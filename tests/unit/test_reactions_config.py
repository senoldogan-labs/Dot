"""The settings of the reactions on Dot's messages (item 586): what a reaction does after a run and the switch of the
follow-ups are written in place under ``[reactions]`` with the file's comments kept, a file without the table gets it,
and a value the daemon cannot run on, or a third thing a reaction might do, is refused when the file is read."""

from typing import get_args

import pytest
from pydantic import JsonValue, ValidationError

from dotagent.config import AppConfig, ReactionsConfig, load_default_config
from dotagent.config_edit import ReactionsSetting
from dotagent.core.types import JsonObject
from dotagent.server.views import ReactionSettingRequest


def test_the_route_takes_the_keys_the_file_edit_writes_and_they_are_the_settings_the_owner_may_change() -> None:
    """One list of keys: the route's request is typed with the one ``set_setting`` takes, and those are the settings of
    the table but its two limits, which are set in the file."""
    assert ReactionSettingRequest.model_fields["key"].annotation is ReactionsSetting
    assert set(get_args(ReactionsSetting.__value__)) == set(ReactionsConfig.model_fields) - {
        "follow_ups_per_hour",
        "hold_minutes",
    }


def _with(key: str, value: JsonValue) -> JsonObject:
    """The default configuration as read from a file, with ``[reactions] key`` set to ``value``."""
    data: JsonObject = load_default_config().model_dump(mode="json")
    section = data["reactions"]
    assert isinstance(section, dict)
    section[key] = value
    return data


@pytest.mark.parametrize("key", ["follow_ups_per_hour", "hold_minutes"])
def test_a_limit_that_would_stop_every_reaction_or_every_hold_is_refused(key: str) -> None:
    with pytest.raises(ValidationError) as refused:
        AppConfig.model_validate(_with(key, 0))
    assert [error["loc"] for error in refused.value.errors()] == [("reactions", key)]
