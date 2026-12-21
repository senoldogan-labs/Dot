"""A goal check's end keeps its cause: evidence, a wait on the owner, a provider's refusal, a malformed verdict and a
check that could not run are not one ending. The scripted model plays the reviewer. No model is called."""

import asyncio
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import get_args

import pytest

from dotagent.agent.executor import ToolOutcome
from dotagent.agent.goal_faults import goal_check_fault_note
from dotagent.agent.loop import RunOutcome, _agree_owner_wait, _finish_result, asked_owner_end
from dotagent.agent.review import GOAL_TOOL, GoalChecker, GoalRequest, goal_checker_for
from dotagent.config import load_default_config
from dotagent.core.errors import ProviderProtocolError, ProviderRateLimitError, ProviderRefusedError
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.calls import ModelCall
from dotagent.llm.router import ModelRouter
from dotagent.llm.types import ToolCall
from dotagent.store.db import Store
from dotagent.store.endings import CHECK_TROUBLE, GOAL_CHECK_MARK, Ending, classify_ending
from dotagent.store.models import RunRecord, ThreadRecord
from dotagent.tools.base import ok
from dotagent.tools.meta import FINISH_TOOL

_ANSWER: str = "The notes are in notes.txt."


def _marked(note: str) -> str:
    return f"{_ANSWER}{GOAL_CHECK_MARK}{note}"


def test_each_cause_of_a_goal_check_is_its_own_ending() -> None:
    """The note under the goal check's mark is the cause, and a stored older name still wins when the note is the
    check's own older wording."""
    assert classify_ending("failed", _marked("the evidence is not sufficient. the file was not read.")) == (
        "unmet_evidence"
    )
    assert (
        classify_ending("failed", _marked("the model provider refused the check (the review model declined)"))
        == "provider_refusal"
    )
    assert (
        classify_ending("failed", _marked("the reviewer returned malformed output (the arguments were not a verdict)"))
        == "malformed_verdict"
    )
    assert (
        classify_ending("failed", _marked("the check could not run (HTTP 429); this answer is not verified."))
        == "unavailable"
    )
    # A refusal whose words happen to say a step could not run stays the check's own no.
    assert (
        classify_ending("failed", _marked("the step could not run, so the goal is not reached")) == "goal_check_refused"
    )
    # A run stored before the typed names keeps the name it was given.
    assert (
        classify_ending(
            "failed",
            _marked("the check could not run (HTTP 429); this answer is not verified."),
            "goal_check_unavailable",
        )
        == "goal_check_unavailable"
    )


_REQUEST = GoalRequest(
    goal="Say what the notes are.",
    plan="",
    targets="",
    digest="",
    facts="The record: none",
    answer=_ANSWER,
    claimed_success=True,
    keep_going=False,
    owner_words=("Say what the notes are.",),
)


async def _ignore(call: ModelCall) -> None:
    return None


async def _checker(turns: tuple[ScriptedTurn, ...]) -> GoalChecker:
    router: ModelRouter = ModelRouter(load_default_config(), _ignore, {})
    await router.register("ollama", ScriptedProvider("ollama", turns))
    return goal_checker_for(router, "ollama:scripted", 30.0, "goal", "run_1")


async def test_the_scripted_reviewer_s_three_faults_are_three_causes() -> None:
    """A refusal, a verdict that is not one, and a provider that will not answer are not the same note."""
    refused = await _checker((ScriptedTurn(text="", calls=(), finish="refusal"),))
    with pytest.raises(ProviderRefusedError) as declined:
        await refused(_REQUEST)
    assert goal_check_fault_note(declined.value).startswith("the model provider refused the check")
    broken: ScriptedTurn = ScriptedTurn(
        text="", calls=(ScriptedCall(tool=GOAL_TOOL, arguments={"decision": "continue", "unproven_steps": []}),)
    )
    malformed = await _checker((broken, broken))
    with pytest.raises(ProviderProtocolError) as unreadable:
        await malformed(_REQUEST)
    assert goal_check_fault_note(unreadable.value).startswith("the reviewer returned malformed output")
    # A provider's broken wire (a body that is no JSON) is not the reviewer's answer: the check could not run (item
    # 2502's pre-push review).
    wire: ProviderProtocolError = ProviderProtocolError("the stream line is not JSON", {"model": "ollama:scripted"})
    assert goal_check_fault_note(wire).startswith("the check could not run")
    unavailable = await _checker((ScriptedTurn(text="", calls=(), fault="unavailable"),))
    with pytest.raises(ProviderRateLimitError) as silent:
        await unavailable(_REQUEST)
    note: str = goal_check_fault_note(silent.value)
    assert note.startswith("the check could not run")
    assert classify_ending("failed", _marked(note)) == "unavailable"


