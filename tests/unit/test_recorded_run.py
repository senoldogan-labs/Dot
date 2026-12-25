"""A run's stored events read as a trace (item 2584): each way a run works is read as its events show it, every span
says whether a replay can serve it, and an ambiguous span keeps the trace from being recovered. The evidence end of such
a trace decided again by today's code (item 2585): the verdict counts only when both edges of what the record allows
give it, and the fold follows the order each harness folds in."""

from dotagent.core.types import JsonObject
from dotagent.evals.recorded_run import (
    DOTS_OWN_STEP,
    OPENCODE_TOOL_PREFIX,
    RecordedCall,
    RecordedResult,
    RecordedRun,
    RunHeader,
    SpanReason,
    parse_run,
    trace_recovered,
    unreplayable,
)
from dotagent.evals.replay_evidence import EvidenceReplay, replay_evidence
from dotagent.store.models import EventRecord

RUN: str = "run_trace"


def _header(model: str, mode: str, ending: str) -> RunHeader:
    return RunHeader(id=RUN, model=model, mode=mode, status="failed", ending=ending, source="ui", parent_run_id=None)


def _events(*items: tuple[str, JsonObject]) -> list[EventRecord]:
    return [
        EventRecord(id=index, run_id=RUN, ts=1000.0 + index, kind=kind, data=data)
        for index, (kind, data) in enumerate(items, start=1)
    ]


def _reply(step: int, *tools: str) -> tuple[str, JsonObject]:
    return "assistant", {"step": step, "text": "", "tool_calls": list(tools)}


def _call(call_id: str, tool: str, args: JsonObject) -> tuple[str, JsonObject]:
    return "tool_call", {"call_id": call_id, "tool": tool, "args": args, "timeout_s": 30.0}


def _nested_call(call_id: str, tool: str, args: JsonObject, parent: str) -> tuple[str, JsonObject]:
    """A call a ``code_run`` made, inside the call ``parent``."""
    return "tool_call", {**_call(call_id, tool, args)[1], "via": "code", "parent_call_id": parent}


def _result(call_id: str, tool: str, kind: str, target: str, ok: bool, text: str) -> tuple[str, JsonObject]:
    decision: JsonObject = {
        "verdict": "allow",
        "source": "preset",
        "reason": "",
        "rule_id": None,
        "answered_by": "policy",
        "preset": "yolo",
        "tainted": False,
    }
    return "tool_result", {
        "call_id": call_id,
        "tool": tool,
        "ok": ok,
        "refused": False,
        "steered": False,
        "text": text,
        "images": [],
        "kind": kind,
        "risk": "low" if kind else "",
        "target": target,
        "summary": f"{tool} {target}",
        "tally": None,
        "tainted": False,
        "decision": decision if kind else None,
        "flags": [],
    }


def _call_of(run: RecordedRun, call_id: str) -> RecordedCall:
    return next(call for call in run.calls if call.call_id == call_id)


def _reasons(run: RecordedRun) -> list[SpanReason | None]:
    return [span.reason for span in unreplayable(run)]


def test_dots_loop_is_read_step_by_step_with_its_nested_calls_and_its_own_reads_before_the_first_reply() -> None:
    cut: str = "head\n...[9000 chars omitted]...\ntail"
    events: list[EventRecord] = _events(
        _call("call_skill_0_run_trace", "skill", {"name": "follow-up"}),
        _result("call_skill_0_run_trace", "skill", "read", "follow-up", True, "Skill follow-up"),
        _reply(1, "write_file", "code_run"),
        _call("c1", "write_file", {"path": "notes.md", "content": "# Notes"}),
        _result("c1", "write_file", "write", "/w/notes.md", True, "wrote notes.md"),
        _call("c2", "code_run", {"code": "print(1)"}),
        _nested_call("c2a", "read_file", {"path": "notes.md"}, "c2"),
        _result("c2a", "read_file", "read", "/w/notes.md", True, "# Notes"),
        _result("c2", "code_run", "shell", "python", True, cut),
        ("evidence_reminder", {"open_acts": [{"kind": "file", "tool": "write_file", "target": "/w/notes.md"}]}),
        _reply(2, "finish"),
        _call("c3", "finish", {"success": True, "answer": "Done."}),
        _result("c3", "finish", "meta", "", True, "Finished."),
        ("steer", {"text": "use the browser", "files": []}),
        ("run_finished", {"status": "failed"}),
    )
    run: RecordedRun = parse_run(_header("anthropic:claude-sonnet-5-5", "task", "unverified"), events)
    assert run.harness == "dot"
    assert trace_recovered(run)
    assert [step.number for step in run.steps] == [1, 2]
    assert _call_of(run, "call_skill_0_run_trace").step == DOTS_OWN_STEP
    assert [(call.call_id, call.step) for call in run.calls[1:]] == [("c1", 1), ("c2", 1), ("c2a", 1), ("c3", 2)]
    nested: RecordedCall = _call_of(run, "c2a")
    assert nested.parent_call_id == "c2"
    code_result: RecordedResult | None = _call_of(run, "c2").result
    assert code_result is not None and code_result.text_cut and code_result.action is not None
    assert code_result.action.kind == "shell"
    written: RecordedResult | None = _call_of(run, "c1").result
    assert written is not None and written.ok and not written.handed_off and written.tainted is False
    assert [act.target for act in run.reminders[0].open_acts] == ["/w/notes.md"]
    # The owner's words are a span the trace tells but no replay serves yet; everything else is replayable.
    assert _reasons(run) == ["owner_input"]


