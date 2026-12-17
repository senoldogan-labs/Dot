"""A batch stops when a step brings another application to the front (item 749): the keys of the steps after it would
go to that application, which the model has not looked at. The steps and the macOS calls are stand-ins."""

from pathlib import Path

import pytest

from dotagent.config import load_default_config
from dotagent.core.errors import DesktopError, DesktopPermissionError
from dotagent.desktop import memory
from dotagent.desktop.actions import Effect, StepEnv
from dotagent.desktop.session import DesktopSession, no_browser_chrome
from dotagent.desktop.types import AppInfo, Step


def _app(pid: int, name: str) -> AppInfo:
    return AppInfo(
        pid=pid, name=name, bundle_id=None, bundle_path=f"/Applications/{name}.app", kind="regular", frontmost=False
    )


_MAIL: AppInfo = _app(10, "Mail")
_SAFARI: AppInfo = _app(11, "Safari")
_FINDER: AppInfo = _app(12, "Finder")
_RUNNING: tuple[AppInfo, ...] = (_MAIL, _SAFARI, _FINDER)
_THREE: list[Step] = [
    Step(action="click", ref="a1"),
    Step(action="type", text="hello"),
    Step(action="key", key="return"),
]


def _env(tmp_path: Path, front: int | None) -> StepEnv:
    return StepEnv(
        app=_MAIL,
        app_element=None,  # type: ignore[arg-type]
        elements={},
        running=_RUNNING,
        displays=(),
        scale=1.0,
        source=None,  # type: ignore[arg-type]
        config=load_default_config().desktop,
        failsafe_file=tmp_path / "stop",
        expected_front=front,
        expected_pointer=None,
        preferred=frozenset(),
        secure_field=None,  # type: ignore[arg-type]
        owner_here=False,
    )


def _session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fronts: list[int | None]) -> DesktopSession:
    """A session whose steps do nothing and whose front is the next of ``fronts`` each time it is asked."""
    config = load_default_config().desktop.model_copy(update={"show_pointer": False, "settle_ms": 0})
    monkeypatch.setattr("dotagent.desktop.session._STEP_GAP_S", 0.0)
    monkeypatch.setattr("dotagent.desktop.session.apps.frontmost_pid", lambda: fronts.pop(0))
    monkeypatch.setattr("dotagent.desktop.session.apps.list_apps", lambda: _RUNNING)
    return DesktopSession(config, tmp_path / "stop", no_browser_chrome)


async def _run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, start: int | None, fronts: list[int | None]
) -> tuple[list[str], str | None]:
    session: DesktopSession = _session(tmp_path, monkeypatch, fronts)

    async def done(env: StepEnv, step: Step, index: int, reviewer: object) -> Effect:
        return Effect(detail="done", pointer=None, opens_ui=False, switched_to=None)

    monkeypatch.setattr(session, "_run_step", done)
    try:
        batch = await session._run_steps(
            "chat",
            memory.fresh_thread(),
            _env(tmp_path, start),
            _THREE,
            None,  # type: ignore[arg-type]
        )
    finally:
        await session.close()
    return [report.outcome for report in batch.reports], batch.stopped


async def test_a_step_that_brings_another_application_forward_stops_the_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outcomes, stopped = await _run(tmp_path, monkeypatch, _MAIL.pid, [_SAFARI.pid, _SAFARI.pid])
    assert outcomes == ["done", "skipped", "skipped"]
    assert stopped == "Safari came to the front after step 1; look at the screen before going on"


