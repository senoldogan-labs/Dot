"""The pure parts of judge_items: the batches a list goes in, the state and the questions of one request, the ranking
and its rendering, the arguments it refuses, and how the judge service's score answers and its failures are read."""

import pytest
from pydantic import ValidationError

from dotagent.agent.judge import request_error
from dotagent.core.errors import ProviderAuthError, ProviderHttpError, ProviderProtocolError
from dotagent.core.types import JsonObject
from dotagent.llm.decisions import ChoiceQuestion, ScoreAnswer, ScoreQuestion, _by_id, _choices, _scores
from dotagent.llm.provider_errors import classify_google
from dotagent.tools.judge_items import (
    Item,
    Judged,
    JudgeItemsArgs,
    batches,
    judged_scores,
    noul_questions,
    ranked,
    render,
    score_questions,
    state_of,
)

QUESTION: str = "Is this post about Python packaging?"
LEVELS: tuple[str, ...] = ("unrelated", "mentions packaging in passing", "about Python packaging")
ITEMS: tuple[Item, ...] = (
    Item(id="p1", text="uv 0.5 ships a lockfile format that replaces requirements.txt"),
    Item(id="p2", text="My cat learned to open the fridge"),
    Item(id="p-3", text="Why wheels beat sdists: a packaging story"),
)


def test_a_list_goes_in_batches_of_the_request_size_in_its_order() -> None:
    assert batches(ITEMS, 2) == ((ITEMS[0], ITEMS[1]), (ITEMS[2],))
    assert batches(ITEMS, 3) == (ITEMS,)
    assert batches((), 3) == ()


def test_one_request_holds_the_items_by_id_and_one_question_per_item_naming_its_path() -> None:
    assert state_of(ITEMS) == {
        "candidates": {
            "p1": "uv 0.5 ships a lockfile format that replaces requirements.txt",
            "p2": "My cat learned to open the fridge",
            "p-3": "Why wheels beat sdists: a packaging story",
        }
    }
    nouls = noul_questions(QUESTION, ITEMS)
    assert [question.id for question in nouls] == ["p1", "p2", "p-3"]
    assert nouls[2].instructions == f"About the candidate at `candidates.p-3`: {QUESTION}"
    scores = score_questions(QUESTION, ITEMS[:1], LEVELS)
    assert scores == (ScoreQuestion(id="p1", instructions=nouls[0].instructions, levels=LEVELS),)


def test_the_ranking_puts_the_highest_value_first_and_keeps_the_order_of_equals() -> None:
    judged: tuple[Judged, ...] = (
        Judged(id="a", value=0.2, level=None),
        Judged(id="b", value=0.9, level=None),
        Judged(id="c", value=0.2, level=None),
    )
    assert [item.id for item in ranked(judged)] == ["b", "a", "c"]


def test_score_answers_become_the_expected_level_and_the_likeliest_level() -> None:
    answers: dict[str, ScoreAnswer] = {
        "p1": ScoreAnswer(score=1.7, probabilities=(0.1, 0.1, 0.8), confidence=0.8),
        "p2": ScoreAnswer(score=0.3, probabilities=(0.7, 0.3, 0.0), confidence=0.7),
    }
    assert judged_scores(answers, LEVELS) == (
        Judged(id="p1", value=1.7, level="about Python packaging"),
        Judged(id="p2", value=0.3, level="unrelated"),
    )


def test_the_rendering_names_each_item_with_its_value_and_the_start_of_its_text() -> None:
    texts: dict[str, str] = {item.id: item.text for item in ITEMS}
    nouls: str = render(
        QUESTION,
        (Judged(id="p1", value=0.93, level=None), Judged(id="p2", value=0.04, level=None)),
        texts,
        (),
        1,
    )
    assert nouls == (
        f"2 items judged on “{QUESTION}” in 1 request; the probability of yes, the likeliest yes first:\n"
        "1. p1 0.93 — uv 0.5 ships a lockfile format that replaces requirements.t…\n"
        "2. p2 0.04 — My cat learned to open the fridge"
    )
    scores: str = render(QUESTION, (Judged(id="p-3", value=1.84, level="about Python packaging"),), texts, LEVELS, 2)
    assert scores == (
        f"1 items rated on “{QUESTION}” in 2 requests; the expected level (where 0 = unrelated, 1 = mentions "
        "packaging in passing, 2 = about Python packaging) and the likeliest level, the highest first:\n"
        "1. p-3 1.84 (about Python packaging) — Why wheels beat sdists: a packaging story"
    )


