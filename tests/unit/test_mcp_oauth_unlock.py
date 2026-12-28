"""Unit tests for MCP OAuth root trailing-slash issuer normalization and CIMD URL support (item 2929)."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

import httpx2
import pytest
from mcp.client.auth import OAuthFlowError
from mcp.shared.auth import AuthorizationCodeResult, OAuthClientInformationFull, OAuthToken
from pydantic import ValidationError

from dotagent.config import McpOwnerClient, McpServerConfig
from dotagent.mcp.signin import (
    DotOAuthClientProvider,
    canonical_root_issuer,
    client_metadata,
)


class _MemStorage:
    def __init__(self) -> None:
        self.tokens: OAuthToken | None = None
        self.client: OAuthClientInformationFull | None = None

    async def get_tokens(self) -> OAuthToken | None:
        return self.tokens

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self.tokens = tokens

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        return self.client

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self.client = client_info


async def _first_write(server_url: str, send: Callable[[httpx2.Request], Awaitable[httpx2.Response]]) -> httpx2.Request:
    """The first request of Dot's sign-in to ``server_url`` that is not a GET, never sent: the client's registration."""

    async def never_redirected(url: str) -> None:
        raise AssertionError(url)

    async def never_called_back() -> AuthorizationCodeResult:
        raise AssertionError("no sign-in was made")

    provider = DotOAuthClientProvider(
        server_url=server_url,
        client_metadata=client_metadata("http://127.0.0.1:8765/oauth/callback"),
        storage=_MemStorage(),
        redirect_handler=never_redirected,
        callback_handler=never_called_back,
    )
    opening = httpx2.Request("POST", server_url)
    flow = provider.async_auth_flow(opening)
    try:
        outgoing = await flow.__anext__()
        while outgoing is opening or outgoing.method == "GET":
            outgoing = await flow.asend(await send(outgoing))
        return outgoing
    finally:
        await flow.aclose()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://login.semgrep.dev/", "https://login.semgrep.dev"),
        ("https://login.semgrep.dev", "https://login.semgrep.dev"),
        ("https://auth.example.com:8443/", "https://auth.example.com:8443"),
        ("https://auth.example.com/tenant/", "https://auth.example.com/tenant/"),
        ("https://auth.example.com/tenant", "https://auth.example.com/tenant"),
    ],
)
def test_canonical_root_issuer_strips_only_root_trailing_slash(raw: str, expected: str) -> None:
    assert canonical_root_issuer(raw) == expected


async def test_a_sign_in_registers_when_prm_has_root_trailing_slash_and_oasm_omits_it() -> None:
    """Replicate/Semgrep pattern: PRM lists ``https://auth.example.com/`` while OASM issuer is ``https://auth.example.com``."""
    server_url = "https://mcp.example.com/mcp"

    async def send(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        if request.method == "POST" and url == server_url:
            return httpx2.Response(
                401,
                headers={
                    "WWW-Authenticate": 'Bearer resource_metadata="https://mcp.example.com/.well-known/oauth-protected-resource"'
                },
                request=request,
            )
        if url == "https://mcp.example.com/.well-known/oauth-protected-resource":
            body = json.dumps(
                {
                    "resource": server_url,
                    "authorization_servers": ["https://auth.example.com/"],
                }
            )
            return httpx2.Response(200, text=body, headers={"Content-Type": "application/json"}, request=request)
        if url == "https://auth.example.com/.well-known/oauth-authorization-server":
            body = json.dumps(
                {
                    "issuer": "https://auth.example.com",
                    "authorization_endpoint": "https://auth.example.com/authorize",
                    "token_endpoint": "https://auth.example.com/token",
                    "registration_endpoint": "https://auth.example.com/register",
                    "response_types_supported": ["code"],
                    "code_challenge_methods_supported": ["S256"],
                }
            )
            return httpx2.Response(200, text=body, headers={"Content-Type": "application/json"}, request=request)
        return httpx2.Response(404, request=request)

    assert str((await _first_write(server_url, send)).url) == "https://auth.example.com/register"


async def test_a_sign_in_still_rejects_non_root_or_different_host_issuer_mismatch() -> None:
    server_url = "https://mcp.example.com/mcp"

    async def send(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        if request.method == "POST" and url == server_url:
            return httpx2.Response(
                401,
                headers={
                    "WWW-Authenticate": 'Bearer resource_metadata="https://mcp.example.com/.well-known/oauth-protected-resource"'
                },
                request=request,
            )
        if url == "https://mcp.example.com/.well-known/oauth-protected-resource":
            body = json.dumps(
                {
                    "resource": server_url,
                    "authorization_servers": ["https://auth.example.com/"],
                }
            )
            return httpx2.Response(200, text=body, headers={"Content-Type": "application/json"}, request=request)
        if url == "https://auth.example.com/.well-known/oauth-authorization-server":
            body = json.dumps(
                {
                    "issuer": "https://evil.example.org",
                    "authorization_endpoint": "https://evil.example.org/authorize",
                    "token_endpoint": "https://evil.example.org/token",
                    "registration_endpoint": "https://evil.example.org/register",
                    "response_types_supported": ["code"],
                    "code_challenge_methods_supported": ["S256"],
                }
            )
            return httpx2.Response(200, text=body, headers={"Content-Type": "application/json"}, request=request)
        return httpx2.Response(404, request=request)

    with pytest.raises(OAuthFlowError, match=r"(?i)mismatch"):
        await _first_write(server_url, send)


async def test_cimd_provider_uses_client_metadata_url_when_server_supports_cimd() -> None:
    server_url = "https://api.example.com/v1/mcp"
    cimd_url = "https://dot.example.com/oauth-client.json"
    redirected: list[str] = []

    async def on_redirect(url: str) -> None:
        redirected.append(url)

    async def on_callback() -> AuthorizationCodeResult:
        raise RuntimeError("stop after redirect")

    provider = DotOAuthClientProvider(
        server_url=server_url,
        client_metadata=client_metadata("http://127.0.0.1:8765/oauth/callback"),
        storage=_MemStorage(),
        redirect_handler=on_redirect,
        callback_handler=on_callback,
        client_metadata_url=cimd_url,
    )

    opening = httpx2.Request("POST", server_url)
    flow = provider.async_auth_flow(opening)
    try:
        outgoing = await flow.__anext__()
        while True:
            url = str(outgoing.url)
            if outgoing is opening:
                resp = httpx2.Response(
                    401,
                    headers={
                        "WWW-Authenticate": 'Bearer resource_metadata="https://api.example.com/.well-known/oauth-protected-resource"'
                    },
                    request=outgoing,
                )
            elif url == "https://api.example.com/.well-known/oauth-protected-resource":
                body: dict[str, Any] = {
                    "resource": server_url,
                    "authorization_servers": ["https://auth.example.com/"],
                }
                resp = httpx2.Response(
                    200, text=json.dumps(body), headers={"Content-Type": "application/json"}, request=outgoing
                )
            elif url == "https://auth.example.com/.well-known/oauth-authorization-server":
                body = {
                    "issuer": "https://auth.example.com",
                    "authorization_endpoint": "https://auth.example.com/authorize",
                    "token_endpoint": "https://auth.example.com/token",
                    "client_id_metadata_document_supported": True,
                    "response_types_supported": ["code"],
                    "code_challenge_methods_supported": ["S256"],
                }
                resp = httpx2.Response(
                    200, text=json.dumps(body), headers={"Content-Type": "application/json"}, request=outgoing
                )
            else:
                resp = httpx2.Response(404, request=outgoing)
            outgoing = await flow.asend(resp)
    except RuntimeError as exc:
        assert "stop after redirect" in str(exc)
    finally:
        await flow.aclose()

    assert len(redirected) == 1
    assert "client_id=https%3A%2F%2Fdot.example.com%2Foauth-client.json" in redirected[0]


def test_mcp_server_config_validates_client_metadata_url() -> None:
    valid = McpServerConfig(
        name="elevenlabs",
        url="https://api.elevenlabs.io/v1/mcp",
        oauth=True,
        client_metadata_url="https://example.com/dot/oauth-client.json",
    )
    assert valid.client_metadata_url == "https://example.com/dot/oauth-client.json"

    with pytest.raises(ValidationError, match="oauth = true"):
        McpServerConfig(
            name="elevenlabs",
            url="https://api.elevenlabs.io/v1/mcp",
            oauth=False,
            client_metadata_url="https://example.com/dot/oauth-client.json",
        )

    with pytest.raises(ValidationError, match="non-root path"):
        McpServerConfig(
            name="elevenlabs",
            url="https://api.elevenlabs.io/v1/mcp",
            oauth=True,
            client_metadata_url="https://example.com/",
        )

    with pytest.raises(ValidationError, match="non-root path"):
        McpServerConfig(
            name="elevenlabs",
            url="https://api.elevenlabs.io/v1/mcp",
            oauth=True,
            client_metadata_url="http://example.com/client.json",
        )

    with pytest.raises(ValidationError, match="not both"):
        McpServerConfig(
            name="elevenlabs",
            url="https://api.elevenlabs.io/v1/mcp",
            oauth=True,
            owner_client=McpOwnerClient(client_id="${EL_ID}"),
            client_metadata_url="https://example.com/dot/oauth-client.json",
        )