def test_a_finish_that_names_questions_keeps_the_claim_and_counts_them() -> None:
    ended: RunOutcome = _finish_result(
        ToolOutcome(
            call=ToolCall(
                id="c",
                name=FINISH_TOOL,
                arguments={"answer": _ANSWER, "success": True, "questions": [{"question": "Which domain?"}]},
            ),
            result=ok("Run finished; 1 question(s) left for the user."),
            seconds=0.0,
            action=None,
        )
    )
    assert ended.status == "done"
    assert ended.owner_questions == 1


@dataclass(frozen=True)
class _Runtime:
    store: Store


@dataclass(frozen=True)
class _Agent:
    run: RunRecord
    runtime: _Runtime
    cancel: asyncio.Event = field(default_factory=asyncio.Event)


async def test_a_claimed_success_with_a_pending_question_waits_and_one_with_no_card_does_not(tmp_path: Path) -> None:
    """The wait is the open question, not the success flag. A reached goal with no question named stays reached."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        thread: ThreadRecord = await store.create_thread("Notes", "ui")
        run: RunRecord = await store.create_run(
            thread.id, "Say the notes.", "task", "ollama:a", None, "ui", "medium", "standard", None, "ask", False,
            None, None,
        )  # fmt: skip
        agent: _Agent = _Agent(run=run, runtime=_Runtime(store=store))
        claimed: RunOutcome = RunOutcome(status="done", result=_ANSWER, needs="", owner_questions=1)
        reached: RunOutcome = RunOutcome(status="done", result=_ANSWER, needs="")
        assert await asked_owner_end(agent, claimed, True) is claimed  # type: ignore[arg-type]
        assert await asked_owner_end(agent, reached, True) is reached  # type: ignore[arg-type]
        await store.create_left_approval(run.id, "ask_user", "Which domain?", "question", {"question": "Which domain?"})
        waiting: RunOutcome = await asked_owner_end(agent, claimed, True)  # type: ignore[arg-type]
        assert waiting.status == "done"
        assert classify_ending(waiting.status, waiting.result) == "owner_wait"
        assert (waiting.pending_questions, waiting.pending_approvals) == (1, 0)
        # Item 2720: the wait is the open question, whether or not the finish named it: a reached goal with a question
        # of its task open waits too.
        asked: RunOutcome = await asked_owner_end(agent, reached, True)  # type: ignore[arg-type]
        assert classify_ending(asked.status, asked.result) == "owner_wait"
        # Goal mode: an accepted claim is not reached while the question is still open, and a refusal is.
        agreed: RunOutcome | object = await _agree_owner_wait(agent, reached)  # type: ignore[arg-type]
        assert isinstance(agreed, RunOutcome)
        assert classify_ending(agreed.status, agreed.result) == "owner_wait"
        refused: RunOutcome = RunOutcome(
            status="failed",
            result=_marked("the model provider refused the check (declined)"),
            needs="",
            owner_questions=1,
        )
        assert await _agree_owner_wait(agent, refused) is refused  # type: ignore[arg-type]
        # A check that found the evidence short stays failed with its cause: a pending question does not make it a
        # wait, which is done, so no check is loosened (item 2502's review).
        unmet: RunOutcome = RunOutcome(
            status="failed", result=_marked("the evidence is not sufficient. the file was not read."), needs=""
        )
        assert await _agree_owner_wait(agent, unmet) is unmet  # type: ignore[arg-type]
    finally:
        await store.close()


ROOT: Path = Path(__file__).resolve().parents[2]
_WEB_OUTCOME: Path = ROOT / "src" / "dotagent" / "server" / "static" / "js" / "runoutcome.js"
_WEB_MESSAGES: Path = ROOT / "src" / "dotagent" / "server" / "static" / "js" / "messages.js"
_WEB_WORDS: dict[str, Path] = {
    "en": ROOT / "src" / "dotagent" / "server" / "static" / "js" / "lang" / "en.js",
    "tr": ROOT / "src" / "dotagent" / "server" / "static" / "js" / "lang" / "tr.js",
}
_PHONE_MODELS: Path = ROOT / "ios" / "DotEngine" / "Sources" / "DotEngine" / "Contract" / "Models.swift"
_PHONE_CARD: Path = ROOT / "ios" / "Next" / "Components" / "RunEndCards.swift"
_PHONE_WORDS: Path = ROOT / "ios" / "Next" / "Resources" / "Localizable.xcstrings"
# The one cause of an end the goal check did not accept that is still told (item 2502), and the failed ends its own
# trouble made, which are not (item 2981): the name a check that could not run was stored under before is among them.
_CAUSES: frozenset[str] = frozenset({"unmet_evidence"})
_CHECK_TROUBLE: frozenset[str] = frozenset(
    {"unavailable", "goal_check_unavailable", "provider_refusal", "malformed_verdict"}
)
# The web's line of each cause (``runoutcome.js``).
_PHONE_CASE: dict[str, str] = {"unmet": "unmetEvidence"}


def _table(text: str, start: str) -> dict[str, str]:
    """The ``key: "value"`` lines of the table that ``start`` opens in ``text``, up to its closing brace."""
    body: str = text[text.index(start) + len(start) :].split("};", 1)[0]
    return dict(re.findall(r'^\s*(\w+): "([^"]+)",', body, re.MULTILINE))


def _word(path: Path, key: str) -> str:
    """The words of ``key`` in the web's catalogue at ``path``, its escapes read as JSON reads them."""
    found: re.Match[str] | None = re.search(
        rf'"{re.escape(key)}": "((?:[^"\\]|\\.)*)"', path.read_text(encoding="utf-8")
    )
    assert found is not None, f"{path} has no {key}"
    words: object = json.loads(f'"{found.group(1)}"')
    assert isinstance(words, str)
    return words


