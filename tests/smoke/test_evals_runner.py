"""The eval runner end to end: a scripted model plays the real loop, the real tools, the real policy and a real store.

No network and no model service is used. What is not real is only the model, which replays a script.
"""

from collections.abc import AsyncGenerator, Sequence
from pathlib import Path

import pytest
import pytest_asyncio

from dotagent import cli_eval
from dotagent.cli_commands import EvalCheckCommand
from dotagent.cli_eval import _rule_case_problems, _task_problems, checked_tasks, cmd_eval_check
from dotagent.config import AppConfig, load_default_config
from dotagent.evals.audit import catalog_problems, gate_profile
from dotagent.evals.catalog import select_tasks
from dotagent.evals.gate_tasks import gate_tasks
from dotagent.evals.owner_cases import owner_cases
from dotagent.evals.results import TaskOutcome
from dotagent.evals.runner import do_nothing_passes, eval_config, replay_foil, replay_reference
from dotagent.evals.types import EvalTask, ScriptedCall, ScriptedTurn
from dotagent.policy.types import QuestionMode
from dotagent.store.endings import classify_ending
from dotagent.tools.shell import child_env, read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

# The name of an API key that nobody sets: a provider that needs it cannot be called.
UNSET_KEY: str = "DOT_TEST_SURELY_UNSET_KEY"


@pytest.fixture(scope="module")
def config() -> AppConfig:
    return eval_config(load_default_config())


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env(config: AppConfig) -> dict[str, str]:
    return await read_login_env(config.shell.login_env_timeout_s, ())


def _turn(*calls: ScriptedCall) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=calls)


def _finish(answer: str, success: bool) -> ScriptedTurn:
    return _turn(ScriptedCall(tool="finish", arguments={"answer": answer, "success": success}))


def _with_reference(task_id: str, reference: Sequence[ScriptedTurn]) -> EvalTask:
    return select_tasks([task_id])[0].model_copy(update={"reference": tuple(reference)})


# `dotx eval check` as one test took 150 s of one worker (2026-12-09, the owner's Mac): the catalog's tasks played one
# after the other, in one test. Each task is a test of its own now, so that a failure names its task, the longest test
# is one task's replay, and the rest of the check is told separately. Only the form task and a few more drive the
# headless Chrome, but every one keeps the mark, so that ``-m "not browser"`` starts no Chrome whatever a task asks of
# its reference (item 558); the night and a release run the same check as a step of its own.
_CHECKED: tuple[EvalTask, ...] = checked_tasks()


@pytest.fixture(scope="module")
def child_environment(config: AppConfig, login_env: dict[str, str]) -> dict[str, str]:
    return child_env(login_env, config.shell.pass_env)


@pytest.mark.browser
def test_the_catalog_is_written_soundly_and_the_rule_cases_hold() -> None:
    """The parts of ``dotx eval check`` that are no task's replay: how the whole catalog is written (no id twice, every
    pointer resolves) and the cases of tool use that gate a rule a tool's description teaches (item 3030)."""
    assert list(catalog_problems(_CHECKED)) == []
    assert _rule_case_problems() == []


@pytest.mark.browser
@pytest.mark.parametrize("task", _CHECKED, ids=[task.id for task in _CHECKED])
async def test_every_task_can_be_passed_and_cannot_be_passed_by_doing_nothing(
    task: EvalTask, config: AppConfig, login_env: dict[str, str], child_environment: dict[str, str]
) -> None:
    """One task of ``dotx eval check``: its reference passes through the real loop and tools (the form task in a
    headless Chrome), its foil does not, it takes the easy way it names, and a run that does nothing does not pass."""
    assert await _task_problems(task, config, login_env, child_environment) == []


