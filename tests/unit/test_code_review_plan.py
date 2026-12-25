"""The plan of the pre-push review (item 1663): which models it tries, in order, for a change of a size and its
paths, read from `[code_review]` and REVIEW.md."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from dotagent.code_review import (
    ReviewPlan,
    human_paths,
    plan_is_spent,
    plan_text,
    review_plan,
    touches_human_path,
)
from dotagent.config import CodeReviewConfig, load_default_config

_GUIDE: Path = Path(__file__).resolve().parents[2] / "REVIEW.md"


def _config(small_model: str) -> CodeReviewConfig:
    return CodeReviewConfig(
        model="claude_code:opus",
        effort="medium",
        fallback=["opencode_go:deepseek-v4.1-flash", "openrouter:z-ai/glm-5"],
        fallback_effort="high",
        high_risk=[],
        small_model=small_model,
        small_max_lines=150,
        max_minutes=15,
    )


def test_the_defaults_keep_the_review_on_opus_then_deepseek() -> None:
    plan: ReviewPlan = review_plan(load_default_config().code_review, 10, False, False)
    assert plan_text(plan) == (
        "size full\nlimit 900\nroute default\nwhy the review model, then the fallbacks\n"
        "try claude_code:opus medium\ntry opencode_go:deepseek-v4.1-flash high\n"
    )


def test_a_spent_plan_window_sends_the_review_to_the_second_model_first() -> None:
    """Item 1954: the plan's five-hour window ran out six times in a week, and the reviews were 28.6 % of its use."""
    plan: ReviewPlan = review_plan(_config(""), 400, False, True)
    assert plan.route == "plan_spent" and plan.tries[0].model == "opencode_go:deepseek-v4.1-flash"
    assert [one.model for one in plan.tries].count("claude_code:opus") == 1


@pytest.mark.parametrize(
    ("status", "utilization", "resets_at", "spent"),
    [
        ("allowed", 0.5, 2000.0, False),
        ("allowed", 0.8, 2000.0, True),
        ("allowed_warning", 0.99, 2000.0, True),
        ("rejected", None, 2000.0, True),
        # A window that has reset since it was seen is not spent, whatever it said then.
        ("rejected", 1.0, 900.0, False),
        # A reading that does not say when it resets counts until another reading comes.
        ("allowed", 0.9, None, True),
        ("allowed", None, None, False),
    ],
)
def test_the_plan_window_is_spent_from_eighty_percent_or_when_it_refuses_until_it_resets(
    status: str, utilization: float | None, resets_at: float | None, spent: bool
) -> None:
    assert plan_is_spent(status, utilization, resets_at, 1000.0) is spent


def test_the_paths_that_need_a_human_are_read_from_review_md() -> None:
    paths: tuple[str, ...] = human_paths(_GUIDE.read_text(encoding="utf-8"))
    assert "src/dotagent/policy/" in paths and "src/dotagent/secrets.py" in paths
    assert touches_human_path(["docs/x.md", "src/dotagent/policy/shell.py"], paths)
    assert touches_human_path(["src/dotagent/secrets.py"], paths)
    assert not touches_human_path(["src/dotagent/secrets_view.py", "docs/safety.md"], paths)


def test_a_guide_without_the_heading_is_an_error() -> None:
    with pytest.raises(ValueError, match="Always needs a human"):
        human_paths("# Review guide\n")


def _tiered() -> CodeReviewConfig:
    """The owner's three tiers (item 2617): the Claude plan, then OpenCode Go when it gives no verdict, and the
    Anthropic API only for a change that needs a human."""
    return _config("").model_copy(
        update={"fallback": ["opencode_go:deepseek-v4.1-flash"], "high_risk": ["anthropic:claude-sonnet-5-5"]}
    )


def _models(plan: ReviewPlan) -> list[str]:
    return [one.model for one in plan.tries]


def test_an_ordinary_change_on_a_plan_with_room_starts_on_the_plan_and_never_reaches_the_paid_tier() -> None:
    plan: ReviewPlan = review_plan(_tiered(), 400, False, False)
    assert plan.route == "default"
    assert _models(plan) == ["claude_code:opus", "opencode_go:deepseek-v4.1-flash"]


def test_an_ordinary_change_on_a_spent_plan_goes_to_the_cheap_tier_and_never_to_the_paid_one() -> None:
    """When the cheap tier gives no verdict (each call already retried with backoff by its connector), the chain ends
    and the push stops: the paid tier is not a silent last resort for an ordinary change."""
    plan: ReviewPlan = review_plan(_tiered(), 400, False, True)
    assert plan.route == "plan_spent"
    assert _models(plan) == ["opencode_go:deepseek-v4.1-flash", "claude_code:opus"]


def test_a_high_risk_change_on_a_spent_plan_goes_to_the_paid_tier_first() -> None:
    plan: ReviewPlan = review_plan(_tiered(), 10, True, True)
    assert plan.route == "high_risk_plan_spent"
    assert _models(plan) == ["anthropic:claude-sonnet-5-5", "claude_code:opus"]
    assert "why the change touches a path that always needs a human and the Claude plan" in plan_text(plan)


def test_a_small_change_stays_off_the_paid_tier() -> None:
    plan: ReviewPlan = review_plan(_tiered().model_copy(update={"small_model": "ollama:qwen3"}), 5, False, True)
    assert plan.route == "small" and "anthropic:claude-sonnet-5-5" not in _models(plan)


def test_a_review_model_off_the_plan_is_not_moved_behind_the_paid_tier() -> None:
    elsewhere: CodeReviewConfig = _tiered().model_copy(update={"model": "openrouter:z-ai/glm-5"})
    plan: ReviewPlan = review_plan(elsewhere, 10, True, True)
    assert plan.route == "high_risk" and _models(plan) == ["openrouter:z-ai/glm-5", "anthropic:claude-sonnet-5-5"]


def test_a_model_in_two_tiers_is_refused() -> None:
    with pytest.raises(ValidationError, match="twice"):
        CodeReviewConfig.model_validate({**_tiered().model_dump(), "high_risk": ["opencode_go:deepseek-v4.1-flash"]})
