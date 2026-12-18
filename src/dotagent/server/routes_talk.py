"""Routes of Talk to Dot (item 2652): the owner's switch, a session's ticket, and the session's WebSocket.

``GET /api/voice/talk`` says whether Talk can start and why not; ``PUT /api/voice/talk`` is the owner's switch
(``[voice] live``), from the Mac alone: while it is on, the microphone's audio goes to Google. ``POST
/api/voice/sessions`` checks the switch, Cadence, the key and the chat, and hands out a one-use ticket; the page opens
``/api/voice/live`` and sends the ticket as its first message (:mod:`dotagent.voice.talk_session`). The guard lets that
one WebSocket through, from a page of this Mac's own loopback address (:func:`dotagent.server.guard.check_socket`), or
from Dot Next with a paired phone's own key that no run holds (:func:`dotagent.server.guard.check_phone_socket`, item
2739).
"""

import asyncio
import os
import time
from typing import TYPE_CHECKING

from fastapi import APIRouter, Request, WebSocket

from dotagent.config import VoiceConfig
from dotagent.config_edit import set_voice_live
from dotagent.core.errors import PhoneRefused, TalkError
from dotagent.core.logs import get_logger
from dotagent.core.paths import config_path
from dotagent.secrets import optional_secret
from dotagent.server.context import ServerContext
from dotagent.server.guard import PHONE_STATE, mac_only_context
from dotagent.server.views import TalkOpen, TalkReport, TalkSwitch, TalkTicketView, TalkView
from dotagent.voice.talk_bridge import TalkBridge
from dotagent.voice.talk_chat import TalkChat
from dotagent.voice.talk_choice import TalkChoice, parse_choice
from dotagent.voice.talk_session import (
    ControlReader,
    ConversationFactory,
    FactoryMaker,
    Readiness,
    RefusalCode,
    TalkLimits,
    cadence_factory,
    load_judge,
    serve_talk,
    talk_refusal,
    unsafe_environment,
)
from dotagent.voice.talk_tickets import TICKET_S, Tickets
from dotagent.voice.talk_words import SPOKEN_CHARS, WORDS, TalkWords

if TYPE_CHECKING:
    from cadence.local.turn_end import Judge

log = get_logger(__name__)

_REFUSALS: dict[RefusalCode, str] = {
    "off": "Talk to Dot is off: switch it on in Settings › General › Voice",
    "unavailable": "Talk to Dot needs a Mac with Apple silicon: its voice does not run on this Mac",
    "missing_key": "Talk to Dot needs your Google AI Studio key: add it in Settings › AI services › Google",
    "unsafe_environment": "the daemon's environment sets CADENCE_SMART_TURN, a voice model Dot cannot check: remove it",
    "talking": "a Talk session is already open: end it first",
}


async def _readiness(ctx: ServerContext, state: dict[str, bool], cadence: bool) -> Readiness:
    key_name: str = ctx.runtime.config.providers.google.api_key_env
    key: str | None = await asyncio.to_thread(optional_secret, key_name)
    return Readiness(
        live=state["live"], cadence=cadence, key=bool(key), unsafe_environment=unsafe_environment(dict(os.environ))
    )


async def _talk_view(ctx: ServerContext, tickets: Tickets, state: dict[str, bool], cadence: bool) -> TalkView:
    voice: VoiceConfig = ctx.runtime.config.voice
    return TalkView(
        live=state["live"],
        refusal=talk_refusal(await _readiness(ctx, state, cadence)),
        language=voice.language,
        talking_in=await tickets.talking_in(),
    )


async def _switch_talk(
    ctx: ServerContext,
    tickets: Tickets,
    state: dict[str, bool],
    cadence: bool,
    request: TalkSwitch,
    http: Request,
) -> TalkView:
    if isinstance(getattr(http.state, PHONE_STATE, None), str):
        raise PhoneRefused(
            "Talk to Dot is switched on on your Mac, in Settings › General › Voice",
            mac_only_context("Settings › General › Voice"),
        )
    await asyncio.to_thread(set_voice_live, config_path(), request.live)
    state["live"] = request.live
    log.info("talk_switched", on=request.live)
    return await _talk_view(ctx, tickets, state, cadence)


async def _open_session(
    ctx: ServerContext, tickets: Tickets, state: dict[str, bool], cadence: bool, request: TalkOpen
) -> TalkTicketView:
    refusal: RefusalCode | None = talk_refusal(await _readiness(ctx, state, cadence))
    if refusal is not None:
        raise TalkError(_REFUSALS[refusal], {"code": refusal})
    await ctx.runtime.store.get_thread(request.thread_id)
    ticket: str | None = await tickets.issue(request.thread_id, time.time(), request.switch)
    if ticket is None:
        raise TalkError(_REFUSALS["talking"], {"code": "talking", "chat": await tickets.talking_in()})
    log.info("talk_ticket_issued", chat=request.thread_id)
    return TalkTicketView(ticket=ticket, seconds=TICKET_S)


