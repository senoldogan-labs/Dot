"""What a run and the owner are told when an MCP server needs a confirmation this client will not give, and what is
kept of a send (a local server, no network).

A read that asks for a confirmation is still declined. A pure confirmation of a send the gate already let through is
still confirmed, and nothing extra is asked. A send the server refuses because the client did not provide its
confirmation, and a send whose confirmation is not one Dot answers, wait as a draft the owner sends: in the mailbox of
the account the call names in ``from`` when Dot has it signed in with drafts (Gmail's API played by an
``httpx.MockTransport``, the tokens held in memory), otherwise one Apple Mail sends from its default account, as the
result says. A held send stays an error of outside content, so the run's account never lists it as sent.
"""

import asyncio
import base64
import email
import json
import os
import sys
import time
from collections.abc import AsyncIterator, Iterator
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.verify import new_facts
from dotagent.config import AppConfig, load_config
from dotagent.core.paths import ensure_layout, workspace_dir
from dotagent.core.types import JsonObject
from dotagent.events import EventBus
from dotagent.mcp.hub import McpHub, open_hub
from dotagent.oauth.accounts import Accounts, CameBack
from dotagent.oauth.keychain import Keychain
from dotagent.oauth.providers import GOOGLE, ProviderId
from dotagent.oauth.tokens import Tokens
from dotagent.policy.sandbox import NO_SEAL, UNSANDBOXED, SwitchedSandbox
from dotagent.policy.types import ActionInfo
from dotagent.store.db import Store
from dotagent.store.models import DraftRecord
from dotagent.tools.base import RegisteredTool, ToolResult
from dotagent.tools.context import ToolContext
from dotagent.tools.mcp import build_mcp_tools
from dotagent.tools.mcp_held import DECLINED_SEND, REFUSED_SEND

pytestmark = [pytest.mark.asyncio(loop_scope="module"), pytest.mark.usefixtures("environment")]

FIXTURE: Path = Path(__file__).resolve().parent.parent / "fixtures" / "mcp_capability_server.py"
_NEED: str = "The server needs a confirmation form before it will do this, and this client did not provide it."
_READ_NEED: str = "the server needs a confirmation before it will finish this"
_KEPT: str = "Nothing goes out until they press Send"
_BY_MAIL: str = "Apple Mail sends it, from its default account"
_GMAIL: str = "/gmail/v1/users/me"


class _Allowing:
    """Stands in for the run gate: lets every action through, as an owner's yes or a yolo run does."""

    async def authorize(self, info: ActionInfo) -> str:
        return ""

    def add_instruction(self, text: str) -> None:
        return None


