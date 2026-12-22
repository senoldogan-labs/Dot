"""The plain sign-in window, cast to the phone (item 3447): DevTools on a random loopback port of its own
(``--remote-debugging-port=0``), never ``[browser] debug_port`` (Dot's own Chrome's, let go of first). Dot speaks
DevTools directly (no Playwright, no automation switches) for a picture of the newest page, the owner's input and
a graceful close that writes the cookies; the Mac window is the fallback. What is typed is kept nowhere (logs and
errors hold kinds only, results the host only); once the phone uses it, ten idle minutes close it."""

import asyncio
import base64
import contextlib
import json
import time
import uuid
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any, Literal, Protocol, Self
from urllib.parse import urlparse

from pydantic import ConfigDict, Field, JsonValue, ValidationError, model_validator
from websockets.asyncio.client import ClientConnection, connect

from dotagent.browser.attach import endpoint_url, parse_port_file
from dotagent.browser.remote_input import InputEvent, KeyPress, PointerDown, PointerMove, PointerUp, TextInput, Wheel
from dotagent.browser.safety import normalize_url
from dotagent.core.errors import BrowserError
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel

_log = get_logger("dotagent.browser.sign_in")

IDLE_TIMEOUT_S: float = 600.0
_PORT_WAIT_S: float = 5.0
_CALL_TIMEOUT_S: float = 10.0
_CAST_EDGE: int = 1280
_CAST_QUALITY: int = 70
# Named keys the screen sends, with the virtual key code Chrome expects beside each.
_KEYS: dict[str, int] = {"Enter": 13, "Tab": 9, "Backspace": 8, "Escape": 27, "Delete": 46, "Space": 32,
                         "ArrowLeft": 37, "ArrowUp": 38, "ArrowRight": 39, "ArrowDown": 40,
                         "Home": 36, "End": 35, "PageUp": 33, "PageDown": 34}  # fmt: skip
_MODIFIERS: dict[str, int] = {"Alt": 1, "Control": 2, "ControlOrMeta": 4, "Meta": 4, "Shift": 8}


class SignInFrame(FrozenModel):
    """One JPEG of the sign-in page, with the host it is on (never the whole address)."""

    host: str
    data: bytes


class SignInInput(FrozenModel):
    """What the owner did: input events, or one move (``go`` back/reload, or ``url``); ``session_id`` names it."""

    session_id: str
    events: list[InputEvent] = Field(default_factory=list, max_length=64)
    go: Literal["back", "reload"] | None = None
    url: str | None = Field(default=None, max_length=2048)

    @model_validator(mode="after")
    def _move_or_events(self) -> Self:  # a move with events would silently drop the events
        if self.events and (self.go is not None or self.url is not None):
            raise ValueError("sign-in input is events or one move, not both")
        return self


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


class _Viewport(_Wire):
    clientWidth: float = 0
    clientHeight: float = 0


class _LayoutMetrics(_Wire):
    cssVisualViewport: _Viewport | None = None
    layoutViewport: _Viewport | None = None


class _HistoryEntry(_Wire):
    id: int


class _NavigationHistory(_Wire):
    entries: list[_HistoryEntry] = Field(default_factory=list)
    currentIndex: int = 0


class _NavigateResult(_Wire):
    errorText: str | None = None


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

    @property
    def returncode(self) -> int | None: ...

    async def wait(self) -> int: ...  # item 3478 waits on the window quitting


class _Refused(Exception):
    """The window refused a call; its words are dropped, as they may quote what was sent."""


def _host(url: str) -> str:
    return urlparse(url).hostname or ""


def _key_params(key: str) -> dict[str, Any]:
    """A key or chord as DevTools dispatch parameters: modifiers as a bitmask, the key, and its text when it types."""
    *chords, name = key.split("+")
    modifiers: int = 0
    for chord in chords:
        modifiers |= _MODIFIERS.get(chord, 0)
    params: dict[str, Any] = {"key": " " if name == "Space" else name, "modifiers": modifiers}
    if name in _KEYS:
        params["windowsVirtualKeyCode"] = _KEYS[name]
        params["nativeVirtualKeyCode"] = _KEYS[name]
    elif len(name) == 1 and not modifiers & 0b110:  # not with Control or Meta: those are shortcuts, not typing
        params["text"] = name
    return params


