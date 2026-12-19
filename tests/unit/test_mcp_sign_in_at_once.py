"""Signing in to the two catalogue services whose sign-in never reached its page (item 3490): Clerk's server, which
answers the ``initialize`` and lists its tools to anyone and asks for a token only when one is called, so the library,
which signs in on a 401 alone, never started; and Heroku's, whose authorization page answers ``invalid_request`` to the
``prompt=consent`` the library adds when a sign-in asks for ``offline_access``. The library's own flow, through Dot's
sign-in, against a server answered in this process (``httpx2.MockTransport``, the HTTP of the client library)."""

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from mcp.client.auth.oauth2 import OAuthClientProvider

from dotagent.config import McpServerConfig
from dotagent.mcp.catalogue import MCP_SERVICES, McpService
from dotagent.mcp.signin import SignInAtOnce, SignIns, StoredSignIn, read_sign_in, sign_in_path, without_refused_prompt
from dotagent.server.routes_mcp import known_to_sign_in

MCP_URL: str = "https://mcp.example.test/mcp"
ORIGIN: str = "http://127.0.0.1:8765"
ACCESS: str = "access-1"
# Where a server that asks for a token says its protected resource metadata is, and where one that does not has it by
# the standard's own rule (the path after the well-known).
ANNOUNCED: str = "https://mcp.example.test/where/the/401/says"
STANDARD: str = "https://mcp.example.test/.well-known/oauth-protected-resource/mcp"
SCOPES: list[str] = ["openid", "offline_access"]


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DOT_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    yield


@dataclass
class _Server:
    """An MCP server and its authorization server at ``auth``. ``open_to_all``: it answers a request with no token as
    Clerk's does, else with a 401 that says where its metadata is. ``seen`` is each request it got, a ``+token`` after
    the ones that came with one."""

    open_to_all: bool
    auth: str = "https://auth.example.test"
    seen: list[str] = field(default_factory=list)

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        url: str = str(request.url).split("?")[0]
        sent: str = f"{request.method} {url}"
        self.seen.append(sent + (" +token" if request.headers.get("authorization") else ""))
        if url == MCP_URL:
            if request.headers.get("authorization") == f"Bearer {ACCESS}" or self.open_to_all:
                return httpx2.Response(200, json={"ok": True})
            return httpx2.Response(401, headers={"WWW-Authenticate": f'Bearer resource_metadata="{ANNOUNCED}"'})
        if url == (STANDARD if self.open_to_all else ANNOUNCED):
            return httpx2.Response(
                200,
                json={"resource": MCP_URL, "authorization_servers": [self.auth], "scopes_supported": SCOPES},
            )
        if url == f"{self.auth}/.well-known/oauth-authorization-server":
            return httpx2.Response(
                200,
                json={
                    "issuer": self.auth,
                    "authorization_endpoint": f"{self.auth}/auth",
                    "token_endpoint": f"{self.auth}/token",
                    "registration_endpoint": f"{self.auth}/reg",
                    "scopes_supported": SCOPES,
                    "response_types_supported": ["code"],
                    "grant_types_supported": ["authorization_code", "refresh_token"],
                    "token_endpoint_auth_methods_supported": ["none"],
                    "code_challenge_methods_supported": ["S256"],
                },
            )
        if url == f"{self.auth}/reg":
            return httpx2.Response(201, json={"client_id": "client-1", "redirect_uris": [f"{ORIGIN}/oauth/callback"]})
        if url == f"{self.auth}/token":
            return httpx2.Response(
                200, json={"access_token": ACCESS, "token_type": "Bearer", "expires_in": 3600, "refresh_token": "r-1"}
            )
        return httpx2.Response(404)


def _config() -> McpServerConfig:
    return McpServerConfig(name="clerk", url=MCP_URL, oauth=True)


async def _sign_in(server: _Server, links: list[str], *, at_once: bool = True) -> httpx2.Response:
    """The owner signs in as the page of ``links`` asks: the browser comes back with a code at once."""
    sign_ins: SignIns = SignIns(None)

    def on_link(link: str) -> None:
        links.append(link)
        state: str = parse_qs(urlsplit(link).query)["state"][0]
        asyncio.get_running_loop().call_soon(sign_ins.answer, state, "code-1", None, None)

    provider: OAuthClientProvider = sign_ins.flow(_config(), ORIGIN, on_link)
    auth: httpx2.Auth = SignInAtOnce(provider) if at_once else provider
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(server), auth=auth) as client:
        return await client.post(MCP_URL, json={"method": "initialize"})


def _tokens_kept() -> str | None:
    stored: StoredSignIn | None = read_sign_in(sign_in_path("clerk"))
    return None if stored is None or stored.tokens is None else stored.tokens.access_token


