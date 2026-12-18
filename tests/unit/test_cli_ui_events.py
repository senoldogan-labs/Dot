"""Every event kind ``TerminalUi.handle`` knows, plus an unknown one, byte for byte (item 3379): the expected text
was captured before the split, colour codes included (``@`` is the escape). Stateful: streaming, reset, delegation."""

from types import SimpleNamespace

import pytest
from pydantic import JsonValue

from dotagent import cli_ui
from dotagent.cli_ui import TerminalUi, UiOptions
from dotagent.config import ServerConfig
from dotagent.core.types import JsonObject
from dotagent.store.models import ApprovalRecord, EventRecord

_NOW: float = 1_700_000_000.0
_SERVER: ServerConfig = ServerConfig(host="127.0.0.1", port=8765, reach=[], hook_hosts=[], keep_awake=False)


def _ev(name: str, run: str = "run_1", **data: JsonValue) -> tuple[str, str, JsonObject]:
    return name, run, data


def _ask(name: str, summary: str, severity: str, args: JsonObject) -> tuple[str, str, JsonObject]:
    return _ev(name, approval_id="apr_1", tool="shell", summary=summary, severity=severity, args=args)


_EVENTS: list[tuple[str, str, JsonObject]] = [_ev("run_started", model="model-a")]
_EVENTS += [_ev("delta", kind="thinking", text="thinking", step=1), _ev("delta", kind="text", text="Hello ", step=1)]
_EVENTS += [_ev("delta", kind="text", text="world\r", step=1)]
_EVENTS += [_ev("assistant", step=1, text="Hello world", tool_calls=[], input_tokens=10, output_tokens=5)]
_EVENTS += [_ev("delta", kind="reset", text="", step=2), _ev("delta", kind="text", text="Second answer", step=2)]
_EVENTS += [_ev("assistant", step=3, text="Shown words\nsecond line", tool_calls=[], input_tokens=20, output_tokens=7)]
_EVENTS += [_ev("tool_call", call_id="c1", tool="shell", args={"command": "ls -la", "path": "/tmp"})]
_EVENTS += [
    _ev("tool_result", call_id="c", tool="sh", ok=True, text="ok\nmore\nthird", images=["i"], seconds=1, summary="")
]
_EVENTS += [_ev("policy", summary="shell wants the network", verdict="ask", reason="not allowed yet")]
_EVENTS += [_ev("plan", targets="ship", steps=[{"text": "a", "status": "done"}, {"text": "b", "status": "pending"}])]
_EVENTS += [_ev("limit_reached", seconds=3661.0, tokens=12345, max_minutes=60.0, max_tokens=10000)]
_EVENTS += [_ask("approval_requested", "run the thing", "high", {})]
_EVENTS += [_ask("question_left", "Colour?", "question", {"options": [{"label": "red", "recommended": True}, "blue"]})]
_EVENTS += [_ev("approval_auto", tool="shell", summary="ran ls", status="approved", decided_by="yolo", note="")]
_EVENTS += [_ev("approval_auto", tool="sh", summary="delete", status="denied", decided_by="judge", note="risky")]
_EVENTS += [_ev("goal_check", decision="continue", reason="tests fail", check=2, patience=3, final=False)]
_EVENTS += [_ev("answer_paths", missing=["a.md", "b"]), _ev("memories", ids=["m1"]), _ev("memories", ids=["m1", "m2"])]
_EVENTS += [_ev("stall", warnings=3, action="consult", detail="same", diagnosis="loops", next_steps=["retry"])]
_EVENTS += [_ev("page_shown", page_id="pg_1", title="Page"), _ev("compacted"), _ev("steer", text="focus")]
_EVENTS += [_ev("resumed", from_run_id="r0", cut_off="blocked", automatic=True, calls=[])]
_EVENTS += [_ev("claude_code_continued", cut_at="18:00", attempt=1, of=2, fresh_session=False, signal="SIGKILL")]
_EVENTS += [_ev("model_switched", **{"from": "model-a", "to": "model-b", "reason": "quota"})]
_EVENTS += [_ev("helper_unavailable", model="helper-a", reason="quota", until=None)]
_EVENTS += [_ev("embedding_failed", purpose="notes", error="down"), _ev("judge_error", error="bad request")]
_EVENTS += [_ev("takeover", source="web", url="https://example.test/page"), _ev("handback", source="web", held_s=42.4)]
_EVENTS += [_ev("judge_unavailable", reason="quota", until=_NOW + 1800, error="x")]
_EVENTS += [_ev("run_started", "run_2", model="model-a", parent_run_id="run_1")]
_EVENTS += [_ev("tool_call", "run_2", call_id="c3", tool="read", args={"path": "notes.md"})]
_EVENTS += [_ev("delta", "run_2", kind="text", text="child words", step=1)]
_EVENTS += [_ev("assistant", "run_2", step=1, text="child answer", tool_calls=[], input_tokens=3, output_tokens=2)]
_EVENTS += [_ev("run_finished", "run_2", needs="child"), _ev("later", x=1), _ev("run_finished", needs=" the key ")]
_EXPECTED: str = """\
@36m▶ run_1 · model-a@0m\n@2mthinking@0mHello world\\x0d\n@2m  · step 1: 10 in / 5 out tokens@0m
@2m  … retrying the model call@0m\nSecond answer\nShown words\nsecond line\n@2m  · step 3: 20 in / 7 out tokens@0m
  @36m›@0m @1mshell@0m ls -la path=/tmp\n  @32m✓@0m @2m1.0s@0m [1 image]  ok\n@2m      more@0m\n@2m      third@0m
@33m  ⚠ ask: shell wants the network (not allowed yet)@0m\n@1m  plan@0m\n@1m    ◎ ship@0m\n    ● a\n    ○ b
@33m  ⏱ limit reached (61.0 of 60 minutes and 12,345 of 10,000 tokens): told to finish now@0m
@1;33m  ⚠ approval (high): run the thing@0m\n@2m    no interactive terminal: denied@0m\n@1;35m  ? Colour?@0m
@2m    1. red (recommended)@0m\n@2m    2. blue@0m\n@2m    answer with a number, or in your own words@0m
@2m    left for you: the run goes on without the answer@0m\n@33m  ⚡ yolo: ran ls@0m
@31m  ⚖ judge denied: delete — risky@0m\n@33m  ◎ goal check 2/3: not yet, back to work — tests fail@0m
@33m  ◎ the answer names paths that do not exist, back to work: a.md, b@0m\n@2m  ◆ 1 saved note in context@0m
@2m  ◆ 2 saved notes in context@0m\n@33m  ↻ not getting anywhere: same → second opinion from the review model@0m
@2m    loops@0m\n@2m    → retry@0m\n@36m  ▣ page “Page”: http://127.0.0.1:8765/pages/pg_1@0m
@2m  ⇲ older context summarised@0m\n@35m  ✎ focus@0m
@35m  ↺ resumed on its own when the daemon started: run r0 was blocked@0m
@33m  ↺ the program was cut off at 18:00 (SIGKILL); Dot continued the run in its session (1 of 2)@0m
@33m  ⇄ model-a cannot answer (quota); on model-b now@0m\n@33m  ⚠ helper helper-a (quota) cannot answer@0m
@33m  ⚠ notes recalled by their words alone: the embedding service failed (down)@0m
@33m  ⚠ The judge service rejected a request: bad request@0m
@33m  ✋ you took the browser over at https://example.test/page; the run waits@0m
@33m  ✋ you gave the browser back after 42 s; the run goes on@0m
@33m  ⚠ the typed judge cannot answer (quota) for 30 min; the patterns and the goal checker decide alone@0m
    │ @36m↳ run_2 · model-a@0m\n    │   @36m›@0m @1mread@0m notes.md\n    │ child answer
    │ @2m  · step 1: 3 in / 2 out tokens@0m
""".replace("@", "\x1b[")


