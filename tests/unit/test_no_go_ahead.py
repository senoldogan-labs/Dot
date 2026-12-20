"""A run whose owner chose to be asked nothing (yolo or free mode) takes a next step it can take instead of offering it
(item 3609): its instructions and its note in the app say so."""

from pathlib import Path

from dotagent.agent.prompt import _DECIDE, PromptInputs, collect_prompt_inputs, started_note, unasked
from dotagent.server import UI_SOURCE
from dotagent.tools.meta import ASK_USER_TOOL


def test_a_run_that_asks_nothing_is_told_to_take_a_step_it_can_take() -> None:
    assert "never offered" in _DECIDE and "go-ahead" in _DECIDE


def _app_run() -> PromptInputs:
    return collect_prompt_inputs(
        "task", UI_SOURCE, "aggressive", "yolo", "choose", False, False, Path("/tmp/work"), [], 0,
        ["shell", ASK_USER_TOOL], [], 0, [], None, (), (), None, "full",
    )  # fmt: skip


def test_an_app_run_that_asks_nothing_takes_the_next_step_instead_of_offering_it() -> None:
    asking: str = started_note(_app_run())
    declining: str = started_note(unasked(_app_run()))
    assert "Offer an optional next step" in asking and "never end with an offer" not in asking
    assert "never end with an offer" in declining and "Offer an optional next step" not in declining
