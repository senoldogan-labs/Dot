"""The acts of a run that only a later look can prove (item 2096): which stay open, what closes them, and how the end
of a run reads them. Every outcome here is scripted; nothing runs."""

from dataclasses import replace

from dotagent.agent.executor import ToolOutcome
from dotagent.agent.loop import RunOutcome, SendBack, evidence_end
from dotagent.agent.resume import handoff_of
from dotagent.agent.verify import OpenAct, RunFacts, new_facts, script_reads, with_outcomes
from dotagent.core.outcomes import StepTally
from dotagent.core.types import JsonObject
from dotagent.llm.types import ImageData, ToolCall
from dotagent.policy.types import ActionInfo, ActionKind, Flag
from dotagent.scheduler.recovery import retry_why
from dotagent.store.endings import UNVERIFIED_MARK, classify_ending
from dotagent.store.models import RunRecord
from dotagent.tools.base import ToolResult, fail, ok

_HELD: StepTally = StepTally(verified=2, contradicted=0, uncertain=0, not_checked=0, failed=0)
_UNCHECKED: StepTally = StepTally(verified=0, contradicted=0, uncertain=0, not_checked=1, failed=0)


def _ran(
    name: str,
    kind: ActionKind,
    target: str,
    result: ToolResult,
    flags: tuple[Flag, ...],
    arguments: JsonObject,
) -> ToolOutcome:
    action: ActionInfo = ActionInfo(tool=name, kind=kind, risk="safe", summary=name, target=target, flags=flags)
    return ToolOutcome(
        call=ToolCall(id=name, name=name, arguments=arguments), result=result, seconds=0.0, action=action
    )


def _write(path: str) -> ToolOutcome:
    return _ran("write_file", "write", path, ok("written"), (), {"path": path})


def _read(path: str) -> ToolOutcome:
    return _ran("read_file", "read", path, ok("the text"), (), {"path": path})


def _shell(command: str, result: ToolResult) -> ToolOutcome:
    return _ran("shell", "shell", command, result, (), {"command": command})


def _browser(name: str, kind: ActionKind, result: ToolResult) -> ToolOutcome:
    return _ran(name, kind, "https://shop.example/cart", result, (), {})


def _open(outcomes: list[ToolOutcome]) -> tuple[OpenAct, ...]:
    return with_outcomes(new_facts(), outcomes).open_acts


def test_a_written_file_stays_open_until_a_later_call_reads_it_names_it_or_a_check_passes() -> None:
    written: OpenAct = OpenAct(kind="file", tool="write_file", target="/w/report.md")
    assert _open([_write("/w/report.md")]) == (written,)
    assert _open([_write("/w/report.md"), _read("/w/report.md")]) == ()
    assert _open([_write("/w/report.md"), _read("/w/other.md")]) == (written,)
    assert _open([_write("/w/report.md"), _shell("wc -l report.md", ok("[exit 0]\n3 report.md"))]) == ()
    assert _open([_write("/w/report.md"), _shell("pytest -q", ok("[exit 0]\n4 passed"))]) == ()
    # A name that only starts or ends like the file's is not the file's.
    assert _open([_write("/w/report.md"), _shell("cat old-report.md", ok("[exit 0]"))]) == (written,)
    # A look that failed proves nothing, and a look before the act is not a look at it.
    assert _open([_write("/w/report.md"), _shell("pytest -q", fail("[exit 1]\n1 failed"))]) == (written,)
    assert _open([_read("/w/report.md"), _write("/w/report.md")]) == (written,)
    # Written again after the look: open again, once.
    assert _open([_write("/w/report.md"), _read("/w/report.md"), _write("/w/report.md"), _write("/w/report.md")]) == (
        written,
    )


def test_a_failed_act_opens_nothing_and_a_change_of_dots_own_files_is_its_own_record() -> None:
    assert _open([_ran("write_file", "write", "/w/a.md", fail("denied"), (), {})]) == ()
    assert _open([_ran("write_file", "write", "/home/skills/x.md", ok("applied"), ("self_change",), {})]) == ()


