"""A run whose tools run no command (an agent the owner gave no shell and no terminal) is told so in its system prompt
(item 936): the prompt's ways of working name the shell first, and three runs of agents without one called `shell`,
which their tool list did not have, and lost a step each. Since item 3655 that line stands in the section that names
the general abilities the offered tools give, and no other."""

from pathlib import Path

import pytest

from dotagent.agent.prompt import build_system_prompt, collect_prompt_inputs
from dotagent.config import PromptStyle

_HEADING: str = "# Tools in this run"


def _prompt(tools: list[str], style: PromptStyle) -> str:
    return build_system_prompt(
        collect_prompt_inputs(
            "task",
            "team",
            "aggressive",
            "yolo",
            "wait",
            False,
            False,
            Path("/tmp/work"),
            [],
            0,
            tools,
            [],
            0,
            [],
            None,
            (),
            (),
            None,
            style,
        )
    )


@pytest.mark.parametrize("style", ["full", "lean"])
def test_a_run_without_shell_or_terminal_is_told_no_command_runs(style: PromptStyle) -> None:
    told: str = _prompt(["web_fetch", "browser_open", "read_file", "finish"], style)
    assert _HEADING in told
    assert "no shell and no terminal" in told
    assert "The general abilities of this run are only: files, a browser and the web." in told
    # Said after the ways of working that name the shell, so that it is read as their exception.
    assert told.index(_HEADING) > told.index("shell")


@pytest.mark.parametrize("tools", [["shell", "web_fetch"], ["terminal_open", "terminal_send", "web_fetch"]])
def test_a_run_that_can_run_a_command_is_not_told_no_command_runs(tools: list[str]) -> None:
    # It is still bounded in its other abilities, so the section stands without the no-command line.
    told: str = _prompt(tools, "full")
    assert _HEADING in told
    assert "no command runs in this run" not in told
