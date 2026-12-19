"""The plain sign-in window, cast to the phone (item 3447): Dot speaks the DevTools protocol directly (no Playwright,
no automation switches) to its own random loopback port. The cast and wire shapes; wiring is item 3478.
"""

import asyncio
import base64
import contextlib
import json
import time
import uuid
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any, Literal, Protocol
from urllib.parse import urlparse

from pydantic import ConfigDict, Field, JsonValue, ValidationError
from websockets.asyncio.client import ClientConnection, connect

from dotagent.browser.attach import endpoint_url, parse_port_file
from dotagent.browser.remote_input import InputEvent
from dotagent.core.errors import BrowserError
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel

_log = get_logger("dotagent.browser.sign_in")

_PORT_WAIT_S: float = 5.0
_CALL_TIMEOUT_S: float = 10.0
_CAST_EDGE: int = 1280
_CAST_QUALITY: int = 70


class SignInFrame(FrozenModel):
    """One JPEG of the sign-in page, with the host it is on (never the whole address)."""

    host: str
    data: bytes


class SignInInput(FrozenModel):
    """What the owner did: input events, or one move (``go`` back/reload, or ``url``)."""

    session_id: str
    events: list[InputEvent] = Field(default_factory=list, max_length=64)
    go: Literal["back", "reload"] | None = None
    url: str | None = Field(default=None, max_length=2048)


class SignInDone(FrozenModel):
    """The owner is done: close the window ``session_id`` names gracefully."""

    session_id: str


class SignInResult(FrozenModel):
    """What the page took: events (a move counts one), the host, and its size in CSS pixels."""

    accepted: int
    host: str
    width: int
    height: int


class _Wire(FrozenModel):
    """A DevTools answer, as much of it as Dot reads; Chrome says more, which is left out. The page influences
    these answers, so none of one is used before it is validated into a model here."""

    model_config = ConfigDict(frozen=True, extra="ignore")


class _TargetInfo(_Wire):
    targetId: str
    type: str
    url: str = ""


class _Targets(_Wire):
    targetInfos: list[_TargetInfo]


class _AttachResult(_Wire):
    sessionId: str


class _ScreencastMetadata(_Wire):
    deviceWidth: float | None = None
    deviceHeight: float | None = None


class _ScreencastFrame(_Wire):
    data: str
    sessionId: int
    metadata: _ScreencastMetadata = Field(default_factory=_ScreencastMetadata)


class _Message(_Wire):
    id: int | None = None
    method: str | None = None
    sessionId: str | None = None
    params: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    error: JsonValue = None


def _validated[ModelT: FrozenModel](model: type[ModelT], raw: object) -> ModelT:
    """One DevTools answer as its model; a shape Dot cannot read is a BrowserError naming no content."""
    try:
        return model.model_validate(raw)
    except ValidationError:
        raise BrowserError("the sign-in window answered in a shape Dot cannot read", {}) from None


def encode_sign_in_frame(frame: SignInFrame) -> bytes:
    """One sign-in frame as a server-sent event, the shape of a run's cast with the host where its address is."""
    data: str = json.dumps({"host": frame.host, "jpeg_b64": base64.b64encode(frame.data).decode()})
    return f"event: frame\ndata: {data}\n\n".encode()


class _Window(Protocol):
    """The sign-in window's process, as much of it as the session needs."""

    returncode: int | None

    async def wait(self) -> int: ...  # item 3478 waits on the window quitting


class _Refused(Exception):
    """The window refused a call; its words are dropped, as they may quote what was sent."""


def _host(url: str) -> str:
    return urlparse(url).hostname or ""