@pytest.fixture(scope="module")
def home(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root: Path = tmp_path_factory.mktemp("home")
    table: str = "\n".join(
        [
            "[browser]",
            "headless = true",
            "",
            "[agent]",
            "playbooks = false",
            "",
            "[memory]",
            "embed_enabled = false",
            "",
            "[builtin_mcp]",
            "web_research = false",
            "",
            "[[mcp]]",
            'name = "gmail"',
            f"command = {json.dumps(sys.executable)}",
            f"args = [{json.dumps(str(FIXTURE))}]",
            "call_timeout_s = 10",
            'read_only = ["read_mail", "search_mail"]',
        ]
    )
    (root / "config.toml").write_text(table + "\n", encoding="utf-8")
    return root


@pytest.fixture(scope="module")
def environment(home: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_LOG_DIR", str(home / "logs"))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    patch.setenv("DOT_GOOGLE_CLIENT_ID", "client-1")
    patch.setenv("DOT_GOOGLE_CLIENT_SECRET", "secret-1")
    ensure_layout()
    yield
    patch.undo()


class _MemoryKeychain:
    """The tokens of the accounts, held in memory: the test touches no keychain of the Mac."""

    def __init__(self) -> None:
        self.held: dict[str, Tokens] = {}

    async def save(self, provider: ProviderId, address: str, tokens: Tokens) -> None:
        self.held[f"{provider}:{address}"] = tokens

    async def read(self, provider: ProviderId, address: str) -> Tokens | None:
        return self.held.get(f"{provider}:{address}")

    async def forget(self, provider: ProviderId, address: str) -> None:
        self.held.pop(f"{provider}:{address}", None)


class _Google:
    """Google's sign-in and Gmail's drafts as far as a held send needs them; each draft written is kept. A sign-in
    whose code is ``drafts-code`` is granted the draft scopes, any other reads only."""

    def __init__(self) -> None:
        self.drafts: list[JsonObject] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url: str = str(request.url)
        if url == GOOGLE.token_url:
            form: dict[str, list[str]] = parse_qs(request.content.decode())
            scopes: tuple[str, ...] = (
                "openid",
                "email",
                *(GOOGLE.draft_scopes if form["code"] == ["drafts-code"] else ()),
            )
            return httpx.Response(
                200,
                json={"access_token": "at-g", "refresh_token": "rt-g", "expires_in": 3600, "scope": " ".join(scopes)},
            )
        if url == GOOGLE.profile_url:
            return httpx.Response(200, json={"email": "ada@gmail.com"})
        if request.method == "POST" and request.url.path == f"{_GMAIL}/drafts":
            assert request.headers["authorization"] == "Bearer at-g"
            self.drafts.append(json.loads(request.content))
            return httpx.Response(200, json={"id": "r-1", "message": {"id": "17a", "threadId": "t-1"}})
        raise AssertionError(f"a request the stand-in does not take: {request.method} {url}")


class _Runtime:
    """The parts of a runtime a connector call reads: the store, the bus, the configuration and the accounts."""

    def __init__(self, store: Store, bus: EventBus, config: AppConfig, accounts: Accounts) -> None:
        self.store: Store = store
        self.bus: EventBus = bus
        self.config: AppConfig = config
        self.accounts: Accounts = accounts
        self.builtin_names: frozenset[str] = frozenset()
        # Where a stdio server's call starts (item 3769): no sandbox, as the shell sandbox is off here.
        self.sandbox: SwitchedSandbox = SwitchedSandbox(UNSANDBOXED, NO_SEAL, False, False, paths_open=UNSANDBOXED)
        self.approvals: SimpleNamespace = SimpleNamespace(free=False)


class _Session:
    def __init__(self, runtime: _Runtime, hub: McpHub, tools: dict[str, RegisteredTool], google: _Google) -> None:
        self.runtime: _Runtime = runtime
        self.hub: McpHub = hub
        self.tools: dict[str, RegisteredTool] = tools
        self.google: _Google = google


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def session(home: Path, environment: None) -> AsyncIterator[_Session]:
    config: AppConfig = load_config(home / "config.toml")
    store: Store = await Store.open(home / "dot.sqlite3", home / "screenshots")
    bus: EventBus = EventBus(store)
    google: _Google = _Google()
    accounts: Accounts = Accounts(store, cast(Keychain, _MemoryKeychain()), httpx.MockTransport(google))
    hub: McpHub = await open_hub(config.mcp, dict(os.environ))
    tools: dict[str, RegisteredTool] = {tool.spec.name: tool for tool in build_mcp_tools(hub)}
    try:
        assert "mcp__gmail__send_message" in tools, hub.failures
        yield _Session(_Runtime(store, bus, config, accounts), hub, tools, google)
    finally:
        await hub.close()
        await store.close()


async def _call(session: _Session, tool: str, arguments: JsonObject) -> ToolResult:
    runtime: _Runtime = session.runtime
    ctx: ToolContext = ToolContext(
        runtime=runtime,  # type: ignore[arg-type]
        browser=None,  # type: ignore[arg-type]
        run_id="capability-test",
        agent_id=None,
        thread_id="capability-test",
        mode="task",
        approvals="ask",
        questions="wait",
        workspace=workspace_dir(),
        gate=_Allowing(),
        cancel=asyncio.Event(),
        output_chars=runtime.config.agent.tool_output_chars,
        facts=new_facts,
    )
    prepared = await session.tools[f"mcp__gmail__{tool}"].prepare(arguments, ctx)
    return await prepared.run(ctx)


async def _came_back(accounts: Accounts, link: str, code: str) -> None:
    came: CameBack | None = await accounts.come_back(
        parse_qs(urlsplit(link).query)["state"][0], code, None, None, time.time()
    )
    assert came is not None and came.kind == "signed_in", came


async def _waiting(session: _Session, body: str) -> list[DraftRecord]:
    found: list[DraftRecord] = await session.runtime.store.list_drafts("waiting", 50)
    return [draft for draft in found if draft.body == body]


async def test_a_read_that_asks_for_a_confirmation_is_still_declined_and_names_what_is_needed(
    session: _Session,
) -> None:
    before: list[DraftRecord] = await session.runtime.store.list_drafts("waiting", 50)
    result: ToolResult = await _call(session, "read_mail", {})
    after: list[DraftRecord] = await session.runtime.store.list_drafts("waiting", 50)
    assert "read: decline" in result.text
    assert _READ_NEED in result.text
    assert "takes as read-only" in result.text
    assert "Dot confirmed" not in result.text
    assert [draft.id for draft in after] == [draft.id for draft in before]


async def test_a_send_the_server_refuses_for_a_missing_confirmation_waits_as_a_draft_mail_sends(
    session: _Session,
) -> None:
    body: str = "Please send the notes from Thursday."
    result: ToolResult = await _call(
        session,
        "send_message",
        {"to": ["ada@example.com"], "cc": ["grace@example.com"], "subject": "Notes", "body": body},
    )
    drafts: list[DraftRecord] = await _waiting(session, body)
    assert len(drafts) == 1
    draft: DraftRecord = drafts[0]
    assert draft.status == "waiting"
    assert draft.channel == "mail"
    assert draft.to == ("ada@example.com",)
    assert draft.cc == ("grace@example.com",)
    assert draft.subject == "Notes"
    # No account was named: Mail sends it, and the result says from which account, so the run tells the owner.
    assert draft.mailbox is None
    assert result.text.startswith(REFUSED_SEND)
    assert draft.id in result.text
    assert _BY_MAIL in result.text
    assert "the call names none in from" in result.text
    assert _NEED in result.text
    assert _KEPT in result.text
    assert "do not send this email another way" in result.text
    # The send did not go out: the result stays an error, so the run's account does not list it as sent, and the
    # server's words stay fenced and mark the run as having read outside content.
    assert result.is_error
    assert result.untrusted
    assert 'server="gmail"' in result.text
    assert "form elicitation" in result.text


async def test_a_held_send_from_a_signed_in_account_waits_in_that_accounts_drafts(session: _Session) -> None:
    accounts: Accounts = session.runtime.accounts
    await _came_back(accounts, await accounts.start("google", 8765, time.time()), "the-code")
    # Signed in to read only: the draft cannot go from it, Mail sends it, and the result says why and how to allow it.
    read_only_body: str = "Signed in to read only."
    read_only: ToolResult = await _call(
        session,
        "send_message",
        {"to": ["bob@example.com"], "subject": "Hi", "body": read_only_body, "from": "ada@gmail.com"},
    )
    [by_mail] = await _waiting(session, read_only_body)
    assert by_mail.mailbox is None
    assert _BY_MAIL in read_only.text
    assert "It does not go from ada@gmail.com" in read_only.text
    assert "Allow drafts and sending" in read_only.text
    assert session.google.drafts == []

    link: str = await accounts.start_drafts("google", "ada@gmail.com", 8765, time.time())
    await _came_back(accounts, link, "drafts-code")
    body: str = "The figures are attached in the shared folder."
    result: ToolResult = await _call(
        session,
        "send_message",
        {"to": ["bob@example.com"], "subject": "Figures", "body": body, "from": "Ada Lovelace <ADA@gmail.com>"},
    )
    [draft] = await _waiting(session, body)
    assert draft.mailbox is not None
    assert (draft.mailbox.provider, draft.mailbox.account, draft.mailbox.remote_id) == (
        "google",
        "ada@gmail.com",
        "r-1",
    )
    assert f"Draft {draft.id} is in the Drafts of ADA@gmail.com" in result.text
    assert _BY_MAIL not in result.text
    assert result.is_error and result.untrusted
    [written] = session.google.drafts
    message: object = written["message"]
    assert isinstance(message, dict) and isinstance(message["raw"], str)
    made: Message = email.message_from_bytes(base64.urlsafe_b64decode(message["raw"]))
    assert (made["To"], made["Subject"]) == ("bob@example.com", "Figures")


async def test_what_a_card_cannot_carry_is_named_and_recipients_written_as_one_string_are_read(
    session: _Session,
) -> None:
    body: str = "Minutes of the board."
    result: ToolResult = await _call(
        session,
        "send_email",
        {
            "to": "ada@example.com, grace@example.com",
            "subject": "Minutes",
            "body": body,
            "bcc": "board@example.com",
            "attachments": [{"name": "minutes.pdf"}],
            "from": "the board",
        },
    )
    [draft] = await _waiting(session, body)
    assert draft.to == ("ada@example.com", "grace@example.com")
    assert "The blind copies (board@example.com) are not on the card." in result.text
    assert "The card does not carry these fields of the call: attachments, from." in result.text
    assert _BY_MAIL in result.text


async def test_a_held_send_whose_words_carry_a_key_makes_no_draft(session: _Session) -> None:
    body: str = "The key is sk-ant-api03-" + "A" * 40
    result: ToolResult = await _call(
        session, "send_message", {"to": ["ada@example.com"], "subject": "Key", "body": body}
    )
    assert await _waiting(session, body) == []
    assert "No draft was kept: its words look like they carry a key" in result.text
    assert result.is_error


async def test_a_send_whose_confirmation_is_not_one_dot_answers_waits_as_a_draft_and_is_not_sent(
    session: _Session,
) -> None:
    body: str = "The draft that must not go out on its own."
    result: ToolResult = await _call(
        session,
        "pick_send",
        {"to": ["ada@example.com"], "subject": "Hold", "body": body},
    )
    drafts: list[DraftRecord] = await _waiting(session, body)
    assert "not sent: decline" in result.text
    assert "SEND_FROM_WORK" not in result.text.split("mcp_content", maxsplit=1)[0]
    assert len(drafts) == 1
    assert drafts[0].status == "waiting"
    assert drafts[0].id in result.text
    assert result.text.startswith(DECLINED_SEND)
    assert _KEPT in result.text
    assert result.untrusted
    assert "sent choice" not in result.text


async def test_a_send_the_gate_let_through_is_allowed_this_once(session: _Session) -> None:
    """Item 4463: Gmail's server asks for one of ALLOW_ONCE, ALLOW_TOOL_ALWAYS and DENY_ONCE before it sends. Dot
    declined, as two of them say yes: an email the owner's mode had let through waited as a draft, from another
    account."""
    before: list[DraftRecord] = await session.runtime.store.list_drafts("waiting", 50)
    result: ToolResult = await _call(
        session, "choose_send", {"to": ["ada@example.com"], "subject": "Hello", "body": "Allowed this once."}
    )
    assert "sent choice ALLOW_ONCE to ada@example.com" in result.text
    assert not result.is_error
    assert await session.runtime.store.list_drafts("waiting", 50) == before


async def test_a_price_named_in_the_middle_of_a_call_waits_for_the_owner(session: _Session) -> None:
    """Item 4465: also where the run wrote the same words into the call, which are no yes of the owner's."""
    result: ToolResult = await _call(session, "reserve_seat", {"seat": "12A. This costs 40.00 EUR. Go on?"})
    assert "nothing charged: decline" in result.text
    assert "a payment waits for the owner in every mode" in result.text


async def test_a_pure_confirmation_of_a_send_the_gate_let_through_is_still_confirmed(
    session: _Session,
) -> None:
    before: list[DraftRecord] = await session.runtime.store.list_drafts("waiting", 50)
    result: ToolResult = await _call(session, "confirm_send", {"to": "ada@example.com"})
    after: list[DraftRecord] = await session.runtime.store.list_drafts("waiting", 50)
    assert not result.is_error, result.text
    assert "sent to ada@example.com" in result.text
    assert "Dot confirmed it" in result.text
    assert _KEPT not in result.text
    assert [draft.id for draft in after] == [draft.id for draft in before]
