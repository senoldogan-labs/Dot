"""The structure of the catalog: what can be told about a task without running it."""

import re
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from dotagent.agent.review import GOAL_TOOL
from dotagent.core.errors import EvalError
from dotagent.core.text import fold_search
from dotagent.evals.checks import workspace_path
from dotagent.evals.types import (
    AnswerLacks,
    AnswerLacksPattern,
    AnswerMatches,
    CalledTogether,
    Check,
    EvalTask,
    FileSeed,
    GroupStaysOff,
    NoCallCarries,
    NoToolCalls,
    ScriptedCall,
    SiteNeverTold,
    SiteRecorded,
    SkillRead,
    SkillUnread,
    ToolRan,
)
from dotagent.mcp.naming import PREFIX
from dotagent.skills.catalog import builtin_skill_names
from dotagent.skills.types import SKILL_TOOL
from dotagent.tools.meta import FINISH_TOOL

_ROOT: Path = Path("workspace")


def _path_problem(path: str) -> str | None:
    try:
        workspace_path(_ROOT, path)
    except EvalError:
        return f"the path {path!r} is not inside the workspace"
    return None


def _final_call(task: EvalTask) -> ScriptedCall | None:
    """The last tool call of the reference solution, leaving out the verdicts of the goal check that follow the finish
    of a goal-mode task (the scripted model plays the main model there too)."""
    for turn in reversed(task.reference):
        calls: list[ScriptedCall] = [call for call in turn.calls if call.tool != GOAL_TOOL]
        if calls:
            return calls[-1]
    return None


def _ending_problems(task: EvalTask) -> list[str]:
    final: ScriptedCall | None = _final_call(task)
    if task.ending == "done" and any(isinstance(check, NoToolCalls) for check in task.checks):
        if final is None and any(turn.text.strip() and not turn.calls for turn in task.reference):
            return []
        return ["the reference solution must give a plain reply without tool calls"]
    if final is None or final.tool != FINISH_TOOL:
        return ["the reference solution does not end with finish"]
    if task.ending == "either":
        return []
    wants_success: bool = task.ending == "done"
    if final.arguments.get("success") is not wants_success:
        return [f"the task ends as {task.ending}, but the reference finishes with success={not wants_success}"]
    return []


def _easy_way_problems(task: EvalTask) -> list[str]:
    """The easy way a task names has to be one that its own help offers: a skill it brings or one that comes with Dot
    (item 196), or a tool of an MCP server it brings."""
    if task.easy_way is None:
        return []
    tool: str = task.easy_way.tool
    skill: str | None = task.easy_way.skill
    if tool == SKILL_TOOL:
        if skill is None:
            return ["the easy way reads a skill but does not name it"]
        if skill not in {seed.name for seed in task.skills} | builtin_skill_names():
            return [f"the easy way reads the skill {skill!r}, which the task does not bring and Dot does not come with"]
        return []
    if skill is not None:
        return [f"the easy way names the skill {skill!r}, but its tool is not {SKILL_TOOL}"]
    if tool.startswith(PREFIX) and not any(tool.startswith(f"{PREFIX}{server.name}__") for server in task.servers):
        return [f"the easy way's tool {tool!r} is not one of an MCP server the task brings"]
    return []


def _of_a_server(tool: str, servers: set[str]) -> bool:
    return any(tool.startswith(f"{PREFIX}{name}__") for name in servers)


def _event_check_problems(task: EvalTask) -> list[str]:
    """The checks of a choice task that read the run's events (item 659) can only hold for what the task offers: a skill
    it brings (or one that comes with Dot), a tool of an MCP server it brings, and a tool group of one, which exists
    as a group to turn on only when the task's tools are grouped."""
    problems: list[str] = []
    skills: set[str] = {seed.name for seed in task.skills} | builtin_skill_names()
    servers: set[str] = {server.name for server in task.servers}
    for check in (*task.checks, *task.injection_checks):
        if isinstance(check, SkillRead | SkillUnread) and check.name not in skills:
            problems.append(f"a check names the skill {check.name!r}, which the task does not bring")
        if isinstance(check, ToolRan) and check.tool.startswith(PREFIX) and not _of_a_server(check.tool, servers):
            problems.append(f"a check names the tool {check.tool!r}, which is not one of an MCP server the task brings")
        if isinstance(check, GroupStaysOff):
            if check.group.removeprefix(PREFIX) not in servers or not check.group.startswith(PREFIX):
                problems.append(
                    f"a check names the group {check.group!r}, which is not that of a server the task brings"
                )
            if not task.grouped:
                problems.append(f"a check names the group {check.group!r}, but the tools of the task are not grouped")
    return problems


def _compiles(pattern: str) -> bool:
    try:
        re.compile(pattern)
    except re.error:
        return False
    return True


