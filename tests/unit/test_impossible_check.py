"""Item 2484: ``dotx impossible check`` runs each entry of IMPOSSIBLE.md again. An MCP server's entry is opened by Dot's
own sign-in client, as Dot opens it, against a stand-in that answers as the real services answered on 2026-12-03 (their
metadata read by GET); the check follows the sign-in up to the registration and never sends it. An entry that needs
the owner is skipped with its reason and reaches nothing."""

import json
from collections.abc import Mapping

import httpx2
import pytest

from dotagent.cli import build_parser, parse_command
from dotagent.cli_commands import ImpossibleCheckCommand
from dotagent.cli_impossible import dispatch
from dotagent.impossible.entries import ImpossibleEntry, ImpossibleError, McpSignInCheck, SkipCheck
from dotagent.impossible.probe import CheckResult, check_entry, render_results, select_entries

_MCP: str = "https://mcp.example.com/mcp"
_PRM: str = "https://mcp.example.com/.well-known/oauth-protected-resource/mcp"
_AS: str = "https://auth.example.com/.well-known/oauth-authorization-server"
_REGISTER: str = "https://auth.example.com/oauth/register"
_CHALLENGE: dict[str, str] = {"www-authenticate": f'Bearer resource_metadata="{_PRM}"'}

type Page = tuple[int, Mapping[str, str], object]


class _StandIn:
    """The services' answers by address; anything else is a 404. Every request it was sent is kept."""

    def __init__(self, pages: Mapping[str, Page]) -> None:
        self._pages: Mapping[str, Page] = pages
        self.sent: list[tuple[str, str]] = []

    async def send(self, request: httpx2.Request) -> httpx2.Response:
        url: str = str(request.url)
        self.sent.append((request.method, url))
        status, headers, body = self._pages.get(url, (404, {}, None))
        return httpx2.Response(
            status, headers=dict(headers), content=b"" if body is None else json.dumps(body).encode(), request=request
        )


def _authorization_server(issuer: str, extra: Mapping[str, object]) -> dict[str, object]:
    return {
        "issuer": issuer,
        "authorization_endpoint": f"{issuer.rstrip('/')}/oauth/authorize",
        "token_endpoint": f"{issuer.rstrip('/')}/oauth/token",
        "response_types_supported": ["code"],
        "code_challenge_methods_supported": ["S256"],
        **extra,
    }


def _signs_in(authorization_servers: list[str], metadata: dict[str, object]) -> dict[str, Page]:
    return {
        _MCP: (401, _CHALLENGE, None),
        _PRM: (200, {}, {"resource": _MCP, "authorization_servers": authorization_servers}),
        _AS: (200, {}, metadata),
    }


def _entry(check: McpSignInCheck | SkipCheck) -> ImpossibleEntry:
    return ImpossibleEntry(
        id="mcp-example",
        asked="connect it",
        evidence="commit `0123456789`",
        why="no registration",
        would_make_possible="registration",
        rerun="dotx impossible check --id mcp-example",
        check=check,
    )


_SIGN_IN: McpSignInCheck = McpSignInCheck(kind="mcp-sign-in", url=_MCP)


def _wrote_nothing(stand_in: _StandIn) -> None:
    """The first request is the initialize Dot opens a server with, without a token; every one after it is a GET."""
    assert stand_in.sent[0] == ("POST", _MCP), stand_in.sent
    assert all(method == "GET" for method, _ in stand_in.sent[1:]), stand_in.sent


async def test_a_server_whose_sign_in_offers_no_registration_is_still_impossible() -> None:
    # As Slack's, Asana's, Box's, HubSpot's and Render's answer: no registration endpoint, a client with a secret.
    stand_in = _StandIn(
        _signs_in(
            ["https://auth.example.com"],
            _authorization_server(
                "https://auth.example.com", {"token_endpoint_auth_methods_supported": ["client_secret_post"]}
            ),
        )
    )
    result: CheckResult = await check_entry(_entry(_SIGN_IN), stand_in.send)
    assert result.verdict == "still impossible"
    assert "offers no dynamic client registration" in result.detail and "https://auth.example.com" in result.detail
    _wrote_nothing(stand_in)


async def test_a_server_that_takes_client_id_metadata_documents_alone_says_so() -> None:
    # As ElevenLabs' and PagerDuty's answer.
    stand_in = _StandIn(
        _signs_in(
            ["https://auth.example.com"],
            _authorization_server("https://auth.example.com", {"client_id_metadata_document_supported": True}),
        )
    )
    result: CheckResult = await check_entry(_entry(_SIGN_IN), stand_in.send)
    assert result.verdict == "still impossible"
    assert "client ID metadata document" in result.detail
    _wrote_nothing(stand_in)


