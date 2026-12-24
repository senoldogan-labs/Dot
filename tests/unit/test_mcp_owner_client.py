"""Signing in to an MCP server with an OAuth client the owner registered (item 2111), against a server answered in this
process as Google's Workspace servers answer: ``initialize`` and ``tools/list`` without a token, a protected resource
metadata that names ``accounts.google.com``-like authorization server, no registration, and a token endpoint that
wants the client's secret. Dot signs in before it connects, asks for the client's scopes with PKCE and the resource,
trades the code with the secret, keeps no secret in the file of the sign-in, renews the token with the client read again
from the owner's secrets, and sends nothing to the server without a token. GitHub's lockdown and read-only headers
(item 2113) are checked here too: they are pure."""

import asyncio
import base64
import hashlib
import json
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import httpx2
import pytest
from mcp.shared.auth import OAuthMetadata, OAuthToken

from dotagent.config import McpOwnerClient, McpServerConfig
from dotagent.core.errors import McpError
from dotagent.core.paths import env_file_path
from dotagent.mcp.catalogue import MCP_SERVICES, McpService, on_this_install
from dotagent.mcp.github import read_only_of, with_lockdown, with_read_only
from dotagent.mcp.launch import referenced_secrets, server_headers
from dotagent.mcp.signin import (
    NOT_SIGNED_IN,
    SIGN_IN_AGAIN,
    SignIns,
    StoredSignIn,
    found_server,
    kept_sign_in,
    owner_authorization_link,
    read_sign_in,
    sign_in_path,
)
from dotagent.secrets import write_env_value
from dotagent.server.routes_mcp import client_names, owner_client_of, service_config
from dotagent.server.views import McpClientAdd

MCP_URL: str = "https://workspace.example.test/mcp/v1"
PRM_URL: str = "https://workspace.example.test/.well-known/oauth-protected-resource/mcp/v1"
AUTH: str = "https://accounts.example.test"
ORIGIN: str = "http://127.0.0.1:8765"
CLIENT_ID: str = "owner-client.apps.example.test"
SECRET: str = "owner-secret-xyz"
SCOPES: list[str] = ["https://www.example.test/auth/mail.readonly", "https://www.example.test/auth/mail.compose"]
ACCESS: str = "access-1"
RENEWED: str = "access-2"


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DOT_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    yield


def _metadata() -> dict[str, object]:
    return {
        "issuer": AUTH,
        "authorization_endpoint": f"{AUTH}/o/oauth2/v2/auth",
        "token_endpoint": f"{AUTH}/token",
        "response_types_supported": ["code"],
        "token_endpoint_auth_methods_supported": ["client_secret_post", "client_secret_basic"],
        "code_challenge_methods_supported": ["S256"],
        "authorization_response_iss_parameter_supported": True,
    }


@dataclass
class _Workspace:
    """An MCP server and its authorization server, as Google's answer: the server lists its tools to anyone, refuses a
    call without a token, and its authorization server registers no client and wants the secret at its token
    endpoint. ``issuer`` is the authorization server the metadata names; ``codes`` maps a code to its PKCE challenge."""

    issuer: str = AUTH
    codes: dict[str, str] = field(default_factory=dict)
    grants: list[str] = field(default_factory=list)
    resources: list[str] = field(default_factory=list)
    unauthenticated: list[str] = field(default_factory=list)
    refresh_ok: bool = True

    def _form(self, request: httpx.Request | httpx2.Request) -> dict[str, str]:
        return {key: values[0] for key, values in parse_qs(request.content.decode()).items()}

    def _secret_ok(self, request: httpx.Request | httpx2.Request, form: dict[str, str]) -> bool:
        header: str = request.headers.get("authorization", "")
        if header.startswith("Basic "):
            client, _, secret = base64.b64decode(header.removeprefix("Basic ")).decode().partition(":")
            return (client, secret) == (CLIENT_ID, SECRET)
        return (form.get("client_id"), form.get("client_secret")) == (CLIENT_ID, SECRET)

    def token(self, request: httpx.Request | httpx2.Request) -> tuple[int, dict[str, object]]:
        form: dict[str, str] = self._form(request)
        if not self._secret_ok(request, form):
            return 401, {"error": "invalid_client"}
        self.grants.append(form["grant_type"])
        self.resources.append(form.get("resource", ""))
        if form["grant_type"] == "authorization_code":
            challenge: str = self.codes.pop(form["code"])
            digest: bytes = hashlib.sha256(form["code_verifier"].encode()).digest()
            if base64.urlsafe_b64encode(digest).rstrip(b"=").decode() != challenge:
                return 400, {"error": "invalid_grant"}
            return 200, {"access_token": ACCESS, "token_type": "Bearer", "expires_in": 3600, "refresh_token": "r-1"}
        if not self.refresh_ok:
            return 400, {"error": "invalid_grant"}
        return 200, {"access_token": RENEWED, "token_type": "Bearer", "expires_in": 3600}

    def metadata(self, url: str) -> tuple[int, dict[str, object]]:
        if url == PRM_URL:
            return 200, {"resource": MCP_URL, "authorization_servers": [f"{self.issuer}/"], "scopes_supported": SCOPES}
        if url == f"{self.issuer}/.well-known/oauth-authorization-server":
            return 200, {**_metadata(), "issuer": self.issuer}
        return 404, {}

    def sign_in(self, request: httpx.Request) -> httpx.Response:
        url: str = str(request.url).split("?")[0]
        if url == f"{AUTH}/token":
            status, body = self.token(request)
            return httpx.Response(status, json=body)
        status, body = self.metadata(url)
        return httpx.Response(status, json=body)

    def mcp(self, request: httpx2.Request) -> httpx2.Response:
        url: str = str(request.url).split("?")[0]
        if url == f"{AUTH}/token":
            status, body = self.token(request)
            return httpx2.Response(status, json=body)
        if url == MCP_URL:
            if request.headers.get("authorization") in (f"Bearer {ACCESS}", f"Bearer {RENEWED}"):
                return httpx2.Response(200, json={"ok": True})
            # Google's servers list their tools without a token: only a call is refused.
            self.unauthenticated.append(url)
            return httpx2.Response(200, json={"tools": []})
        status, body = self.metadata(url)
        return httpx2.Response(status, json=body)


