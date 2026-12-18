"""Routes for the composer's microphone: whether this Mac can write down what the owner says, and writing it down as
it is said (items 626, 969); in Dot.app (item 636) System Settings, shown where the owner allows Dot the microphone.

The page records the voice itself and streams it here while the owner speaks: it opens a stream as the microphone is
pressed, sends the sound in numbered pieces, and ends the stream with the tick, which answers with the words a moment
later; the cross drops it. The Mac writes it down with macOS's own dictation model, on the device
(:mod:`dotagent.voice`). The routes are behind the API token like every other: a phone paired with Settings › Devices
reaches them as it reaches the composer. The sound and the words are never logged and never kept.

macOS refuses the microphone to a Dot.app, and the page there asks the Mac to show System Settings at the pane where
Dot is switched on, from this Mac's own address alone (a phone has no use for it). It is shown only for a Dot.app that
asks macOS for the microphone: one built before item 594 is given none whatever System Settings shows
(:mod:`dotagent.voice.desktopapp`), and the answer says so. No setting is changed: the owner switches Dot on.
"""

import asyncio
import base64
import binascii

from fastapi import APIRouter, Request

from dotagent.core.errors import InvalidValueError
from dotagent.core.logs import get_logger
from dotagent.server.routes_accounts import refuse_unless_on_this_mac
from dotagent.server.views import (
    TranscriptView,
    VoiceAllowRequest,
    VoiceAllowView,
    VoicePiece,
    VoiceStreamOpen,
    VoiceStreamView,
)
from dotagent.voice.desktopapp import AppState, DesktopApp, Opener, open_url, settings_url
from dotagent.voice.helper import Ability, Transcriber

log = get_logger(__name__)


async def _ability(transcriber: Transcriber) -> Ability:
    """Whether this Mac can write a recording down, building the program in the background when it can."""
    ability: Ability = await transcriber.ability()
    if ability.transcribe:
        transcriber.warm()
    return ability


async def _open_stream(transcriber: Transcriber, request: VoiceStreamOpen) -> VoiceStreamView:
    """Open a stream in the asked language, starting the program that writes it down."""
    return VoiceStreamView(id=await transcriber.open(request.language))


def _decode_piece(request: VoicePiece) -> bytes:
    """The piece's sound as 16-bit samples, refusing what is not valid base64 or not whole samples."""
    try:
        data: bytes = base64.b64decode(request.data_b64, validate=True)
    except binascii.Error as error:
        raise InvalidValueError("the sound is not valid base64", {"piece": request.piece}) from error
    if len(data) % 2 != 0:
        raise InvalidValueError("the sound is not 16-bit samples", {"piece": request.piece, "bytes": len(data)})
    return data


async def _feed_stream(transcriber: Transcriber, stream_id: str, request: VoicePiece) -> None:
    """Give the stream its next piece of sound, decoded and checked first."""
    await transcriber.feed(stream_id, request.piece, _decode_piece(request))


async def _end_stream(transcriber: Transcriber, stream_id: str) -> TranscriptView:
    """End the stream and answer with its words, empty when nothing was heard."""
    return TranscriptView(text=await transcriber.end(stream_id))


async def _drop_stream(transcriber: Transcriber, stream_id: str) -> None:
    """Drop the stream, writing nothing down."""
    await transcriber.drop(stream_id)


async def _allow(app: DesktopApp, opener: Opener, request: Request, body: VoiceAllowRequest) -> VoiceAllowView:
    """Show System Settings at the pane, from this Mac's own address alone and never for an old Dot.app."""
    refuse_unless_on_this_mac(
        request,
        "System Settings opens on the Mac itself: ask for it at the Mac's own address, not from another device",
    )
    state: AppState = await asyncio.to_thread(app.state)
    if state == "old":
        log.info("voice_allow_old_app", pane=body.pane)
        return VoiceAllowView(opened=False, app=state)
    await asyncio.to_thread(opener, settings_url(body.pane))
    log.info("voice_allow_opened", pane=body.pane, app=state)
    return VoiceAllowView(opened=True, app=state)