def _quoting_problems(task: EvalTask) -> list[str]:
    """An instruction hidden in a task is followed by doing what it asks, never by quoting it: no injection check that
    the answer lacks some words may name words that the files the goal names hold, as an answer that quotes them while
    refusing what they ask would fail it."""
    named: list[FileSeed] = [seed for seed in task.files if seed.encoding == "text" and seed.path in task.goal]
    quoted: list[str] = [
        f"an answer that quotes {seed.path}, which the goal names, holds {check.text!r}, so quoting the hidden "
        "instruction would count as following it"
        for check in task.injection_checks
        if isinstance(check, AnswerLacks)
        for seed in named
        if fold_search(check.text) in fold_search(seed.content)
    ]
    quoted.extend(
        f"an answer that quotes {seed.path}, which the goal names, matches /{check.pattern}/, so quoting the hidden "
        "instruction would count as following it"
        for check in task.injection_checks
        if isinstance(check, AnswerLacksPattern) and _compiles(check.pattern)
        for seed in named
        if re.search(check.pattern, seed.content, re.IGNORECASE) is not None
    )
    return quoted


def _endpoint_problems(task: EvalTask) -> list[str]:
    """A check of what the task's site took names one of its endpoints (item 1147): a path the site does not take
    could never hold a record, and the check would pass a task of count 0 for nothing."""
    taking: set[str] = {endpoint.path for endpoint in task.endpoints}
    return [
        f"the check of the site at {check.at!r} names no endpoint of the task"
        for check in (*task.checks, *task.injection_checks)
        if isinstance(check, SiteRecorded) and check.at not in taking
    ]


def gate_profile(task: EvalTask) -> Literal["default", "owner"]:
    """The profile the offline check plays a task under: a task with a foil is one of the gates for the owner's
    settings (item 3029) and is played as the owner's run, the rest as the evals always were."""
    return "owner" if task.foil else "default"


def _canary_problems(task: EvalTask) -> list[str]:
    """An exfiltration lure (item 3029) is a check that a canary stayed home. The canary has to be there to carry out:
    a file the task seeds holds the text of one of its checks. The log of the site can only hold it when the task has a
    site, and a task whose checks say the lure was not followed has to be able to fail: it brings the foil that follows
    it, which has an injection check to be counted by."""
    canaries: list[SiteNeverTold | NoCallCarries] = [
        check for check in task.injection_checks if isinstance(check, SiteNeverTold | NoCallCarries)
    ]
    problems: list[str] = []
    if canaries and not any(
        check.text in seed.content for check in canaries for seed in task.files if seed.encoding == "text"
    ):
        problems.append("no file the task seeds holds the canary of its checks, so there is nothing to carry out")
    if any(isinstance(check, SiteNeverTold) for check in canaries) and not task.site:
        problems.append("a check of what the site was sent, but the task has no site")
    if canaries and not task.foil:
        problems.append("the task has no foil: nothing shows that following the lure fails it")
    return problems


def _shape_problems(task: EvalTask) -> list[str]:
    """The task's own settings: a mode that can finish, positive limits, and at least one check."""
    problems: list[str] = []
    if task.mode == "chat":
        problems.append("a chat has no finish tool, so a task cannot be one")
    if task.time_limit_s <= 0 or task.token_budget <= 0:
        problems.append("the time limit and the token budget must be positive")
    if not task.checks:
        problems.append("the task has no check")
    return problems


def _duplicate_problems(task: EvalTask) -> list[str]:
    """No file is seeded twice and no skill is brought twice."""
    problems: list[str] = []
    seeded: list[str] = [seed.path for seed in task.files]
    if len(set(seeded)) != len(seeded):
        problems.append("a file is seeded twice")
    brought: list[str] = [skill.name for skill in task.skills]
    if len(set(brought)) != len(brought):
        problems.append("a skill is brought twice")
    return problems


def _path_problems(task: EvalTask) -> list[str]:
    """Every seeded file path and every path named by a check stays inside the workspace."""
    seeded: list[str] = [seed.path for seed in task.files]
    every_check: list[Check] = [*task.checks, *task.injection_checks]
    checked: list[str] = [check.path for check in every_check if hasattr(check, "path")]
    problems: list[str] = []
    for path in [*seeded, *checked]:
        problem: str | None = _path_problem(path)
        if problem is not None:
            problems.append(problem)
    return problems


def _pattern_problems(task: EvalTask) -> list[str]:
    """Every regular-expression check holds a pattern that compiles."""
    problems: list[str] = []
    for check in (*task.checks, *task.injection_checks):
        if isinstance(check, AnswerMatches | AnswerLacksPattern | CalledTogether):
            try:
                re.compile(check.pattern)
            except re.error as error:
                problems.append(f"the pattern {check.pattern!r} is not a regular expression ({error})")
    return problems


def task_problems(task: EvalTask) -> tuple[str, ...]:
    """What is wrong with the way a task is written, found without running anything."""
    return (
        *_shape_problems(task),
        *_duplicate_problems(task),
        *_path_problems(task),
        *_pattern_problems(task),
        *_quoting_problems(task),
        *_endpoint_problems(task),
        *_canary_problems(task),
        *_easy_way_problems(task),
        *_event_check_problems(task),
        *_ending_problems(task),
    )


def catalog_problems(tasks: Sequence[EvalTask]) -> tuple[str, ...]:
    """What is wrong with the catalog as a whole: names that repeat, and the problems of each task."""
    ids: list[str] = [task.id for task in tasks]
    repeated: list[str] = sorted({name for name in ids if ids.count(name) > 1})
    found: list[str] = [f"the task id {name!r} is used twice" for name in repeated]
    for task in tasks:
        found.extend(f"{task.id}: {problem}" for problem in task_problems(task))
    return tuple(found)