def _client() -> McpOwnerClient:
    return McpOwnerClient(
        client_id="${MCP_MAIL_CLIENT_ID}",
        client_secret="${MCP_MAIL_CLIENT_SECRET}",
        scopes=SCOPES,
        authorize_params={"access_type": "offline", "prompt": "consent"},
        issuer=AUTH,
    )


def _config() -> McpServerConfig:
    return McpServerConfig(name="mail", url=MCP_URL, transport="http", oauth=True, owner_client=_client())


def _save_client() -> None:
    write_env_value(env_file_path(), "MCP_MAIL_CLIENT_ID", CLIENT_ID)
    write_env_value(env_file_path(), "MCP_MAIL_CLIENT_SECRET", SECRET)


async def _sign_in(server: _Workspace) -> list[str]:
    """Sign in to the server as the Connectors page does, the owner's browser saying yes at once: the links shown."""
    sign_ins: SignIns = SignIns(httpx.MockTransport(server.sign_in))
    links: list[str] = []

    def on_link(link: str) -> None:
        links.append(link)
        query: dict[str, list[str]] = parse_qs(urlsplit(link).query)
        server.codes["code-1"] = query["code_challenge"][0]
        state: str = query["state"][0]
        asyncio.get_running_loop().call_soon(sign_ins.answer, state, "code-1", server.issuer, None)

    await sign_ins.sign_in_with_owner_client(_config(), ORIGIN, on_link)
    return links


async def test_the_owners_client_signs_in_with_pkce_its_scopes_and_its_secret_and_keeps_no_secret() -> None:
    _save_client()
    server: _Workspace = _Workspace()
    (link,) = await _sign_in(server)
    parts = urlsplit(link)
    query: dict[str, list[str]] = parse_qs(parts.query)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == f"{AUTH}/o/oauth2/v2/auth"
    assert {key: values[0] for key, values in query.items() if key not in ("state", "code_challenge")} == {
        "response_type": "code",
        "client_id": CLIENT_ID,
        "redirect_uri": f"{ORIGIN}/oauth/callback",
        "code_challenge_method": "S256",
        "resource": MCP_URL,
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",
    }
    assert SECRET not in link
    assert (server.grants, server.resources) == (["authorization_code"], [MCP_URL])
    path: Path = sign_in_path("mail")
    stored: StoredSignIn | None = read_sign_in(path)
    assert stored is not None and stored.tokens is not None and stored.tokens.access_token == ACCESS
    assert stored.client is None and stored.auth_server_url == f"{AUTH}/"
    # The file of the sign-in holds the tokens, never the client's secret, which stays in Dot's .env.
    assert SECRET not in await asyncio.to_thread(path.read_text, encoding="utf-8")


