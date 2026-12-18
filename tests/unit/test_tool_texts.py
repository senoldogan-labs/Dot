"""A tool's own words name its parameters as its definition does (item 2410): a model that reads "by its id" writes
``id``, and a tool whose parameter is ``memory_id`` refused each such call (mail_read, schedule_delete, read_chat)."""

import re

import pytest

from dotagent.config import AppConfig, load_default_config
from dotagent.runtime import _tool_groups
from dotagent.tools.registry import ToolRegistry, build_registry

_DEFAULT: AppConfig = load_default_config()
REGISTRY: ToolRegistry = build_registry(
    _tool_groups(
        _DEFAULT.model_copy(
            update={
                "desktop": _DEFAULT.desktop.model_copy(update={"enabled": True}),
                "image_generation": _DEFAULT.image_generation.model_copy(update={"enabled": True}),
            }
        ),
        True,
    )
)
_BY_ID: re.Pattern[str] = re.compile(r"\bby (its|their) ids?\b")


@pytest.mark.parametrize("name", sorted(REGISTRY.tools))
def test_a_tool_that_takes_a_record_by_its_id_has_a_parameter_named_id(name: str) -> None:
    parameters: dict[str, dict[str, str]] = REGISTRY.tools[name].spec.parameters.get("properties", {})
    texts: list[str] = [REGISTRY.tools[name].spec.description] + [
        str(field.get("description", "")) for field in parameters.values()
    ]
    said: list[str] = [text for text in texts if _BY_ID.search(text)]
    assert not said or "id" in parameters, f"{name} says 'by its id' but takes {sorted(parameters)}: name the one"