class _Desk:
    """A desk that only records the terminal's decisions; nothing is decided elsewhere."""

    def __init__(self) -> None:
        self.decided: list[tuple[str, bool, str]] = []

    async def settled(self, approval_id: str) -> None:
        raise AssertionError(f"nothing decides {approval_id} elsewhere")

    async def record(self, approval_id: str) -> ApprovalRecord:
        raise AssertionError(f"nothing decides {approval_id} elsewhere")

    async def resolve(self, approval_id: str, approve: bool, note: str) -> None:
        self.decided.append((approval_id, approve, note))


async def test_handle_writes_every_event_kind_byte_for_byte(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli_ui, "time", SimpleNamespace(time=lambda: _NOW))
    desk: _Desk = _Desk()
    ui = TerminalUi(desk, _SERVER, UiOptions(interactive=False, stream_text=True, show_thinking=True, verbose=True))
    ui._color = True  # as on a terminal: the colour codes are part of the expected bytes
    for number, (kind, run_id, data) in enumerate(_EVENTS, 1):
        await ui.handle(EventRecord(id=number, run_id=run_id, ts=0.0, kind=kind, data=data))
    assert capsys.readouterr().err == _EXPECTED
    assert ui.needs_from_user == "the key" and ui.streamed("Second answer")
    assert desk.decided == [("apr_1", False, "no interactive terminal was available")]
