"""The socket on which a phone that holds the Mac says what the finger does (item 4027).

``WS /api/desktop/control``: the guard lets only a paired phone's key reach it. The first message names the hold, which
has to be live and that phone's own (:mod:`dotagent.server.routes_desktop_hold`), and the answer says how large the
display is and where the count of messages goes on. From then on each message is a
:class:`~dotagent.desktop.control_events.ControlBatch`, and what was done, refused or over comes back. A socket that
breaks lets go of what it pressed and leaves the hold its time to live, within which the phone may open another; the
newest is the one that counts.

A message is never logged or repeated in an error, as it may hold what the owner typed: only its length is.
"""

import asyncio
from contextlib import suppress
from functools import partial
from importlib import import_module
from typing import TYPE_CHECKING, Literal

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import Field, ValidationError

from dotagent.core.errors import DesktopError
from dotagent.core.logs import get_logger
from dotagent.core.paths import failsafe_path
from dotagent.core.types import FrozenModel
from dotagent.desktop.control_events import ControlBatch
from dotagent.desktop.remote_hold import HoldRefused, Lease
from dotagent.server.context import ServerContext
from dotagent.server.guard import PHONE_STATE

if TYPE_CHECKING:
    from dotagent.desktop.control_hand import ControlHand, ControlTold

log = get_logger(__name__)

_FIRST_S: float = 5.0
_MESSAGE_CHARS: int = 32_768
_POLICY: int = 1008
# How long an application may take to say where its keyboard is, asked as words are typed for the phone.
_FIELD_S: float = 0.1


class ControlHello(FrozenModel):
    hold_id: str = Field(min_length=1, max_length=64)


class ControlReady(FrozenModel):
    kind: Literal["ready"] = "ready"
    width: float
    height: float
    applied_seq: int
    # This Mac takes ``correct`` events (item 4175), which a phone sends to no Mac that does not say so.
    corrects: Literal[True] = True


class ControlNotReady(FrozenModel):
    kind: Literal["not_ready"] = "not_ready"
    reason: str


async def _mac_hand(
    ctx: ServerContext, told: "asyncio.Queue[ControlTold]", loop: asyncio.AbstractEventLoop
) -> "ControlHand":
    """The hand of this Mac. macOS says where its keyboard has each character on the main thread alone, which is the
    event loop's; the rest is asked on another."""
    keyboard = await asyncio.to_thread(import_module, "dotagent.desktop.control_input")
    return await asyncio.to_thread(_made_hand, ctx, told, loop, keyboard.layout_codes())


def _made_hand(
    ctx: ServerContext,
    told: "asyncio.Queue[ControlTold]",
    loop: asyncio.AbstractEventLoop,
    codes: dict[str, tuple[int, bool]],
) -> "ControlHand":
    import Quartz

    from dotagent.desktop import apps, ax, input, perms, screen
    from dotagent.desktop.control_hand import ControlHand
    from dotagent.desktop.control_target import MacReader, MainDisplay, TargetJudge
    from dotagent.desktop.types import Rect

    perms.require_accessibility()

    def main_display() -> MainDisplay:
        display_id: int = int(Quartz.CGMainDisplayID())
        bounds = Quartz.CGDisplayBounds(display_id)
        return MainDisplay(display_id, Rect(bounds.origin.x, bounds.origin.y, bounds.size.width, bounds.size.height))

    def post(event: input.CGEvent) -> None:
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)

    def tell(what: "ControlTold") -> None:
        loop.call_soon_threadsafe(told.put_nowait, what)

    reader: MacReader = MacReader(
        screen.windows_on_screen,
        screen.screen_state,
        apps.frontmost_pid,
        partial(ax.keyboard_field, timeout_s=_FIELD_S),
        apps.bundle_ids,
        main_display,
    )
    return ControlHand(ctx.remote_hold, TargetJudge(reader), codes, post, tell, failsafe_path().exists)


async def _hello(ws: WebSocket) -> str | None:
    try:
        async with asyncio.timeout(_FIRST_S):
            return ControlHello.model_validate_json(await ws.receive_text()).hold_id
    except (TimeoutError, ValidationError):
        return None


async def _tell_phone(ws: WebSocket, told: "asyncio.Queue[ControlTold]") -> None:
    """Send what the hand says until the hold is over."""
    while True:
        what: ControlTold = await told.get()
        await ws.send_text(what.model_dump_json())
        if what.kind == "ended":
            await ws.close()
            return


async def _hear_phone(ws: WebSocket, hand: "ControlHand") -> None:
    while True:
        message: str = await ws.receive_text()
        try:
            if len(message) > _MESSAGE_CHARS:
                raise ValueError("too long")
            batch: ControlBatch = ControlBatch.model_validate_json(message)
        except ValueError:  # pydantic's own is one, whose words would repeat the message
            log.warning("desktop_control_unreadable", chars=len(message))
            await ws.close(_POLICY)
            return
        if not hand.submit(batch):
            log.warning("desktop_control_flooded")
            await ws.close(_POLICY)
            return


async def _serve(
    ws: WebSocket, hand: "ControlHand", told: "asyncio.Queue[ControlTold]", stopping: asyncio.Event
) -> None:
    """Both directions, until either ends or the daemon stops."""
    tasks: tuple[asyncio.Task[None] | asyncio.Task[bool], ...] = (
        asyncio.create_task(_hear_phone(ws, hand)),
        asyncio.create_task(_tell_phone(ws, told)),
        asyncio.create_task(stopping.wait()),
    )
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        for ended in await asyncio.gather(*tasks, return_exceptions=True):
            # A phone that went away is no failure: Starlette says it with either of these two.
            if isinstance(ended, Exception) and not isinstance(ended, WebSocketDisconnect | RuntimeError):
                log.error("desktop_control_socket_failed", error_type=type(ended).__name__)


async def _control(ctx: ServerContext, ws: WebSocket, phone: str) -> None:
    hold_id: str | None = await _hello(ws)
    if hold_id is None:
        await ws.close(_POLICY)
        return
    told: asyncio.Queue[ControlTold] = asyncio.Queue()
    try:
        ctx.remote_hold.heartbeat(phone, hold_id, ctx.remote_hold.now())  # this phone's own live hold, before any work
        hand: ControlHand = await _mac_hand(ctx, told, asyncio.get_running_loop())
        lease: Lease = hand.take(phone, hold_id)
    except (HoldRefused, DesktopError, ImportError) as error:
        reason: str = error.reason if isinstance(error, HoldRefused) else str(error)
        log.info("desktop_control_refused", phone=phone, reason=reason)
        await ws.send_text(ControlNotReady(reason=reason).model_dump_json())
        await ws.close(_POLICY)
        return
    try:
        size = hand.display.bounds
        await ws.send_text(
            ControlReady(width=size.width, height=size.height, applied_seq=lease.applied_seq).model_dump_json()
        )
        hand.start()
        log.info("desktop_control_opened", phone=phone)
        await _serve(ws, hand, told, ctx.stopping)
    finally:
        hand.close()
        log.info("desktop_control_closed", phone=phone)


def desktop_control_router(ctx: ServerContext) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")

    @router.websocket("/desktop/control")
    async def control(ws: WebSocket) -> None:
        phone: object = getattr(ws.state, PHONE_STATE, None)
        if not isinstance(phone, str):  # the guard lets no other through; asked again where it matters
            await ws.close(_POLICY)
            return
        await ws.accept()
        with suppress(WebSocketDisconnect):
            await _control(ctx, ws, phone)

    return router
