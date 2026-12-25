"""Describe what you need (item 2684): what the fast model is shown, and how its answer is read into the bots it
recommends and the one-job bot it proposes."""

import json

import pytest

from dotagent.agent.template_catalogue import catalogue
from dotagent.agent.template_match import (
    MOST_PICKS,
    MOST_QUESTIONS,
    NEED_CHARS,
    QUESTION_CHARS,
    WHY_CHARS,
    match_question,
    match_system,
    read_match,
)
from dotagent.agent.templates import TEMPLATES, AgentTemplate
from dotagent.core.errors import ProviderProtocolError

GALLERY: tuple[AgentTemplate, ...] = (*TEMPLATES, *catalogue())
MODEL: str = "scripted:fast"


def _answer(picks: list[tuple[str, str]], name: str, questions: list[str]) -> str:
    return json.dumps(
        {"picks": [{"id": each, "why": why} for each, why in picks], "name": name, "questions": questions},
        ensure_ascii=False,
    )


def test_the_prompt_shows_every_bot_of_the_gallery_and_names_the_owners_language() -> None:
    system: str = match_system(GALLERY, "Turkish")
    for template in GALLERY:
        assert f"{template.id} | {template.name} | {template.role}" in system
    assert "in Turkish, the owner's language" in system
    assert "Never ask for a password" in system


def test_the_need_is_fenced_and_cut_to_its_length() -> None:
    question: str = match_question("  " + "x" * (NEED_CHARS + 50) + "  ", "abc")
    assert question.startswith("The need:\n<<NEED abc>>\n")
    assert question.endswith("\n<<end NEED abc>>")
    assert "x" * NEED_CHARS in question
    assert "x" * (NEED_CHARS + 1) not in question


def test_picks_keep_only_the_gallerys_ids_each_once_best_first_and_at_most_three() -> None:
    text: str = _answer(
        [
            ("competitor-watch", "Watches their pricing pages."),
            ("made-up-bot", "Does it all."),
            ("competitor-watch", "Again."),
            ("gbt-aeo-watch", "Tracks answer engines."),
            ("research-desk", "Checks the claims."),
            ("gbt-cited-brief", "A cited brief."),
        ],
        "Pricing watch",
        ["Which competitors?"],
    )
    match = read_match(text, GALLERY, MODEL)
    assert [pick.id for pick in match.picks] == ["competitor-watch", "gbt-aeo-watch", "research-desk"]
    assert len(match.picks) == MOST_PICKS
    assert match.picks[0].why == "Watches their pricing pages."
    assert match.model == MODEL


def test_an_answer_in_a_fence_or_with_words_after_it_is_read() -> None:
    """The fast model wrapped its JSON in a fence, and once wrote more after it (measured on 2026-12-05)."""
    body: str = _answer([("gbt-subscription-audit", "Abonelikleri tarar.")], "Abonelik Avcısı", ["Hangi hesap?"])
    for text in (f"```json\n{body}\n```", f"{body}\n\nI hope this helps {{the owner}}."):
        match = read_match(text, GALLERY, MODEL)
        assert [pick.id for pick in match.picks] == ["gbt-subscription-audit"]
        assert match.name == "Abonelik Avcısı"
        assert match.questions == ("Hangi hesap?",)


def test_questions_drop_blank_ones_keep_three_and_every_line_is_cut() -> None:
    long: str = "word " * 80
    text: str = _answer(
        [("agb-daily-brief", long)],
        "  Morning   brief  ",
        ["", "What time?", "  ", "Which inbox?", long, "Fourth?"],
    )
    match = read_match(text, GALLERY, MODEL)
    assert match.name == "Morning brief"
    assert match.questions[:2] == ("What time?", "Which inbox?")
    assert len(match.questions) == MOST_QUESTIONS
    assert len(match.questions[2]) == QUESTION_CHARS
    assert match.questions[2].endswith("…")
    assert len(match.picks[0].why) == WHY_CHARS


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Here are the bots: competitor-watch, research-desk.",
        '{"picks": [{"id": "competitor-watch", "why": "fits"}], "name": "Watch"}',
        '{"picks": [{"id": "competitor-watch"}], "name": "Watch", "questions": []}',
        '{"picks": [{"id": "competitor-watch", "why": "fits"}',
    ],
)
def test_an_answer_that_is_not_the_asked_json_is_an_error(text: str) -> None:
    with pytest.raises(ProviderProtocolError) as raised:
        read_match(text, GALLERY, MODEL)
    assert raised.value.context["model"] == MODEL