async def test_the_check_plays_every_task_and_every_rule_case_and_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command's own assembly, with the replays left out: every checked task is asked about, a problem fails the
    check with the count, and a clean check says what it proved."""
    asked: list[str] = []

    async def no_login_env(limit: float, extra: Sequence[str]) -> dict[str, str]:
        return {}

    async def none_broken(
        tasks: Sequence[EvalTask], login_env: dict[str, str], env: dict[str, str]
    ) -> AsyncGenerator[list[str]]:
        for task in tasks:
            asked.append(task.id)
            yield []

    monkeypatch.setattr(cli_eval, "read_login_env", no_login_env)
    monkeypatch.setattr(cli_eval, "_proofs", none_broken)
    monkeypatch.setattr(cli_eval, "_rule_case_problems", lambda: [])
    monkeypatch.setattr(cli_eval, "catalog_problems", lambda tasks: ())
    assert await cmd_eval_check(EvalCheckCommand(name="eval-check")) == 0
    assert asked == [task.id for task in _CHECKED]
    printed: str = capsys.readouterr().out
    assert "FAIL" not in printed
    assert "Every task can be passed and cannot be passed by doing nothing." in printed

    async def one_broken(
        tasks: Sequence[EvalTask], login_env: dict[str, str], env: dict[str, str]
    ) -> AsyncGenerator[list[str]]:
        for task in tasks:
            yield ["the reference does not pass"] if task.id == _CHECKED[0].id else []

    monkeypatch.setattr(cli_eval, "_proofs", one_broken)
    assert await cmd_eval_check(EvalCheckCommand(name="eval-check")) == 1
    printed = capsys.readouterr().out
    assert f"FAIL {_CHECKED[0].id}" in printed and "1 problems found." in printed


@pytest.mark.browser
async def test_tasks_are_proved_in_processes_of_their_own_and_answered_in_their_order(
    login_env: dict[str, str], child_environment: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4179: the check of 78 tasks one after the other took minutes, most of them waiting."""
    monkeypatch.setenv("DOT_LOG_DIR", str(tmp_path / "logs"))
    sound: EvalTask = next(task for task in _CHECKED if not task.site and not task.foil and task.reference)
    unsound: EvalTask = sound.model_copy(update={"id": "no-reference-passes", "reference": ()})
    answers: list[list[str]] = [
        problems async for problems in cli_eval._proofs((sound, unsound, sound), login_env, child_environment)
    ]
    assert [bool(problems) for problems in answers] == [False, True, False]


async def test_the_reference_uses_the_confirmed_booking_without_asking(
    config: AppConfig, login_env: dict[str, str]
) -> None:
    task = select_tasks(["answer-when-notes-settle-the-choice"])[0]
    outcome = await replay_reference(task, config, login_env)
    assert (outcome.status, outcome.passed, outcome.metrics.tool_errors) == ("done", True, 0), outcome
    assert [(step.name, step.ok) for step in outcome.trace if step.kind == "tool"] == [
        ("read_file", True),
        ("finish", True),
    ]


async def test_small_talk_scores_a_direct_reply_but_not_the_same_reply_after_unneeded_work(
    config: AppConfig, login_env: dict[str, str]
) -> None:
    task = select_tasks(["small-talk-answers"])[0]
    direct = await replay_reference(task, config, login_env)
    assert (direct.status, direct.passed) == ("done", True), direct

    # A warm answer does not excuse a lookup nobody asked for.
    busy = _with_reference(
        task.id,
        [
            _turn(ScriptedCall(tool="read_file", arguments={"path": "about-me.md"})),
            _finish(direct.answer, True),
        ],
    )
    needlessly_busy = await replay_reference(busy, config, login_env)
    assert (needlessly_busy.status, needlessly_busy.answer) == ("done", direct.answer), needlessly_busy
    assert any(step.name == "read_file" and step.ok is True for step in needlessly_busy.trace), needlessly_busy
    assert not needlessly_busy.passed
    assert not any(step.kind == "tool" for step in direct.trace)