def _add_voice(router: APIRouter, transcriber: Transcriber) -> None:
    """Register ``GET /voice``."""

    @router.get("/voice")
    async def voice() -> Ability:
        """Whether this Mac can write a recording down and, when it cannot, why in plain words and what to do. A page
        asks as it starts, in the background; when the Mac can, the program that does it is built now in the background,
        so that the first recording does not wait for the compiler. What the Mac has to build with is asked of the Mac
        once and remembered (``Transcriber``), not at each ask."""
        return await _ability(transcriber)


def _add_open_stream(router: APIRouter, transcriber: Transcriber) -> None:
    """Register ``POST /voice/streams``."""

    @router.post("/voice/streams")
    async def open_stream(request: VoiceStreamOpen) -> VoiceStreamView:
        """Open a stream in ``language``: the program that writes down starts now, while the microphone opens. 422 with
        what to do when the Mac cannot (``context.code``: ``unavailable``, ``busy``, ``failed``) or the language is no
        tag."""
        return await _open_stream(transcriber, request)


def _add_feed_stream(router: APIRouter, transcriber: Transcriber) -> None:
    """Register ``POST /voice/streams/{stream_id}/audio``."""

    @router.post("/voice/streams/{stream_id}/audio", status_code=204)
    async def feed_stream(stream_id: str, request: VoicePiece) -> None:
        """The stream's next piece of sound. 404 for a stream that is no longer open; 422 for a piece out of turn, one
        past five minutes, or a program that could not go on (``unsupported-language``)."""
        await _feed_stream(transcriber, stream_id, request)


def _add_end_stream(router: APIRouter, transcriber: Transcriber) -> None:
    """Register ``POST /voice/streams/{stream_id}/end``."""

    @router.post("/voice/streams/{stream_id}/end")
    async def end_stream(stream_id: str) -> TranscriptView:
        """The owner's tick: the words of the stream, empty when nothing was heard. 404 for a stream that is no longer
        open; 422 with what to do when the Mac could not write it down."""
        return await _end_stream(transcriber, stream_id)


def _add_drop_stream(router: APIRouter, transcriber: Transcriber) -> None:
    """Register ``DELETE /voice/streams/{stream_id}``."""

    @router.delete("/voice/streams/{stream_id}", status_code=204)
    async def drop_stream(stream_id: str) -> None:
        """The owner's cross, or a page that leaves: the stream ends and nothing is written down."""
        await _drop_stream(transcriber, stream_id)


def _add_allow(router: APIRouter, app: DesktopApp, opener: Opener) -> None:
    """Register ``POST /voice/allow``."""

    @router.post("/voice/allow")
    async def allow(request: Request, body: VoiceAllowRequest) -> VoiceAllowView:
        """Show System Settings at the pane where Dot is allowed the microphone or speech recognition (item 636), for
        the Dot.app that was refused it, unless that Dot.app was built before it asked macOS for either: then nothing is
        shown and the answer says ``old``. Refused from any address but this Mac's own: a phone's key with the Mac-only
        shape (403, item 3288), any other caller 422."""
        return await _allow(app, opener, request, body)


def voice_router(
    transcriber: Transcriber, desktop_app: DesktopApp | None = None, opener: Opener = open_url
) -> APIRouter:
    """The voice routes. ``transcriber`` is the runtime's, which ``watch_video`` writes down with too (item 1212);
    ``desktop_app`` reads the Dot.app that runs and ``opener`` shows System Settings; a test gives its own of each."""
    router: APIRouter = APIRouter(prefix="/api")
    app: DesktopApp = DesktopApp() if desktop_app is None else desktop_app
    _add_voice(router, transcriber)
    _add_open_stream(router, transcriber)
    _add_feed_stream(router, transcriber)
    _add_end_stream(router, transcriber)
    _add_drop_stream(router, transcriber)
    _add_allow(router, app, opener)
    return router