def test_a_claude_code_run_places_a_call_in_the_step_its_reply_names_and_leaves_overlapping_ones_unplaced() -> None:
    events: list[EventRecord] = _events(
        _call("mcp-1", "shell", {"command": "ls"}),
        _reply(1, "shell"),
        _result("mcp-1", "shell", "shell", "ls", True, "[exit 0]"),
        # Two calls asked in one turn, the second reply written between them: the trace cannot place them.
        _call("mcp-2", "read_file", {"path": "a.md"}),
        _reply(2, "read_file", "browser_open"),
        _call("mcp-3", "browser_open", {"url": "https://example.com"}),
        _result("mcp-2", "read_file", "read", "/w/a.md", True, "a"),
        _result("mcp-3", "browser_open", "browser_navigate", "https://example.com", True, "page"),
        _reply(3, "finish"),
        _call("mcp-4", "finish", {"success": True, "answer": "Done."}),
        _result("mcp-4", "finish", "meta", "", True, "Finished."),
        ("approval_auto", {"approval_id": "apr_1"}),
        ("run_finished", {"status": "done"}),
    )
    run: RecordedRun = parse_run(_header("claude_code:sonnet", "task", "finished"), events)
    assert run.harness == "claude_code"
    assert trace_recovered(run)
    assert [(call.call_id, call.step) for call in run.calls] == [
        ("mcp-1", 1),
        ("mcp-2", None),
        ("mcp-3", None),
        ("mcp-4", None),
    ]
    # A recorded answer is fixture data: it is named, never served as an authorization.
    assert _reasons(run) == ["fixture_only"]


def test_an_opencode_run_marks_opencodes_own_tools_unsupported_and_keeps_dots_bridged_ones() -> None:
    events: list[EventRecord] = _events(
        _call("call-1", f"{OPENCODE_TOOL_PREFIX}bash", {"command": "ls"}),
        ("tool_result", {"call_id": "call-1", "tool": "opencode_bash", "ok": True, "text": "a\nb", "kind": ""}),
        _call("call-2", "update_plan", {"steps": []}),
        _result("call-2", "update_plan", "meta", "", True, "Plan kept."),
        _reply(1, "opencode_bash", "update_plan"),
        ("run_finished", {"status": "done"}),
    )
    run: RecordedRun = parse_run(_header("opencode:big-pickle", "task", "finished"), events)
    assert run.harness == "opencode"
    assert _call_of(run, "call-1").native and not _call_of(run, "call-2").native
    assert _reasons(run) == ["opencode_native"]
    # An unsupported span is no ambiguity: the trace is recovered, and says what it cannot replay.
    assert trace_recovered(run)


def test_an_ambiguous_span_keeps_the_trace_from_being_recovered_and_says_why() -> None:
    events: list[EventRecord] = _events(
        _reply(1, "read_file", "read_file"),
        _call("r1", "read_file", {"path": "a.md"}),
        _result("r1", "read_file", "read", "/w/a.md", True, "a"),
        # The same id again: which result is whose cannot be told.
        _call("r1", "read_file", {"path": "b.md"}),
        _result("r1", "read_file", "read", "/w/b.md", True, "b"),
        # A result whose call is not on record, and a call stranded by a stop.
        _result("ghost", "shell", "shell", "ls", True, "x"),
        _reply(2, "shell"),
        _call("s1", "shell", {"command": "sleep 100"}),
        ("run_finished", {"status": "cancelled"}),
    )
    run: RecordedRun = parse_run(_header("anthropic:claude-sonnet-5-5", "task", "stopped"), events)
    assert not trace_recovered(run)
    assert sorted(str(reason) for reason in _reasons(run)) == [
        "repeated_call_id",
        "repeated_call_id",
        "result_without_call",
        "stranded",
    ]