class SignInSession:
    """One open sign-in window: its id (cast/input/done must name it), its DevTools connection (made when first
    needed) and the idle close. ``endpoint`` names the WebSocket directly (tests); else ``DevToolsActivePort``."""

    def __init__(
        self, window: _Window, profile: Path, *, idle_s: float = IDLE_TIMEOUT_S, endpoint: str | None = None
    ) -> None:
        self.id: str = uuid.uuid4().hex
        self._window: _Window = window
        self._profile: Path = profile
        self._idle_s: float = idle_s
        self._endpoint: str | None = endpoint
        self._ws: ClientConnection | None = None
        self._reader: asyncio.Task[None] | None = None
        self._idle: asyncio.Task[None] | None = None
        self._forgetting: asyncio.Task[None] | None = None
        self._next_call: int = 0
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._frames: asyncio.Queue[tuple[int, str, dict[str, Any] | None]] = asyncio.Queue()
        self._generation: int = 0  # bumped per DevTools connection; its session ids die with it
        self._seen: dict[str, int] = {}
        self._target: str | None = None
        self._page: str | None = None  # the DevTools session of the page the cast and input use
        self._url: str = ""
        self._size: tuple[int, int] = (_CAST_EDGE, 800)
        self._last_used: float = time.monotonic()
        self._phone_used: bool = False  # the idle close starts only once the phone casts or types (item 3478)
        self._closed: bool = False
        self._lock: asyncio.Lock = asyncio.Lock()

    @property
    def host(self) -> str:
        """The host of the page the session is on, as last seen; empty before the first look."""
        return _host(self._url)

    def start(self) -> None:  # once the phone uses it, ten idle minutes (no input, frame or new page) close it
        self._idle = asyncio.create_task(self._close_when_idle())

    def _used(self) -> None:  # the phone cast or typed: the idle close now runs from here
        self._phone_used, self._last_used = True, time.monotonic()

    async def prepare(self) -> None:
        """Reach the window and its newest page, so a cast that cannot start is refused before it streams."""
        self._used()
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
        self._used()
        return SignInFrame(host=self.host, data=jpeg), casting, True

    def _frame_image(self, cast: _ScreencastFrame) -> bytes:
        if (cast.metadata.deviceWidth or 0) > 0 and (cast.metadata.deviceHeight or 0) > 0:
            self._size = (int(cast.metadata.deviceWidth or 0), int(cast.metadata.deviceHeight or 0))
        try:
            return base64.b64decode(cast.data, validate=True)
        except ValueError:
            raise BrowserError("the sign-in window answered in a shape Dot cannot read", {}) from None

    async def input(self, request: SignInInput) -> SignInResult:
        """Do what the owner did on the page, in order, and say the host now; a failure names kinds only."""
        self._used()
        kinds: list[JsonValue] = [event.kind for event in request.events]
        async with self._lock:
            try:
                page: str = await self._page_session()
                width, height = await self._layout_size(page)
                if request.url is not None or request.go is not None:
                    await self._move(request, page)
                    accepted = 1
                else:
                    for event in request.events:
                        await self._dispatch(event, page, width, height)
                    accepted = len(request.events)
                await self._newest_page()
            except Exception as error:  # noqa: BLE001 - raised again below without its words
                _log.warning("sign_in_input_failed", events=kinds, error_type=type(error).__name__)
                raise BrowserError(
                    "the sign-in page did not take the input", {"events": kinds, "error_type": type(error).__name__}
                ) from None
        _log.info("sign_in_input", events=kinds, accepted=accepted)
        return SignInResult(accepted=accepted, host=self.host, width=width, height=height)

    async def done(self) -> None:
        """Close the window gracefully (``Browser.close``, cookies written) and wait; no relaunch of Dot's Chrome."""
        if self._closed:
            return
        try:
            if self._window.returncode is None:
                await self._connect()
                await self._call("Browser.close")
                await asyncio.wait_for(self._window.wait(), _CALL_TIMEOUT_S)
        except Exception as error:  # noqa: BLE001 - said below without its words, which may hold the endpoint
            await self._forget()  # drop the connection only: not closed, so a retry sends Browser.close again
            raise BrowserError(
                "the sign-in window could not be closed from here; quit it on your Mac, or try Done again",
                {"error_type": type(error).__name__},
            ) from None
        self._closed = True  # only once the close is confirmed; a failed Done leaves it open and retryable
        if self._idle is not None and self._idle is not asyncio.current_task():
            self._idle.cancel()
        await self._forget()

    def forget_soon(self) -> None:  # from a callback that cannot wait: it quit on its own
        self._forgetting = asyncio.create_task(self.forget())

    async def forget(self) -> None:  # it quit on its own: stop the idle close, drop the connection
        self._closed = True
        if self._idle is not None and self._idle is not asyncio.current_task():
            self._idle.cancel()
        await self._forget()

    async def _forget(self) -> None:
        if self._reader is not None:
            self._reader.cancel()
            self._reader = None
            self._refuse_waiting()
        if self._ws is not None:
            with contextlib.suppress(Exception):
                await self._ws.close()
            self._ws = None

    async def _close_when_idle(self) -> None:
        while not self._closed and self._window.returncode is None:
            await asyncio.sleep(min(30.0, max(0.01, self._idle_s / 4)))
            async with self._lock:  # a look or an input under way is use: it ends before the window may be closed
                if await self._closed_as_idle():
                    return

    async def _closed_as_idle(self) -> bool:
        """Close the window when it stood unused for the idle time. Returns whether it is closed."""
        if self._ws is not None:  # a page that moved on (signed in on the Mac) is use, though no input came here
            before: str = self._url
            with contextlib.suppress(Exception):
                await self._newest_page()
            if self._url != before:
                self._last_used = time.monotonic()
        if not self._phone_used or time.monotonic() - self._last_used < self._idle_s:
            return False
        _log.info("sign_in_idle_close", idle_s=self._idle_s)
        try:
            await self.done()
        except BrowserError:  # it stays open; the next idle stretch tries again
            self._last_used = time.monotonic()
            return False
        return True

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
        self._refuse_waiting()

    def _refuse_waiting(self) -> None:
        """End the calls that wait for an answer on a connection that is over, which would each wait out their time."""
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

    async def _layout_size(self, page: str) -> tuple[int, int]:  # CSS pixels; the last frame's, when it cannot say
        with contextlib.suppress(Exception):
            metrics: _LayoutMetrics = _validated(
                _LayoutMetrics, await self._call("Page.getLayoutMetrics", session_id=page)
            )
            view: _Viewport | None = metrics.cssVisualViewport or metrics.layoutViewport
            if view is not None and view.clientWidth > 0 and view.clientHeight > 0:
                self._size = (int(view.clientWidth), int(view.clientHeight))
        return self._size

    async def _move(self, request: SignInInput, page: str) -> None:
        if request.go == "reload":
            await self._call("Page.reload", session_id=page)
        elif request.go == "back":
            history: _NavigationHistory = _validated(
                _NavigationHistory, await self._call("Page.getNavigationHistory", session_id=page)
            )
            if 0 < history.currentIndex < len(history.entries):
                entry_id: int = history.entries[history.currentIndex - 1].id
                await self._call("Page.navigateToHistoryEntry", {"entryId": entry_id}, page)
        else:
            url: str = normalize_url(request.url or "")
            if urlparse(url).scheme not in ("http", "https"):
                raise BrowserError("only an http or https address can be opened in the sign-in window", {})
            result: _NavigateResult = _validated(_NavigateResult, await self._call("Page.navigate", {"url": url}, page))
            if result.errorText:
                raise _Refused()

    async def _dispatch(self, event: InputEvent, page: str, width: int, height: int) -> None:
        match event:
            case PointerMove(x=x, y=y) | PointerDown(x=x, y=y) | PointerUp(x=x, y=y):
                kind: str = {"move": "mouseMoved", "down": "mousePressed", "up": "mouseReleased"}[event.kind]
                params: dict[str, Any] = {"type": kind, "x": x * width, "y": y * height}
                if isinstance(event, PointerDown | PointerUp):
                    params["button"], params["clickCount"] = event.button, event.clicks
                await self._call("Input.dispatchMouseEvent", params, page)
            case Wheel(x=x, y=y, dx=dx, dy=dy):
                await self._call(
                    "Input.dispatchMouseEvent",
                    {"type": "mouseWheel", "x": x * width, "y": y * height, "deltaX": dx, "deltaY": dy},
                    page,
                )
            case KeyPress(key=key):
                key_params: dict[str, Any] = _key_params(key)
                await self._call("Input.dispatchKeyEvent", {"type": "keyDown", **key_params}, page)
                await self._call("Input.dispatchKeyEvent", {"type": "keyUp", **key_params}, page)
            case TextInput(text=text):
                await self._call("Input.insertText", {"text": text}, page)
