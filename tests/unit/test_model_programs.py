"""Item 4097: the two programs Dot hands a whole run to see Dot's tools and settings as they are."""

from pathlib import Path
from typing import cast

import pytest

from dotagent.agent.prompt import _vault_section, _work_text
from dotagent.claude_code.cut import resume_refused
from dotagent.claude_code.env import claude_env
from dotagent.claude_code.run import ended_clean
from dotagent.claude_code.stream import limit_said
from dotagent.claude_code.versions import CLAUDE_VERSIONS, verdict_of
from dotagent.codemode.tool import description_for
from dotagent.config import load_default_config
from dotagent.core.errors import ToolInputError
from dotagent.llm.types import ImageData, ToolCall
from dotagent.opencode import bridge
from dotagent.opencode.run import _seen_call, harness_text
from dotagent.opencode.server import LEARNING_MODELS
from dotagent.tools.base import ToolResult
from dotagent.tools.context import ToolContext
from dotagent.tools.registry import ToolRegistry
from dotagent.tools.shell import ShellArgs, build_shell_tool
from dotagent.tools.web import _web_fetch_tool, build_web_tools


def test_the_programs_environment_does_not_override_the_run(tmp_path: Path) -> None:
    owners: dict[str, str] = {
        "PATH": "/usr/bin",
        "CLAUDE_CODE_EFFORT_LEVEL": "low",
        "CLAUDE_CODE_DISABLE_THINKING": "1",
        "CLAUDE_CODE_USE_ANTHROPIC_AWS": "1",
        "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD": "1",
        "CLAUDE_CODE_USE_MANTLE": "1",
        "ANTHROPIC_PROFILE": "work",
    }
    given: dict[str, str] = claude_env(owners, tmp_path)
    assert not set(owners) - {"PATH"} & set(given)
    assert given["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"


def test_a_program_too_old_for_dots_command_line_is_refused() -> None:
    # --permission-prompts, which every run passes, is in the program from 2.1.259.
    assert verdict_of((2, 1, 258), CLAUDE_VERSIONS).support == "broken"
    assert verdict_of((2, 1, 259), CLAUDE_VERSIONS).support == "graceful"


def test_a_full_context_is_not_told_as_a_spent_plan() -> None:
    assert not limit_said("Context limit reached · /compact or /clear to continue")
    assert limit_said("5-hour limit reached ∙ resets 3pm")


def test_a_session_of_another_account_is_started_anew() -> None:
    assert resume_refused("The session belongs to another account; add --allow-account-switch (same session)")


def test_the_server_instructions_promise_nothing_the_run_may_lack() -> None:
    assert "besides your own" not in bridge.INSTRUCTIONS
    assert "in this run's list" in bridge.INSTRUCTIONS


def test_read_only_tools_are_marked_so_that_calls_run_side_by_side() -> None:
    registry: ToolRegistry = ToolRegistry(tools={tool.spec.name: tool for tool in build_web_tools()})
    searched = bridge.mcp_tool(registry.tools["web_search"].spec)
    assert searched.annotations is not None and searched.annotations.read_only_hint is True
    # One definition serves its crawl, which writes files.
    assert bridge.mcp_tool(registry.tools["web_fetch"].spec).annotations is None
    assert bridge.mcp_tool(build_shell_tool().spec).annotations is None


def test_a_commands_description_is_its_title() -> None:
    args: ShellArgs = ShellArgs.model_validate({"command": "ls", "description": "List the files"})
    assert args.title == "List the files"
    both: ShellArgs = ShellArgs.model_validate({"command": "ls", "title": "Dosyaları listele", "description": "List"})
    assert both.title == "Dosyaları listele", "a call that gives both is not refused (item 4112)"
    assert ShellArgs.model_validate({"command": "ls", "title": None, "description": "List"}).title == "List"
    assert "description" not in build_shell_tool().spec.parameters["properties"]


@pytest.mark.parametrize(
    ("arguments", "said"),
    [
        ({"url": "https://example.com", "max_pages": 5}, "max_pages belongs to mode crawl, not text"),
        ({"sources": ["a.md"], "fields": []}, "sources and fields belong to mode fields, not text"),
        ({"mode": "fields", "url": "https://example.com"}, "url belongs to mode text or crawl, not fields, which"),
        # Parameters of two modes: neither is named as the right one, and each says what it takes.
        ({"mode": "fields", "url": "https://example.com", "fields": []}, "no mode takes url and fields together: .*"),
        ({"url": "https://example.com", "fields": []}, "mode text takes url, start; .* mode fields takes sources, f"),
        # A parameter no mode takes is the chosen mode's to refuse.
        ({"url": "https://example.com", "pages": 5, "max_pages": 5}, "pages"),
    ],
)
async def test_a_parameter_of_another_mode_is_answered_with_that_mode(arguments: dict[str, object], said: str) -> None:
    fetch = _web_fetch_tool()
    with pytest.raises(ToolInputError, match=said):
        await fetch.prepare(dict(arguments), cast(ToolContext, object()))


def test_a_run_without_saved_logins_is_not_told_of_their_tools() -> None:
    told: str = _vault_section(["browser_create_login"])
    assert "browser_create_login" in told
    assert "browser_logins" not in told and "browser_fill_login" not in told


def test_the_free_models_that_learn_are_marked() -> None:
    for model in (
        "tidepool-alpha-free",
        "iceman-free",
        "flint-v1.1-free",
        "nemotron-3.5-lightning-free",
        "nemotron-3.5-super-vl-free",
    ):
        assert model.startswith(LEARNING_MODELS), model


def test_a_run_without_dots_file_tools_is_not_told_of_them() -> None:
    assert "edit_file" not in _work_text("full", ["shell"]) and "edit_file" not in _work_text("lean", ["shell"])
    assert "edit_file" in _work_text("full", ["shell", "edit_file", "write_file"])


def test_code_is_told_what_it_cannot_call() -> None:
    told: str = description_for(load_default_config().code)
    assert "wait_until" in told and "import read_file" not in told


def test_a_reply_that_stopped_at_a_full_context_is_cut_short() -> None:
    assert not ended_clean(None, "model_context_window_exceeded")


def test_a_free_models_agent_is_told_whose_skill_tool_reads_dots_skills() -> None:
    told: str = "say to call the skill tool, call dot_1a_skill."
    assert told in harness_text("dot_1a", ["shell", "skill"], Path("/w"))
    assert "skill" not in harness_text("dot_1a", ["shell"], Path("/w"))


async def test_a_model_that_reads_no_pictures_is_told_that_one_was_left_out() -> None:
    picture: ImageData = ImageData(media_type="image/png", data_b64="aGk=")

    async def seen(call: ToolCall) -> ToolResult:
        return ToolResult(text="The page", images=(picture,), is_error=False)

    call: ToolCall = ToolCall(id="c1", name="browser_screenshot", arguments={})
    told: ToolResult = await _seen_call(False, seen, call)
    assert told.images == ()
    assert told.text == "The page\n[A picture was left out: this model reads none.]"
    assert (await _seen_call(True, seen, call)).images == (picture,)
