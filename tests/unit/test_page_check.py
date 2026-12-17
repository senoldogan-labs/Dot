"""The pure parts of the judge's checks before a model call: the state and the questions about the page after an
action, the numbers read back and their line, and the state a claim of a goal is judged on."""

import json

import httpx
import pytest

from dotagent.agent.judge import (
    CLAIM_QUESTION,
    EXPECTED_QUESTION,
    PAGE_QUESTIONS,
    PageCheck,
    PageFacts,
    claim_state,
    page_check,
    page_state,
    render_page_check,
)
from dotagent.config import load_default_config
from dotagent.core.types import JsonObject
from dotagent.llm import decisions
from dotagent.llm.decisions import DecisionsClient


def test_the_page_after_an_action_is_judged_without_its_query_and_with_what_was_expected() -> None:
    facts: PageFacts = PageFacts(
        url="https://x.com/home?session=abc#top",
        title="Home / X",
        text="Your reply was posted. Reply by @dot: uv locks per platform.",
        expected="the reply shows under the post",
    )
    assert page_state(facts) == {
        "page": {
            "url": "https://x.com/home",
            "title": "Home / X",
            "text": "Your reply was posted. Reply by @dot: uv locks per platform.",
        },
        "expected": "the reply shows under the post",
    }
    assert [question.id for question in (EXPECTED_QUESTION, *PAGE_QUESTIONS)] == [
        "expected",
        "login_wall",
        "captcha",
        "error_page",
    ]
    assert all("`page`" in question.instructions for question in PAGE_QUESTIONS)
    assert "`expected`" in EXPECTED_QUESTION.instructions


def test_the_numbers_read_back_make_the_line_above_the_result() -> None:
    check: PageCheck = page_check({"expected": 0.91, "login_wall": 0.03, "captcha": 0.01, "error_page": 0.05})
    assert check == PageCheck(expected=0.91, login_wall=0.03, captcha=0.01, error_page=0.05)
    assert render_page_check(check) == (
        "Typed check of the page after the steps: what you expected shows 0.91; login wall 0.03, CAPTCHA 0.01, error "
        "page 0.05."
    )


def test_a_claim_of_a_goal_is_judged_on_what_the_goal_checker_reads() -> None:
    assert claim_state("Goal", "1. step", "targets", "digest", "facts", "I did it.") == {
        "goal": "Goal",
        "plan": "1. step",
        "targets": "targets",
        "ledger": "digest",
        "session_facts": "facts",
        "claim": "I did it.",
    }


async def test_the_session_facts_of_a_claim_reach_the_request_input_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Production's claim state always sends the session facts (item 3191): they reach the judge service inside the
    request ``input`` JSON text exactly as rendered, so a claim is judged on the record the run kept."""
    sent: list[JsonObject] = []

    async def post_json(client: object, url: str, headers: object, payload: JsonObject, *rest: object) -> JsonObject:
        sent.append(payload)
        return {"answers": {CLAIM_QUESTION.id: {"type": "noul", "noul": 0.9, "confidence": 0.9}}}

    monkeypatch.setattr(decisions, "post_json", post_json)
    monkeypatch.setattr(decisions, "build_client", lambda *args: httpx.AsyncClient(trust_env=False))
    facts: str = (
        "The record: each successful call of the run, newest last, with its id (cite these ids in evidence):\n"
        "- E1: browser_open https://x.com/dot_example: dot_example (@dot_example) on X … 512 Followers"
    )
    state: JsonObject = claim_state("Goal", "1. step", "targets", "digest", facts, "I did it.")
    client: DecisionsClient = DecisionsClient(load_default_config().judge, "key")
    try:
        assert await client.nouls(state, (CLAIM_QUESTION,)) == {CLAIM_QUESTION.id: 0.9}
    finally:
        await client.aclose()
    assert len(sent) == 1
    assert json.loads(str(sent[0]["input"])) == state
    assert json.loads(str(sent[0]["input"]))["session_facts"] == facts
