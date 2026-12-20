"""Item 3536: claim outcomes and the before-read transient retry gate."""

from asyncio import CancelledError
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock, Mock, call

import pytest
from pydantic import JsonValue

from dotagent.agent import manager as manager_module
from dotagent.agent import queue_follow
from dotagent.agent.manager import RunManager
from dotagent.config import ResumeMode
from dotagent.core.errors import DotError, RestartingError, RunConflict
from dotagent.server import CLI_SOURCE, UI_SOURCE, VOICE_SOURCE


@pytest.mark.parametrize(
    ("error", "write", "handling", "notice"),
    [
        (None, "drop", "handled", False),
        (RestartingError("restart pending", {}), "release", "handled", False),
        (RunConflict("chat moved on", {"run": "first"}), "hold", "handled", True),
        (RuntimeError("unexpected failure"), "hold", "reraise", False),
    ],
)
def test_claim_end(error: Exception | None, write: str, handling: str, notice: bool) -> None:
    plan = queue_follow.claim_end(error)
    assert plan.write == write and plan.handling == handling
    assert plan.notice is (error if notice else None)
    if plan.notice is not None:
        assert isinstance(plan.notice, DotError)
        assert plan.notice.context == {"run": "first"}


@pytest.mark.parametrize(
    ("stopping", "mode", "source", "allowed"),
    [
        (False, "safe", UI_SOURCE, True),
        (False, "safe", VOICE_SOURCE, True),
        (True, "safe", UI_SOURCE, False),
        (False, "off", UI_SOURCE, False),
        (False, "safe", CLI_SOURCE, False),
        (False, "safe", "resume", False),
    ],
)
def test_transient_retry_checks_before_reads(stopping: bool, mode: ResumeMode, source: str, allowed: bool) -> None:
    assert queue_follow.transient_retry_enabled(stopping, mode, source) is allowed


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        ({"kind": "passing"}, "passing"),
        ({"kind": "lasting"}, None),
        ({"kind": "plan_limit"}, None),
        ({"kind": 7}, None),
        ("passing", None),
        (None, None),
    ],
)
def test_transient_kind_uses_only_the_stored_passing_error(error: JsonValue, kind: str | None) -> None:
    assert queue_follow.transient_retry_kind(error) == kind


@pytest.mark.parametrize(
    ("error", "trailing"),
    [
        (None, [call.drop_claimed("chat"), call.deliver(ANY)]),
        (RestartingError("restart pending"), [call.release_claimed("chat")]),
        (
            RunConflict("chat moved on", {"run": "first"}),
            [
                call.warning(
                    "queued_message_not_started",
                    thread_id="chat",
                    message_id="queued",
                    error="chat moved on",
                    context={"run": "first"},
                ),
                call.hold_claimed("chat"),
                call.changed("chat", None, None, "chat moved on"),
            ],
        ),
        (RuntimeError("unexpected failure"), [call.hold_claimed("chat")]),
        (CancelledError(), []),
    ],
)
async def test_claim_io_order(monkeypatch, error, trailing):
    trace = Mock()
    manager = RunManager.__new__(RunManager)
    message, run = SimpleNamespace(id="queued"), object()

    async def claim(thread_id: str, owner: str):
        assert thread_id not in manager._left_claims
        return message

    for name in (
        "left",
        "claim_queued",
        "release_claimed",
        "hold_claimed",
        "drop_claimed",
        "changed",
        "deliver",
        "start",
    ):
        trace.attach_mock(AsyncMock(), name)
    trace.claim_queued.side_effect = claim
    trace.start.return_value, trace.start.side_effect = run, error
    manager._runtime = SimpleNamespace(store=trace)
    manager._owner_id = lambda: "owner"
    manager._left_claims = {"chat": trace.left}
    manager._start_queued, manager._queue_changed, manager._delivered_from_queue = (
        trace.start,
        trace.changed,
        trace.deliver,
    )
    monkeypatch.setattr(manager_module, "log", SimpleNamespace(warning=trace.warning))

    if isinstance(error, (RuntimeError, CancelledError)):
        with pytest.raises(type(error)) as raised:
            await manager._start_next("chat")
        assert raised.value is error
    else:
        assert await manager._start_next("chat") is (run if error is None else None)
    assert trace.mock_calls == [call.left("chat"), call.claim_queued("chat", "owner"), call.start(message), *trailing]


async def test_retry_io_order_for_a_nonpassing_error():
    trace = Mock()
    manager = RunManager.__new__(RunManager)
    run = SimpleNamespace(id="ended", thread_id="chat", source=UI_SOURCE)
    manager._stopping, manager._resume_mode = False, "safe"
    manager._runtime = SimpleNamespace(store=trace)
    for name, result in (
        ("get_run", run),
        ("last_event", SimpleNamespace(data={"error": {"kind": "lasting"}})),
        ("newest", run.id),
        ("result_steps", ()),
        ("calls_without_result", ()),
        ("helper_calls_without_result", 0),
    ):
        trace.attach_mock(AsyncMock(return_value=result), name)
    manager._newest_run_id = trace.newest
    assert not await manager._retry_transient(run)
    assert trace.mock_calls == [
        call.get_run("ended"),
        call.last_event("ended", "run_finished"),
        call.newest("chat"),
        call.result_steps("ended"),
        call.calls_without_result("ended"),
        call.helper_calls_without_result("ended"),
    ]