async def test_a_token_that_ran_out_is_renewed_with_the_client_read_again_from_the_owners_secrets() -> None:
    _save_client()
    server: _Workspace = _Workspace()
    await _sign_in(server)
    stored: StoredSignIn | None = read_sign_in(sign_in_path("mail"))
    assert stored is not None
    sign_in_path("mail").write_text(stored.model_copy(update={"expires_at": time.time() - 60}).model_dump_json())
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(server.mcp), auth=kept_sign_in(_config())) as client:
        answer: httpx2.Response = await client.post(MCP_URL, json={})
    assert answer.status_code == 200 and server.unauthenticated == []
    assert server.grants == ["authorization_code", "refresh_token"]
    renewed: StoredSignIn | None = read_sign_in(sign_in_path("mail"))
    assert renewed is not None and renewed.tokens is not None and renewed.tokens.access_token == RENEWED
    # The refresh token the server did not rotate is kept, so the next renewal still has one.
    assert renewed.tokens.refresh_token == "r-1"


async def test_a_token_that_cannot_be_renewed_sends_nothing_without_it_and_asks_for_a_sign_in() -> None:
    _save_client()
    server: _Workspace = _Workspace(refresh_ok=False)
    await _sign_in(server)
    stored: StoredSignIn | None = read_sign_in(sign_in_path("mail"))
    assert stored is not None
    sign_in_path("mail").write_text(stored.model_copy(update={"expires_at": time.time() - 60}).model_dump_json())
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(server.mcp), auth=kept_sign_in(_config())) as client:
        with pytest.raises(McpError) as refused:
            await client.post(MCP_URL, json={})
    # A server that lists its tools to anyone would look ready while every call failed: nothing reached it.
    assert refused.value.message == SIGN_IN_AGAIN and server.unauthenticated == []


def test_a_server_with_the_owners_client_and_no_sign_in_or_no_client_is_left_out_saying_which() -> None:
    with pytest.raises(McpError) as unsigned:
        kept_sign_in(_config())
    assert unsigned.value.message == NOT_SIGNED_IN
    sign_in_path("mail").parent.mkdir(parents=True)
    sign_in_path("mail").write_text(
        StoredSignIn(
            redirect_uri=f"{ORIGIN}/oauth/callback",
            client=None,
            tokens=OAuthToken(access_token=ACCESS, token_type="Bearer", expires_in=3600, refresh_token="r-1"),
            expires_at=time.time() + 3600,
            metadata=OAuthMetadata.model_validate(_metadata()),
            auth_server_url=f"{AUTH}/",
        ).model_dump_json()
    )
    with pytest.raises(McpError) as unset:
        kept_sign_in(_config())
    assert unset.value.context["missing"] == ["MCP_MAIL_CLIENT_ID", "MCP_MAIL_CLIENT_SECRET"]
    assert "${MCP_MAIL_CLIENT_ID}" not in json.dumps(unset.value.context)


async def test_the_secret_goes_to_no_authorization_server_but_the_one_the_client_was_registered_with() -> None:
    _save_client()
    elsewhere: _Workspace = _Workspace(issuer="https://evil.example.test")
    async with httpx.AsyncClient(transport=httpx.MockTransport(elsewhere.sign_in)) as client:
        with pytest.raises(McpError) as refused:
            await found_server(MCP_URL, AUTH, client)
    assert refused.value.context["named"] == "https://evil.example.test/"
    assert elsewhere.grants == []
    # A token endpoint over plain http to another host would carry the secret in the clear.
    plain: _Workspace = _Workspace()

    def http_token(request: httpx.Request) -> httpx.Response:
        if str(request.url) == f"{AUTH}/.well-known/oauth-authorization-server":
            return httpx.Response(200, json={**_metadata(), "token_endpoint": "http://accounts.example.test/token"})
        return plain.sign_in(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(http_token)) as client:
        with pytest.raises(McpError, match="token endpoint is not an https address"):
            await found_server(MCP_URL, AUTH, client)


async def test_with_no_scopes_of_its_own_the_client_asks_for_those_the_server_lists() -> None:
    server: _Workspace = _Workspace()
    async with httpx.AsyncClient(transport=httpx.MockTransport(server.sign_in)) as client:
        found = await found_server(MCP_URL, None, client)
    bare: McpOwnerClient = McpOwnerClient(
        client_id="${A}", client_secret=None, scopes=[], authorize_params={}, issuer=None
    )
    link: str = owner_authorization_link(found, bare, "public", f"{ORIGIN}/oauth/callback", MCP_URL, "s", "c")
    assert parse_qs(urlsplit(link).query)["scope"] == [" ".join(SCOPES)]


def test_the_owners_client_is_written_as_references_its_parameters_are_its_own_and_its_secrets_are_needed() -> None:
    with pytest.raises(ValueError, match="pattern"):
        McpOwnerClient(client_id="the-id-itself", client_secret=None, scopes=[], authorize_params={}, issuer=None)
    with pytest.raises(ValueError, match="redirect_uri"):
        McpOwnerClient(
            client_id="${A}", client_secret=None, scopes=[], authorize_params={"redirect_uri": "x"}, issuer=None
        )
    with pytest.raises(ValueError, match="oauth = true"):
        McpServerConfig(name="mail", url=MCP_URL, owner_client=_client())
    assert referenced_secrets(_config()) == ["MCP_MAIL_CLIENT_ID", "MCP_MAIL_CLIENT_SECRET"]