async def test_a_server_that_answers_without_a_token_is_signed_in_to_at_once() -> None:
    server: _Server = _Server(open_to_all=True)
    links: list[str] = []
    answer: httpx2.Response = await _sign_in(server, links)
    assert answer.status_code == 200
    assert len(links) == 1 and links[0].startswith("https://auth.example.test/auth?")
    assert _tokens_kept() == ACCESS
    # The request that was answered with no token is sent again with the one the sign-in gave.
    assert server.seen[0] == f"POST {MCP_URL}"
    assert server.seen[-1] == f"POST {MCP_URL} +token"


async def test_the_library_alone_never_signs_in_to_such_a_server() -> None:
    """What the wrapper mends: the answer was a 200, so no sign-in started and the server was kept with none."""
    server: _Server = _Server(open_to_all=True)
    links: list[str] = []
    answer: httpx2.Response = await _sign_in(server, links, at_once=False)
    assert answer.status_code == 200
    assert links == []
    assert _tokens_kept() is None


async def test_a_server_that_asks_for_a_token_is_signed_in_to_as_the_library_does() -> None:
    """A 401 is the library's: it reads the metadata where the 401 says it is, which a 401 told to it would not."""
    server: _Server = _Server(open_to_all=False)
    links: list[str] = []
    answer: httpx2.Response = await _sign_in(server, links)
    assert answer.status_code == 200
    assert len(links) == 1
    assert _tokens_kept() == ACCESS
    assert server.seen[:2] == [f"POST {MCP_URL}", f"GET {ANNOUNCED}"]
    assert server.seen[-1] == f"POST {MCP_URL} +token"


async def test_a_token_that_is_kept_is_used_and_no_sign_in_starts_again() -> None:
    server: _Server = _Server(open_to_all=True)
    links: list[str] = []
    await _sign_in(server, links)
    server.seen.clear()
    answer: httpx2.Response = await _sign_in(server, links)
    assert answer.status_code == 200
    assert len(links) == 1
    assert server.seen == [f"POST {MCP_URL} +token"]


async def test_a_sign_in_the_owner_says_no_to_is_not_a_connection_made_without_one() -> None:
    """A server that lets a request in without a token is still not connected until the owner has signed in."""
    server: _Server = _Server(open_to_all=True)
    sign_ins: SignIns = SignIns(None)

    def on_link(link: str) -> None:
        state: str = parse_qs(urlsplit(link).query)["state"][0]
        asyncio.get_running_loop().call_soon(sign_ins.answer, state, None, None, "access_denied")

    auth: SignInAtOnce = SignInAtOnce(sign_ins.flow(_config(), ORIGIN, on_link))
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(server), auth=auth) as client:
        with pytest.raises(Exception, match="not completed"):
            await client.post(MCP_URL, json={"method": "initialize"})
    assert _tokens_kept() is None


async def test_heroku_s_page_is_sent_the_link_without_the_prompt_it_refuses() -> None:
    server: _Server = _Server(open_to_all=False, auth="https://mcp.heroku.com")
    links: list[str] = []
    answer: httpx2.Response = await _sign_in(server, links, at_once=False)
    assert answer.status_code == 200
    query: dict[str, list[str]] = parse_qs(urlsplit(links[0]).query)
    assert urlsplit(links[0]).hostname == "mcp.heroku.com" and "prompt" not in query
    assert query["scope"] == ["openid offline_access"] and len(query["state"]) == 1


async def test_another_server_is_sent_the_prompt_the_library_adds() -> None:
    """So that the test above says something: the library does add the prompt when the scope has offline_access."""
    server: _Server = _Server(open_to_all=False)
    links: list[str] = []
    await _sign_in(server, links, at_once=False)
    assert parse_qs(urlsplit(links[0]).query)["prompt"] == ["consent"]


def test_only_a_server_known_to_sign_in_is_signed_in_to_at_once() -> None:
    """A server added by its address may be open to all, and is not signed in to unless it asks."""
    clerk: McpServerConfig = McpServerConfig(name="clerk", url="https://mcp.clerk.com/mcp")
    open_service: McpService = next(one for one in MCP_SERVICES if one.url is not None and not one.signs_in)
    open_to_all: McpServerConfig = McpServerConfig(name=open_service.id, url=open_service.url)
    by_address: McpServerConfig = McpServerConfig(name="mine", url="https://mine.example.test/mcp")
    assert known_to_sign_in(clerk)
    assert known_to_sign_in(by_address.model_copy(update={"oauth": True}))
    assert not known_to_sign_in(open_to_all)
    assert not known_to_sign_in(by_address)


def test_only_the_refused_prompt_of_the_refusing_host_is_taken_out_of_a_link() -> None:
    link: str = "https://mcp.heroku.com/auth?response_type=code&state=a%20b&prompt=consent&scope=openid+offline_access"
    assert without_refused_prompt(link) == (
        "https://mcp.heroku.com/auth?response_type=code&state=a+b&scope=openid+offline_access"
    )
    assert without_refused_prompt("https://mcp.heroku.com/auth?state=s") == "https://mcp.heroku.com/auth?state=s"
    other: str = "https://auth.example.test/auth?state=s&prompt=consent"
    assert without_refused_prompt(other) == other
