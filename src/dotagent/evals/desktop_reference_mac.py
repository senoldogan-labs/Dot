"""Drive only the child and window this reference started. There is deliberately no pointer or keyboard path."""

import json
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path

from dotagent.config import load_default_config
from dotagent.core.errors import DesktopError, DesktopPermissionError, EvalError, OwnerAtTheMac
from dotagent.core.paths import failsafe_path
from dotagent.desktop import ax
from dotagent.desktop.actions import check_stop
from dotagent.desktop.perms import require_accessibility
from dotagent.desktop.presence import idle_seconds
from dotagent.desktop.types import AXElement, Snapshot
from dotagent.evals.desktop_reference import form_steps, require_fixture_pid
from dotagent.evals.perf.play import window_process
from dotagent.evals.perf.types import MacTask


def fixture_driver() -> Callable[[MacTask, Path], None]:
    config = load_default_config().desktop
    started = time.monotonic()

    def guard() -> None:
        check_stop(config, failsafe_path())
        require_accessibility()
        elapsed = time.monotonic() - started
        idle = idle_seconds()
        if idle is None or idle < elapsed:
            raise OwnerAtTheMac("the Mac received input or its idle time is unknown; stopping the fixture", {})

    def drive(task: MacTask, log: Path) -> None:
        steps = form_steps(task.id, task.variant)
        guard()  # Even launching the fixture brings up a window.
        with window_process(task.variant, log) as (process, fixture):
            pid = fixture.pid

            check = partial(_check_identity, pid, process.poll, guard)

            try:
                require_fixture_pid(pid, process.pid, process.poll() is not None)
                app = ax.app_element(pid, config.ax_timeout_s)
                check(app, None)
                windows = ax.windows_of(app, pid)
                if len(windows) != 1:
                    raise EvalError("the fixture must own exactly one window", {"windows": len(windows)})
                window = windows[0]
                check(window, None)
                if ax.title_of(window, pid) != "Dot Perf Form":
                    raise EvalError("unexpected fixture window title", {"child": pid})
                limits = ax.WalkLimits(config.ax_max_nodes, config.ax_max_depth, config.ax_budget_s)
                tree = ax.snapshot(None, (ax.Root(window, None),), pid, 1, limits)
                _apply_form(pid, tree, window, steps, check)
                deadline = time.monotonic() + 2.0
                while not _save_arrived(log) and time.monotonic() < deadline:
                    guard()
                    time.sleep(0.02)
            finally:
                require_fixture_pid(pid, process.pid, process.poll() is not None)
                guard()

    return drive


def _check_identity(
    pid: int, poll: Callable[[], int | None], guard: Callable[[], None], element: AXElement, window: AXElement | None
) -> None:
    guard()
    try:
        require_fixture_pid(pid, ax.pid_of(element), poll() is not None)
        if window is not None and ax.window_of(element, pid) != window:
            raise EvalError("control no longer belongs to the fixture window", {"child": pid})
    except DesktopPermissionError:
        raise
    except DesktopError as exc:
        raise EvalError("cannot establish the fixture element's identity", {"child": pid}) from exc
    guard()


def _apply_form(
    pid: int,
    tree: Snapshot,
    window: AXElement,
    steps: tuple[tuple[str, str, str | None], ...],
    check: Callable[[AXElement, AXElement | None], None],
) -> None:
    for role, label, value in steps:
        matches = [node for node in tree.nodes if node.role == role and node.label == label]
        if len(matches) != 1 or matches[0].secure() or not matches[0].enabled:
            raise DesktopError("fixture control missing, ambiguous or unavailable", {"label": label})
        element = tree.elements[matches[0].ref]
        check(element, window)
        if value is None:
            ax.press(element, pid)
        else:
            ax.set_attribute(element, "AXValue", value, pid)


def _save_arrived(log: Path) -> bool:
    """Wait for the independent record, not another action. Score the actual fields after cleanup."""
    return any(json.loads(line).get("event") == "saved" for line in log.read_text().split("\n")[:-1] if line)
