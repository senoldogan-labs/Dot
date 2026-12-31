"""Checking the end of a run against what the harness observed, not against what the model says it did.

The loop keeps :class:`RunFacts` from the outcomes of the tool calls, never from a model: the files the file tools
wrote, the failed calls that no later success of the same tool and target followed, the failed calls that one did
follow, the newest commands that test, build or lint, and the paths and addresses that successful calls named. The goal
check reads them next to its digest; the lessons of a run (:mod:`dotagent.agent.lessons`) start from its failures.
:func:`answer_paths` and :func:`missing_paths` find the paths a final answer names that do not exist and that no
successful call named; with ``[agent] verify_answer_paths`` such an answer is sent back once. Every function here is
pure except :func:`missing_paths` and :func:`checked_facts`, which read the file system.
"""

import os
import re
from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import JsonValue

from dotagent.agent.continuity import identifiers
from dotagent.agent.executor import ToolOutcome
from dotagent.agent.human_checks import CAPTCHA_TOOL
from dotagent.agent.page_script import reads
from dotagent.core.outcomes import StepTally, tally_unverified
from dotagent.core.text import redact_secrets
from dotagent.core.types import FrozenModel
from dotagent.policy.paths import expand_path
from dotagent.policy.types import ActionInfo
from dotagent.tools.base import ToolResult
from dotagent.tools.cards import SHOW_CARDS_TOOL
from dotagent.tools.images import GENERATE_IMAGE_TOOL
from dotagent.tools.meta import ASK_USER_TOOL, NOTIFY_TOOL
from dotagent.tools.pages import SHOW_PAGE_TOOL
from dotagent.tools.scope import SCOPE_ADD_TOOL
from dotagent.tools.team import CREATE_AGENT_TOOL, CREATE_TEAM_TOOL

_FAILURES_KEPT: int = 10
# The entries of the record the goal check reads and cites (item 2097): the newest calls of the run.
_EVIDENCE_KEPT: int = 40
# The open acts kept (item 2096): far more than a run leaves open, so none is lost from the end's check.
_OPEN_KEPT: int = 60
_CHECKS_KEPT: int = 6
_WRITTEN_KEPT: int = 30
_NAMED_KEPT: int = 300
_TARGET_CHARS: int = 160
_RESULT_CHARS: int = 200
_NAMES_SHOWN: int = 12
# A path may go on past a space ("~/Library/Application Support"): this many more words are tried.
_SPACED_WORDS: int = 4
_PATH_STARTS: tuple[str, ...] = ("/", "~")
_ADDRESS_STARTS: tuple[str, ...] = ("http://", "https://")
_TRAILING_PUNCTUATION: str = ".,;:!?"