def test_a_step_whose_calls_are_not_the_ones_its_reply_named_is_ambiguous() -> None:
    events: list[EventRecord] = _events(
        _reply(1, "read_file"),
        _call("r1", "shell", {"command": "ls"}),
        _result("r1", "shell", "shell", "ls", True, "x"),
        ("run_finished", {"status": "done"}),
    )
    run: RecordedRun = parse_run(_header("ollama:gemma4:cloud", "task", "finished"), events)
    assert _reasons(run) == ["calls_unlike_reply"]
    assert not trace_recovered(run)


_SHOP: str = "https://shop.example/cart"
_FINISH_ARGS: JsonObject = {"success": True, "answer": "Done."}


def _finish(step: int, call_id: str) -> list[tuple[str, JsonObject]]:
    return [
        _reply(step, "finish"),
        _call(call_id, "finish", _FINISH_ARGS),
        _result(call_id, "finish", "meta", "", True, ""),
    ]


def _reminder(kind: str, tool: str, target: str) -> tuple[str, JsonObject]:
    return "evidence_reminder", {"open_acts": [{"kind": kind, "tool": tool, "target": target}]}


def _act_then_finish_twice(act: list[tuple[str, JsonObject]], kind: str, tool: str, target: str) -> list[EventRecord]:
    """A run of Dot's loop that acts, finishes with success, is sent back for the act, and finishes again."""
    return _events(
        *act,
        *_finish(2, "f1"),
        _reminder(kind, tool, target),
        *_finish(3, "f2"),
        ("run_finished", {"status": "failed"}),
    )


def _click(call_id: str, tool: str, args: JsonObject) -> list[tuple[str, JsonObject]]:
    return [_reply(1, tool), _call(call_id, tool, args), _result(call_id, tool, "browser_click", _SHOP, True, "ok")]


def _replayed(model: str, ending: str, events: list[EventRecord]) -> EvidenceReplay:
    return replay_evidence(parse_run(_header(model, "task", ending), events))


def test_a_page_act_left_open_is_reproduced_as_not_verified_and_the_reminder_agrees() -> None:
    events: list[EventRecord] = _act_then_finish_twice(
        _click("a1", "browser_act", {"steps": []}), "page", "browser_act", _SHOP
    )
    replay: EvidenceReplay = _replayed("anthropic:claude-sonnet-5-5", "unverified", events)
    assert (replay.recorded, replay.fewest, replay.most) == ("unverified", "unverified", "unverified")
    assert (replay.reproduced, replay.reminder_agrees, replay.unknowns) == ("yes", "yes", ())
    assert [(act.kind, act.target) for act in replay.open_acts] == [("page", _SHOP)]


def test_a_look_at_the_page_after_the_reminder_lets_the_run_pass_as_it_did() -> None:
    look: list[tuple[str, JsonObject]] = [
        _reply(3, "browser_snapshot"),
        _call("s1", "browser_snapshot", {}),
        _result("s1", "browser_snapshot", "browser_read", _SHOP, True, "cart: 2 items"),
    ]
    events: list[EventRecord] = _events(
        *_click("a1", "browser_act", {"steps": []}),
        *_finish(2, "f1"),
        _reminder("page", "browser_act", _SHOP),
        *look,
        *_finish(4, "f2"),
        ("run_finished", {"status": "done"}),
    )
    replay: EvidenceReplay = _replayed("anthropic:claude-sonnet-5-5", "finished", events)
    assert (replay.recorded, replay.fewest, replay.most, replay.reproduced) == ("passes", "passes", "passes", "yes")


def test_a_write_whose_read_back_the_record_lacks_leaves_the_verdict_undetermined() -> None:
    write: list[tuple[str, JsonObject]] = [
        _reply(1, "write_file"),
        _call("w1", "write_file", {"path": "notes.md", "content": "# Notes"}),
        _result("w1", "write_file", "write", "/w/notes.md", True, "wrote notes.md"),
    ]
    events: list[EventRecord] = _act_then_finish_twice(write, "file", "write_file", "/w/notes.md")
    replay: EvidenceReplay = _replayed("anthropic:claude-sonnet-5-5", "unverified", events)
    # A write that read itself back (item 2568) leaves nothing open; one that did not leaves its file open.
    assert (replay.fewest, replay.most, replay.reproduced) == ("passes", "unverified", "undetermined")
    assert replay.unknowns == ("read_back",)