def test_a_write_whose_read_back_failed_stays_open_for_its_own_file_until_a_look() -> None:
    """Item 2568, the pre-push review: the file changed on disk though the call failed, so its own file is an open act,
    and only that file; a read of it closes it."""
    unheld: ToolResult = fail("the file read back after the write does not hold the bytes written").model_copy(
        update={"unheld_write": True}
    )
    write: ToolOutcome = _ran("write_file", "write", "/w/lost.txt", unheld, (), {"path": "/w/lost.txt"})
    assert _open([write]) == (OpenAct(kind="file", tool="write_file", target="/w/lost.txt"),)
    assert _open([write, _read("/w/lost.txt")]) == ()


def test_an_act_on_a_page_or_the_screen_stays_open_until_a_later_call_looks() -> None:
    clicked: ToolOutcome = _browser("browser_act", "browser_click", ok("clicked"))
    assert [act.kind for act in _open([clicked])] == ["page"]
    assert _open([clicked, _browser("browser_snapshot", "browser_read", ok("the page"))]) == ()
    # Opening another page is not a look at what the click did.
    assert _open([clicked, _browser("browser_open", "browser_navigate", ok("opened"))]) != ()
    # The act call's own tally (item 1744) can say each step held; one with a step not checked stays open.
    assert (
        _open([_browser("browser_act", "browser_input", ToolResult(text="ok", images=(), is_error=False, tally=_HELD))])
        == ()
    )
    assert (
        _open(
            [
                _browser(
                    "browser_act", "browser_input", ToolResult(text="ok", images=(), is_error=False, tally=_UNCHECKED)
                )
            ]
        )
        != ()
    )
    typed: ToolOutcome = _ran("desktop_act", "desktop_input", "TextEdit", ok("typed"), (), {})
    assert [act.kind for act in _open([typed])] == ["screen"]
    assert _open([typed, _ran("desktop_look", "desktop_observe", "TextEdit", ok("seen"), (), {})]) == ()


def _script(script: str) -> ToolOutcome:
    """A script that ran in the page of the shop, as the browser's script tool classifies it: a click's kind, the whole
    script as its body."""
    action: ActionInfo = ActionInfo(
        tool="browser_eval", kind="browser_click", risk="medium", summary="Run a script in the page",
        target="https://shop.example/cart", flags=(), body=script,
    )  # fmt: skip
    call: ToolCall = ToolCall(id="browser_eval", name="browser_eval", arguments={"script": script})
    return ToolOutcome(call=call, result=ok("The script returned"), seconds=0.0, action=action)


def test_a_script_that_only_reads_the_page_is_a_look_and_one_that_acts_is_an_act() -> None:
    """Item 2275: a script's value is the page as it stands. One that only reads leaves nothing to prove and shows what
    the acts before it on its site did; one that clicks, sets, sends or goes elsewhere stays an act a later look
    proves. Whether a script only reads is ``tests/unit/test_page_script.py``'s; this holds what the evidence makes
    of it."""
    reads: list[str] = [
        "[...document.querySelectorAll('.row')].map((row) => row.textContent.trim())",
        "(() => { const total = document.querySelector('#total'); return total === null ? null : total.innerText; })()",
        "fetch('/api/cart').then((answer) => answer.json())",
        "JSON.stringify({ title: document.title, count: document.forms.length, ready: a.value == b.value })",
    ]
    for script in reads:
        assert script_reads(_script(script).action), script
        assert _open([_script(script)]) == (), script
    acts: list[str] = [
        "document.querySelector('#buy').click()",
        "(el) => { el.value = 'two'; el.dispatchEvent(new Event('input', { bubbles: true })); }",
        "document.forms[0].submit()",
        "fetch('/api/cart', { method: 'POST', body: '{}' }).then((answer) => answer.status)",
        "location.href = '/checkout'",
        "window.location = '/checkout'",
        "localStorage.setItem('seen', '1')",
        "document.querySelector('#note').textContent = 'done'",
        "eval(atob(code))",
        "new XMLHttpRequest()",
        # A click that is not written as a plain call is a click.
        "HTMLElement.prototype.click.call(document.querySelector('#buy'))",
        "document.querySelector('#buy')['click']()",
        "document.querySelector('#buy')?.click?.()",
    ]
    for script in acts:
        assert not script_reads(_script(script).action), script
        assert [act.tool for act in _open([_script(script)])] == ["browser_eval"], script
    # The read is the look at what the click before it did, on its site; on another site it shows nothing of it.
    clicked: ToolOutcome = _browser("browser_act", "browser_click", ok("clicked"))
    assert _open([clicked, _script(reads[0])]) == ()
    elsewhere: ToolOutcome = _script(reads[0])
    other: ActionInfo = elsewhere.action.model_copy(update={"target": "https://other.example/"})
    assert [act.tool for act in _open([clicked, replace(elsewhere, action=other)])] == ["browser_act"]
    # A script with no text (never the tool's) and another tool's click are acts as before.
    assert not script_reads(_script("  ").action)
    assert not script_reads(clicked.action)