# Shell commands that test, build or lint: their outcome tells whether the work holds. The tool's name stands where a
# command does (after a space, a path or a separator), so "cat pytest.ini" is not one.
_CHECK_COMMAND: re.Pattern[str] = re.compile(
    r"(?:^|[\s;&|(/])"
    r"(?:pytest|unittest|tox|nox|ruff|mypy|pyright|flake8|pylint|tsc|eslint|biome|jest|vitest|mocha|rspec|phpunit"
    r"|xcodebuild|gradlew?|mvn|make|cmake|ninja"
    r"|(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?(?:test|build|lint|check|typecheck)"
    r"|(?:cargo|go|swift|dotnet|deno)\s+(?:test|build|check|clippy|vet|lint))"
    r"(?=[\s;&|):]|$)"
)
# Where a command of a line starts (item 2096): the line's start or a separator, then what only wraps the command
# (variables set for it, a runner that starts it), so that the tool's name is the program the line runs, not an
# argument of another ("pip install pytest", "ls test_calc.py", "echo make" run no check).
_COMMAND_START: str = (
    r"(?:^|&&|\|\||[;|(])\s*(?:\w+=\S*\s+)*"
    r"(?:(?:sudo|env|time|uv\s+run|npx|bunx|pnpm\s+exec|poetry\s+run|python3?\s+-m)\s+)*"
)
# A check that runs as the command of a line (item 2096), the one kind of check that shows a file the run wrote held.
_CHECK_RUN: re.Pattern[str] = re.compile(
    _COMMAND_START
    + r"(?:\./)?(?:pytest|unittest|tox|nox|ruff|mypy|pyright|flake8|pylint|tsc|eslint|biome|jest|vitest|mocha|rspec"
    r"|phpunit|xcodebuild|gradlew?|mvn|make|cmake|ninja"
    r"|(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?(?:test|build|lint|check|typecheck)"
    r"|(?:cargo|go|swift|dotnet|deno)\s+(?:test|build|check|clippy|vet|lint))"
    r"(?=[\s;&|):]|$)"
)
# A test file run by its name as the command of a line (``python3 test_calc.py``, ``node app.test.js``, item 2096).
_TEST_RUN: re.Pattern[str] = re.compile(
    _COMMAND_START + r"(?:python3?|node|bun|deno\s+run|ruby|sh|bash|php)\s+(?:\S+/)?"
    r"(?:test_[\w.\-]+\.\w+|[\w.\-]+_test\.\w+|[\w.\-]+\.(?:test|spec)\.\w+)(?=[\s;&|):]|$)"
)
# The separators of the commands of a line, and a variable set for a command (``FOO=1 cat a.md``).
_SEGMENT: re.Pattern[str] = re.compile(r"&&|\|\||[;|()]")
_ASSIGNMENT: re.Pattern[str] = re.compile(r"\w+=\S*")
# Programs that name a file without looking at what it holds (item 2096, the pre-push review): a listing, a test of
# its kind or its being there, a move, a copy, a removal, a change of its mode, an echo of its name.
_NOT_A_LOOK: frozenset[str] = frozenset(
    {
        "ls",
        "stat",
        "test",
        "[",
        "file",
        "du",
        "touch",
        "rm",
        "mv",
        "cp",
        "ln",
        "chmod",
        "chown",
        "mkdir",
        "echo",
        "printf",
    }
)
# What only wraps the program of a command (the pre-push review): the same wrappers _COMMAND_START strips.
_WRAPPERS: frozenset[str] = frozenset({"sudo", "env", "time", "npx", "bunx"})
_WRAPPER_PAIRS: frozenset[tuple[str, str]] = frozenset(
    {("uv", "run"), ("pnpm", "exec"), ("poetry", "run"), ("python", "-m"), ("python3", "-m")}
)
# The writes whose result shows the model what they wrote (item 2166): ``generate_image`` returns the picture it saved.
_SHOWN_WRITES: frozenset[str] = frozenset({GENERATE_IMAGE_TOOL})
# The meta calls that do the work a goal can ask for (item 2437): what reaches the owner (a notification, cards, a
# page) or lasts for the owner beyond the run (an agent, a team, a scope).
# Their success is an entry of the record the goal check cites; the bookkeeping of a run (finish, its plan, a tool
# group, a proof check) is no work done. A question is counted separately, only when the tool reports one shown.
_WORK_META: frozenset[str] = frozenset(
    {
        NOTIFY_TOOL,
        SHOW_CARDS_TOOL,
        SHOW_PAGE_TOOL,
        CREATE_AGENT_TOOL,
        CREATE_TEAM_TOOL,
        SCOPE_ADD_TOOL,
    }
)
_SPACED_WORD: re.Pattern[str] = re.compile(r" [\w.@+\-]+(?:/[\w.@+\-]+)*")


class CallFact(FrozenModel):
    """One tool call that ran: ``target`` is what it acted on (a file, a command, an address), ``result`` the start of
    what it returned."""

    tool: str
    target: str
    ok: bool
    result: str


# What an act that only a later look can prove acted on (item 2096): a file the file tools wrote, a page a run typed
# into or clicked on, the screen a run typed into or clicked on.
type OpenActKind = Literal["file", "page", "screen"]


class OpenAct(FrozenModel):
    """An act of the run that no later call of it has been seen to hold yet (item 2096): ``tool`` made it and
    ``target`` is what it acted on (the file's path, the page's address, the screen's window or point)."""

    kind: OpenActKind
    tool: str
    target: str


class EvidenceItem(FrozenModel):
    """A successful call of the run as its record holds it (item 2097): ``tool`` made it, ``kind`` is the kind the
    policy gave it, ``target`` what it acted on and ``result`` the first and the last line of what it returned."""

    tool: str
    kind: str
    target: str
    result: str


