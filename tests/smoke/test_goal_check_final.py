"""A goal check is marked ``final`` only when the run ends on it (item 3070), in the real loop with a scripted model:
the owner wrote while the check was asked, so the run read their message and went on, and the page drew a final card
followed by more work."""

import asyncio

import pytest
import pytest_asyncio
from test_keep_going import NOT_ASKED, WHOLE, _verdict
from test_run_limits import RecordingProvider, _config, _finish, _played, _session

from dotagent.agent.manager import RunManager
from dotagent.config import load_default_config
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply
from dotagent.store.models import RunRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_WAIT_S: float = 60.0


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


class _WrittenToDuringTheFirstCheck(RecordingProvider):
    """The scripted model, whose first goal check is asked while the owner writes to the run."""

    def __init__(self, script: ScriptedProvider) -> None:
        super().__init__(script)
        self.manager: RunManager | None = None
        self.written: bool = False

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if request.session_key.endswith(":goal") and not self.written and self.manager is not None:
            self.written = True
            await self.manager.steer_at_work(
                request.session_key.removesuffix(":goal"), "One more thing: add a title.", ()
            )
        return await super().complete(request, sink)


async def test_a_check_the_owner_wrote_during_is_not_the_last_and_the_one_the_run_ends_on_is(
    login_env: dict[str, str],
) -> None:
    model: _WrittenToDuringTheFirstCheck = _WrittenToDuringTheFirstCheck(
        ScriptedProvider(
            _PROVIDER,
            [
                _finish(WHOLE, True),
                _verdict("achieved", "All ten facts are in the answer."),
                _finish(WHOLE, True),
                _verdict("achieved", "All ten facts are in the answer, with a title."),
            ],
        )
    )
    async with _session(_config(0.0, 0, False), login_env, model) as (runtime, manager):
        model.manager = manager
        run: RunRecord = await manager.start(
            NOT_ASKED, "task", SCRIPTED_MODEL, None, EVAL_SOURCE, None, None, "standard", None, "ask", True, ()
        )
        async with asyncio.timeout(_WAIT_S):
            record: RunRecord = await manager.wait(run.id)
        played = await _played(runtime, model, record)
        assert model.written
        assert record.status == "done", record
        assert [(check["decision"], check["final"]) for check in played.data("goal_check")] == [
            ("achieved", False),
            ("achieved", True),
        ]
