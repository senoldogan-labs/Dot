"""A plan's fan-out ends its wait when the owner writes to the run (item 3070), as a ``delegate`` call's does (item
1351): the helpers are not stopped, go on in the background and report to the chat when they end, and their steps stay
in progress. Before, the run read nothing of the owner's until every helper was done (up to four hours).

No network and no model service is used: a scripted model plays the runs, one script for the helpers and one for every
other run."""

import asyncio

import pytest
import pytest_asyncio
from test_helper_wake import (
    GOAL,
    WAIT_S,
    _ended,
    _finish,
    _helpers_of,
    _report,
    _Roles,
    _session,
    _settled,
    _thread_text,
    _turn,
)

from dotagent.agent.plan import PLAN_EVENT, plan_from_event
from dotagent.config import load_default_config
from dotagent.core.paths import workspace_dir
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.server import UI_SOURCE
from dotagent.store.models import WORKING_STATUSES, EventRecord, RunRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

_HELPER_GOAL: str = "HELPER-JOB"
# A helper works until the test puts the file in the workspace.
_WORK: str = "while [ ! -f go_on ]; do sleep 0.05; done"


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


def _step(name: str) -> dict[str, object]:
    return {"text": f"Count {name}", "status": "pending", "brief": f"{_HELPER_GOAL} {name}"}


async def test_a_message_of_the_owner_ends_the_wait_for_the_helpers_of_a_plans_fan_out(
    login_env: dict[str, str],
) -> None:
    roles: _Roles = _Roles(
        main=[
            _turn("update_plan", {"steps": [_step("a"), _step("b")]}),
            _turn(
                "update_plan",
                {"steps": [{"text": "Count a", "status": "skipped"}, {"text": "Count b", "status": "skipped"}]},
            ),
            _finish("Went on after your message."),
            _finish("Told."),
            _finish("Told."),
        ],
        helpers=[
            _turn("shell", {"command": _WORK}),
            _turn("shell", {"command": _WORK}),
            _finish(_report("a")),
            _finish(_report("b")),
        ],
    )
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await manager.start(
            GOAL, "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
        )
        helpers: list[RunRecord] = await _helpers_of(runtime, parent, 2)
        manager.steer(parent.id, "Change of plan: do not wait for them.", ())
        ended: RunRecord = await _ended(manager, parent.id)
        assert (ended.status, ended.result) == ("done", "Went on after your message.")
        # The helpers were not stopped by the release, and are not done: the run did not wait for them.
        assert {(await runtime.store.get_run(helper.id)).status in WORKING_STATUSES for helper in helpers} == {True}
        results: list[EventRecord] = await runtime.store.events_of_kind(parent.id, "tool_result", 20)
        [fanned] = [
            str(event.data["text"])
            for event in reversed(results)
            if "ran at once as helpers" in str(event.data["text"])
        ]
        assert fanned.count("keeps working in the background") == 2, fanned
        assert "Step 1, by its helper:" in fanned and "Step 2, by its helper:" in fanned
        plans: list[EventRecord] = await runtime.store.events_of_kind(parent.id, PLAN_EVENT, 20)
        in_progress: list[list[str]] = [
            [step.status for step in plan_from_event(plan).steps]
            for plan in reversed(plans)
            if {step.status for step in plan_from_event(plan).steps} == {"in_progress"}
        ]
        assert len(in_progress) >= 2, "the steps stay in progress after the fan-out, the plan's readiness leaves them"
        assert "do not wait for them" in await _thread_text(runtime, parent.thread_id)
        (workspace_dir() / "go_on").touch()
        async with asyncio.timeout(WAIT_S):
            await _settled(runtime, manager, parent.thread_id)
        text: str = await _thread_text(runtime, parent.thread_id)
        assert "Report of a: all good." in text and "Report of b: all good." in text