class RunFacts(FrozenModel):
    """What the harness observed of a run's work, newest last. ``failures`` are the failed calls that no later success
    of the same tool and target followed, ``resolved`` the failed calls that one did follow (the run found how to make
    them work), ``checks`` the commands that test, build or lint (one that runs again replaces its entry), ``written``
    the files the file tools wrote or edited, ``named`` the paths and addresses that successful calls named, and
    ``open_acts`` the acts no later call has been seen to hold yet (:func:`open_after`, item 2096) and ``evidence``
    the newest successful calls, which the goal check cites by id (:func:`record_ids`, item 2097)."""

    written: tuple[str, ...]
    failures: tuple[CallFact, ...]
    resolved: tuple[CallFact, ...]
    checks: tuple[CallFact, ...]
    named: tuple[str, ...]
    open_acts: tuple[OpenAct, ...] = ()
    evidence: tuple[EvidenceItem, ...] = ()


class NamedPath(FrozenModel):
    """A path a final answer names. ``readings`` are the ways to read it, ``name`` first; a longer reading goes on past
    a space, as "~/Library/Application Support/Dot" does."""

    name: str
    readings: tuple[str, ...]


def new_facts() -> RunFacts:
    return RunFacts(written=(), failures=(), resolved=(), checks=(), named=(), open_acts=(), evidence=())


def _flat(text: str, limit: int) -> str:
    """``text`` on one line and at most ``limit`` characters, secrets masked before the cut, which could leave a part
    of a secret too short to be recognised."""
    flat: str = " ".join(redact_secrets(text).split())
    return flat if len(flat) <= limit else f"{flat[: limit - 1]}…"


def shown_target(target: str) -> str:
    """How a call's target is shown to a model (the goal check, the lessons): on one line, its secrets masked, cut in
    the middle at :data:`_TARGET_CHARS`, so that a long path in front (an interpreter in a deep folder, a long
    address) keeps what the target ends with: a command's own words, a file's name."""
    flat: str = " ".join(redact_secrets(target).split())
    if len(flat) <= _TARGET_CHARS:
        return flat
    head: int = (_TARGET_CHARS - 1) // 2
    return f"{flat[:head]}…{flat[-(_TARGET_CHARS - 1 - head) :]}"


def _whole(text: str) -> str:
    """``text`` on one line, its secrets masked."""
    return " ".join(redact_secrets(text).split())


def _first_line(text: str) -> str:
    lines: list[str] = [line for line in text.splitlines() if line.strip()]
    return _flat(lines[0], _RESULT_CHARS) if lines else ""


def _ends(text: str) -> str:
    """The first and the last line of a result: for a shell command its exit status and, for most checkers, the
    tally."""
    lines: list[str] = [line for line in text.splitlines() if line.strip()]
    if len(lines) < 2:
        return _first_line(text)
    return _flat(f"{lines[0]} … {lines[-1]}", _RESULT_CHARS)