def test_acts_their_own_record_proves_leave_nothing_open() -> None:
    assert (
        _open(
            [
                _shell("gh pr create --fill", ok("[exit 0]\nhttps://github.com/o/r/pull/1")),
                _ran("mail_send", "message", "ana@example.org", ok("sent"), ("external_send", "message_send"), {}),
                _ran("web_fetch", "network", "https://example.org", ok("text"), (), {}),
                _ran("schedule_create", "schedule", "daily", ok("made"), (), {}),
                _ran("memory_save", "memory_write", "", ok("saved"), (), {}),
            ]
        )
        == ()
    )


def test_a_step_the_owner_did_and_a_picture_shown_as_it_is_written_leave_nothing_open() -> None:
    """A hand-off's result is no error, yet the run did not write the file: the owner did it, or chose to (item 481),
    so it adds nothing to the run's facts. A picture its tool shows the model in the same result is looked at as it is
    written."""
    handed: ToolOutcome = replace(
        _ran("write_file", "write", "/w/notes.txt", ok("The user handled this step themselves."), (), {}), refused=True
    )
    assert with_outcomes(new_facts(), [handed]) == new_facts()
    picture: ImageData = ImageData(media_type="image/png", data_b64="iVBORw0KGgo=")
    drawn: ToolResult = ToolResult(text="Saved /w/card.png", images=(picture,), is_error=False)
    assert _open([_ran("generate_image", "write", "/w/card.png", drawn, (), {})]) == ()


def _done(answer: str) -> RunOutcome:
    return RunOutcome(status="done", result=answer, needs="")


def _held_write(name: str, path: str) -> ToolOutcome:
    """A write whose tool read the file back and found the bytes it wrote (item 2568)."""
    return _ran(name, "write", path, ok("Wrote 5 bytes").model_copy(update={"read_back": True}), (), {"path": path})


def test_a_write_its_tool_read_back_leaves_no_act_and_is_a_look_at_that_file_alone() -> None:
    """Item 2568: ``write_file`` and ``edit_file`` read their file back and mark their result so; such a write is held
    by its own record and shows what the file holds, closing an act a write of another tool left on it. The mark, not
    the tool's name, is what counts: the same tool's write with no read-back stays open."""
    assert _open([_held_write("edit_file", "/w/app.js"), _held_write("write_file", "/w/notes.md")]) == ()
    assert [act.target for act in _open([_ran("write_file", "write", "/w/app.js", ok("Wrote"), (), {})])] == [
        "/w/app.js"
    ]
    other: ToolOutcome = _ran("write", "write", "/w/app.js", ok("Wrote"), (), {"filePath": "/w/app.js"})
    assert _open([other, _held_write("edit_file", "/w/app.js")]) == ()
    assert [act.target for act in _open([other, _held_write("edit_file", "/w/other.js")])] == ["/w/app.js"]


