"""Making pictures is a plugin, off by default (item 3259): while ``[image_generation] enabled`` is false, no run is
offered ``generate_image`` and no prompt sentence names it or its ``images`` group; turned on, the tool is registered
as before. Pictures already made are not the tool's to show, so nothing here touches how they stand in a chat.
"""

from pathlib import Path

from dotagent.agent.prompt import PromptInputs, build_system_prompt, collect_prompt_inputs
from dotagent.config import AppConfig, load_default_config
from dotagent.runtime import _tool_groups
from dotagent.tools.groups import group_lines
from dotagent.tools.registry import build_registry, specs_for_mode

_DEFAULT: AppConfig = load_default_config()


def _task_tools(config: AppConfig) -> list[str]:
    """The tools a task run is offered under ``config``, the Mac's desktop ones left out (they need macOS)."""
    without_desktop: AppConfig = config.model_copy(
        update={"desktop": config.desktop.model_copy(update={"enabled": False})}
    )
    registry = build_registry(_tool_groups(without_desktop, False))
    return [spec.name for spec in specs_for_mode(registry, "task")]


def _prompt(tool_names: list[str]) -> str:
    inputs: PromptInputs = collect_prompt_inputs(
        "task",
        "cli",
        "aggressive",
        "ask",
        "wait",
        False,
        False,
        Path("/tmp/work"),
        [],
        0,
        tool_names,
        [],
        0,
        [],
        None,
        (),
        (),
        None,
        "full",
    )
    return build_system_prompt(inputs)


def test_making_pictures_is_off_by_default_and_no_prompt_names_it() -> None:
    assert _DEFAULT.image_generation.enabled is False
    tools: list[str] = _task_tools(_DEFAULT)
    assert "generate_image" not in tools
    assert not any(line.startswith("- images:") for line in group_lines(tools))
    assert "generate_image" not in _prompt(tools)


def test_turning_it_on_registers_the_tool_and_the_prompt_names_its_group() -> None:
    config: AppConfig = _DEFAULT.model_copy(
        update={"image_generation": _DEFAULT.image_generation.model_copy(update={"enabled": True})}
    )
    tools: list[str] = _task_tools(config)
    assert "generate_image" in tools
    assert any(line.startswith("- images:") and "(generate_image)" in line for line in group_lines(tools))
    assert "generate_image" in _prompt(tools)