def test_the_arguments_refuse_one_level_repeated_ids_and_ids_with_other_characters() -> None:
    items: list[JsonObject] = [{"id": "a", "text": "x"}, {"id": "b", "text": "y"}]
    JudgeItemsArgs.model_validate({"question": QUESTION, "items": items})
    JudgeItemsArgs.model_validate({"question": QUESTION, "items": items, "levels": ["low", "high"]})
    with pytest.raises(ValidationError, match="at least 2"):
        JudgeItemsArgs.model_validate({"question": QUESTION, "items": items, "levels": ["only"]})
    with pytest.raises(ValidationError, match="ids repeat: a"):
        JudgeItemsArgs.model_validate({"question": QUESTION, "items": [*items, {"id": "a", "text": "z"}]})
    with pytest.raises(ValidationError, match="pattern"):
        JudgeItemsArgs.model_validate({"question": QUESTION, "items": [{"id": "a.b", "text": "x"}]})


def test_a_score_answer_is_read_as_the_reference_documents_it_and_anything_else_is_a_protocol_error() -> None:
    question: ScoreQuestion = ScoreQuestion(id="q", instructions="How formal?", levels=("casual", "formal"))
    reply: JsonObject = {
        "answers": {
            "q": {
                "type": "score",
                "score": 0.6,
                "confidence": 0.2,
                "legend": {"0": "casual", "1": "formal"},
                "probabilities": {"0": 0.4, "1": 0.6},
            }
        }
    }
    assert _scores(reply, (question,), "u") == {"q": ScoreAnswer(score=0.6, probabilities=(0.4, 0.6), confidence=0.2)}
    short: JsonObject = {
        "answers": {"q": {"type": "score", "score": 0.6, "confidence": 0.2, "probabilities": {"0": 1}}}
    }
    with pytest.raises(ProviderProtocolError, match="no score"):
        _scores(short, (question,), "u")
    with pytest.raises(ProviderProtocolError, match="no score"):
        _scores({"answers": {"q": {"type": "score", "score": 1.5}}}, (question,), "u")


@pytest.mark.parametrize(
    ("score", "probabilities"),
    [(1.0, {"0": 0.9, "1": 0.1}), (0.5, {"0": 0.9, "1": 0.9}), (0.0, {"0": 0.0, "1": 0.0})],
)
def test_a_score_its_own_probabilities_contradict_is_refused(score: float, probabilities: dict[str, float]) -> None:
    question: ScoreQuestion = ScoreQuestion(id="q", instructions="How formal?", levels=("casual", "formal"))
    answer: JsonObject = {"score": score, "confidence": 0.2, "probabilities": dict(probabilities)}
    with pytest.raises(ProviderProtocolError, match="contradicts its own probabilities"):
        _scores({"answers": {"q": answer}}, (question,), "u")


def test_a_choice_another_option_beats_is_refused_and_a_rounded_tie_is_not() -> None:
    question: ChoiceQuestion = ChoiceQuestion(id="q", instructions="Which?", options={"a": "A", "b": "B"})

    def reply(a: float, b: float) -> JsonObject:
        return {"answers": {"q": {"choice": "a", "confidence": 0.5, "probabilities": {"a": a, "b": b}}}}

    assert _choices(reply(0.495, 0.5), (question,), "u")["q"].choice == "a"
    for a, b in ((0.2, 0.8), (0.9, 0.9)):
        with pytest.raises(ProviderProtocolError, match="contradicts its own probabilities"):
            _choices(reply(a, b), (question,), "u")


def test_two_questions_with_one_id_are_not_sent_as_one() -> None:
    asked: list[tuple[str, JsonObject]] = [("a", {"type": "noul"}), ("b", {"type": "noul"})]
    assert _by_id(asked) == dict(asked)
    nameless: list[tuple[str, JsonObject]] = [("", {"type": "noul"})]
    for wrong in ([*asked, asked[0]], nameless):
        with pytest.raises(ValueError, match="an id of its own"):
            _by_id(wrong)


def test_a_rejected_request_and_a_malformed_answer_are_request_errors_and_an_outage_is_not() -> None:
    assert request_error(ProviderHttpError("provider answered HTTP 400", 400, {}))
    assert request_error(ProviderProtocolError("no score", {}))
    assert not request_error(ProviderHttpError("provider answered HTTP 500", 500, {}))
    assert not request_error(ProviderAuthError("provider answered HTTP 401", 401, {}))
    assert not request_error(TimeoutError())


def test_a_key_google_does_not_know_is_a_refused_key_and_any_other_400_a_request_error() -> None:
    """Found by the pre-push review of item 3191: Google answers a wrong key with HTTP 400 (measured: reason
    ``API_KEY_INVALID``), so every judged click failed as a request error and the judge never paused."""
    bad_key: JsonObject = {
        "response_body": '{"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.", '
        '"status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}]}}'
    }
    refused = classify_google(400, None, None, bad_key)
    assert isinstance(refused, ProviderAuthError) and not request_error(refused)
    rejected = classify_google(400, None, None, {"response_body": '{"error": {"status": "INVALID_ARGUMENT"}}'})
    assert type(rejected) is ProviderHttpError and request_error(rejected)
    assert isinstance(classify_google(401, None, None, {}), ProviderAuthError)