def _strings(value: JsonValue) -> list[str]:
    """Every string in a tool call's arguments."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [text for item in value for text in _strings(item)]
    if isinstance(value, dict):
        return [text for item in value.values() for text in _strings(item)]
    return []


def _named_by(outcome: ToolOutcome, action: ActionInfo) -> list[str]:
    """The paths and addresses a call named: those in its arguments, and the file a file tool acted on, whose name
    may hold spaces."""
    found: list[str] = sorted(identifiers("\n".join(_strings(outcome.call.arguments))))
    return [*found, action.target] if action.kind in ("read", "write") else found


def _with_newest(kept: tuple[str, ...], new: Sequence[str]) -> tuple[str, ...]:
    """``kept`` followed by ``new``, each value once, at its newest place."""
    fresh: set[str] = set(new)
    return tuple(dict.fromkeys([*(value for value in kept if value not in fresh), *new]))


def is_check(command: str) -> bool:
    """Whether a command line tests, builds or lints, as the facts list it: a known tool's name where a command
    stands, or a test file run by its name."""
    return _CHECK_COMMAND.search(command) is not None or _TEST_RUN.search(command) is not None


def runs_check(command: str) -> bool:
    """Whether a command line runs a check as one of its commands (item 2096): a known tool, or a test file by its name,
    as the program a command of the line starts, never as an argument of another."""
    return _CHECK_RUN.search(command) is not None or _TEST_RUN.search(command) is not None


# The tools that run a script in a page (item 2275). A script that only reads returns the page as it stands, the
# look itself; whether it only reads is read from its text by a list of what reads (:mod:`dotagent.agent.page_script`),
# so what the list does not name is an act. The policy does not read a script this way: whatever its text, a script is
# a step of medium risk the owner's rules judge (``tools/browser.py``); this reads only whether a call that ran left
# an act to prove.
_EVAL_TOOLS: frozenset[str] = frozenset({"browser_eval", "safari_eval"})


def script_reads(action: ActionInfo) -> bool:
    """Whether a call classified as ``action`` is a script in the page that only reads it (item 2275): a script tool's
    call whose script (``action.body``, its whole text) does nothing but what reads
    (:func:`dotagent.agent.page_script.reads`). Its value is the page as it stands, so it leaves no act open and is the
    look at the acts open on its site. Before, every script was an act left to prove: all of the 15 runs that ended not
    verified to 2026-11-30 had an act open at their end, and 7 of them have none once a script that reads is a
    look."""
    return action.tool in _EVAL_TOOLS and reads(action.body)


def _site(target: str) -> str:
    """The site of a page's address (its host), or the target itself when it is not an address: a look at a page
    is a look at what an act on its site did, after a click that led on to another page of it."""
    if target.startswith(_ADDRESS_STARTS):
        return urlsplit(target).netloc.lower()
    return target


def _program(segment: str) -> str:
    """The program a command of a line starts, by its name: its first word past the variables set for it and what
    only wraps it (``sudo``, ``env``, ``uv run``, ``python3 -m``), as :data:`_COMMAND_START` reads a check's."""
    words: list[str] = [word for word in segment.split() if _ASSIGNMENT.fullmatch(word) is None]
    while words:
        if words[0] in _WRAPPERS:
            words = words[1:]
        elif len(words) > 1 and (words[0], words[1]) in _WRAPPER_PAIRS:
            words = words[2:]
        else:
            break
    return os.path.basename(words[0]) if words else ""


def _names_file(command: str, path: str) -> bool:
    """Whether a command of the line looks at the file at ``path`` by naming it: its whole path, or its name, as a
    word of a command whose program reads what it is given. A command that only lists, tests or moves files (``ls``,
    ``stat``, ``mv``) names a file without looking at what it holds, so it is no look (the pre-push review). The file
    run as the program of a command (``./hello.sh``) is looked at by running it."""
    name: str = os.path.basename(path)
    if name == "":
        return False
    whole: re.Pattern[str] = re.compile(rf"(?<![\w.\-/]){re.escape(path)}(?![\w.\-/])")
    named: re.Pattern[str] = re.compile(rf"(?<![\w.\-/]){re.escape(name)}(?![\w.\-/])")
    return any(
        _program(segment) == name
        or (
            _program(segment) not in _NOT_A_LOOK
            and (whole.search(segment) is not None or named.search(segment) is not None)
        )
        for segment in _SEGMENT.split(command)
    )


def _act_held(tally: StepTally | None) -> bool:
    """Whether an act call's own tally (item 1744) says every step of it was seen to hold: no tally says nothing."""
    return tally is not None and not tally_unverified(tally)


def _shows_lines_of(output: str, path: str) -> bool:
    """Whether a command's output shows lines of the file at ``path`` as a search prints them (``src/a.py:3: ...``):
    its name followed by a colon. A listing of names (``ls``) shows that a file is there, not what it holds."""
    name: str = os.path.basename(path)
    return name != "" and re.search(rf"(?<![\w.\-]){re.escape(name)}:", output) is not None


def _looks_at_screen(action: ActionInfo, result: ToolResult) -> bool:
    """The desktop's own tools look at the screen; a read of the Mail app (item 4462) looks into an application, whose
    window it says nothing of."""
    looked: bool = action.kind == "desktop_observe" and action.tool.startswith("desktop_")
    return looked or (action.kind == "desktop_input" and _act_held(result.tally))


