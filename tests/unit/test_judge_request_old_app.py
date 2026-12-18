"""The extra checker's switch of a Dot Next build made before item 3191 (found by the pre-push review of #2383): the
app sends ``typesafe`` to switch the judge on, which the daemon must still read as on."""

import pytest
from pydantic import ValidationError

from dotagent.server.views import JudgeRequest


def test_an_old_app_switching_the_checker_on_switches_it_on() -> None:
    assert JudgeRequest.model_validate({"provider": "typesafe"}).provider == "gemini"


def test_the_current_values_pass_and_others_are_refused() -> None:
    assert JudgeRequest.model_validate({"provider": "gemini"}).provider == "gemini"
    assert JudgeRequest.model_validate({"provider": "none"}).provider == "none"
    with pytest.raises(ValidationError):
        JudgeRequest.model_validate({"provider": "other"})
