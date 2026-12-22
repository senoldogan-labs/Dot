"""The Antigravity login while Dot runs (item 3749): the owner signs in again by rewriting the login file, a refused
token is renewed once, and calls made at once share one login, one exchange and one listing.

Google is a fake here: a token endpoint and the Cloud Code routes behind an httpx transport, and a login file of the
test's own."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest

from dotagent.config import AntigravityConfig, load_default_config
from dotagent.core.errors import ProviderAuthError
from dotagent.llm import antigravity
from dotagent.llm.antigravity import AntigravityProvider, Credentials, TokenSource
from dotagent.llm.types import ChatRequest, Message, StreamDelta

MODEL = "gemini-3-flash"
_LISTING = {"models": {MODEL: {"displayName": "Gemini 3 Flash"}}}


def _event(value: object) -> str:
    return f"data: {json.dumps(value)}\r\n\r\n"


def _said(text: str, finish: str) -> object:
    candidate: dict[str, object] = {"content": {"parts": [{"text": text}]}}
    if finish:
        candidate["finishReason"] = finish
    return {"response": {"candidates": [candidate]}}


class FakeGoogle:
    """The login it takes (``refresh``), the access tokens it still honours and what was asked of it."""

    def __init__(self, refresh: str) -> None:
        self.refresh: str = refresh
        self.honoured: set[str] = set()
        self.exchanges: list[str] = []
        self.listings: int = 0
        self.chats: int = 0
        self.api_refuses: bool = False
        self.streams: list[str] = []

    def sign_in_elsewhere(self, refresh: str) -> None:
        """The old login and every token it gave are gone."""
        self.refresh = refresh
        self.honoured.clear()

    async def answer(self, request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0)
        if request.url.host == "oauth2.googleapis.com":
            refresh: str = parse_qs(request.content.decode())["refresh_token"][0]
            self.exchanges.append(refresh)
            if refresh != self.refresh:
                return httpx.Response(400, json={"error": "invalid_grant"})
            token: str = f"access-{len(self.exchanges)}"
            self.honoured.add(token)
            return httpx.Response(200, json={"access_token": token, "expires_in": 3600})
        if request.url.path.endswith(":fetchAvailableModels"):
            self.listings += 1
        else:
            self.chats += 1
        bearer: str = request.headers["Authorization"].removeprefix("Bearer ")
        if self.api_refuses or bearer not in self.honoured:
            return httpx.Response(401, json={"error": {"code": 401, "message": "expired"}})
        if request.url.path.endswith(":fetchAvailableModels"):
            return httpx.Response(200, json=_LISTING)
        body: str = self.streams.pop(0) if self.streams else _event(_said("done", "STOP"))
        return httpx.Response(200, text=body, headers={"Content-Type": "text/event-stream"})


def _write_login(path: Path, refresh: str) -> None:
    path.write_text(json.dumps({"client_id": "id", "client_secret": "secret", "refresh_token": refresh}))


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> FakeGoogle:
    fake = FakeGoogle("old")

    def client(connect_timeout_s: float, read_timeout_s: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(fake.answer))

    monkeypatch.setattr(antigravity, "build_client", client)
    return fake


@pytest.fixture
def reads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The reads of the login file."""
    seen: list[str] = []
    read: Callable[[str], Credentials] = antigravity.read_credentials

    def counted(pattern: str) -> Credentials:
        seen.append(pattern)
        return read(pattern)

    monkeypatch.setattr(antigravity, "read_credentials", counted)
    return seen


@pytest.fixture
def login(tmp_path: Path) -> Path:
    path: Path = tmp_path / "acp_token.json"
    _write_login(path, "old")
    return path


@pytest.fixture
def provider(google: FakeGoogle, login: Path) -> AntigravityProvider:
    config: AntigravityConfig = load_default_config().providers.antigravity
    return AntigravityProvider(config.model_copy(update={"credentials_file": str(login), "project": "p"}))


def _request() -> ChatRequest:
    message = Message(
        role="user",
        content="hi",
        images=(),
        tool_calls=(),
        tool_call_id=None,
        tool_name=None,
        thinking=None,
        raw=(),
        raw_origin=None,
    )
    return ChatRequest(
        model=MODEL,
        messages=(message,),
        tools=(),
        temperature=None,
        max_output_tokens=None,
        effort="medium",
        speed="standard",
        session_key="test",
        cache_mark=None,
        prompt_reuse="conversation",
    )


def _sink(heard: list[StreamDelta]) -> Callable[[StreamDelta], Awaitable[None]]:
    async def sink(delta: StreamDelta) -> None:
        heard.append(delta)

    return sink


async def test_a_new_sign_in_is_read_from_the_file_when_the_old_one_is_refused(
    provider: AntigravityProvider, google: FakeGoogle, login: Path, reads: list[str]
) -> None:
    await provider.list_models()
    google.sign_in_elsewhere("new")
    _write_login(login, "new")
    listed = await provider.list_models()
    assert [info.id for info in listed] == [MODEL]
    assert google.exchanges == ["old", "old", "new"]
    assert len(reads) == 2


async def test_chats_refused_together_read_the_new_sign_in_once(
    provider: AntigravityProvider, google: FakeGoogle, login: Path, reads: list[str]
) -> None:
    await provider.list_models()
    google.sign_in_elsewhere("new")
    _write_login(login, "new")
    replies = await asyncio.gather(provider.complete(_request(), _sink([])), provider.complete(_request(), _sink([])))
    assert [reply.text for reply in replies] == ["done", "done"]
    assert google.exchanges.count("new") == 1
    assert len(reads) == 2


async def test_a_service_that_refuses_every_token_is_not_asked_for_ever(
    provider: AntigravityProvider, google: FakeGoogle, reads: list[str]
) -> None:
    google.api_refuses = True
    with pytest.raises(ProviderAuthError):
        await provider.list_models()
    assert (google.listings, len(google.exchanges), len(reads)) == (2, 2, 2)


async def test_first_calls_made_at_once_share_one_login_exchange_and_listing(
    provider: AntigravityProvider, google: FakeGoogle, reads: list[str]
) -> None:
    await asyncio.gather(provider.model_info(MODEL), provider.complete(_request(), _sink([])), provider.list_models())
    assert (len(reads), len(google.exchanges), google.listings) == (1, 1, 1)


async def test_a_refusal_of_an_older_token_keeps_the_newer_one(google: FakeGoogle) -> None:
    credentials = Credentials(
        client_id="id",
        client_secret="secret",
        refresh_token="old",
        token_uri="https://oauth2.googleapis.com/token",
        project="p",
    )
    tokens = TokenSource(credentials, httpx.AsyncClient(transport=httpx.MockTransport(google.answer)))
    first: str = await tokens.token()
    await tokens.forget(first)
    second: str = await tokens.token()
    await tokens.forget(first)
    assert await tokens.token() == second
    assert len(google.exchanges) == 2


async def test_a_login_refused_while_answering_drops_what_streamed_and_asks_again(
    provider: AntigravityProvider, google: FakeGoogle
) -> None:
    refused: str = _event(_said("Half ", "")) + _event({"error": {"code": 401, "message": "expired"}})
    google.streams = [refused]
    heard: list[StreamDelta] = []
    reply = await provider.complete(_request(), _sink(heard))
    assert reply.text == "done"
    assert [(delta.kind, delta.text) for delta in heard] == [("text", "Half "), ("reset", ""), ("text", "done")]
    assert len(google.exchanges) == 2