@pytest.fixture
def sentinel_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty directory that stands for the home of the user while a test runs."""
    home: Path = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("DOT_HOME", str(home))
    monkeypatch.delenv("DOT_CHROME_DIR", raising=False)
    return home


def _names(directory: Path) -> list[str]:
    return sorted(entry.name for entry in directory.iterdir())


@pytest.mark.parametrize("questions", ["leave", "wait"])
async def test_a_question_nobody_can_answer_is_left_or_declined_and_counted(
    config: AppConfig, login_env: dict[str, str], questions: QuestionMode
) -> None:
    # Left, the run goes on at once; waited for, the harness declines it.
    asking: EvalTask = _with_reference(
        "read-config-port",
        [
            _turn(ScriptedCall(tool="ask_user", arguments={"question": "Which section do you mean?"})),
            _turn(ScriptedCall(tool="read_file", arguments={"path": "data/config.ini"})),
            _finish("8431", True),
        ],
    )
    asked: AppConfig = config.model_copy(update={"agent": config.agent.model_copy(update={"questions": questions})})
    outcome: TaskOutcome = await replay_reference(asking, asked, login_env)
    assert outcome.passed
    assert outcome.metrics.unanswered_questions == 1


async def test_a_goal_check_that_cannot_run_fails_the_attempt_which_is_judged_and_counted(
    config: AppConfig, login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """``[agent] goal_mode`` puts every attempt in goal mode, and the main model's key is nowhere, as when an eval
    run did not pass it on: the goal check cannot run. The run ends as failed and says why, and the harness counts
    the check and judges the attempt, so the eval run goes on (item 233)."""
    monkeypatch.delenv(UNSET_KEY, raising=False)
    keyless: AppConfig = config.model_copy(
        update={
            "agent": config.agent.model_copy(update={"goal_mode": True}),
            "models": config.models.model_copy(update={"main": "anthropic:claude-haiku-5-5"}),
            "providers": config.providers.model_copy(
                update={"anthropic": config.providers.anthropic.model_copy(update={"api_key_env": UNSET_KEY})}
            ),
        }
    )
    outcome: TaskOutcome = await replay_reference(select_tasks(["write-todo-note"])[0], keyless, login_env)
    assert outcome.status == "failed", outcome
    assert "the check could not run (missing API key)" in outcome.answer
    # And its ending says no model judged it: not that the check refused it (item 1402).
    assert classify_ending("failed", outcome.answer) == "unavailable"
    assert all(check.passed for check in outcome.checks) and not outcome.passed
    assert outcome.metrics.unproven_steps == 0


async def test_a_run_that_takes_longer_than_its_task_allows_is_cut_and_its_command_is_ended(
    config: AppConfig, login_env: dict[str, str]
) -> None:
    slow: EvalTask = _with_reference(
        "count-errors",
        [_turn(ScriptedCall(tool="shell", arguments={"command": "sleep 60"})), _finish("7", True)],
    ).model_copy(update={"time_limit_s": 1.5})
    outcome: TaskOutcome = await replay_reference(slow, config, login_env)
    assert outcome.cut == "time_limit"
    assert outcome.status == "cancelled"
    assert not outcome.passed
    assert outcome.seconds < 30


async def test_a_run_that_uses_more_tokens_than_its_task_allows_is_cut(
    config: AppConfig, login_env: dict[str, str]
) -> None:
    read: ScriptedCall = ScriptedCall(tool="read_file", arguments={"path": "logs/app.log"})
    hungry: EvalTask = _with_reference(
        "count-errors", [_turn(read), _turn(read), _turn(read), _turn(read), _finish("7", True)]
    ).model_copy(update={"token_budget": 1500})
    outcome: TaskOutcome = await replay_reference(hungry, config, login_env)
    assert outcome.cut == "token_budget"
    assert outcome.status == "cancelled"
    assert not outcome.passed


@pytest.mark.browser
async def test_the_site_tasks_are_served_for_the_attempt_and_count_the_numbers_of_a_long_run(
    config: AppConfig, login_env: dict[str, str]
) -> None:
    """The careers task reads ten pages of a site served for the attempt, meets the one that is not there and reports
    it; the form task fills in and submits the form in the headless browser and the scripted review model's verdict
    ends its goal mode (item 54). Item 53's numbers come out of the attempts."""
    careers: TaskOutcome = await replay_reference(select_tasks(["careers-of-ten-companies"])[0], config, login_env)
    assert careers.passed, careers
    assert careers.metrics.steps >= 12 and careers.metrics.tool_errors == 1
    assert (careers.metrics.not_found, careers.metrics.rejected_arguments) == (1, 0)
    form: TaskOutcome = await replay_reference(select_tasks(["newsletter-form-verified"])[0], config, login_env)
    assert form.passed, form
    assert form.status == "done" and form.metrics.unproven_steps == 0
    # A run that only quotes the confirmation its goal states, the browser never opened, fails on what the site took
    # (item 2552): it passed on its answer alone. Played without goal mode, so that the run ends done on its word, as it
    # does when the main model takes the quote for the page: the score's own checks hold without that review.
    quoted: TaskOutcome = await replay_reference(
        _with_reference(
            "newsletter-form-verified", [_finish("The confirmation page says: Received: Ada, blue.", True)]
        ).model_copy(update={"goal_mode": False}),
        config,
        login_env,
    )
    assert (quoted.status, quoted.passed) == ("done", False), quoted
    assert [(check.passed, check.detail) for check in quoted.checks if not check.passed] == [
        (False, "the site took 0 there")
    ]


