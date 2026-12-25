"""Item 4211: a line the guard reads for long does not hold Dot still. Item 4251: a line whose reading runs past
its limit of the reading thread's own processor time is refused in every mode, never judged high and unread, so a
payment behind it does not run in yolo or free mode either. Every line here is judged, never run."""

import asyncio
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest

from dotagent.config import load_default_config
from dotagent.core.errors import PolicyDenied
from dotagent.desktop.remote_hold import RemoteHold
from dotagent.policy import shell as policy_shell
from dotagent.policy.shell import TANGLED_LINE_REASON, ShellAssessment, assess_applescript, assess_shell, assess_typed
from dotagent.policy.types import ApprovalMode
from dotagent.tools import apple, schedule, shell, terminal, waits
from dotagent.tools.base import RegisteredTool
from dotagent.tools.context import ToolContext

_PRESS: str = 'tell application "System Events" to click button "Pay now" of window 1 of process "Safari"'
_PAY: str = "osascript -e '" + _PRESS.replace("'", "'\\''") + "'"
# Each level reads the one before twice (item 4227's shape), twelve levels deep, with a payment behind it.
_DOUBLING: str = "a0=true; " + "; ".join(f"a{at}='eval $a{at - 1}; eval $a{at - 1}'" for at in range(1, 13))
_TANGLED: str = f"{_DOUBLING}; eval $a12; {_PAY}"


def _context(tmp_path: Path, approvals: ApprovalMode = "ask", free: bool = False) -> ToolContext:
    session: Any = SimpleNamespace(
        id="t1", pending_line="", awaiting_secret=False, cwd=tmp_path, cwd_known=True, command="zsh", confinement=None
    )
    sandbox: Any = SimpleNamespace(
        confines_as_far=lambda *_: True, for_run=lambda *_, **__: SimpleNamespace(commands=None)
    )
    runtime: Any = SimpleNamespace(
        desktop=SimpleNamespace(remote_hold=RemoteHold(lambda *_: False)),
        protected=(),
        dot_paths=(),
        approvals=SimpleNamespace(free=free),
        terminals=SimpleNamespace(get=lambda *_: session),
        sandbox=sandbox,
        config=load_default_config(),
        schedule_zone=ZoneInfo("UTC"),
    )
    return ToolContext(
        runtime=cast(Any, runtime),
        browser=cast(Any, None),
        run_id="run_time",
        agent_id=None,
        thread_id="thr_time",
        mode="task",
        approvals=approvals,
        questions="leave",
        workspace=tmp_path,
        gate=cast(Any, None),
        cancel=asyncio.Event(),
        output_chars=20_000,
        facts=cast(Any, lambda: None),
    )


_TOOLS: tuple[RegisteredTool, ...] = (
    shell.build_shell_tool(),
    apple.build_apple_tool(),
    *terminal.build_terminal_tools(),
    *waits.build_wait_tools(),
    *schedule.build_schedule_tools(),
)


def test_a_refusal_far_into_a_long_line_is_told_in_a_few_words(tmp_path: Path) -> None:
    """Item 4272: a scope holds every one before it. pytest writes the arguments of each frame of a failure, and over a
    line of 1,800 commands that took gigabytes and the machine with it."""
    scope: policy_shell.ShellScope = policy_shell._scope(tmp_path, tmp_path, (), ())
    assert len(repr(scope)) < 200


