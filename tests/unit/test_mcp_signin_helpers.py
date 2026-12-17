"""Unit tests for the pure discovery metadata helpers of ``dotagent.mcp.signin``."""

import json

import pytest

from dotagent.core.errors import McpError
from dotagent.mcp.signin import _checked_auth_server, _oauth_from_answer, _resource_from_answer

SERVER_URL: str = "https://workspace.example.test/mcp/v1"
PRM_URL: str = "https://workspace.example.test/.well-known/oauth-protected-resource/mcp/v1"
AUTH_URL: str = "https://accounts.example.test"
OASM_URL: str = "https://accounts.example.test/.well-known/oauth-authorization-server"


def _prm_bytes(resource: str = SERVER_URL, auth_server: str = f"{AUTH_URL}/") -> bytes:
    return json.dumps({"resource": resource, "authorization_servers": [auth_server]}).encode()


def _oasm_bytes(issuer: str = AUTH_URL, token_endpoint: str = f"{AUTH_URL}/token") -> bytes:
    return json.dumps(
        {
            "issuer": issuer,
            "authorization_endpoint": f"{AUTH_URL}/authorize",
            "token_endpoint": token_endpoint,
            "response_types_supported": ["code"],
        }
    ).encode()


def test_resource_from_answer_parses_ok_skips_misses_and_refuses_bad_answers() -> None:
    assert _resource_from_answer(PRM_URL, 404, b"") is None
    parsed = _resource_from_answer(PRM_URL, 200, _prm_bytes())
    assert parsed is not None and str(parsed.resource) == SERVER_URL

    with pytest.raises(McpError, match="could not say where to sign in") as server_err:
        _resource_from_answer(PRM_URL, 503, b"unavailable")
    assert server_err.value.context == {"url": PRM_URL, "status": 503}

    with pytest.raises(McpError, match="protected resource metadata cannot be read") as invalid_err:
        _resource_from_answer(PRM_URL, 200, b"{not-json")
    assert invalid_err.value.context == {"url": PRM_URL, "errors": 1}


def test_checked_auth_server_verifies_resource_and_pinned_issuer() -> None:
    valid = _resource_from_answer(PRM_URL, 200, _prm_bytes())
    assert valid is not None
    assert _checked_auth_server(SERVER_URL, valid, None) == f"{AUTH_URL}/"
    assert _checked_auth_server(SERVER_URL, valid, AUTH_URL) == f"{AUTH_URL}/"

    wrong_resource = _resource_from_answer(PRM_URL, 200, _prm_bytes(resource="https://other.example.test/mcp"))
    assert wrong_resource is not None
    with pytest.raises(McpError, match="metadata is for another resource") as resource_err:
        _checked_auth_server(SERVER_URL, wrong_resource, None)
    assert resource_err.value.context == {"server_url": SERVER_URL, "resource": "https://other.example.test/mcp"}

    with pytest.raises(McpError, match="other than the one your client was registered with") as issuer_err:
        _checked_auth_server(SERVER_URL, valid, "https://pinned.example.test")
    assert issuer_err.value.context == {"named": f"{AUTH_URL}/", "registered_with": "https://pinned.example.test"}


def test_oauth_from_answer_verifies_status_json_issuer_and_https_token_endpoint() -> None:
    assert _oauth_from_answer(OASM_URL, 404, b"", f"{AUTH_URL}/") is None
    metadata = _oauth_from_answer(OASM_URL, 200, _oasm_bytes(), f"{AUTH_URL}/")
    assert metadata is not None and str(metadata.issuer).rstrip("/") == AUTH_URL

    with pytest.raises(McpError, match="authorization server could not say how to sign in") as server_err:
        _oauth_from_answer(OASM_URL, 502, b"bad gateway", f"{AUTH_URL}/")
    assert server_err.value.context == {"url": OASM_URL, "status": 502}

    with pytest.raises(McpError, match="authorization server's metadata cannot be read") as invalid_err:
        _oauth_from_answer(OASM_URL, 200, b"{}", f"{AUTH_URL}/")
    assert invalid_err.value.context["url"] == OASM_URL and isinstance(invalid_err.value.context["errors"], int)

    with pytest.raises(McpError, match="metadata names another issuer") as issuer_err:
        _oauth_from_answer(OASM_URL, 200, _oasm_bytes(issuer="https://evil.example.test/oauth"), f"{AUTH_URL}/")
    assert issuer_err.value.context == {
        "url": OASM_URL,
        "issuer": "https://evil.example.test/oauth",
        "expected": f"{AUTH_URL}/",
    }

    with pytest.raises(McpError, match="token endpoint is not an https address"):
        _oauth_from_answer(OASM_URL, 200, _oasm_bytes(token_endpoint="http://accounts.example.test/token"), AUTH_URL)