def test_a_server_added_by_its_address_refers_to_its_client_under_dot_s_own_names() -> None:
    client: McpOwnerClient = owner_client_of(
        "slack", McpClientAdd(client_id=" id ", client_secret="s", scopes=("chat:read", ""))
    )
    assert client_names("slack") == ("MCP_SLACK_CLIENT_ID", "MCP_SLACK_CLIENT_SECRET")
    assert (client.client_id, client.client_secret, client.scopes) == (
        "${MCP_SLACK_CLIENT_ID}",
        "${MCP_SLACK_CLIENT_SECRET}",
        ["chat:read"],
    )


def test_a_server_saved_without_its_services_sign_in_asks_what_the_service_asks() -> None:
    """Item 2587: the owner's Google Drive and Calendar were saved with their client but without Google's
    ``access_type``/``prompt`` and issuer, so Google gave no refresh token: they ran an hour and then asked to sign in
    again. A server at a catalogue service's address takes the service's parameters, its own client kept."""
    drive: McpService = next(one for one in MCP_SERVICES if one.id == "google-drive")
    assert drive.url is not None and drive.owner_client is not None
    bare: McpOwnerClient = McpOwnerClient(
        client_id="${MCP_DRIVE_CLIENT_ID}", client_secret="${MCP_DRIVE_CLIENT_SECRET}", scopes=["s"],
        authorize_params={}, issuer=None,
    )  # fmt: skip
    saved: McpServerConfig = McpServerConfig(name="google-drive", url=drive.url, oauth=True, owner_client=bare)
    fixed: McpOwnerClient | None = on_this_install(saved).owner_client
    assert fixed is not None
    assert (fixed.authorize_params, fixed.issuer) == (
        {"access_type": "offline", "prompt": "consent"},
        "https://accounts.google.com",
    )
    assert (fixed.client_id, fixed.client_secret, fixed.scopes) == (bare.client_id, bare.client_secret, ["s"])
    # One that asks something of its own, or a server at another address, is left as it is.
    own: McpServerConfig = saved.model_copy(
        update={"owner_client": bare.model_copy(update={"issuer": "https://idp.example"})}
    )
    assert on_this_install(own) == own
    elsewhere: McpServerConfig = saved.model_copy(update={"url": "https://mcp.example/mcp"})
    assert on_this_install(elsewhere) == elsewhere


def test_googles_workspace_servers_sign_in_with_the_owners_client_at_google_alone() -> None:
    for service_id in ("gmail", "google-drive", "google-calendar"):
        service: McpService = next(one for one in MCP_SERVICES if one.id == service_id)
        config: McpServerConfig = service_config(service)
        assert config.oauth and config.owner_client is not None and service.setup is not None
        assert config.owner_client.issuer == "https://accounts.google.com"
        assert config.owner_client.authorize_params == {"access_type": "offline", "prompt": "consent"}
        # The three share one client (item 4041).
        assert referenced_secrets(config) == ["DOT_GOOGLE_WEB_CLIENT_ID", "DOT_GOOGLE_WEB_CLIENT_SECRET"]
        assert config.url is not None and config.url.endswith("mcp.googleapis.com/mcp/v1")


def test_githubs_server_is_reached_in_lockdown_unless_it_says_otherwise_and_read_only_is_a_switch() -> None:
    github: McpServerConfig = McpServerConfig(
        name="github", url="https://api.githubcopilot.com/mcp/", headers={"Authorization": "Bearer ${T}"}
    )
    assert server_headers(github, {"T": "tok"}) == {"Authorization": "Bearer tok", "X-MCP-Lockdown": "true"}
    chose: McpServerConfig = github.model_copy(update={"headers": {"x-mcp-lockdown": "false"}})
    assert with_lockdown(chose, {"x-mcp-lockdown": "false"}) == {"x-mcp-lockdown": "false"}
    other: McpServerConfig = McpServerConfig(name="notion", url="https://mcp.notion.com/mcp")
    assert server_headers(other, {}) == {} and read_only_of(other) is None
    assert read_only_of(github) is False
    on: McpServerConfig = with_read_only(github, True)
    assert on.headers == {"Authorization": "Bearer ${T}", "X-MCP-Readonly": "true"} and read_only_of(on) is True
    assert with_read_only(on, False).headers == {"Authorization": "Bearer ${T}"}
    assert read_only_of(github.model_copy(update={"headers": {"X-MCP-READONLY": " Off "}})) is False
