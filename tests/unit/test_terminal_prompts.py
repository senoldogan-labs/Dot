"""The terminal's prompts for a decision (item 558). A line typed while a run worked, before its prompt appeared (the
next message of a chat), is set aside and answers nothing: before, a "yes" typed ahead approved the next step that
asked, and any line but "skip" told the run that a hand-off was done. A line typed at the prompt answers it; the chat's
own prompt keeps what was typed ahead, as does standard input that is no terminal. A pseudo-terminal of the test's own
stands for the terminal, and a stand-in of the broker for the approvals."""

import asyncio
import os
import select
import sys
import threading
from collections.abc import Iterator

import pytest

from dotagent import cli_ui
from dotagent.cli_ui import ApprovalPayload, TerminalUi, UiOptions
from dotagent.config import ServerConfig, load_default_config
from dotagent.core.errors import PaymentNotProven
from dotagent.core.types import JsonObject
from dotagent.store.models import ApprovalRecord, EventRecord

_ARRIVES_S: float = 5.0
_SERVER: ServerConfig = load_default_config().server
# How long a prompt for a decision is left to read what was typed ahead, which it must not take.
_LEFT_S: float = 0.5


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> Iterator[int]:
    """A pseudo-terminal as standard input; yields the side the test types on."""
    keyboard, screen = os.openpty()
    stdin = os.fdopen(screen, "r")
    monkeypatch.setattr(sys, "stdin", stdin)
    try:
        yield keyboard
    finally:
        stdin.close()
        os.close(keyboard)


def _type(keyboard: int, line: bytes) -> None:
    """Type ``line`` and wait until the terminal has it to read."""
    os.write(keyboard, line)
    ready, _, _ = select.select([sys.stdin.fileno()], [], [], _ARRIVES_S)
    assert ready, "the line did not reach the terminal"


def test_a_line_typed_before_a_decision_prompt_answers_nothing(typed: int, capsys: pytest.CaptureFixture[str]) -> None:
    _type(typed, b"y\n")
    stop: threading.Event = threading.Event()
    timer: threading.Timer = threading.Timer(_LEFT_S, stop.set)
    timer.start()
    try:
        assert cli_ui._read_line_blocking("allow? [y/N]> ", stop, True) is None
    finally:
        timer.cancel()
    assert "set aside" in capsys.readouterr().err


def test_a_line_typed_at_a_decision_prompt_answers_it(typed: int) -> None:
    stop: threading.Event = threading.Event()
    # The line is typed once the prompt is up; the second timer only keeps a failure from waiting for ever.
    typing: threading.Timer = threading.Timer(_LEFT_S, os.write, (typed, b"n\n"))
    giving_up: threading.Timer = threading.Timer(_ARRIVES_S, stop.set)
    typing.start()
    giving_up.start()
    try:
        assert cli_ui._read_line_blocking("allow? [y/N]> ", stop, True) == "n"
    finally:
        typing.cancel()
        giving_up.cancel()


def test_the_chats_own_prompt_keeps_what_was_typed_ahead(typed: int) -> None:
    _type(typed, b"and the weather?\n")
    assert cli_ui._read_line_blocking("you> ", threading.Event(), False) == "and the weather?"


def test_standard_input_that_is_no_terminal_keeps_its_lines() -> None:
    reading, writing = os.pipe()
    try:
        os.write(writing, b"y\n")
        assert not cli_ui._set_aside_typed(reading)
        assert os.read(reading, 16) == b"y\n"
    finally:
        os.close(reading)
        os.close(writing)


class _Desk:
    """The decisions as the terminal meets them: nothing decides elsewhere, and each decision is written down."""

    def __init__(self) -> None:
        self.decided: list[tuple[str, bool, str]] = []

    async def settled(self, approval_id: str) -> None:
        await asyncio.Event().wait()

    async def record(self, approval_id: str) -> ApprovalRecord:
        raise AssertionError(f"nothing decides {approval_id} elsewhere")

    async def resolve(self, approval_id: str, approve: bool, note: str) -> None:
        self.decided.append((approval_id, approve, note))