@pytest.mark.parametrize(
    ("name", "module", "judge", "arguments"),
    [
        ("shell", shell, "classify_shell", {"command": "echo held"}),
        ("apple_script", apple, "_classify", {"script": 'do shell script "echo held"'}),
        ("terminal_open", terminal, "assess_shell", {"command": "echo held"}),
        ("terminal_send", terminal, "assess_typed", {"session": "t1", "text": "echo held\n"}),
        ("wait_until", waits, "classify_shell", {"command": "test -e held", "within_minutes": 1}),
        ("schedule_create", schedule, "classify_shell", {"name": "Held", "cron": "0 9 * * *", "command": "echo held"}),
    ],
)
async def test_the_loop_answers_while_a_line_is_judged(
    name: str,
    module: ModuleType,
    judge: str,
    arguments: dict[str, object],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entered: threading.Event = threading.Event()
    release: threading.Event = threading.Event()
    real: Callable[..., object] = getattr(module, judge)

    def held(*args: object, **named: object) -> object:
        entered.set()
        assert release.wait(timeout=5), "the loop could not let the judge go: it was held with it"
        return real(*args, **named)

    monkeypatch.setattr(module, judge, held)
    (tool,) = (tool for tool in _TOOLS if tool.spec.name == name)
    preparing: asyncio.Task[Any] = asyncio.create_task(tool.prepare(arguments, _context(tmp_path)))
    assert await asyncio.to_thread(entered.wait, 4)
    assert not preparing.done()
    release.set()
    assert "held" in (await preparing).action.summary


def test_a_printf_format_of_zeroes_is_read_at_once(tmp_path: Path) -> None:
    """`printf '%000...'` backtracked in the slot pattern (item 4211): the same slots, read at once."""
    workspace: Path = tmp_path / "workspace"
    cases: tuple[tuple[str, str], ...] = (
        (f"printf '%{'0' * 16_000}'", "safe"),
        (f"printf '%{'0' * 16_000}d' 'a[$(rm -rf ~)]'", "high"),
        ("printf '%05d' 3", "safe"),
        ("printf '%0*d' 3 4", "safe"),
        ("printf '%0*s' 'a[$(rm -rf ~)]' x", "high"),
    )
    for line, risk in cases:
        started: float = time.process_time()
        judged: ShellAssessment = assess_shell(line, workspace, workspace, (), ())
        assert time.process_time() - started < 1.0, line[:20]
        assert judged.risk == risk, line[:20]


@pytest.mark.parametrize(("approvals", "free"), [("yolo", False), ("ask", True), ("supervised", True)])
async def test_a_line_past_its_reading_limit_is_refused_in_yolo_and_free_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, approvals: ApprovalMode, free: bool
) -> None:
    """The doubling line with a payment behind it: refused while it is classified, so nothing of it runs, and the
    run reads the one plain sentence that names the way forward (item 4251). The limit is cut to nothing here so
    the test does not wait out the real one; the line is the shape that runs past it."""
    monkeypatch.setattr(policy_shell, "_MOST_READ_S", 0.0)
    (tool,) = (tool for tool in _TOOLS if tool.spec.name == "shell")
    with pytest.raises(PolicyDenied) as refused:
        await tool.prepare({"command": _TANGLED}, _context(tmp_path, approvals, free))
    assert str(refused.value).startswith(TANGLED_LINE_REASON)
    assert "several simple ones" in TANGLED_LINE_REASON


def test_every_reading_of_a_line_past_its_limit_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A typed terminal line and a script's shell lines are refused the same way, and so is one simple command
    whose own reading runs past the limit, caught as its reading returns (item 4251)."""
    workspace: Path = tmp_path / "workspace"
    monkeypatch.setattr(policy_shell, "_MOST_READ_S", 0.0)
    with pytest.raises(PolicyDenied):
        assess_typed([_TANGLED], workspace, workspace, (), ())
    script: str = 'do shell script "' + _TANGLED.replace("\\", "\\\\").replace('"', '\\"') + '"'
    with pytest.raises(PolicyDenied):
        assess_applescript(script, "AppleScript", workspace, workspace, (), ())
    monkeypatch.setattr(policy_shell, "_MOST_READ_S", 0.01)
    with pytest.raises(PolicyDenied):
        assess_shell("echo x " + ">x " * 2_000, workspace, workspace, (), ())


def test_links_made_inside_links_are_refused_at_the_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A line of ordinary length whose reading grows with the cube of its links: 200 of them, 5,000 characters, had not
    ended after a minute (item 4152). It is refused at the limit, which is cut here so that the test is quick."""
    monkeypatch.setattr(policy_shell, "_MOST_READ_S", 0.2)
    links: str = "".join(f"d=b{at}; ln -s $d a{at - 1}/a{at}; " for at in range(1, 120))
    started: float = time.thread_time()
    with pytest.raises(PolicyDenied):
        assess_shell(f"d=out; d=other; ln -s $d a0; {links}rm -rf a119/x", tmp_path, tmp_path, (), ())
    assert time.thread_time() - started < 3.0


def test_a_line_that_ran_and_passes_its_limit_when_read_again_counts_as_fetched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4251: the second look at a line comes after it ran, so a refusal there would lose its output."""
    assert not shell._fetched("ls src", tmp_path, tmp_path, (), ())
    monkeypatch.setattr(policy_shell, "_MOST_READ_S", 0.0)
    assert shell._fetched("ls src", tmp_path, tmp_path, (), ())


def test_a_line_read_within_its_limit_keeps_its_verdict(tmp_path: Path) -> None:
    """The honest neighbour: read within the limit, judged exactly as before item 4251, payment and all."""
    workspace: Path = tmp_path / "workspace"
    neighbour: ShellAssessment = assess_shell("echo hello; ls src", workspace, workspace, (), ())
    assert neighbour.risk == "safe" and neighbour.flags == ()
    paying: ShellAssessment = assess_shell(_PAY, workspace, workspace, (), ())
    assert paying.risk == "high" and "financial" in paying.flags
