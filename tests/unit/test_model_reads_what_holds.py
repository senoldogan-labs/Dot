"""What a model is told or answered holds for its run (item 4100): the skills named under its message, the tools it is
offered, the words of its notes and of a refused call, and what a door's tools say of themselves."""

from types import SimpleNamespace
from typing import cast

import pytest

from dotagent.agent.loop import EMPTY_NOTE, PromptFacts, turn_skills, withheld_tools
from dotagent.agent.progress import Alert, ask_note, nudge_note, replan_note
from dotagent.agent.templates import TEMPLATES
from dotagent.codemode.tool import build_code_run_tools
from dotagent.config import load_default_config
from dotagent.core.errors import ToolInputError
from dotagent.opencode.bridge import INSTRUCTIONS
from dotagent.server import REVIEW_SOURCE, UI_SOURCE
from dotagent.tools.context import ToolContext
from dotagent.tools.web import build_web_tools


def _ctx() -> ToolContext:
    """What a refused call of web_fetch reads of its run: the browser, which masks the values it holds."""
    browser = SimpleNamespace(mask_held=lambda thread_id, error: None)
    return cast(ToolContext, SimpleNamespace(browser=browser, thread_id="thr_1"))


def _facts(tools: tuple[str, ...]) -> PromptFacts:
    skills = (SimpleNamespace(name="invoices"),)
    facts = SimpleNamespace(
        agent_record=SimpleNamespace(tools=list(tools)) if tools else None,
        listing=SimpleNamespace(skills=(), left=1),
        fitting=SimpleNamespace(skills=skills, left=1),
    )
    return cast(PromptFacts, facts)


def test_no_skill_is_named_under_the_message_of_a_bot_without_the_skill_tool() -> None:
    assert [skill.name for skill in turn_skills(_facts(()))] == ["invoices"]
    assert [skill.name for skill in turn_skills(_facts(("web_fetch", "skill")))] == ["invoices"]
    assert turn_skills(_facts(("web_fetch",))) == []


async def _withheld(source: str, offered: frozenset[str]) -> frozenset[str]:
    """:func:`withheld_tools` on a Dot with every part of it on."""

    async def items() -> list[object]:
        return []

    runtime = SimpleNamespace(
        vault_items=SimpleNamespace(items=items),
        browser=SimpleNamespace(config=SimpleNamespace(enabled=True)),
        phone_link=SimpleNamespace(present=lambda: None, can_wake=lambda: False),
        config=load_default_config(),
        runs_add_scopes=SimpleNamespace(on=True),
    )
    run = SimpleNamespace(source=source)
    return await withheld_tools(runtime, run, [], offered, True, True, ("helper",))  # type: ignore[arg-type]


async def test_a_code_review_is_offered_no_way_to_ask(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dotagent.agent.loop.kept_token", lambda: None)
    offered: frozenset[str] = frozenset({"ask_user", "ask_secret", "shell", "finish"})
    assert await _withheld(REVIEW_SOURCE, offered) >= {"ask_user", "ask_secret"}
    assert not await _withheld(UI_SOURCE, offered) & {"ask_user", "ask_secret"}


async def test_a_secrets_card_is_offered_only_with_a_shell_that_can_read_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dotagent.agent.loop.kept_token", lambda: None)
    assert "ask_secret" in await _withheld(UI_SOURCE, frozenset({"ask_secret", "read_file"}))
    assert "ask_secret" not in await _withheld(UI_SOURCE, frozenset({"ask_secret", "terminal_open"}))


def test_no_note_sends_a_run_to_finish_which_a_chat_does_not_have() -> None:
    alert = Alert(level=1, rung="nudge", pattern="repeat", detail="The same call again.")
    for note in (EMPTY_NOTE, nudge_note(alert), replan_note(alert, True), ask_note(alert)):
        assert "call finish" not in note, note


@pytest.mark.parametrize(
    ("arguments", "problem"),
    [
        ({"url": "https://acme.example/", "max_pages": 5}, "max_pages"),
        ({"mode": "fields", "url": "https://acme.example/"}, "sources"),
    ],
)
async def test_a_refused_web_fetch_call_says_which_mode_takes_which_field(
    arguments: dict[str, object], problem: str
) -> None:
    tool = build_web_tools()[-1]
    assert tool.spec.name == "web_fetch"
    with pytest.raises(ToolInputError) as refused:
        await tool.prepare(arguments, _ctx())  # type: ignore[arg-type]  # JSON
    said: str = refused.value.message
    assert problem in said
    assert '"crawl" url, scope, max_pages and max_depth; "fields" sources and fields' in said


async def test_a_null_for_another_modes_field_is_a_field_not_given() -> None:
    tool = build_web_tools()[-1]
    arguments = {"url": "https://acme.example/", "max_pages": None, "sources": None, "depth": 1}
    with pytest.raises(ToolInputError) as refused:
        await tool.prepare(arguments, _ctx())  # type: ignore[arg-type]  # JSON
    assert "max_pages" not in refused.value.message.split("By mode:")[0]


def test_the_texts_name_no_way_a_path_lacks() -> None:
    code = build_code_run_tools(load_default_config().code)[0].spec.description
    # OpenCode's runs have its own file tools, which code cannot call.
    assert "import read_file" not in code
    # The door's words reach Claude Code too, whose model has no tools of its own, and no list of tools there holds
    # for every run.
    assert "besides your own" not in INSTRUCTIONS and "ask_user" not in INSTRUCTIONS
    release_qa = next(template for template in TEMPLATES if "Walk the steps" in template.instructions)
    assert "ask_user" not in release_qa.instructions
