"""The typed judge's pure parts: which clicks it is asked about, what its probabilities add to a click, how two
answers to the same question are read together, and that it asks with the google key (item 3191)."""

import asyncio
import time
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import pytest

from dotagent.agent.judge import (
    CLICK_QUESTIONS,
    SECOND_CLICK_QUESTIONS,
    ClaimJudgment,
    ClickFacts,
    ClickJudgment,
    JudgeService,
    NoulQuestion,
    SwitchedJudge,
    agreed_click_judgment,
    claim_refused,
    click_judgment,
    describe_claim,
)
from dotagent.browser.safety import unexplained_clicks
from dotagent.browser.types import Step
from dotagent.config import AppConfig, JudgeConfig, load_default_config, providers_by_key
from dotagent.core.errors import ConfigError
from dotagent.llm.provider_errors import classify_generic
from dotagent.policy.elements import Element

BOOST: Element = Element(role="button", name="Boost")


def test_only_clicks_on_controls_whose_names_no_pattern_knows_are_asked_about_each_once() -> None:
    steps: list[tuple[Step, Element | None]] = [
        (Step(action="click", ref="e1"), BOOST),
        (Step(action="double_click", ref="e1"), BOOST),
        (Step(action="click", ref="e2"), Element(role="button", name="Post")),
        (Step(action="click", ref="e3"), Element(role="heading", name="Follow the news")),
        (Step(action="hover", ref="e4"), Element(role="button", name="Follow")),
        (Step(action="check", ref="e5"), Element(role="checkbox", name="Notify my followers")),
        (Step(action="click_at", x=10, y=20), None),
    ]
    assert unexplained_clicks(steps) == (BOOST, Element(role="checkbox", name="Notify my followers"))


def test_a_probability_at_the_threshold_adds_its_reason_and_the_note_names_each_one_found() -> None:
    found: ClickJudgment = click_judgment(
        {"public_post": 0.93, "external_send": 0.12, "financial": 0.0, "destructive": 0.7}, 0.7
    )
    assert found == ClickJudgment(reasons=("post", "destructive"), note="judge: public_post 0.93, destructive 0.70")
    nothing: ClickJudgment = click_judgment(
        {"public_post": 0.69, "external_send": 0.2, "financial": 0.01, "destructive": 0.3}, 0.7
    )
    assert nothing == ClickJudgment(reasons=(), note="")


def test_a_second_opinion_that_disagrees_keeps_the_flag_and_says_so_while_an_agreed_no_adds_nothing() -> None:
    assert [question.id for question in SECOND_CLICK_QUESTIONS] == [question.id for question, _ in CLICK_QUESTIONS]
    first: dict[str, float] = {"public_post": 0.62, "external_send": 0.2, "financial": 0.0, "destructive": 0.8}
    second: dict[str, float] = {"public_post": 0.31, "external_send": 0.1, "financial": 0.0, "destructive": 0.9}
    assert agreed_click_judgment(first, second, 0.45) == ClickJudgment(
        reasons=("post", "destructive"), note="judge: public_post 0.62/0.31 (disagreed), destructive 0.80/0.90"
    )
    assert agreed_click_judgment(second, second, 0.45) == ClickJudgment(
        reasons=("destructive",), note="judge: destructive 0.90/0.90"
    )
    assert agreed_click_judgment({**first, "destructive": 0.1}, {**second, "destructive": 0.1}, 0.7) == ClickJudgment(
        reasons=(), note=""
    )


def test_a_claim_is_refused_only_when_every_answer_is_below_the_threshold() -> None:
    assert claim_refused(ClaimJudgment(probability=0.08, second=None), 0.15)
    assert claim_refused(ClaimJudgment(probability=0.08, second=0.11), 0.15)
    assert not claim_refused(ClaimJudgment(probability=0.08, second=0.31), 0.15)
    assert not claim_refused(ClaimJudgment(probability=0.4, second=0.05), 0.15)
    assert not claim_refused(ClaimJudgment(probability=None, second=None), 0.15)
    assert describe_claim(ClaimJudgment(probability=0.08, second=0.11)) == "0.08 and 0.11 on a second phrasing"
    assert describe_claim(ClaimJudgment(probability=0.08, second=None)) == "0.08"


