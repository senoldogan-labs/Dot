"""Whether Google would take the address a sign-in comes back to (item 4135): Dot asks its authorization address once,
follows nothing, and says the address is missing only when Google's answer names ``redirect_uri_mismatch``. The stand-in
answers as Google did on 2026-12-24: a 302 to ``/signin/oauth/error`` whose ``authError`` names the error, or one to
its sign-in page. Nothing here reaches Google."""

import asyncio
import base64
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from dotagent.config import McpOwnerClient, McpServerConfig
from dotagent.core.paths import env_file_path
from dotagent.mcp import google_return
from dotagent.mcp.catalogue import GOOGLE_CLIENTS_PAGE
from dotagent.mcp.signin import SignIns
from dotagent.mcp.types import McpGoogleReturn
from dotagent.secrets import write_env_value

GOOGLE: str = "https://accounts.google.com"
RETURN: str = "https://mac.tail.example.test/oauth/callback"
LINK: str = (
    f"{GOOGLE}/o/oauth2/v2/auth?response_type=code&client_id=c&redirect_uri={RETURN}&state=real-state"
    "&code_challenge=real-challenge&code_challenge_method=S256&scope=a+b"
)
MCP_URL: str = "https://workspace.example.test/mcp/v1"


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DOT_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    yield


def _error_page(error: str) -> str:
    """Google's error address: ``authError`` is a protocol buffer whose first field is the error's name."""
    name: bytes = error.encode()
    words: bytes = bytes([0x0A, len(name)]) + name + b"\x12\x02no"
    return f"{GOOGLE}/signin/oauth/error?authError={base64.urlsafe_b64encode(words).decode().rstrip('=')}&flowName=x"


def _answering(status: int, location: str | None) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, headers={} if location is None else {"location": location})

    return httpx.MockTransport(answer), seen


async def _asked(transport: httpx.AsyncBaseTransport, link: str) -> McpGoogleReturn | None:
    async with httpx.AsyncClient(transport=transport) as client:
        return await google_return.google_return(link, RETURN, client)


async def test_a_mismatch_names_the_address_to_add_and_sends_no_state() -> None:
    transport, seen = _answering(302, _error_page("redirect_uri_mismatch"))

    found: McpGoogleReturn | None = await _asked(transport, LINK)

    assert found == McpGoogleReturn(address=RETURN, clients_page=GOOGLE_CLIENTS_PAGE, refused=True)
    assert len(seen) == 1
    sent: dict[str, list[str]] = parse_qs(urlsplit(str(seen[0].url)).query)
    assert sent["redirect_uri"] == [RETURN]
    assert sent["state"] != ["real-state"]
    assert sent["code_challenge"] != ["real-challenge"]


@pytest.mark.parametrize(
    ("status", "location"),
    [
        (302, f"{GOOGLE}/v3/signin/identifier?client_id=c"),
        (302, _error_page("invalid_client")),
        (302, _error_page("redirect_uri_mismatch_and_more")),
        (302, f"{GOOGLE}/signin/oauth/error?authError=%%%"),
        (302, f"{GOOGLE}/signin/oauth/error"),
        (302, _error_page("redirect_uri_mismatch").replace("accounts.google.com", "evil.example.test")),
        (302, None),
        (302, "https://["),
        (200, None),
        (500, _error_page("redirect_uri_mismatch")),
    ],
)
async def test_any_other_answer_does_not_say_the_address_is_missing(status: int, location: str | None) -> None:
    transport, seen = _answering(status, location)

    found: McpGoogleReturn | None = await _asked(transport, LINK)

    assert found == McpGoogleReturn(address=RETURN, clients_page=GOOGLE_CLIENTS_PAGE, refused=False)
    assert len(seen) == 1


async def test_no_answer_in_time_is_not_a_missing_address(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(google_return, "PROBE_TIMEOUT_S", 0.01)

    async def never(_request: httpx.Request) -> httpx.Response:
        await asyncio.Event().wait()
        raise AssertionError("the request was not given up")

    found: McpGoogleReturn | None = await _asked(httpx.MockTransport(never), LINK)

    assert found == McpGoogleReturn(address=RETURN, clients_page=GOOGLE_CLIENTS_PAGE, refused=False)


async def test_a_connection_that_fails_is_not_a_missing_address() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    found: McpGoogleReturn | None = await _asked(httpx.MockTransport(refuse), LINK)

    assert found is not None and not found.refused


@pytest.mark.parametrize(
    "link",
    ["https://accounts.example.test/o/auth?state=s", "http://accounts.google.com/o/oauth2/v2/auth?state=s"],
)
async def test_nothing_is_asked_of_another_authorization_server(link: str) -> None:
    transport, seen = _answering(302, _error_page("redirect_uri_mismatch"))

    assert await _asked(transport, link) is None
    assert seen == []


def _google_server(asked: list[str]) -> httpx.MockTransport:
    """A server that signs in with Google, whose client lacks the address: metadata, then the refusal."""

    def answer(request: httpx.Request) -> httpx.Response:
        url: str = str(request.url).split("?")[0]
        if url == "https://workspace.example.test/.well-known/oauth-protected-resource/mcp/v1":
            return httpx.Response(200, json={"resource": MCP_URL, "authorization_servers": [f"{GOOGLE}/"]})
        if url == f"{GOOGLE}/.well-known/oauth-authorization-server":
            return httpx.Response(
                200,
                json={
                    "issuer": GOOGLE,
                    "authorization_endpoint": f"{GOOGLE}/o/oauth2/v2/auth",
                    "token_endpoint": f"{GOOGLE}/token",
                    "response_types_supported": ["code"],
                },
            )
        if url == f"{GOOGLE}/o/oauth2/v2/auth":
            asked.append(str(request.url))
            return httpx.Response(302, headers={"location": _error_page("redirect_uri_mismatch")})
        return httpx.Response(404, json={})

    return httpx.MockTransport(answer)


async def test_a_sign_in_knows_google_refuses_its_address_when_it_gives_the_link() -> None:
    write_env_value(env_file_path(), "MCP_MAIL_CLIENT_ID", "client")
    config: McpServerConfig = McpServerConfig(
        name="mail",
        url=MCP_URL,
        oauth=True,
        owner_client=McpOwnerClient(
            client_id="${MCP_MAIL_CLIENT_ID}", client_secret=None, scopes=["a"], authorize_params={}, issuer=None
        ),
    )
    asked: list[str] = []
    sign_ins: SignIns = SignIns(_google_server(asked))
    link: asyncio.Future[str] = asyncio.get_running_loop().create_future()
    waiting: asyncio.Task[None] = asyncio.create_task(
        sign_ins.sign_in_with_owner_client(config, "https://mac.tail.example.test", link.set_result)
    )
    try:
        found: McpGoogleReturn | None = sign_ins.return_of(await link)

        assert found == McpGoogleReturn(address=RETURN, clients_page=GOOGLE_CLIENTS_PAGE, refused=True)
        assert len(asked) == 1
    finally:
        waiting.cancel()
        await asyncio.wait({waiting})