@pytest.mark.parametrize(
    ("answer", "done"), [("", True), ("done", True), ("yes", True), ("skip", False), ("no", False), ("later", False)]
)
async def test_a_hand_off_is_done_only_on_enter_or_a_yes(
    answer: str, done: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    async def typed_at_the_prompt(prompt: str, fresh: bool = False) -> str:
        assert fresh, "a prompt for a decision sets aside what was typed before it"
        asked.append(prompt)
        return answer

    monkeypatch.setattr(cli_ui, "read_line", typed_at_the_prompt)
    desk: _Desk = _Desk()
    ui: TerminalUi = TerminalUi(
        desk, _SERVER, UiOptions(interactive=True, stream_text=False, show_thinking=False, verbose=False)
    )
    request: ApprovalPayload = ApprovalPayload(
        approval_id="apr_1", tool="browser_act", summary="Pay the invoice", severity="handoff", args={}
    )
    await ui._ask_approval(request)
    (decision,) = desk.decided
    assert decision[:2] == ("apr_1", done)
    assert ("completed" in decision[2]) is done
    assert "any other answer skips it" in asked[0]


@pytest.mark.parametrize("answer", ["y", "yes", "made-up-token-0123456789", ""])
async def test_a_card_that_asks_for_a_secret_is_never_answered_yes_in_the_terminal(
    answer: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 857: a secret is given on the card of Dot's page alone; what is typed here, a yes or the value, declines
    it and is written nowhere."""
    asked: list[str] = []

    async def typed_at_the_prompt(prompt: str, fresh: bool = False) -> str:
        asked.append(prompt)
        return answer

    monkeypatch.setattr(cli_ui, "read_line", typed_at_the_prompt)
    desk: _Desk = _Desk()
    ui: TerminalUi = TerminalUi(
        desk, _SERVER, UiOptions(interactive=True, stream_text=False, show_thinking=False, verbose=False)
    )
    request: ApprovalPayload = ApprovalPayload(
        approval_id="apr_2", tool="ask_secret", summary="Demo API token", severity="secret", args={}
    )
    await ui._ask_approval(request)
    assert desk.decided == [("apr_2", False, "")]
    assert "Dot's page" in asked[0]


class _PaymentDesk(_Desk):
    """A desk whose broker refuses a payment's yes without the owner's proof (item 2339), as the daemon does."""

    async def resolve(self, approval_id: str, approve: bool, note: str) -> None:
        if approve:
            raise PaymentNotProven("a payment is approved only with your own proof", {"approval_id": approval_id})
        await super().resolve(approval_id, approve, note)


async def test_a_yes_typed_on_a_payment_says_where_it_is_given_and_leaves_the_card_open(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Item 2339: the terminal gives no proof of the owner, so a yes typed on a payment is refused; the prompt says
    where the payment is approved and goes on, and nothing is decided."""

    async def typed_at_the_prompt(prompt: str, fresh: bool = False) -> str:
        return "y"

    monkeypatch.setattr(cli_ui, "read_line", typed_at_the_prompt)
    desk: _PaymentDesk = _PaymentDesk()
    ui: TerminalUi = TerminalUi(
        desk, _SERVER, UiOptions(interactive=True, stream_text=False, show_thinking=False, verbose=False)
    )
    request: ApprovalPayload = ApprovalPayload(
        approval_id="apr_3", tool="browser_act", summary="Pay 12 EUR", severity="high", args={}
    )
    await ui._ask_approval(request)
    assert desk.decided == []
    assert "Face ID in Dot Next" in capsys.readouterr().err


async def test_terminal_events_show_control_characters_as_text(capsys: pytest.CaptureFixture[str]) -> None:
    ui = TerminalUi(
        _Desk(), _SERVER, UiOptions(interactive=False, stream_text=False, show_thinking=False, verbose=False)
    )
    marker: str = "sample\x1b\x9b\rtext"
    request = ApprovalPayload(approval_id="apr_1", tool="shell", summary=marker, severity="medium", args={})
    await ui.handle(EventRecord(id=1, run_id="run_1", ts=0, kind="approval_requested", data=request.model_dump()))
    approval: str = capsys.readouterr().err
    await ui.handle(
        EventRecord(
            id=2,
            run_id="run_1",
            ts=0,
            kind="tool_call",
            data={"call_id": "call_1", "tool": "shell", "args": {"command": marker}},
        )
    )
    tool: str = capsys.readouterr().err
    for shown in (approval, tool):
        assert r"sample\x1b\x9b\x0dtext" in shown


async def test_terminal_streams_keep_line_breaks_and_show_direction_controls(
    capsys: pytest.CaptureFixture[str],
) -> None:
    ui = TerminalUi(
        _Desk(), _SERVER, UiOptions(interactive=False, stream_text=True, show_thinking=False, verbose=False)
    )
    for sequence, text in enumerate(("one\r", "\ntwo\r\nthree\u202e", "four\r"), 1):
        await ui.handle(
            EventRecord(id=sequence, run_id="run_1", ts=0, kind="delta", data={"step": 1, "kind": "text", "text": text})
        )
    await ui.handle(EventRecord(id=4, run_id="run_1", ts=0, kind="run_finished", data={"needs": ""}))
    assert capsys.readouterr().err == "one\ntwo\nthree<U+202E>four\\x0d"


def test_notice_lines_render_each_single_line_event_with_its_colour() -> None:
    judge_text: str = (
        "  ⚠ the typed judge cannot answer (rate limit) for 3 min; the patterns and the goal checker decide alone"
    )
    cases: tuple[tuple[str, JsonObject, tuple[str, str]], ...] = (
        ("policy", {"verdict": "ask", "summary": "run ls", "reason": "shell"}, ("  ⚠ ask: run ls (shell)", "33")),
        (
            "answer_paths",
            {"missing": ["/tmp/a.txt", "/tmp/b.txt"]},
            ("  ◎ the answer names paths that do not exist, back to work: /tmp/a.txt, /tmp/b.txt", "33"),
        ),
        ("memories", {"ids": ["m1"]}, ("  ◆ 1 saved note in context", "2")),
        ("memories", {"ids": ["m1", "m2"]}, ("  ◆ 2 saved notes in context", "2")),
        ("compacted", {}, ("  ⇲ older context summarised", "2")),
        ("steer", {"text": "focus on src/"}, ("  ✎ focus on src/", "35")),
        (
            "model_switched",
            {"from": "m1", "to": "m2", "reason": "timeout"},
            ("  ⇄ m1 cannot answer (timeout); on m2 now", "33"),
        ),
        (
            "embedding_failed",
            {"purpose": "skills", "error": "offline"},
            ("  ⚠ skills listed by their words alone: the embedding service failed (offline)", "33"),
        ),
        ("judge_error", {"error": "bad schema"}, ("  ⚠ TypeSafe rejected a request: bad schema", "33")),
        (
            "takeover",
            {"source": "web", "url": "https://example.com"},
            ("  ✋ you took the browser over at https://example.com; the run waits", "33"),
        ),
        (
            "handback",
            {"source": "web", "held_s": 12.4},
            ("  ✋ you gave the browser back after 12 s; the run goes on", "33"),
        ),
        ("judge_unavailable", {"reason": "rate limit", "until": 1_180.0, "error": "429"}, (judge_text, "33")),
    )
    for kind, data, expected in cases:
        assert cli_ui._notice_line(kind, data, _SERVER, now=1_000.0) == expected
    shown = cli_ui._notice_line("page_shown", {"page_id": "p1", "title": "Summary"}, _SERVER, now=1_000.0)
    assert shown is not None and shown[1] == "36" and "page “Summary”:" in shown[0] and "/p1" in shown[0]
    helper_data: JsonObject = {"model": "fast", "reason": "down", "until": 1_120.0}
    helper = cli_ui._notice_line("helper_unavailable", helper_data, _SERVER, now=1_000.0)
    assert helper is not None and helper[1] == "33" and "helper" in helper[0] and "cannot answer" in helper[0]
    assert cli_ui._notice_line("unknown_event", {}, _SERVER, now=1_000.0) is None
