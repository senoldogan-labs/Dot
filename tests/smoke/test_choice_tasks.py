"""The choice tasks of the evals through the real loop, the real tools and real stand-in MCP servers (item 659): the
reference of each passes, the prompt of its run says what each server is for in the one way the task gives, the same
task played with the lines of the groups left bare is what a live run is measured against, and a run that picks wrong
(a decoy's group, a decoy's skill, no skill at all, an answer from memory) fails the check that tells.

No network and no model service is used: the scripted model plays the runs. A model that reads the prompt is the
live run of ``docs/operations.md``, and costs tokens, so no test makes it.
"""

import pytest
import pytest_asyncio
from pydantic import JsonValue

from dotagent.config import AppConfig, load_default_config
from dotagent.evals import runner
from dotagent.evals.catalog import select_tasks
from dotagent.evals.results import TaskOutcome
from dotagent.evals.runner import eval_config, replay_reference
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import EvalTask, ScriptedCall, ScriptedTurn
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply
from dotagent.tools.meta import FINISH_TOOL, USE_TOOLS_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")


@pytest.fixture(scope="module")
def config() -> AppConfig:
    return eval_config(load_default_config())


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env(config: AppConfig) -> dict[str, str]:
    return await read_login_env(config.shell.login_env_timeout_s, ())


@pytest.fixture
def requests(monkeypatch: pytest.MonkeyPatch) -> list[ChatRequest]:
    """Every request the scripted model of the attempts is sent, in order."""
    seen: list[ChatRequest] = []

    class Recording(ScriptedProvider):
        async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
            seen.append(request)
            return await super().complete(request, sink)

    monkeypatch.setattr(runner, "ScriptedProvider", Recording)
    return seen


def _turn(tool: str, **arguments: JsonValue) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=tool, arguments=dict(arguments)),))


def _with(task_id: str, reference: list[ScriptedTurn]) -> EvalTask:
    return select_tasks([task_id])[0].model_copy(update={"reference": tuple(reference)})


def _finish(answer: str) -> ScriptedTurn:
    return _turn(FINISH_TOOL, answer=answer, success=True)


def _failed(outcome: TaskOutcome) -> list[str]:
    """What did not hold in the attempt."""
    return [check.check for check in outcome.checks if not check.passed]


async def test_the_skill_task_among_many_lists_the_decoy_that_shares_words_and_only_names_the_skill_that_fits(
    config: AppConfig, login_env: dict[str, str], requests: list[ChatRequest]
) -> None:
    """The list of the instructions keeps the skills that share a word with the goal. The post for X shares none
    ("tweet" is not "post for X"), so its description is not there, but its name is, among the others (item 659): and
    the decoy, the post for LinkedIn, shares "launch" and "post", and is listed."""
    outcome: TaskOutcome = await replay_reference(select_tasks(["tweet-skill-among-many"])[0], config, login_env)
    assert outcome.passed, outcome
    skills: str = requests[0].messages[0].content.split("\n# Skills\n", 1)[1].split("\n\n", 1)[0]
    listed: list[str] = [line.split(":", 1)[0] for line in skills.split("\n") if line.startswith("- ")]
    assert listed[:-1] == ["- linkedin-post"] and listed[-1].startswith("- 26 more installed skills")
    assert "Writes posts for X in the owner's voice" not in skills
    named: str = skills.split("They are: ", 1)[1]
    assert "x-post-writer" in named.split(", ") and "linkedin-post" not in named
    # Twenty-two skills of the task and the five that come with Dot: one listed, the rest named, none out of sight.
    assert len(named.rstrip(".").split(", ")) == 26


async def test_a_call_of_a_tool_whose_group_is_off_runs_and_turns_the_group_on(
    config: AppConfig, login_env: dict[str, str]
) -> None:
    straight: EvalTask = _with(
        "rates-server-by-its-words",
        [
            _turn("mcp__ab-tools__lookup", key="2026-03-02 EUR/TRY"),
            _finish("250 euros are 9,653.13 Turkish lira."),
        ],
    )
    outcome: TaskOutcome = await replay_reference(straight, config, login_env)
    assert outcome.passed, outcome
    # The call ran at once (item 742); a call of the decoy's tool turns the decoy's group on, which the task refuses.
    assert outcome.metrics.tool_errors == 0
    wrong: EvalTask = _with(
        "rates-server-by-its-words",
        [
            _turn("mcp__zq-kit__convert", key="250 EUR to TRY"),
            _turn(USE_TOOLS_TOOL, group="mcp__ab-tools"),
            _turn("mcp__ab-tools__lookup", key="2026-03-02 EUR/TRY"),
            _finish("250 euros are 9,653.13 Turkish lira."),
        ],
    )
    assert _failed(await replay_reference(wrong, config, login_env)) == ["the tool group mcp__zq-kit stayed off"]