def _report_fields(request: TalkReport) -> dict[str, object]:
    """The structured log fields of a client's audio report, with levels rounded to three places."""
    return {
        "phase": request.phase,
        "audio_context": request.audio_context,
        "sample_rate": request.sample_rate,
        "microphone": request.microphone,
        "played": request.played,
        "level": round(request.level, 3),
        "why": request.why,
        "input_rate": request.input_rate,
        "input_channels": request.input_channels,
        "frames_sent": request.frames_sent,
        "mic_level": None if request.mic_level is None else round(request.mic_level, 3),
    }


def _bridge_for(ctx: ServerContext, words: TalkWords, thread_id: str) -> TalkBridge:
    chat: TalkChat = TalkChat(ctx.manager, ctx.runtime.store, ctx.runtime.bus, thread_id)
    return TalkBridge(
        ctx.manager,
        ctx.runtime.store,
        ctx.runtime.bus,
        thread_id,
        words,
        SPOKEN_CHARS,
        ctx.runtime.workspace,
        chat,
    )


async def _serve_live(
    ctx: ServerContext,
    tickets: Tickets,
    state: dict[str, bool],
    maker: FactoryMaker,
    read_control: ControlReader,
    cadence: bool,
    ws: WebSocket,
) -> None:
    voice: VoiceConfig = ctx.runtime.config.voice
    words: TalkWords = WORDS[voice.language]
    key_name: str = ctx.runtime.config.providers.google.api_key_env
    key: str | None = await asyncio.to_thread(optional_secret, key_name) if state["live"] and cadence else None
    if key is None:
        # Switched off, no Cadence or no key since the ticket: refused before the socket is accepted.
        log.warning("talk_socket_refused", live=state["live"], cadence=cadence)
        await ws.close(1008)
        return

    # The call screen's voice and pace ride on the socket's address (item 2767); only listed names get through.
    choice: TalkChoice = parse_choice(ws.query_params.get("voice"))

    async def factory() -> ConversationFactory:
        return await maker(voice, words, key, choice)

    await serve_talk(
        ws,
        tickets,
        factory,
        read_control,
        lambda thread_id: _bridge_for(ctx, words, thread_id),
        words,
        TalkLimits(idle_s=voice.idle_minutes * 60, most_s=voice.most_minutes * 60),
        lambda: state["live"],
    )


def talk_router(
    ctx: ServerContext, make_factory: FactoryMaker | None, read_control: ControlReader, cadence: bool
) -> APIRouter:
    """The Talk routes. ``make_factory`` builds Cadence's conversations (``None``: Cadence's own, :func:`real_factory`);
    ``cadence`` is whether Cadence is on this Mac."""
    router: APIRouter = APIRouter(prefix="/api")
    tickets: Tickets = Tickets()
    state: dict[str, bool] = {"live": ctx.runtime.config.voice.live}
    maker: FactoryMaker = real_factory() if make_factory is None else make_factory

    @router.get("/voice/talk")
    async def talk_state() -> TalkView:
        return await _talk_view(ctx, tickets, state, cadence)

    @router.put("/voice/talk")
    async def switch(request: TalkSwitch, http: Request) -> TalkView:
        """The owner's switch, from the Mac: a phone's key may not send the room's audio to Google."""
        return await _switch_talk(ctx, tickets, state, cadence, request, http)

    @router.post("/voice/sessions")
    async def open_session(request: TalkOpen) -> TalkTicketView:
        return await _open_session(ctx, tickets, state, cadence, request)

    @router.post("/voice/report", status_code=204)
    async def report(request: TalkReport) -> None:
        """What the page saw of its own audio (item 2704): logged beside the session's own counts, so that a session
        nothing came back from shows whether the page's audio never ran or the voice never spoke; Dot Next's also says
        its microphone's format, the frames it sent and how loud it was (item 2743)."""
        log.info("talk_page_report", **_report_fields(request))

    @router.websocket("/voice/live")
    async def live(ws: WebSocket) -> None:
        await _serve_live(ctx, tickets, state, maker, read_control, cadence, ws)

    return router


def real_factory() -> FactoryMaker:
    """Cadence's Gemini Live conversations, with Smart Turn loaded once, at the first session that got past its
    ticket."""
    judges: list[Judge | None] = []
    lock: asyncio.Lock = asyncio.Lock()

    async def make(voice: VoiceConfig, words: TalkWords, key: str, choice: TalkChoice) -> ConversationFactory:
        async with lock:
            if not judges:
                judges.append(await load_judge())
        return cadence_factory(voice.language, words, voice.model, key, judges[0], choice)

    return make