class SignInSession:
    """One open sign-in window and its DevTools connection, made when first needed. ``endpoint`` names the
    WebSocket directly (the tests' stand-in); else it is read from ``DevToolsActivePort``, never logged."""

    def __init__(self, window: _Window, profile: Path, *, endpoint: str | None = None) -> None:
        self.id: str = uuid.uuid4().hex
        self._window: _Window = window
        self._profile: Path = profile
        self._endpoint: str | None = endpoint
        self._ws: ClientConnection | None = None
        self._reader: asyncio.Task[None] | None = None
        self._forgetting: asyncio.Task[None] | None = None
        self._next_call: int = 0
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._frames: asyncio.Queue[tuple[int, str, dict[str, Any] | None]] = asyncio.Queue()
        self._generation: int = 0  # bumped per DevTools connection; its session ids die with it
        self._seen: dict[str, int] = {}
        self._target: str | None = None
        self._page: str | None = None  # the DevTools session of the page the cast and input use
        self._url: str = ""
        self._size: tuple[int, int] = (_CAST_EDGE, 800)  # item 3478 maps phone taps with it
        self._closed: bool = False
        self._lock: asyncio.Lock = asyncio.Lock()

    @property
    def host(self) -> str:
        """The host of the page the session is on, as last seen; empty before the first look."""
        return _host(self._url)

    async def prepare(self) -> None:
        """Reach the window and its newest page, so a cast that cannot start is refused before it streams."""
        async with self._lock:
            await self._page_session()

    async def frames(self) -> AsyncGenerator[SignInFrame | None]:
        """JPEG frames of the newest page (a popup is followed) while the caller reads; ``None`` once a second
        in between, so the caller can keep the stream alive. Nothing is cast while nobody reads this."""
        casting: tuple[int, str] | None = None  # (connection generation, page session)
        try:
            while not self._closed and self._window.returncode is None:
                casting = await self._ensure_cast(casting)
                frame, casting, should_yield = await self._next_frame(casting)
                if should_yield:
                    yield frame
        finally:
            if casting is not None and casting[0] == self._generation and self._ws is not None:
                await self._stop_cast(casting[1])

    async def _ensure_cast(self, casting: tuple[int, str] | None) -> tuple[int, str]:
        async with self._lock:
            page: str = await self._page_session()
            if (self._generation, page) == casting:
                return casting
            if casting is not None and casting[0] == self._generation:
                await self._stop_cast(casting[1])
            params: dict[str, Any] = {"format": "jpeg", "quality": _CAST_QUALITY, "maxWidth": _CAST_EDGE,
                                      "maxHeight": _CAST_EDGE, "everyNthFrame": 1}  # fmt: skip
            await self._call("Page.startScreencast", params, page)
            return (self._generation, page)

    async def _next_frame(
        self, casting: tuple[int, str] | None
    ) -> tuple[SignInFrame | None, tuple[int, str] | None, bool]:
        try:
            generation, _session, frame = await asyncio.wait_for(self._frames.get(), 1.0)
        except TimeoutError:
            return None, casting, True
        if frame is None or generation != self._generation:  # the reader ended, or a dead connection's frame
            return None, None if frame is None and generation == self._generation else casting, False
        cast: _ScreencastFrame = _validated(_ScreencastFrame, frame)
        jpeg: bytes = self._frame_image(cast)
        if self._reader is not None and not self._reader.done() and casting is not None:
            await self._call("Page.screencastFrameAck", {"sessionId": cast.sessionId}, casting[1])
        else:
            casting = None  # it died under this frame; the next look reconnects and recasts
        return SignInFrame(host=self.host, data=jpeg), casting, True

    def _frame_image(self, cast: _ScreencastFrame) -> bytes:
        if (cast.metadata.deviceWidth or 0) > 0 and (cast.metadata.deviceHeight or 0) > 0:
            self._size = (int(cast.metadata.deviceWidth or 0), int(cast.metadata.deviceHeight or 0))
        try:
            return base64.b64decode(cast.data, validate=True)
        except ValueError:
            raise BrowserError("the sign-in window answered in a shape Dot cannot read", {}) from None

    def forget_soon(self) -> None:
        """Forget the window from a callback that cannot wait (item 3478: it quit on its own)."""
        self._forgetting = asyncio.create_task(self.forget())

    async def forget(self) -> None:
        """Forget a window that quit on its own: drop the DevTools connection."""
        self._closed = True
        await self._forget()

    async def _forget(self) -> None:
        if self._reader is not None:
            self._reader.cancel()
            self._reader = None
        if self._ws is not None:
            with contextlib.suppress(Exception):
                await self._ws.close()
            self._ws = None

    async def _connect(self) -> ClientConnection:
        if self._ws is not None and self._reader is not None and not self._reader.done():
            return self._ws
        if self._ws is not None:  # the reader died: drop the connection and make a new one at once
            with contextlib.suppress(Exception):
                await self._ws.close()
            self._ws, self._reader = None, None
        try:
            endpoint: str = self._endpoint or await self._read_endpoint()
            self._ws = await connect(endpoint, max_size=16 * 1024 * 1024)
        except Exception as error:  # noqa: BLE001 - said below without its words, which may hold the endpoint
            raise BrowserError(
                "the sign-in window could not be reached; finish signing in on your Mac",
                {"error_type": type(error).__name__},
            ) from None
        self._generation += 1
        self._target, self._page = None, None  # session ids belong to the connection they attached on
        while not self._frames.empty():
            self._frames.get_nowait()
        self._reader = asyncio.create_task(self._read())
        return self._ws

    async def _read_endpoint(self) -> str:
        """Where the window listens, from its profile's port file, waited for briefly while Chrome starts."""
        port_file: Path = self._profile / "DevToolsActivePort"
        deadline: float = time.monotonic() + _PORT_WAIT_S
        while True:
            try:
                text: str = await asyncio.to_thread(port_file.read_text, encoding="utf-8")
                return endpoint_url(parse_port_file(text, port_file))
            except (OSError, BrowserError):
                if time.monotonic() >= deadline or self._window.returncode is not None:
                    raise
                await asyncio.sleep(0.1)

    async def _read(self) -> None:
        assert self._ws is not None
        generation: int = self._generation
        try:
            async for raw in self._ws:
                try:
                    message: _Message = _Message.model_validate_json(raw)
                except ValidationError as error:
                    _log.warning("sign_in_message_unreadable", error_type=type(error).__name__)
                    continue
                if message.id is not None:
                    future: asyncio.Future[dict[str, Any]] | None = self._pending.pop(message.id, None)
                    if future is not None and not future.done():
                        if message.error is not None:
                            future.set_exception(_Refused())
                        else:
                            future.set_result(message.result or {})
                elif message.method == "Page.screencastFrame":
                    self._frames.put_nowait((generation, message.sessionId or "", message.params))
        except Exception as error:  # noqa: BLE001 - the calls waiting below are told, without words
            _log.warning("sign_in_read_failed", error_type=type(error).__name__)
        self._frames.put_nowait((generation, "", None))  # tell frames() this connection is over
        for future in self._pending.values():
            if not future.done():
                future.set_exception(_Refused())
        self._pending.clear()

    async def _call(
        self, method: str, params: dict[str, Any] | None = None, session_id: str | None = None
    ) -> dict[str, Any]:
        ws: ClientConnection = await self._connect()
        self._next_call += 1
        call_id: int = self._next_call
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[call_id] = future
        message: dict[str, Any] = {"id": call_id, "method": method, "params": params or {}}
        if session_id is not None:
            message["sessionId"] = session_id
        try:
            await ws.send(json.dumps(message))
            return await asyncio.wait_for(future, _CALL_TIMEOUT_S)
        except asyncio.CancelledError:
            self._pending.pop(call_id, None)
            raise
        except Exception as error:  # noqa: BLE001 - said below without its words, which may quote what was sent
            self._pending.pop(call_id, None)
            raise BrowserError(
                "the sign-in window did not answer; finish signing in on your Mac",
                {"error_type": type(error).__name__},
            ) from None

    async def _newest_page(self) -> str | None:
        """The newest page target's id (a popup opened later wins), remembering its address for the host."""
        targets: _Targets = _validated(_Targets, await self._call("Target.getTargets"))
        pages: list[_TargetInfo] = [t for t in targets.targetInfos if t.type == "page"]
        for page in pages:
            self._seen.setdefault(page.targetId, len(self._seen))
        if not pages:
            return None
        newest: _TargetInfo = max(pages, key=lambda page: self._seen[page.targetId])
        self._url = newest.url
        return newest.targetId

    async def _page_session(self) -> str:
        """The DevTools session of the newest page, attached to when it is a page not attached to yet."""
        target: str | None = await self._newest_page()
        if target is None:
            raise BrowserError("the sign-in window has no page open", {})
        if target != self._target or self._page is None:
            attach: _AttachResult = _validated(
                _AttachResult, await self._call("Target.attachToTarget", {"targetId": target, "flatten": True})
            )
            self._target, self._page = target, attach.sessionId
        return self._page

    async def _stop_cast(self, page: str) -> None:
        try:
            await self._call("Page.stopScreencast", session_id=page)
        except Exception as error:  # noqa: BLE001 - the cast is stopping either way; the class only is logged
            _log.warning("sign_in_stop_cast_failed", error_type=type(error).__name__)
        while not self._frames.empty():  # an old page's frame must never wear the new page's host
            self._frames.get_nowait()
