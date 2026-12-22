"""The sign-in window cast to the phone (item 3447), against a stand-in DevTools server: no real Chrome."""

import asyncio
import base64
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs
from websockets.asyncio.server import Server, ServerConnection, serve

from dotagent.browser.login import chrome_arguments
from dotagent.browser.sign_in import SignInInput, SignInSession, encode_sign_in_frame
from dotagent.core.errors import BrowserError, RunConflict
from dotagent.server.routes_browser import _sign_in_session

pytestmark = pytest.mark.asyncio

SECRET: str = "typed-secret-3447"
_URL: str = "https://accounts.example.com/login?code=sign-in-code"


class FakeChrome:
    """A DevTools server that answers as Chrome does for the calls the sign-in session makes, and notes them."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.targets: list[dict[str, Any]] = [{"targetId": "t1", "type": "page", "url": _URL}]
        self.fail_insert: bool = False
        self.fail_close: bool = False
        self.closed: asyncio.Event = asyncio.Event()
        self.malformed: bool = False
        self.sockets: list[ServerConnection] = []
        self.attaches: int = 0
        self.attaching: asyncio.Event = asyncio.Event()
        self.may_attach: asyncio.Event = asyncio.Event()  # cleared, Chrome answers all but an attach
        self.may_attach.set()
        self.late: list[asyncio.Task[None]] = []

    def sent(self, method: str) -> list[dict[str, Any]]:
        return [call for call in self.calls if call["method"] == method]

    async def handle(self, ws: ServerConnection) -> None:
        self.sockets.append(ws)
        async for raw in ws:
            message: dict[str, Any] = json.loads(raw)
            self.calls.append(message)
            method: str = message["method"]
            params: dict[str, Any] = message.get("params") or {}
            if method == "Browser.close" and self.fail_close:
                self.fail_close = False
                await ws.send(json.dumps({"id": message["id"], "error": {"code": -1, "message": "refused"}}))
                continue
            if method == "Input.insertText" and self.fail_insert:
                # Chrome's words may quote what was sent; the session must drop them.
                await ws.send(json.dumps({"id": message["id"], "error": {"code": -1, "message": params["text"]}}))
                continue
            result: dict[str, Any] = self._result(method, params)
            if method == "Target.attachToTarget" and not self.may_attach.is_set():
                self.late.append(asyncio.create_task(self._attach_later(ws, message["id"], result)))
                self.attaching.set()
                continue
            await ws.send(json.dumps({"id": message["id"], "result": result}))
            if method == "Page.startScreencast" and self.malformed:
                await ws.send("not json, sign-in-secret")
                await ws.send(json.dumps({"method": "Page.screencastFrame", "params": {"note": "sign-in-secret"}}))
            elif method == "Page.startScreencast":
                frame: dict[str, Any] = {
                    "method": "Page.screencastFrame",
                    "sessionId": message.get("sessionId"),
                    "params": {
                        "data": base64.b64encode(b"jpeg-bytes").decode(),
                        "sessionId": 7,
                        "metadata": {"deviceWidth": 1000, "deviceHeight": 500},
                    },
                }
                await ws.send(json.dumps(frame))
            if method == "Browser.close":
                self.closed.set()

    async def _attach_later(self, ws: ServerConnection, call_id: int, result: dict[str, Any]) -> None:
        await self.may_attach.wait()
        await ws.send(json.dumps({"id": call_id, "result": result}))

    def _result(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        match method:
            case "Target.getTargets":
                return {"targetInfos": self.targets}
            case "Target.attachToTarget":
                self.attaches += 1
                return {"sessionId": f"s-{params['targetId']}-{self.attaches}"}
            case "Page.getLayoutMetrics":
                return {"cssVisualViewport": {"clientWidth": 1000, "clientHeight": 500}}
            case "Page.getNavigationHistory":
                return {"entries": [{"id": 1}, {"id": 2}], "currentIndex": 1}
            case _:
                return {}


class FakeWindow:
    """The sign-in window's process: it quits when Chrome is told to close."""

    def __init__(self, chrome: FakeChrome) -> None:
        self.returncode: int | None = None
        self._chrome: FakeChrome = chrome

    async def wait(self) -> int:
        await self._chrome.closed.wait()
        self.returncode = 0
        return 0


@asynccontextmanager
async def _session(tmp_path: Path, idle_s: float = 600.0) -> AsyncIterator[tuple[SignInSession, FakeChrome]]:
    chrome: FakeChrome = FakeChrome()
    server: Server = await serve(chrome.handle, "127.0.0.1", 0)
    port: int = server.sockets[0].getsockname()[1]
    session: SignInSession = SignInSession(
        FakeWindow(chrome), tmp_path, idle_s=idle_s, endpoint=f"ws://127.0.0.1:{port}/devtools/browser/fake"
    )
    try:
        yield session, chrome
    finally:
        await session.forget()
        for late in chrome.late:
            late.cancel()
        server.close()
        await server.wait_closed()