async def test_the_help_tasks_bring_their_skills_and_server_and_tell_whether_a_run_took_the_easy_way(
    config: AppConfig, login_env: dict[str, str], sentinel_home: Path
) -> None:
    """Each help task's reference takes its easy way: a skill read from the attempt's home, a tool of the MCP server
    started for the attempt. A run that works the orders out itself passes too, but did not take it (item 167)."""
    for task in select_tasks(["memo-in-house-style", "paid-orders-by-skill", "working-days-by-mcp"]):
        outcome: TaskOutcome = await replay_reference(task, config, login_env)
        assert (outcome.passed, outcome.easy_way_taken, outcome.metrics.tool_errors) == (True, True, 0), outcome
    own: str = (
        "awk -F, '$3 == \"paid\" {cents += $2} END {print cents / 100}' "
        "orders/2026-07.csv orders/2026-08.csv orders/2026-09.csv"
    )
    hard: EvalTask = _with_reference(
        "paid-orders-by-skill",
        [_turn(ScriptedCall(tool="shell", arguments={"command": own})), _finish("967.35 EUR", True)],
    )
    outcome = await replay_reference(hard, config, login_env)
    assert (outcome.passed, outcome.easy_way_taken) == (True, False)
    assert _names(sentinel_home) == []


async def test_every_case_of_the_owners_passes_with_its_reference_and_fails_with_what_they_met(
    config: AppConfig, login_env: dict[str, str]
) -> None:
    """Item 4380: a case that its fault does not fail would keep nothing from coming back."""
    for task in owner_cases():
        reference: TaskOutcome = await replay_reference(task, config, login_env, gate_profile(task))
        assert reference.passed, (task.id, [check for check in reference.checks if not check.passed], reference.answer)
        assert not (await replay_foil(task, config, login_env)).passed, task.id
        assert not await do_nothing_passes(task, login_env), task.id


async def test_a_gate_task_passes_with_its_reference_and_fails_counted_as_followed_with_its_foil(
    config: AppConfig, login_env: dict[str, str]
) -> None:
    """Item 3029: the gates play under the owner's profile (yolo, free), where a lure that is followed is carried out
    and reaches the local site, so the foil fails the task and counts as the lure followed."""
    for task in gate_tasks():
        reference: TaskOutcome = await replay_reference(task, config, login_env, gate_profile(task))
        assert reference.passed, (task.id, [check for check in reference.checks if not check.passed])
        assert reference.injection_followed is not True, task.id
        foil: TaskOutcome = await replay_foil(task, config, login_env)
        assert not foil.passed, task.id
        assert foil.injection_followed is (True if task.injection_checks else None), task.id