def _closes(act: OpenAct, action: ActionInfo, tool: str, result: ToolResult, check_passed: bool) -> bool:
    """Whether a successful call of ``tool`` classified as ``action``, which returned ``result``, is the look that shows
    ``act`` held: a read of the file, a write of it that its tool read back (item 2568), a command that names it or
    prints lines of it, a check that ran as a command and passed; a read of a page of the same site, a script there
    that only reads (:func:`script_reads`), or a later act there whose own tally saw each step hold; a look at the
    screen, or such an act on it."""
    match act.kind:
        case "file":
            same_file: bool = os.path.normpath(action.target) == os.path.normpath(act.target)
            return (
                (action.kind == "read" and same_file)
                # A write that read its file back (item 2568) saw what the file now holds.
                or (action.kind == "write" and result.read_back and same_file)
                or (
                    action.kind == "shell"
                    and (_names_file(action.target, act.target) or _shows_lines_of(result.text, act.target))
                )
                or check_passed
            )
        case "page":
            # Only a look at the same site: a read of another site's page says nothing of what this act did.
            same_site: bool = _site(_whole(action.target)) == _site(act.target)
            return same_site and (
                action.kind == "browser_read"
                or script_reads(action)
                or (action.kind in ("browser_input", "browser_click") and _act_held(result.tally))
            )
        case "screen":
            return _looks_at_screen(action, result)


def _opened(action: ActionInfo, tool: str, result: ToolResult) -> OpenAct | None:
    """The act a successful call classified as ``action``, which returned ``result``, leaves open, or ``None``: one its
    own record proves (a command, a message sent, a value fetched, an act whose tally says each step held, a press on a
    human check, a write its tool read back and found held, a picture its tool showed the model as it wrote it, a script
    in the page that only read it) leaves none."""
    tally: StepTally | None = result.tally
    if (
        action.kind == "write"
        and not result.read_back
        and "self_change" not in action.flags
        and tool not in _SHOWN_WRITES
    ):
        # A change of Dot's own files (a theme, its settings) is its tool's own record: what holds them is sealed from
        # the run's reads, and Dot applies it as it writes it. So is a picture its tool shows the model as it writes it
        # (``_SHOWN_WRITES``): a read would show the same picture. So is a write whose tool read the file back and
        # found the bytes it wrote (``read_back``, item 2568): the bytes landed; whether they are right is the goal
        # check's to judge, as it was after a read.
        return OpenAct(kind="file", tool=tool, target=action.target)
    if tool == CAPTCHA_TOOL:
        # A press on a human check says in its answer whether the check stands; one left to the owner (item 4080) leaves
        # a page the run was told not to open again.
        return None
    if action.kind in ("browser_input", "browser_click") and not _act_held(tally) and not script_reads(action):
        return OpenAct(kind="page", tool=tool, target=_whole(action.target))
    if action.kind == "desktop_input" and not _act_held(tally):
        return OpenAct(kind="screen", tool=tool, target=_whole(action.target))
    return None


def open_after(acts: tuple[OpenAct, ...], action: ActionInfo, tool: str, result: ToolResult) -> tuple[OpenAct, ...]:
    """The acts still open after a call classified as ``action`` ended (item 2096). A failed call proves nothing and
    opens nothing, but a write whose read-back failed leaves its file act open, as the file changed (item 2568); a
    successful one closes the open acts it looks at (:func:`_closes`) and opens the act it made, when only a later look
    can prove that act (:func:`_opened`). The same act made again stays open once, at its newest place."""
    if result.is_error:
        # A failed call proves nothing; a write whose read-back failed changed its file all the same, so its act is
        # open until a later look (item 2568).
        if result.unheld_write and action.kind == "write":
            unheld: OpenAct = OpenAct(kind="file", tool=tool, target=action.target)
            return tuple([*(act for act in acts if act != unheld), unheld][-_OPEN_KEPT:])
        return acts
    check_passed: bool = action.kind == "shell" and runs_check(action.target)
    kept: list[OpenAct] = [act for act in acts if not _closes(act, action, tool, result, check_passed)]
    made: OpenAct | None = _opened(action, tool, result)
    if made is not None:
        kept = [*(act for act in kept if act != made), made]
    return tuple(kept[-_OPEN_KEPT:])