class _Service:
    """A stand-in for the judge service: it counts the questions and answers each with a probability of 1."""

    def __init__(self) -> None:
        self.asked: int = 0

    async def nouls(self, state: object, questions: tuple[NoulQuestion, ...], run_id: str) -> dict[str, float]:
        self.asked += 1
        return {question.id: 1.0 for question in questions}

    async def retire(self) -> None:
        return None

    async def aclose(self) -> None:
        return None


async def test_the_switched_judge_answers_through_the_service_only_while_it_is_on() -> None:
    config: JudgeConfig = load_default_config().judge
    service: _Service = _Service()
    judge: SwitchedJudge = SwitchedJudge(cast(JudgeService, service), config, "none")
    facts: ClickFacts = ClickFacts(label="Boost", role="button", url="https://example.org/home")
    assert await judge.judge_click(facts, "run") == ClickJudgment(reasons=(), note="")
    assert service.asked == 0
    judge.set_provider("gemini")
    assert await judge.judge_click(facts, "run") != ClickJudgment(reasons=(), note="")
    assert service.asked == 1
    judge.set_provider("none")
    assert await judge.judge_claim({"claim": "done"}, "run") == ClaimJudgment(probability=None, second=None)
    assert service.asked == 1


def test_the_switched_judge_refuses_to_turn_on_without_the_service() -> None:
    judge: SwitchedJudge = SwitchedJudge(None, load_default_config().judge, "none")
    with pytest.raises(ConfigError):
        judge.set_provider("gemini")
    assert judge.provider == "none"
    with pytest.raises(ConfigError):
        SwitchedJudge(None, load_default_config().judge, "gemini")


def test_the_judge_asks_with_the_google_key_and_has_no_row_of_its_own() -> None:
    config: AppConfig = load_default_config()
    assert config.judge.api_key_env == "GOOGLE_API_KEY"
    by_key: dict[str, str] = providers_by_key(config, config.providers.custom)
    assert by_key["GOOGLE_API_KEY"] == "google"
    assert "typesafe" not in by_key.values()


def test_a_config_that_still_names_the_replaced_provider_says_what_to_write() -> None:
    judge: JudgeConfig = load_default_config().judge
    with pytest.raises(ValueError, match="typesafe was replaced by gemini"):
        JudgeConfig.model_validate({**judge.model_dump(), "provider": "typesafe"})


def test_changing_the_google_key_retires_the_connector_and_the_judge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3191: one key, one row; saving it retires both the google connector and the judge client."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from dotagent.server.context import ServerContext
    from dotagent.server.phones import PairedPhones
    from dotagent.server.routes_keys import keys_router

    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    runtime = MagicMock()
    runtime.config = load_default_config()
    runtime.router.custom = {}
    runtime.router.retire = AsyncMock()
    runtime.judge.retire = AsyncMock()
    ctx = ServerContext(
        runtime=runtime,
        manager=MagicMock(),
        scheduler=None,
        token="test-token",
        host="127.0.0.1",
        port=18767,
        started_at=0,
        stopping=asyncio.Event(),
    )
    app = FastAPI()
    app.include_router(keys_router(ctx, PairedPhones.load(tmp_path / "phones.json")))
    with TestClient(app) as client:
        saved = client.post("/api/keys/GOOGLE_API_KEY", json={"value": "not-a-real-google-key"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["provider"] == "google"
    runtime.router.retire.assert_awaited_once_with("google")
    runtime.judge.retire.assert_awaited_once_with()


async def test_the_judge_pauses_for_the_wait_the_provider_named() -> None:
    bus: MagicMock = MagicMock()
    bus.emit = AsyncMock()
    service: JudgeService = JudgeService(load_default_config().judge, 600.0, bus)
    before: float = time.time()
    await service._failed(classify_generic(429, None, 20.0, {}), "run", "state", 1)
    until: float = bus.emit.await_args.args[2]["until"]
    assert before + 20.0 <= until < before + 60.0 and service.unavailable()


async def test_a_model_not_in_the_plan_pauses_the_judge_with_no_timeline_note() -> None:
    bus: MagicMock = MagicMock()
    bus.emit = AsyncMock()
    service: JudgeService = JudgeService(load_default_config().judge, 600.0, bus)
    await service._failed(classify_generic(402, None, None, {}), "run", "state", 1)
    assert service.unavailable()
    bus.emit.assert_not_awaited()