def test_with_its_writes_read_back_a_run_is_still_sent_back_for_a_page_a_screen_or_a_write_with_no_read_back() -> None:
    """Item 2568 closes the file writes that read themselves back and nothing else of item 2096: a press on a page, an
    input on the screen and a write whose result carries no read-back still send a finish back, then end it not
    verified."""
    held: list[ToolOutcome] = [_held_write("edit_file", "/w/app.js"), _held_write("write_file", "/w/notes.md")]
    assert evidence_end(with_outcomes(new_facts(), held), _done("Done."), False) is None
    unseen: ToolResult = ToolResult(text="ok", images=(), is_error=False, tally=_UNCHECKED)
    for act in (
        _browser("browser_act", "browser_click", unseen),
        _ran("desktop_act", "desktop_input", "TextEdit", ok("typed"), (), {}),
        _write("/w/redirected.txt"),
    ):
        facts: RunFacts = with_outcomes(new_facts(), [*held, act])
        sent: RunOutcome | SendBack | None = evidence_end(facts, _done("Done."), False)
        assert isinstance(sent, SendBack), act.call.name
        ended: RunOutcome | SendBack | None = evidence_end(facts, _done("Done."), True)
        assert isinstance(ended, RunOutcome) and classify_ending(ended.status, ended.result) == "unverified"


def test_the_end_sends_a_finish_with_open_acts_back_once_then_ends_it_not_verified() -> None:
    facts: RunFacts = with_outcomes(new_facts(), [_write("/w/report.md")])
    first: RunOutcome | SendBack | None = evidence_end(facts, _done("Done: /w/report.md"), False)
    assert isinstance(first, SendBack)
    assert "/w/report.md" in first.note
    second: RunOutcome | SendBack | None = evidence_end(facts, _done("Done: /w/report.md"), True)
    assert isinstance(second, RunOutcome)
    assert second.status == "failed"
    assert second.result.startswith("Done: /w/report.md")
    assert UNVERIFIED_MARK in second.result
    assert classify_ending(second.status, second.result) == "unverified"


def test_an_answer_an_end_without_open_acts_and_a_failure_go_on_as_before() -> None:
    assert evidence_end(new_facts(), _done("It is 4."), False) is None
    looked: RunFacts = with_outcomes(new_facts(), [_write("/w/a.md"), _read("/w/a.md")])
    assert evidence_end(looked, _done("Wrote /w/a.md"), True) is None
    open_facts: RunFacts = with_outcomes(new_facts(), [_write("/w/a.md")])
    assert evidence_end(open_facts, RunOutcome(status="failed", result="Could not.", needs=""), True) is None


def test_a_long_answer_keeps_the_mark_within_what_the_end_stores() -> None:
    facts: RunFacts = with_outcomes(new_facts(), [_write("/w/a.md")])
    ended: RunOutcome | SendBack | None = evidence_end(facts, _done("x" * 50_000), True)
    assert isinstance(ended, RunOutcome)
    assert len(ended.result) < 20_000
    assert classify_ending(ended.status, ended.result) == "unverified"


def test_an_end_not_verified_is_never_tried_again_and_the_next_run_is_told_so() -> None:
    for kind in ("passing", "plan_limit", "lasting"):
        assert retry_why("unverified", kind) is None
    facts: RunFacts = with_outcomes(new_facts(), [_write("/w/a.md")])
    ended: RunOutcome | SendBack | None = evidence_end(facts, _done("Wrote /w/a.md"), True)
    assert isinstance(ended, RunOutcome)
    run: RunRecord = RunRecord(
        id="run_1",
        thread_id="t_1",
        goal="Write a.md",
        mode="task",
        model="scripted",
        status="failed",
        created_at=0.0,
        finished_at=1.0,
        result=ended.result,
        steps=2,
        input_tokens=0,
        output_tokens=0,
        parent_run_id=None,
        source="ui",
        effort=None,
        speed="standard",
        once=None,
        approvals="yolo",
        goal_mode=False,
        agent_id=None,
        rewindable=False,
        end_reason="unverified",
    )
    assert handoff_of(run) == "unverified"
    assert handoff_of(run.model_copy(update={"end_reason": "failed", "result": "Could not."})) == "failed"
    # Item 2249: an end the goal check did not accept is handed on as not verified, with what the check said is missing.
    assert handoff_of(run.model_copy(update={"end_reason": "goal_check_refused"})) == "unaccepted"