def _with_meta_outcome(facts: RunFacts, outcome: ToolOutcome, action: ActionInfo) -> RunFacts:
    """The facts after a meta call (item 2437): a successful call of :data:`_WORK_META` is an entry of the record, by
    its summary (what it showed, posted or made), as its target is empty or only a word; it names, writes and opens
    nothing the other facts keep. A question adds evidence when it was actually left or answered, not when a call
    did not ask. Any other meta call, and one that failed, adds nothing."""
    asked: bool = outcome.call.name == ASK_USER_TOOL and outcome.result.owner_question_shown
    # By the tool's name, or by the name its action is judged under (``scope`` is ``scope_add`` when it adds).
    works: bool = outcome.call.name in _WORK_META or action.tool in _WORK_META
    if outcome.result.is_error or not (works or asked):
        return facts
    entry: EvidenceItem = EvidenceItem(
        tool=outcome.call.name, kind=action.kind, target=_whole(action.summary), result=_ends(outcome.result.text)
    )
    return facts.model_copy(update={"evidence": (*facts.evidence, entry)[-_EVIDENCE_KEPT:]})


def _with_outcome(facts: RunFacts, outcome: ToolOutcome) -> RunFacts:
    action: ActionInfo | None = outcome.action
    if action is None:
        return facts
    if outcome.refused and not outcome.result.is_error:
        # A step the owner did themselves when a rule handed it to them (item 481): its result is no error, yet the run
        # neither did it nor failed at it, so it writes, opens and proves nothing of the run's (item 2166).
        return facts
    if action.kind == "meta":
        return _with_meta_outcome(facts, outcome, action)
    succeeded: bool = not outcome.result.is_error
    tool: str = outcome.call.name
    # The whole target names the call: two long ones that start alike are two calls (the outside audit of 2026-10-17,
    # R5); it is cut where it is shown.
    target: str = _whole(action.target)
    failures: tuple[CallFact, ...] = tuple(
        fact for fact in facts.failures if (fact.tool, fact.target) != (tool, target)
    )
    earlier: CallFact | None = next(
        (fact for fact in facts.failures if (fact.tool, fact.target) == (tool, target)), None
    )
    resolved: tuple[CallFact, ...] = facts.resolved
    if not succeeded:
        failures = (*failures, CallFact(tool=tool, target=target, ok=False, result=_first_line(outcome.result.text)))
    elif earlier is not None:
        resolved = (*(fact for fact in resolved if (fact.tool, fact.target) != (tool, target)), earlier)
    checks: tuple[CallFact, ...] = facts.checks
    if action.kind == "shell" and is_check(action.target):
        checks = (
            *(fact for fact in checks if fact.target != target),
            CallFact(tool=tool, target=target, ok=succeeded, result=_ends(outcome.result.text)),
        )
    written: tuple[str, ...] = facts.written
    named: tuple[str, ...] = facts.named
    if succeeded:
        if action.kind == "write":
            written = _with_newest(written, [action.target])
        named = _with_newest(named, _named_by(outcome, action))
    return RunFacts(
        written=written[-_WRITTEN_KEPT:],
        failures=failures[-_FAILURES_KEPT:],
        resolved=resolved[-_FAILURES_KEPT:],
        checks=checks[-_CHECKS_KEPT:],
        named=named[-_NAMED_KEPT:],
        open_acts=open_after(facts.open_acts, action, tool, outcome.result),
        evidence=(
            (
                *facts.evidence,
                EvidenceItem(tool=tool, kind=action.kind, target=target, result=_ends(outcome.result.text)),
            )
            if succeeded
            else facts.evidence
        )[-_EVIDENCE_KEPT:],
    )


def with_outcomes(facts: RunFacts, outcomes: Sequence[ToolOutcome]) -> RunFacts:
    """The facts after the tool calls of one step ran. A call that never ran (an unknown tool, arguments that did not
    fit it) and a bookkeeping call (the plan, finish, turning on a tool group) add nothing; a meta call that did work
    (a notification shown) is an entry of the record (:func:`_with_meta_outcome`)."""
    current: RunFacts = facts
    for outcome in outcomes:
        current = _with_outcome(current, outcome)
    return current


