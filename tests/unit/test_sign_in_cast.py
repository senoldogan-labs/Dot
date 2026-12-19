"""The sign-in cast (item 3447) against a stand-in DevTools server: no real Chrome."""

import asyncio
import base64
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from websockets.asyncio.server import Server, ServerConnection, serve

from dotagent.browser.sign_in import SignInSession, encode_sign_in_frame
from dotagent.core.errors import BrowserError

pytestmark = pytest.mark.asyncio

_URL: str = "https://accounts.example.com/login?code=sign-in-code"


class FakeChrome:
    """A DevTools server that answers as Chrome does for the calls the sign-in session makes, and notes them."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.targets: list[dict[str, Any]] = [{"targetId": "t1", "type": "page", "url": _URL}]
        self.closed: asyncio.Event = asyncio.Event()
        self.malformed: bool = False
        self.sockets: list[ServerConnection] = []
        self.attaches: int = 0

    def sent(self, method: str) -> list[dict[str, Any]]:
        return [call for call in self.calls if call["method"] == method]

    async def handle(self, ws: ServerConnection) -> None:
        self.sockets.append(ws)
        async for raw in ws:
            message: dict[str, Any] = json.loads(raw)
            self.calls.append(message)
            method: str = message["method"]
            params: dict[str, Any] = message.get("params") or {}
            result: dict[str, Any] = self._result(method, params)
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

    def _result(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        match method:
            case "Target.getTargets":
                return {"targetInfos": self.targets}
            case "Target.attachToTarget":
                self.attaches += 1
                return {"sessionId": f"s-{params['targetId']}-{self.attaches}"}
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
async def _session(tmp_path: Path) -> AsyncIterator[tuple[SignInSession, FakeChrome]]:
    chrome: FakeChrome = FakeChrome()
    server: Server = await serve(chrome.handle, "127.0.0.1", 0)
    port: int = server.sockets[0].getsockname()[1]
    session: SignInSession = SignInSession(
        FakeWindow(chrome), tmp_path, endpoint=f"ws://127.0.0.1:{port}/devtools/browser/fake"
    )
    try:
        yield session, chrome
    finally:
        await session.forget()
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