def test_only_a_check_run_as_a_command_closes_a_written_file() -> None:
    """The security review of item 2096: a check's name as an argument of another command ran no check."""
    for command in ("pip install pytest", "brew install make", "npm i -D vitest", "echo make", "ls test_calc.py"):
        assert _open([_write("/w/report.md"), _shell(command, ok("[exit 0]"))]) != (), command
    for command in ("uv run pytest -q", "cd w && make test", "python3 test_calc.py", "FOO=1 npm run test"):
        assert _open([_write("/w/report.md"), _shell(command, ok("[exit 0]"))]) == (), command


def test_a_read_of_another_sites_page_is_no_look_at_an_act() -> None:
    """The security review of item 2096: a click on one site is not seen to hold by reading another site's page."""
    clicked: ToolOutcome = _ran("browser_act", "browser_click", "https://bank.example/transfer", ok("clicked"), (), {})
    elsewhere: ToolOutcome = _ran("browser_snapshot", "browser_read", "https://news.example/", ok("news"), (), {})
    after: ToolOutcome = _ran("browser_snapshot", "browser_read", "https://bank.example/done", ok("Sent"), (), {})
    assert _open([clicked, elsewhere]) != ()
    assert _open([clicked, elsewhere, after]) == ()


def test_a_command_that_only_lists_tests_or_moves_the_file_is_no_look() -> None:
    """The pre-push review of item 2096: naming the open file is a look only for a program that reads it."""
    for command in ("ls report.md", "ls -l /w/report.md", "stat /w/report.md", "test -f report.md", "mv report.md b"):
        assert _open([_write("/w/report.md"), _shell(command, ok("[exit 0]"))]) != (), command
    for command in ("cat /w/report.md", "wc -l report.md", "ls && cat report.md", "FOO=1 head -3 report.md"):
        assert _open([_write("/w/report.md"), _shell(command, ok("[exit 0]"))]) == (), command
    # A path that only starts like the open one is another file.
    assert _open([_write("/w/report.md"), _shell("cat /w/report.md.bak", ok("[exit 0]"))]) != ()


def test_a_read_of_the_same_file_under_another_spelling_is_a_look() -> None:
    """The pre-push review of item 2096: ``/w/./report.md`` is the file ``/w/report.md``."""
    assert _open([_write("/w/report.md"), _read("/w/./report.md")]) == ()


def test_a_script_run_as_the_program_of_a_command_is_looked_at() -> None:
    """``./hello.sh`` runs the file it names: a look, as the eval reference shell-script-hello makes it."""
    assert _open([_write("/w/hello.sh"), _shell("chmod +x hello.sh && ./hello.sh > out.txt", ok("[exit 0]"))]) == ()
    assert _open([_write("/w/hello.sh"), _shell("chmod +x hello.sh", ok("[exit 0]"))]) != ()


def test_a_wrapper_does_not_hide_a_lister() -> None:
    """The pre-push review of item 2096: ``sudo ls`` lists as ``ls`` does; ``uv run python3 -m`` runs what it wraps."""
    for command in ("sudo ls report.md", "env LC_ALL=C ls report.md", "uv run ls report.md", "time stat report.md"):
        assert _open([_write("/w/report.md"), _shell(command, ok("[exit 0]"))]) != (), command
    assert _open([_write("/w/report.md"), _shell("sudo cat report.md", ok("[exit 0]"))]) == ()