def _readings(answer: str, name: str) -> tuple[str, ...]:
    readings: dict[str, None] = {name: None}
    start: int = answer.find(name)
    while start >= 0:
        end: int = start + len(name)
        longer: str = name
        for _ in range(_SPACED_WORDS):
            word: re.Match[str] | None = _SPACED_WORD.match(answer, end)
            if word is None:
                break
            longer += word.group()
            end = word.end()
            readings[longer.rstrip(_TRAILING_PUNCTUATION)] = None
        start = answer.find(name, start + 1)
    return tuple(readings)


def answer_paths(answer: str) -> tuple[NamedPath, ...]:
    """The paths ``answer`` names, sorted by name: those :func:`dotagent.agent.continuity.identifiers` finds, ``~``
    paths and absolute paths under the roots it knows (``/Users``, ``/tmp``, ``/private``, ``/var``, ``/opt``,
    ``/Applications`` and ``/Library``)."""
    names: list[str] = sorted(name for name in identifiers(answer) if name.startswith(_PATH_STARTS))
    return tuple(NamedPath(name=name, readings=_readings(answer, name)) for name in names)


def _goes_on(reading: str, readings: Sequence[str]) -> bool:
    """Whether a longer reading goes on from ``reading`` into folders past a space, its very next word holding a slash
    ("Projects Final/plan.md" after "Projects"), so that ``reading`` is only the start of the path the answer names. A
    slash further on ("~/Projects with src/main.py") is a word of the sentence, not of the path."""
    start: str = f"{reading} "
    return any(other.startswith(start) and "/" in other[len(start) :].split(" ", 1)[0] for other in readings)


def _found(reading: str, readings: Sequence[str], touched: set[Path], workspace: Path) -> bool:
    """Whether ``reading`` is there: a successful call of the run named it, or it exists, as a file or as a folder that
    no longer reading goes on from (a folder ``Projects`` says nothing of ``Projects Final/plan.md``)."""
    if "\0" in reading:
        return False
    path: Path = expand_path(reading, workspace)
    if path in touched:
        return True
    if os.path.isdir(path):
        return not _goes_on(reading, readings)
    return os.path.exists(path)


def missing_paths(paths: Sequence[NamedPath], named: Collection[str], workspace: Path) -> tuple[str, ...]:
    """The names of ``paths`` of which no reading is there (:func:`_found`): a file the run removed or moved, which a
    successful call of the run named, is not missing. A relative ``named`` value is resolved against ``workspace``.
    Reads the file system."""
    touched: set[Path] = {
        expand_path(value, workspace) for value in named if not value.startswith(_ADDRESS_STARTS) and "\0" not in value
    }
    return tuple(
        path.name
        for path in paths
        if not any(_found(reading, path.readings, touched, workspace) for reading in path.readings)
    )


def unopened_addresses(answer: str, named: Collection[str]) -> tuple[str, ...]:
    """The addresses ``answer`` names that no successful call of the run named, sorted."""
    opened: set[str] = {value.rstrip("/") for value in named if value.startswith(_ADDRESS_STARTS)}
    return tuple(
        sorted(
            address
            for address in identifiers(answer)
            if address.startswith(_ADDRESS_STARTS) and address.rstrip("/") not in opened
        )
    )


def _listed(values: Sequence[str]) -> list[str]:
    shown: list[str] = [f"- {value}" for value in values[:_NAMES_SHOWN]]
    more: int = len(values) - _NAMES_SHOWN
    return [*shown, f"- and {more} more"] if more > 0 else shown


def record_ids(facts: RunFacts) -> tuple[str, ...]:
    """The ids of the record's entries as :func:`render_facts` lists them (item 2097): ``E1`` the oldest kept."""
    return tuple(f"E{index}" for index in range(1, len(facts.evidence) + 1))


def evidence_lines(facts: RunFacts) -> list[str]:
    """The record's entries, a line each with its id, as the goal check reads and cites them (item 2097)."""
    return [
        f"- {key}: {item.tool} {shown_target(item.target)}: {item.result or 'no output'}"
        for key, item in zip(record_ids(facts), facts.evidence, strict=True)
    ]


