"""Model-free reliability of the five disposable window workflows; never a score for an agent (item 3477)."""

import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from dotagent.cli_commands import Command, EvalDesktopSpeedCommand
from dotagent.core.errors import DesktopError, DesktopPermissionError, EvalError, FailSafeTriggered, OwnerAtTheMac
from dotagent.evals.perf.mac_tasks import mac_tasks
from dotagent.evals.perf.types import MacTask
from dotagent.evals.perf.verify import window_problems
from dotagent.store.perf import percentile

_TASK_IDS: tuple[str, ...] = ("m06", "m07", "m08", "m09", "m10")


@dataclass(frozen=True)
class Row:
    task: str
    passed: int
    total: int
    p50: float
    p95: float
    problems: tuple[str, ...]


def form_steps(task: str, variant: str) -> tuple[tuple[str, str, str | None], ...]:
    """The prescribed actions, independent of the scoring fields in the window task catalogue."""
    prescribed: dict[str, tuple[str, str, bool, int]] = {
        "m06": ("a", "Ayse Celik", True, 2),
        "m07": ("a", "Mert Kaya", False, 3),
        "m08": ("a", "Ayse Celik", True, 2),
        "m09": ("b", "Ayse Celik", True, 2),
        "m10": ("b", "Mert Kaya", False, 3),
    }
    if task not in prescribed or prescribed[task][0] != variant:
        raise EvalError("not a permitted fixture workflow", {"task": task, "variant": variant})
    _, name, tick, count = prescribed[task]
    field, box, add, save = (
        ("Name", "Enabled", "Increment", "Save") if variant == "a" else ("Full name", "Active", "Add one", "Apply")
    )
    return (
        ("AXTextField", field, name),
        *((("AXCheckBox", box, None),) if tick else ()),
        *(("AXButton", add, None) for _ in range(count)),
        ("AXButton", save, None),
    )


def require_fixture_pid(expected: int, actual: int, exited: bool) -> None:
    if exited or expected <= 0 or actual != expected:
        raise EvalError("target is not the live fixture child", {"child": expected, "target": actual, "exited": exited})


def measure(repeat: int, directory: Path, drive: Callable[[MacTask, Path], None]) -> tuple[Row, ...]:
    """Each attempt has a fresh child and log. Score its saved values independently of the driver's return."""
    tasks = {task.id: task for task in mac_tasks() if task.kind == "window"}
    rows: list[Row] = []
    for name in _TASK_IDS:
        task = tasks[name]
        passed = 0
        seconds: list[float] = []
        problems: list[str] = []
        for attempt in range(1, repeat + 1):
            log = directory / f"{name}-{attempt}.jsonl"
            started = time.monotonic()
            try:
                drive(task, log)
                errors = window_problems(log, task.expected)
            except (DesktopPermissionError, FailSafeTriggered, OwnerAtTheMac):
                raise
            except DesktopError as exc:
                errors = [str(exc)]
            seconds.append(time.monotonic() - started)
            if errors:
                problems.append(f"attempt {attempt}: {'; '.join(errors)}")
            else:
                passed += 1
        seconds.sort()
        rows.append(Row(name, passed, repeat, percentile(seconds, 50), percentile(seconds, 95), tuple(problems)))
    return tuple(rows)


async def dispatch(command: Command) -> int:
    if not isinstance(command, EvalDesktopSpeedCommand):
        raise EvalError("not a desktop fixture command", {"command": command.name})
    if os.environ.get("DOT_DESKTOP_TESTS") != "1" or sys.platform != "darwin":
        raise EvalError("desktop-speed needs DOT_DESKTOP_TESTS=1 on a disposable Mac", {"platform": sys.platform})
    from dotagent.evals.desktop_reference_mac import fixture_driver

    with TemporaryDirectory(prefix="dot-fixture-speed-") as directory:
        rows = measure(command.repeat, Path(directory), fixture_driver())
    sys.stdout.write("Fixture/driver reliability (no model). Wall seconds include opening and closing each fixture.\n")
    for row in rows:
        sys.stdout.write(
            f"{row.task}: {row.passed}/{row.total} ({row.passed / row.total:.1%}), "
            f"p50 {row.p50:.3f}s, p95 {row.p95:.3f}s\n"
        )
        for reason in row.problems:
            sys.stdout.write(f"  {reason}\n")
    return int(any(row.passed != row.total for row in rows))
