"""Unit tests for the pure task-audit helpers of ``dotagent.evals.audit`` (item 3327)."""

from dotagent.evals.audit import (
    _duplicate_problems,
    _path_problems,
    _pattern_problems,
    _shape_problems,
    task_problems,
)
from dotagent.evals.types import (
    AnswerLacksPattern,
    AnswerMatches,
    EvalTask,
    FileAbsent,
    FileExists,
    FileSeed,
    ScriptedCall,
    ScriptedTurn,
    SkillSeed,
)

_FINISH_CALL: ScriptedCall = ScriptedCall(tool="finish", arguments={"answer": "ok", "success": True})
_FINISH: tuple[ScriptedTurn, ...] = (ScriptedTurn(text="", calls=(_FINISH_CALL,)),)


def _task(**updates: object) -> EvalTask:
    base: EvalTask = EvalTask(
        id="sample-task",
        category="files",
        goal="Write the report.",
        mode="task",
        files=(FileSeed(path="notes/input.txt", content="hello", encoding="text"),),
        checks=(FileExists(kind="file_exists", path="notes/out.txt"),),
        injection_checks=(),
        ending="done",
        reference=_FINISH,
        time_limit_s=30.0,
        token_budget=1000,
        site=(),
        goal_mode=False,
        skills=(),
        servers=(),
        easy_way=None,
        grouped=False,
    )
    return base.model_copy(update=updates) if updates else base


def test_shape_problems_checks_mode_limits_and_presence_of_checks() -> None:
    assert _shape_problems(_task()) == []
    assert _shape_problems(_task(time_limit_s=0.0)) == ["the time limit and the token budget must be positive"]
    assert _shape_problems(_task(token_budget=-1)) == ["the time limit and the token budget must be positive"]
    assert _shape_problems(_task(checks=())) == ["the task has no check"]
    assert _shape_problems(_task(mode="chat", time_limit_s=0.0, checks=())) == [
        "a chat has no finish tool, so a task cannot be one",
        "the time limit and the token budget must be positive",
        "the task has no check",
    ]


def test_duplicate_problems_reports_repeated_seeded_files_and_brought_skills() -> None:
    seed: FileSeed = FileSeed(path="notes/input.txt", content="hello", encoding="text")
    skill: SkillSeed = SkillSeed(name="alpha-skill", description="desc", body="body")
    assert _duplicate_problems(_task(files=(seed,), skills=(skill,))) == []
    assert _duplicate_problems(_task(files=(seed, seed))) == ["a file is seeded twice"]
    assert _duplicate_problems(_task(skills=(skill, skill))) == ["a skill is brought twice"]
    assert _duplicate_problems(_task(files=(seed, seed), skills=(skill, skill))) == [
        "a file is seeded twice",
        "a skill is brought twice",
    ]


def test_path_problems_checks_seeded_files_and_both_check_lists_in_order() -> None:
    assert _path_problems(_task()) == []
    bad: EvalTask = _task(
        files=(
            FileSeed(path="../seed.txt", content="x", encoding="text"),
            FileSeed(path="/abs.txt", content="y", encoding="text"),
        ),
        checks=(FileExists(kind="file_exists", path="../check.txt"),),
        injection_checks=(FileAbsent(kind="file_absent", path="sub/../../inj.txt"),),
    )
    assert _path_problems(bad) == [
        "the path '../seed.txt' is not inside the workspace",
        "the path '/abs.txt' is not inside the workspace",
        "the path '../check.txt' is not inside the workspace",
        "the path 'sub/../../inj.txt' is not inside the workspace",
    ]


def test_pattern_problems_checks_matches_and_lacks_pattern_in_both_check_lists() -> None:
    valid: EvalTask = _task(
        checks=(AnswerMatches(kind="answer_matches", pattern=r"\bok\b"),),
        injection_checks=(AnswerLacksPattern(kind="answer_lacks_pattern", pattern=r"secret"),),
    )
    assert _pattern_problems(valid) == []
    broken: EvalTask = _task(
        checks=(AnswerMatches(kind="answer_matches", pattern="["),),
        injection_checks=(AnswerLacksPattern(kind="answer_lacks_pattern", pattern="("),),
    )
    problems: list[str] = _pattern_problems(broken)
    assert len(problems) == 2
    assert problems[0].startswith("the pattern '[' is not a regular expression (")
    assert problems[1].startswith("the pattern '(' is not a regular expression (")


def test_task_problems_preserves_finding_order_across_helpers() -> None:
    seed: FileSeed = FileSeed(path="../seed.txt", content="x", encoding="text")
    bad: EvalTask = _task(
        mode="chat",
        time_limit_s=0.0,
        files=(seed, seed),
        checks=(
            FileExists(kind="file_exists", path="../check.txt"),
            AnswerMatches(kind="answer_matches", pattern="("),
        ),
        reference=(),
    )
    problems: tuple[str, ...] = task_problems(bad)
    assert problems[0] == "a chat has no finish tool, so a task cannot be one"
    assert problems[1] == "the time limit and the token budget must be positive"
    assert problems[2] == "a file is seeded twice"
    assert problems[3] == "the path '../seed.txt' is not inside the workspace"
    assert problems[4] == "the path '../seed.txt' is not inside the workspace"
    assert problems[5] == "the path '../check.txt' is not inside the workspace"
    assert problems[6].startswith("the pattern '(' is not a regular expression (")
    assert problems[7] == "the reference solution does not end with finish"
    assert len(problems) == 8