async def test_the_cast_sends_a_frame_with_the_host_only_and_acknowledges_it(tmp_path: Path) -> None:
    async with _session(tmp_path) as (session, chrome):
        frames = session.frames()
        try:
            frame = await asyncio.wait_for(anext(frames), 5)
            assert frame is not None and frame.host == "accounts.example.com" and frame.data == b"jpeg-bytes"
            assert b"sign-in-code" not in encode_sign_in_frame(frame)
            assert chrome.sent("Page.screencastFrameAck")[0]["params"] == {"sessionId": 7}
            # A popup opened later is the page cast now.
            chrome.targets.append(
                {"targetId": "t2", "type": "page", "url": "https://popup.example.com/oauth?code=other"}
            )
            for _ in range(5):
                frame = await asyncio.wait_for(anext(frames), 5)
                if frame is not None and frame.host == "popup.example.com":
                    break
            assert frame is not None and frame.host == "popup.example.com"
            assert chrome.sent("Target.attachToTarget")[-1]["params"]["targetId"] == "t2"
        finally:
            await frames.aclose()


async def test_a_malformed_frame_is_a_browser_error_naming_no_content(tmp_path: Path) -> None:
    async with _session(tmp_path) as (session, chrome):
        chrome.malformed = True
        frames = session.frames()
        try:
            with pytest.raises(BrowserError) as refused:
                await asyncio.wait_for(anext(frames), 5)
            assert "sign-in-secret" not in str(refused.value)
        finally:
            await frames.aclose()


async def test_the_cast_resumes_after_the_connection_drops_mid_cast(tmp_path: Path) -> None:
    async with _session(tmp_path) as (session, chrome):
        frames = session.frames()
        try:
            frame = await asyncio.wait_for(anext(frames), 5)
            assert frame is not None and frame.data == b"jpeg-bytes"
            await chrome.sockets[-1].close()  # the reader dies; the window itself lives
            for _ in range(5):
                frame = await asyncio.wait_for(anext(frames), 5)
                if frame is not None:
                    break
            assert frame is not None and frame.data == b"jpeg-bytes"
            casts = chrome.sent("Page.startScreencast")
            assert len(casts) == 2 and casts[0]["sessionId"] != casts[1]["sessionId"]
        finally:
            await frames.aclose()


async def test_input_dispatches_pointer_wheel_key_and_text_and_moves_the_page(tmp_path: Path) -> None:
    async with _session(tmp_path) as (session, chrome):
        result = await session.input(
            SignInInput(
                session_id=session.id,
                events=[
                    {"kind": "down", "x": 0.5, "y": 0.4, "button": "left", "clicks": 1},
                    {"kind": "up", "x": 0.5, "y": 0.4, "button": "left", "clicks": 1},
                    {"kind": "wheel", "x": 0.5, "y": 0.5, "dx": 0, "dy": 120},
                    {"kind": "key", "key": "Enter"},
                    {"kind": "key", "key": "Shift+Tab"},
                    {"kind": "text", "text": SECRET},
                ],
            )
        )
        assert (result.accepted, result.host, result.width, result.height) == (6, "accounts.example.com", 1000, 500)
        mouse: list[dict[str, Any]] = [call["params"] for call in chrome.sent("Input.dispatchMouseEvent")]
        assert mouse[0] == {"type": "mousePressed", "x": 500.0, "y": 200.0, "button": "left", "clickCount": 1}
        assert mouse[2]["type"] == "mouseWheel" and mouse[2]["deltaY"] == 120
        keys: list[dict[str, Any]] = [call["params"] for call in chrome.sent("Input.dispatchKeyEvent")]
        assert keys[0]["key"] == "Enter" and keys[0]["windowsVirtualKeyCode"] == 13
        assert keys[2]["key"] == "Tab" and keys[2]["modifiers"] == 8
        assert chrome.sent("Input.insertText")[0]["params"] == {"text": SECRET}
        assert SECRET not in result.model_dump_json() and "sign-in-code" not in result.model_dump_json()

        await session.input(SignInInput(session_id=session.id, url="example.com/login"))
        assert chrome.sent("Page.navigate")[0]["params"] == {"url": "https://example.com/login"}
        await session.input(SignInInput(session_id=session.id, go="back"))
        assert chrome.sent("Page.navigateToHistoryEntry")[0]["params"] == {"entryId": 1}
        await session.input(SignInInput(session_id=session.id, go="reload"))
        assert chrome.sent("Page.reload")


async def test_a_stale_session_id_is_a_conflict(tmp_path: Path) -> None:
    async with _session(tmp_path) as (session, _chrome):
        signing: dict[Any, SignInSession] = {object(): session}
        assert _sign_in_session(signing, session.id) is session
        with pytest.raises(RunConflict):
            _sign_in_session(signing, "a-window-that-closed")
        with pytest.raises(RunConflict):
            _sign_in_session({}, session.id)
        with pytest.raises(Exception, match="events or one move"):  # a move with events would drop the events
            SignInInput(session_id=session.id, go="back", events=[{"kind": "key", "key": "Enter"}])