async def test_a_batch_goes_on_while_the_front_stays_and_when_its_own_application_comes_forward(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outcomes, stopped = await _run(tmp_path, monkeypatch, _MAIL.pid, [_MAIL.pid, _MAIL.pid])
    assert outcomes == ["done", "done", "done"] and stopped is None
    # Mail was behind Finder at the start and a click brings it forward: that is what the batch wanted.
    outcomes, stopped = await _run(tmp_path, monkeypatch, _FINDER.pid, [_MAIL.pid, _MAIL.pid])
    assert outcomes == ["done", "done", "done"] and stopped is None
    # Another application in front all along, or a front that cannot be told: nothing came forward.
    assert (await _run(tmp_path, monkeypatch, _FINDER.pid, [_FINDER.pid, _FINDER.pid]))[1] is None
    assert (await _run(tmp_path, monkeypatch, _MAIL.pid, [None, None]))[1] is None


async def test_another_application_coming_forward_while_a_background_one_is_worked_in_stops_the_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outcomes, stopped = await _run(tmp_path, monkeypatch, _FINDER.pid, [_SAFARI.pid, _SAFARI.pid])
    assert outcomes == ["done", "skipped", "skipped"] and stopped is not None and "Safari" in stopped


async def test_an_activate_step_chooses_the_front_itself(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The front changes after an ``activate`` step by its own doing; the batch goes on."""
    session: DesktopSession = _session(tmp_path, monkeypatch, [_SAFARI.pid, _SAFARI.pid, _SAFARI.pid])

    async def switched(env: StepEnv, step: Step, index: int, reviewer: object) -> Effect:
        return Effect(detail="Safari is in front", pointer=None, opens_ui=True, switched_to=_SAFARI)

    monkeypatch.setattr(session, "_run_step", switched)
    monkeypatch.setattr("dotagent.desktop.session.ax.app_element", lambda pid, timeout: None)
    try:
        batch = await session._run_steps(
            "chat",
            memory.fresh_thread(),
            _env(tmp_path, _MAIL.pid),
            _THREE[:2],
            None,  # type: ignore[arg-type]
        )
    finally:
        await session.close()
    assert batch.stopped is None and [report.outcome for report in batch.reports] == ["done", "done"]


def _unreadable_front() -> int | None:
    raise DesktopError("reading the application in front failed (AX error -25204)", {"code": -25204})


async def test_a_front_that_cannot_be_read_after_a_step_keeps_its_report_and_stops_the_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A step went out and the application in front could not be read after it (a review of 2026-11-19): the error
    left the batch with every report before it, so a run told only that the call failed sent the Send again."""
    session: DesktopSession = _session(tmp_path, monkeypatch, [])
    monkeypatch.setattr("dotagent.desktop.session.apps.frontmost_pid", _unreadable_front)

    async def done(env: StepEnv, step: Step, index: int, reviewer: object) -> Effect:
        return Effect(detail="done", pointer=None, opens_ui=False, switched_to=None)

    monkeypatch.setattr(session, "_run_step", done)
    try:
        batch = await session._run_steps(
            "chat",
            memory.fresh_thread(),
            _env(tmp_path, _MAIL.pid),
            _THREE,
            None,  # type: ignore[arg-type]
        )
    finally:
        await session.close()
    assert [(report.outcome, report.dispatched) for report in batch.reports] == [
        ("done", "sent"),
        ("skipped", "not_sent"),
        ("skipped", "not_sent"),
    ]
    assert batch.stopped is not None and "step 1 was sent" in batch.stopped and "-25204" in batch.stopped


async def test_an_activate_step_whose_new_front_cannot_be_read_keeps_its_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session: DesktopSession = _session(tmp_path, monkeypatch, [])
    monkeypatch.setattr("dotagent.desktop.session.apps.frontmost_pid", _unreadable_front)
    monkeypatch.setattr("dotagent.desktop.session.ax.app_element", lambda pid, timeout: None)

    async def switched(env: StepEnv, step: Step, index: int, reviewer: object) -> Effect:
        return Effect(detail="Safari is in front", pointer=None, opens_ui=True, switched_to=_SAFARI)

    monkeypatch.setattr(session, "_run_step", switched)
    try:
        batch = await session._run_steps(
            "chat",
            memory.fresh_thread(),
            _env(tmp_path, _MAIL.pid),
            _THREE[:2],
            None,  # type: ignore[arg-type]
        )
    finally:
        await session.close()
    first, second = batch.reports
    assert (first.outcome, first.dispatched) == ("done", "sent")
    assert [check.status for check in first.checks] == ["uncertain"] and "-25204" in first.checks[0].evidence
    assert (second.outcome, second.dispatched) == ("skipped", "not_sent")
    assert batch.stopped is not None and "step 1 was sent" in batch.stopped
    # The window read after the batch is the one of the application the step brought forward, the thread's target.
    assert batch.env.app == _SAFARI and batch.state.pid == _SAFARI.pid


async def test_a_lost_accessibility_permission_after_a_step_is_raised_as_it_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session: DesktopSession = _session(tmp_path, monkeypatch, [])

    def no_permission() -> int | None:
        raise DesktopPermissionError("Accessibility permission is missing", {})

    monkeypatch.setattr("dotagent.desktop.session.apps.frontmost_pid", no_permission)

    async def done(env: StepEnv, step: Step, index: int, reviewer: object) -> Effect:
        return Effect(detail="done", pointer=None, opens_ui=False, switched_to=None)

    monkeypatch.setattr(session, "_run_step", done)
    try:
        with pytest.raises(DesktopPermissionError):
            await session._run_steps(
                "chat",
                memory.fresh_thread(),
                _env(tmp_path, _MAIL.pid),
                _THREE,
                None,  # type: ignore[arg-type]
            )
    finally:
        await session.close()


def test_pure_step_helpers_classify_stops_failures_and_checks() -> None:
    from dotagent.core.errors import (
        ApprovalNoted,
        ApprovalParked,
        ApprovalRejected,
        DesktopStepNotSent,
        HandedOff,
        OwnerAtTheMac,
        PolicyDenied,
        ValueNotKept,
    )
    from dotagent.core.outcomes import OutcomeCheck
    from dotagent.desktop.session import _done_outcome, _step_failure, _unverified_stop

    press, write = Step(action="press", ref="a1"), Step(action="type", text="hello")
    assert _unverified_stop(None, 2, press) is None and _unverified_stop(1, 2, write) is None
    held_reason: str | None = _unverified_stop(1, 3, press)
    assert held_reason is not None and "step 1's field is not verified" in held_reason and "from 3 on" in held_reason
    noted = _step_failure(2, press, ApprovalNoted("noted", {}, "check subject"), False)
    assert (noted.report.outcome, noted.report.dispatched) == ("failed", "not_sent") and "note" in noted.stopped
    parked = _step_failure(2, press, ApprovalParked("parked for later", {}), False)
    assert (parked.report.detail, parked.stopped) == ("parked for later", "a step waits for the user")
    denied = _step_failure(2, press, PolicyDenied("blocked", {}), False)
    rejected = _step_failure(2, press, ApprovalRejected("said no", {}), False)
    assert denied.stopped == rejected.stopped == "a step was not allowed" and "Do not retry" in denied.report.detail
    handed = _step_failure(2, press, HandedOff("clicked it", {}), False)
    assert (handed.report.outcome, handed.report.dispatched) == ("done", "not_sent")
    away = _step_failure(4, press, OwnerAtTheMac("here", {"background_refused": "two windows"}), True)
    assert (away.report.outcome, away.waits_from, away.came_back) == ("skipped", 4, True)
    assert "(two windows)" in away.report.detail and "came back" in away.stopped
    unkept = _step_failure(2, press, ValueNotKept("changed", {}), False)
    assert (unkept.report.dispatched, len(unkept.report.checks)) == ("sent", 1)
    assert _step_failure(2, press, DesktopStepNotSent("gone", {}), False).report.dispatched == "not_sent"
    assert _step_failure(2, press, DesktopError("boom", {}), False).report.dispatched == "unknown"
    uncertain = OutcomeCheck(condition="c", status="uncertain", evidence="e", reason="r")
    verified = OutcomeCheck(condition="c", status="verified", evidence="e", reason="")
    effect = Effect(detail="typed", pointer=None, opens_ui=False, switched_to=None, checks=(uncertain,))
    report, stopped, unverified = _done_outcome(2, write, effect, (verified,), None)
    assert (report.outcome, stopped, unverified, len(report.checks)) == ("done", None, 2, 2)
    _, stopped_sight, kept_first = _done_outcome(5, press, effect, (uncertain,), 2)
    assert stopped_sight is not None and "step 5 was sent" in stopped_sight and kept_first == 2