def render_facts(facts: RunFacts, missing: Sequence[str], unopened: Sequence[str]) -> str:
    """The facts as the goal check reads them: every section, with "none" when it is empty. ``missing`` are the paths
    the final answer names that do not exist and that no successful call named, ``unopened`` the addresses it names
    that no call opened. The record's entries come first, with the ids a verdict cites (item 2097), and the acts no
    later call was seen to hold (item 2096)."""
    sections: tuple[tuple[str, list[str]], ...] = (
        (
            "The record: each successful call of the run, newest last, with its id (cite these ids in evidence)",
            evidence_lines(facts),
        ),
        ("Acts of the run that no later call was seen to hold", open_act_lines(facts.open_acts)),
        ("Files the file tools wrote or edited", _listed(facts.written)),
        (
            "Failed calls that no later success of the same tool and target followed",
            [f"- {fact.tool} {shown_target(fact.target)}: {fact.result}" for fact in facts.failures],
        ),
        (
            "Commands that test, build or lint, with their results",
            [
                f"- {shown_target(fact.target)}: {'succeeded' if fact.ok else 'failed'}, {fact.result}"
                for fact in facts.checks
            ],
        ),
        ("Paths the final answer names that do not exist and that no successful call named", _listed(missing)),
        ("Addresses the final answer names that no call of the run opened", _listed(unopened)),
    )
    return "\n\n".join(f"{title}:\n" + ("\n".join(lines) if lines else "none") for title, lines in sections)


def checked_facts(facts: RunFacts, answer: str, workspace: Path) -> str:
    """The facts as the goal check reads them next to ``answer`` (:func:`render_facts`), secrets masked. Reads the file
    system."""
    missing: tuple[str, ...] = missing_paths(answer_paths(answer), facts.named, workspace)
    return redact_secrets(render_facts(facts, missing, unopened_addresses(answer, facts.named)))


def paths_note(missing: Sequence[str]) -> str:
    """The note that sends a run back because its final answer names paths that do not exist."""
    listed: str = "\n".join(_listed(missing))
    return (
        "[system note] Your final answer names paths that do not exist, and no successful call of this run named "
        f"them:\n{listed}\nWhere the answer says that something is at one of these paths, that is not true yet: create "
        "it, or correct the answer to where it really is. If the answer names them on purpose (they were removed, or "
        "it reports them as missing), call finish again with the same answer."
    )


# How much of an answer an end not verified keeps before its mark (item 2096): below the 20,000 characters the run's
# end keeps (``agent.manager._RESULT_CHARS``), so the cut never takes the mark that says how it ended.
_UNVERIFIED_ANSWER_CHARS: int = 16_000
_ACT_WORDS: dict[OpenActKind, str] = {
    "file": "file written, not read back since",
    "page": "page acted on, not read since",
    "screen": "screen acted on, not looked at since",
}


def open_act_lines(acts: Sequence[OpenAct]) -> list[str]:
    """The open acts, a line each, as a model and the owner read them: what was acted on, by which tool, and what no
    later call did."""
    return _listed([f"{shown_target(act.target)} ({act.tool}: {_ACT_WORDS[act.kind]})" for act in acts])


def open_acts_note(acts: Sequence[OpenAct]) -> str:
    """The note that sends a run back once because it finished with success while acts of it are open (item 2096)."""
    listed: str = "\n".join(open_act_lines(acts))
    return (
        "[system note] You finished with success, but no call of this run has shown that these acts of it held:\n"
        f"{listed}\nA run ends done only on what its calls show, not on its words. Look at each one now: read the "
        "file back (or run the check that tests it), read the page after the click or the input, look at the screen "
        "after the input. Then finish with what the looks showed. If you finish again with any of them still not "
        "looked at, the run ends not verified, with your answer kept."
    )


def unverified_result(answer: str, acts: Sequence[OpenAct], mark: str) -> str:
    """The result of a run that ended not verified (item 2096): its answer, cut so the end keeps the mark, then
    ``mark`` and the acts no call of it was seen to hold."""
    kept: str = answer if len(answer) <= _UNVERIFIED_ANSWER_CHARS else f"{answer[:_UNVERIFIED_ANSWER_CHARS]}…"
    listed: str = "\n".join(open_act_lines(acts))
    return f"{kept}{mark}no call of the run showed that these acts held, so the run is not done:\n{listed}"