async def test_the_sign_in_window_never_takes_the_configured_debug_port(tmp_path: Path) -> None:
    # With [browser] debug_port set for Dot's own Chrome, the sign-in window still gets a random port of its own.
    arguments: list[str] = chrome_arguments(tmp_path, None, "mock", binary=Path("/chrome"), cast=True)
    assert "--remote-debugging-port=0" in arguments
    assert "--remote-debugging-address=127.0.0.1" in arguments
    assert not any("9222" in argument for argument in arguments)
    plain: list[str] = chrome_arguments(tmp_path, None, "mock", binary=Path("/chrome"))
    assert not any(argument.startswith("--remote-debugging") for argument in plain)


async def test_done_closes_the_window_gracefully(tmp_path: Path) -> None:
    async with _session(tmp_path) as (session, chrome):
        await session.prepare()
        await session.done()
        assert chrome.sent("Browser.close")
        assert session._window.returncode == 0


async def test_done_can_be_retried_after_browser_close_fails(tmp_path: Path) -> None:
    async with _session(tmp_path) as (session, chrome):
        await session.prepare()
        chrome.fail_close = True
        with pytest.raises(BrowserError):
            await session.done()
        assert not chrome.closed.is_set()  # still open, and not marked closed
        await session.done()  # the retry sends Browser.close again instead of returning at once
        assert len(chrome.sent("Browser.close")) == 2
        assert session._window.returncode == 0


async def test_ten_idle_minutes_close_the_window_once_the_phone_has_used_it(tmp_path: Path) -> None:
    async with _session(tmp_path, idle_s=0.2) as (session, chrome):
        session.start()
        await asyncio.sleep(0.6)  # Mac-only use (a long sign-in, a 2FA wait) is never idle-closed
        assert not chrome.closed.is_set()
        await session.prepare()  # the phone's cast starts the idle close
        await asyncio.wait_for(chrome.closed.wait(), 5)
        assert chrome.sent("Browser.close")


async def test_the_idle_close_waits_for_a_look_that_is_under_way(tmp_path: Path) -> None:
    """Item 3820: Chrome takes longer than the idle time to answer, and the window was closed under the phone's look."""
    async with _session(tmp_path, idle_s=0.1) as (session, chrome):
        chrome.may_attach.clear()
        session.start()
        looking: asyncio.Task[None] = asyncio.create_task(session.prepare())
        await asyncio.wait_for(chrome.attaching.wait(), 5)
        await asyncio.sleep(0.4)
        assert not chrome.closed.is_set()
        chrome.may_attach.set()
        await asyncio.wait_for(looking, 5)
        await asyncio.wait_for(chrome.closed.wait(), 5)


async def test_a_call_under_way_ends_at_once_when_the_window_quits(tmp_path: Path) -> None:
    """Item 3820: the call waited out its ten seconds for an answer nobody could give any more."""
    async with _session(tmp_path) as (session, chrome):
        chrome.may_attach.clear()
        looking: asyncio.Task[None] = asyncio.create_task(session.prepare())
        await asyncio.wait_for(chrome.attaching.wait(), 5)
        await session.forget()
        with pytest.raises(BrowserError):
            await asyncio.wait_for(looking, 2)


async def test_the_routes_refuse_a_stale_session_id_with_a_conflict() -> None:
    from types import SimpleNamespace

    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient

    from dotagent.server.app import status_for
    from dotagent.server.routes_browser import browser_router

    app: FastAPI = FastAPI()

    @app.exception_handler(RunConflict)
    async def conflict(_request: Request, error: RunConflict) -> JSONResponse:
        return JSONResponse({}, status_code=status_for(error))

    app.include_router(browser_router(SimpleNamespace(runtime=SimpleNamespace(browser=object()))))  # type: ignore[arg-type]
    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get("/api/browser/sign-in/screencast", params={"session_id": "stale"}).status_code == 409
        for path, body in [("/input", {"events": [{"kind": "key", "key": "Enter"}]}), ("/done", {})]:
            assert client.post(f"/api/browser/sign-in{path}", json={"session_id": "stale", **body}).status_code == 409


async def test_typed_text_is_in_no_log_or_error(tmp_path: Path) -> None:
    """Item 3496: what the owner types into the sign-in window reaches Chrome and nothing else: not Dot's log lines
    (structlog, so captured with capture_logs) and not the error a refused insert raises, whose Chrome reply quotes
    the text back."""
    async with _session(tmp_path) as (session, chrome):
        await session.prepare()
        with capture_logs() as logs:
            await session.input(SignInInput(session_id=session.id, events=[{"kind": "text", "text": SECRET}]))
            chrome.fail_insert = True
            with pytest.raises(BrowserError) as refused:
                await session.input(SignInInput(session_id=session.id, events=[{"kind": "text", "text": SECRET}]))
        assert [entry["event"] for entry in logs] == ["sign_in_input", "sign_in_input_failed"], logs
        assert SECRET not in repr(logs)
        assert SECRET not in str(refused.value) and SECRET not in repr(refused.value.context)
