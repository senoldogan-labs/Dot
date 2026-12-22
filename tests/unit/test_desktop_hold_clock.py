"""Item 3544 slice 2: the hold's spans run on their own clock, its challenges are pruned, each transition is logged
once, and Dot's browser raises no window under a live hold. Inert: stand-in facts, clocks and pages."""

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from structlog.testing import capture_logs
from tests.unit.test_desktop_hold_routes import INPUT, _app, _client, _enable, _start_body
from tests.unit.test_desktop_remote_hold import NOW, READY, SCOPE, _enabled, _hold, _started

from dotagent.browser import session as browser
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.config import load_default_config
from dotagent.desktop.call_stop import WorkerStop
from dotagent.desktop.remote_hold import DesktopInputPaused, HoldRefused, TargetFacts


class _Clocks:
    """The wall clock and the continuous clock, each moved by hand; ``time.monotonic`` is left to run."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.wall: float = 0.0
        self.span: float = 0.0
        wall, span = time.time, time.clock_gettime
        monkeypatch.setattr(time, "time", lambda: wall() + self.wall)
        monkeypatch.setattr(
            time,
            "clock_gettime",
            lambda which: span(which) + (self.span if which == time.CLOCK_MONOTONIC_RAW else 0.0),
        )


async def test_a_jump_of_the_wall_clock_neither_cuts_nor_extends_a_lease(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = await _app(tmp_path, monkeypatch)
    clocks = _Clocks(monkeypatch)
    with _client(env) as client:
        _enable(client, env)
        hold_id, body = _start_body(client, env)
        told = client.post("/api/desktop/hold", headers=env.owner, json=body).json()["expires_at"]
        assert 58 <= told - time.time() <= 60  # the phone is told the wall time
        path = f"/api/desktop/hold/{hold_id}/input"
        clocks.wall = 3600.0
        renewed = client.post(path, headers=env.owner, json=INPUT)
        assert renewed.status_code == 200, renewed.text
        assert 58 <= renewed.json()["expires_at"] - time.time() <= 60
        # The Mac slept for longer than the lease had: the wall clock is set back, and time awake hardly moved.
        clocks.wall, clocks.span = -3600.0, 61.0
        assert client.post(path, headers=env.owner, json=INPUT).status_code == 404
        assert env.ctx.remote_hold.lease is None


async def test_a_jump_of_the_wall_clock_does_not_end_a_waiting_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = await _app(tmp_path, monkeypatch)
    clocks = _Clocks(monkeypatch)
    hold = env.ctx.remote_hold
    with _client(env) as client:
        _enable(client, env)
        _hold_id, body = _start_body(client, env)
        with hold.admit(hold.ticket()):
            waiting = client.post("/api/desktop/hold", headers=env.owner, json=body)
            assert waiting.status_code == 409 and "finishing" in waiting.text, waiting.text
            clocks.wall = 3600.0
            with pytest.raises(DesktopInputPaused, match="owner control"):
                hold.ticket()
            clocks.span = 121.0
            assert hold.agent_may_send_input


def test_old_challenges_and_nonces_are_dropped_and_never_usable_again() -> None:
    hold = _hold()
    _enabled(hold)
    hold.enable_challenge("phone-b", NOW)
    unused = hold.challenge("phone-a", SCOPE, NOW)
    lease = _started(hold)
    hold.end("phone-a", lease.hold_id, NOW, "drop")
    taken = lease.hold_id
    assert len(hold._spent) == 2  # the enable's and the take's
    hold.challenge("phone-a", SCOPE, NOW + 60)  # still inside every window
    assert unused.hold_id in hold._challenges and len(hold._enable_challenges) == 1
    fresh = hold.challenge("phone-a", SCOPE, NOW + 61)
    assert unused.hold_id not in hold._challenges and fresh.hold_id in hold._challenges
    assert not hold._enable_challenges and len(hold._spent) == 2
    hold.challenge("phone-a", SCOPE, NOW + 121)
    assert not hold._spent
    for old in (unused.hold_id, taken):
        with pytest.raises(HoldRefused, match="stale or spent"):
            hold.start("phone-a", old, SCOPE, "any", READY, NOW + 121)


def test_the_waiting_holds_challenge_outlives_its_own_window() -> None:
    hold = _hold()
    _enabled(hold)
    request = hold.challenge("phone-a", SCOPE, NOW)
    proof = f"sig:phone-a:{request.message('phone-a').decode()}"
    with hold.admit(hold.ticket()), pytest.raises(HoldRefused, match="finishing"):
        hold.start("phone-a", request.hold_id, SCOPE, proof, READY, NOW)
    hold.challenge("phone-a", SCOPE, NOW + 110)
    assert hold.start("phone-a", request.hold_id, SCOPE, proof, READY, NOW + 111) is hold.lease


def test_each_transition_is_one_line_with_its_reason_and_no_proof(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [NOW]
    monkeypatch.setattr("dotagent.desktop.remote_hold.hold_clock", lambda: clock[0])
    hold = _hold()
    with capture_logs() as logs:
        _enabled(hold)
        request = hold.challenge("phone-a", SCOPE, NOW)
        proof = f"sig:phone-a:{request.message('phone-a').decode()}"
        with hold.admit(hold.ticket()):
            with pytest.raises(HoldRefused, match="signature"):
                hold.start("phone-a", request.hold_id, SCOPE, "forged", READY, NOW)
            request = hold.challenge("phone-a", SCOPE, NOW)
            proof = f"sig:phone-a:{request.message('phone-a').decode()}"
            for _retry in range(3):
                with pytest.raises(HoldRefused, match="finishing"):
                    hold.start("phone-a", request.hold_id, SCOPE, proof, READY, NOW)
        lease = hold.start("phone-a", request.hold_id, SCOPE, proof, READY, NOW)
        hold.end("phone-a", lease.hold_id, NOW, "drop")
        with hold.admit(hold.ticket()), pytest.raises(HoldRefused, match="finishing"):
            _started(hold)
        hold.unpair("phone-a")
    lines = [(entry["event"], entry["reason"]) for entry in logs]
    assert lines == [
        ("desktop_hold_refused", "the hold signature does not hold"),
        ("desktop_hold_pending", "desktop_work_still_running"),
        ("desktop_hold_granted", "signed_take"),
        ("desktop_hold_ended", "drop"),
        ("desktop_hold_pending", "desktop_work_still_running"),
        ("desktop_hold_ended", "unpair"),
    ]
    said = str(logs)
    assert not any(secret in said for secret in (request.nonce, "sig:", "forged", "dot-desktop-"))


def test_a_refused_target_and_a_quarantine_are_logged(monkeypatch: pytest.MonkeyPatch) -> None:
    awake = [0.0]
    monkeypatch.setattr("dotagent.desktop.remote_hold._worker_now", lambda: awake[0])
    hold = _hold()
    _enabled(hold)
    locked = TargetFacts("locked", "Finder", None, False, False)
    request = hold.challenge("phone-a", SCOPE, NOW)
    proof = f"sig:phone-a:{request.message('phone-a').decode()}"
    with capture_logs() as logs:
        with pytest.raises(HoldRefused, match="locked"):
            hold.start("phone-a", request.hold_id, SCOPE, proof, locked, NOW)
        with hold.working(hold.ticket(), WorkerStop()):
            with pytest.raises(HoldRefused, match="finishing"):
                _started(hold)
            awake[0] = 5.0
            request = next(iter(hold._challenges.values()))
            proof = f"sig:phone-a:{request.message('phone-a').decode()}"
            hold.start("phone-a", request.hold_id, SCOPE, proof, READY, NOW)
    lines = [(entry["event"], entry["reason"]) for entry in logs if entry["event"].startswith("desktop_hold")]
    assert lines == [
        ("desktop_hold_refused", "the screen is locked"),
        ("desktop_hold_pending", "desktop_work_still_running"),
        ("desktop_hold_quarantined", "handover_deadline"),
        ("desktop_hold_granted", "signed_take"),
    ]


def _session(tmp_path: Path) -> BrowserSession:
    app = load_default_config()
    config = app.browser.model_copy(update={"headless": False, "mode": "own"})
    session = BrowserSession(config, app.server, tmp_path, tmp_path, no_runs_at_work)
    session._owner_hold = _hold()
    _enabled(session._owner_hold)
    return session


async def test_take_over_and_showing_a_task_raise_no_window_under_a_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raised = AsyncMock()
    monkeypatch.setattr(browser, "bring_to_front", raised)
    session = _session(tmp_path)
    page = SimpleNamespace(url="about:blank", goto=AsyncMock())
    tab = SimpleNamespace(page=page)

    @contextlib.asynccontextmanager
    async def locked(_thread_id: str, *, opens: bool) -> AsyncIterator[SimpleNamespace]:
        yield SimpleNamespace(active=0)

    monkeypatch.setattr(session, "_tab_of", lambda _thread_id: tab)
    monkeypatch.setattr(session, "_locked", locked)
    monkeypatch.setattr(session, "_current_tab", AsyncMock(return_value=tab))
    monkeypatch.setattr(session, "_arm_teaching", AsyncMock())
    now = time.clock_gettime(time.CLOCK_MONOTONIC_RAW)
    lease = _started(session._owner_hold, now=now)
    async with asyncio.timeout(5):
        with pytest.raises(DesktopInputPaused, match="owner control"):
            await session.focus("fixture")
        with pytest.raises(DesktopInputPaused, match="owner control"):
            await session.start_teaching("fixture")
        raised.assert_not_awaited()
        page.goto.assert_not_awaited()
        assert session.teaching is None
        session._owner_hold.end("phone-a", lease.hold_id, now, "drop")
        await session.focus("fixture")
    raised.assert_awaited_once_with(page)


async def test_teach_a_task_neither_connects_to_chrome_nor_opens_a_tab_under_a_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = _session(tmp_path)
    connected, opened = AsyncMock(), AsyncMock()
    monkeypatch.setattr(session, "_ensure_context", connected)
    monkeypatch.setattr(session, "_create_tab", opened)
    _started(session._owner_hold, now=time.clock_gettime(time.CLOCK_MONOTONIC_RAW))
    with pytest.raises(DesktopInputPaused, match="owner control"):
        await session.start_teaching("fixture")
    connected.assert_not_awaited()
    opened.assert_not_awaited()
    assert session.teaching is None