async def test_a_root_issuer_that_differs_only_by_trailing_slash_reaches_registration() -> None:
    # Item 2929: DotOAuthClientProvider normalizes a root trailing slash on PRM discovery, while a real issuer mismatch
    # still stops the sign-in.
    stand_in = _StandIn(
        _signs_in(
            ["https://auth.example.com/"],
            _authorization_server("https://auth.example.com", {"registration_endpoint": _REGISTER}),
        )
    )
    result: CheckResult = await check_entry(_entry(_SIGN_IN), stand_in.send)
    assert result.verdict == "may be possible now"
    assert _REGISTER in result.detail
    _wrote_nothing(stand_in)

    mismatch = _StandIn(
        _signs_in(
            ["https://auth.example.com/"],
            _authorization_server("https://other.example.com", {"registration_endpoint": _REGISTER}),
        )
    )
    bad: CheckResult = await check_entry(_entry(_SIGN_IN), mismatch.send)
    assert bad.verdict == "still impossible"
    assert "issuer mismatch" in bad.detail
    _wrote_nothing(mismatch)


async def test_a_server_with_no_sign_in_metadata_is_still_impossible() -> None:
    stand_in = _StandIn({_MCP: (401, {}, None)})
    result: CheckResult = await check_entry(_entry(_SIGN_IN), stand_in.send)
    assert result.verdict == "still impossible"
    assert "no authorization server metadata" in result.detail
    _wrote_nothing(stand_in)


async def test_a_server_that_lets_dot_in_without_a_sign_in_may_be_possible() -> None:
    stand_in = _StandIn({_MCP: (200, {"content-type": "application/json"}, {"jsonrpc": "2.0", "id": 1, "result": {}})})
    result: CheckResult = await check_entry(_entry(_SIGN_IN), stand_in.send)
    assert result.verdict == "may be possible now"
    assert "without a sign-in" in result.detail
    assert stand_in.sent == [("POST", _MCP)]


async def test_a_server_that_answers_the_initialize_with_neither_a_sign_in_nor_an_answer_is_still_impossible() -> None:
    # As Replicate's root address answered on 2026-12-03: 404 Not Found, which the library's flow lets pass as it is.
    stand_in = _StandIn({_MCP: (404, {"content-type": "text/plain"}, None)})
    result: CheckResult = await check_entry(_entry(_SIGN_IN), stand_in.send)
    assert result.verdict == "still impossible"
    assert "404" in result.detail
    assert stand_in.sent == [("POST", _MCP)]


async def test_a_server_that_cannot_be_reached_is_a_failed_check_with_the_error() -> None:
    async def unreachable(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no route to host", request=request)

    result: CheckResult = await check_entry(_entry(_SIGN_IN), unreachable)
    assert result.verdict == "failed"
    assert "no route to host" in result.detail


def test_an_id_picks_its_entry_and_an_unknown_one_names_those_there_are() -> None:
    entry: ImpossibleEntry = _entry(_SIGN_IN)
    assert select_entries((entry,), "mcp-example") == (entry,)
    assert select_entries((entry,), None) == (entry,)
    with pytest.raises(ImpossibleError, match="mcp-example"):
        select_entries((entry,), "mcp-other")


def test_the_report_has_a_line_per_entry_and_the_count_of_each_verdict() -> None:
    lines: list[str] = render_results(
        (
            CheckResult(id="mcp-a", verdict="still impossible", detail="no registration"),
            CheckResult(id="mcp-b", verdict="may be possible now", detail="registration at x"),
            CheckResult(id="meet-c", verdict="skipped", detail="needs the owner"),
        )
    )
    assert lines[0].startswith("mcp-a") and "still impossible" in lines[0] and "no registration" in lines[0]
    assert lines[-1] == "3 entries: 1 still impossible, 1 may be possible now, 1 skipped, 0 failed"


def test_the_command_line_takes_an_id() -> None:
    assert parse_command(build_parser(), ["impossible", "check", "--id", "meet-join"]) == ImpossibleCheckCommand(
        name="impossible-check", id="meet-join"
    )
    assert parse_command(build_parser(), ["impossible", "check"]) == ImpossibleCheckCommand(
        name="impossible-check", id=None
    )


async def test_the_command_checks_an_entry_of_the_real_file(capsys: pytest.CaptureFixture[str]) -> None:
    # meet-join needs the owner, so the command reaches nothing.
    assert await dispatch(ImpossibleCheckCommand(name="impossible-check", id="meet-join")) == 0
    out: str = capsys.readouterr().out
    assert "meet-join" in out and "skipped" in out and "needs the owner" in out