def test_the_web_and_the_phone_tell_the_same_causes_in_the_same_words() -> None:
    """The cause of an end the goal check did not accept that is told has its own line on the web and on the phone, and
    the phone's title of it is the web's line in English and Turkish; the check's own trouble is told by neither, and
    the daemon, the web and the phone name the same endings for it (item 2981)."""
    assert set(get_args(Ending.__value__)) >= _CAUSES | _CHECK_TROUBLE
    assert _CHECK_TROUBLE == CHECK_TROUBLE
    outcome: str = _WEB_OUTCOME.read_text(encoding="utf-8")
    web_trouble: re.Match[str] | None = re.search(r"const CHECK_TROUBLE = new Set\(\[([^\]]*)\]\)", outcome)
    assert web_trouble is not None
    assert set(re.findall(r'"(\w+)"', web_trouble.group(1))) == _CHECK_TROUBLE
    lines: dict[str, str] = _table(outcome, "const CAUSE_LINE = {")
    assert set(lines) == _CAUSES
    models: str = _PHONE_MODELS.read_text(encoding="utf-8")
    phone_trouble: re.Match[str] | None = re.search(r"let checkTroubleReasons: Set<String> = \[([^\]]*)\]", models)
    assert phone_trouble is not None
    assert set(re.findall(r'"(\w+)"', phone_trouble.group(1))) == _CHECK_TROUBLE
    assert 'public let unmetEvidence: String = "unmet_evidence"' in models
    alerts: dict[str, str] = _table(_WEB_MESSAGES.read_text(encoding="utf-8"), "const UNVERIFIED_ALERTS = {")
    assert not {"refused", "malformed", "unavailable"} & set(alerts)
    card: str = _PHONE_CARD.read_text(encoding="utf-8")
    phone_words: dict[str, dict[str, object]] = json.loads(_PHONE_WORDS.read_text(encoding="utf-8"))["strings"]
    for line in _PHONE_CASE:
        web: dict[str, str] = {language: _word(path, alerts[line]) for language, path in _WEB_WORDS.items()}
        found: re.Match[str] | None = re.search(
            r"if run\?\.endReason == unmetEvidence \{\s*return String\(localized: \"([^\"]+)\"", card
        )
        assert found is not None, line
        assert found.group(1) == web["en"]
        translated: object = phone_words[web["en"]]
        assert isinstance(translated, dict)
        assert translated["localizations"]["tr"]["stringUnit"]["value"] == web["tr"]