def test_a_script_that_only_reads_the_page_was_a_failure_then_and_passes_today() -> None:
    reading: list[EventRecord] = _act_then_finish_twice(
        _click("e1", "browser_eval", {"script": "document.title"}), "page", "browser_eval", _SHOP
    )
    acting: list[EventRecord] = _act_then_finish_twice(
        _click("e1", "browser_eval", {"script": "document.querySelector('button').click()"}),
        "page",
        "browser_eval",
        _SHOP,
    )
    # Item 2275 made a script that only reads a look: the run that failed on it is not reproduced, today's code decides
    # otherwise, and the reminder it got differs from today's open acts.
    then: EvidenceReplay = _replayed("anthropic:claude-sonnet-5-5", "unverified", reading)
    assert (then.fewest, then.most, then.reproduced, then.reminder_agrees) == ("passes", "passes", "no", "no")
    assert _replayed("anthropic:claude-sonnet-5-5", "unverified", acting).reproduced == "yes"


def test_a_step_the_owner_did_leaves_no_act_open() -> None:
    handed: tuple[str, JsonObject] = _result("b1", "browser_act", "browser_click", _SHOP, True, "done")
    handed[1]["decision"] = None
    events: list[EventRecord] = _events(
        _reply(1, "browser_act"),
        _call("b1", "browser_act", {"steps": []}),
        handed,
        *_finish(2, "f1"),
        ("run_finished", {"status": "done"}),
    )
    assert _replayed("anthropic:claude-sonnet-5-5", "finished", events).reproduced == "yes"


def _code_that_looks() -> list[EventRecord]:
    """A click, then a code that reads the page it clicked on inside it, then a finish with success."""
    return _events(
        *_click("a1", "browser_act", {"steps": []}),
        _reply(2, "code_run"),
        _call("c1", "code_run", {"code": "snapshot()"}),
        _nested_call("c1a", "browser_snapshot", {}, "c1"),
        _result("c1a", "browser_snapshot", "browser_read", _SHOP, True, "cart"),
        _result("c1", "code_run", "shell", "python", True, "[exit 0]"),
        *_finish(3, "f1"),
        ("run_finished", {"status": "done"}),
    )


def test_each_harness_folds_as_its_loop_does_dots_with_the_calls_made_inside_a_code_and_claude_codes_without() -> None:
    dots: EvidenceReplay = _replayed("anthropic:claude-sonnet-5-5", "finished", _code_that_looks())
    assert (dots.most, dots.reproduced) == ("passes", "yes")
    # On the Claude plan the run's facts take each call of Dot's tool as it ended, never the calls inside it
    # (``claude_code.run._Record.called``): the click stays open, and a first finish is sent back.
    plan: EvidenceReplay = _replayed("claude_code:sonnet", "finished", _code_that_looks())
    assert (plan.most, plan.reproduced) == ("send_back", "no")


def test_a_run_whose_end_the_evidence_end_does_not_decide_is_not_replayed_and_says_why() -> None:
    finished: list[EventRecord] = _act_then_finish_twice(
        _click("a1", "browser_act", {"steps": []}), "page", "browser_act", _SHOP
    )
    failed_finish: list[EventRecord] = _events(
        _reply(1, "finish"),
        _call("f1", "finish", {"success": False, "answer": "Could not."}),
        _result("f1", "finish", "meta", "", True, ""),
        ("run_finished", {"status": "failed"}),
    )
    cases: list[tuple[RunHeader, list[EventRecord], str]] = [
        (_header("anthropic:claude-sonnet-5-5", "chat", "finished"), finished, "chat"),
        (_header("opencode:big-pickle", "task", "finished"), finished, "opencode"),
        (_header("anthropic:claude-sonnet-5-5", "task", "stopped"), finished, "ended_otherwise"),
        (_header("anthropic:claude-sonnet-5-5", "task", "failed"), failed_finish, "finish_failed"),
        (_header("anthropic:claude-sonnet-5-5", "task", "finished"), finished[:3] + finished[-1:], "no_finish"),
    ]
    for header, events, why in cases:
        replay: EvidenceReplay = replay_evidence(parse_run(header, events))
        assert (replay.replayed, replay.not_replayed, replay.reproduced) == (False, why, None), header
