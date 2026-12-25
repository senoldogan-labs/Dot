"""What a model is told or answered holds for its run (item 4100): the skills named under its message, the tools it is
offered, the words of its notes and of a refused call, and what a door's tools say of themselves."""

from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from dotagent.agent.loop import (
    EMPTY_NOTE,
    FREE_MODE_LINE,
    FREE_MODE_PLAN_FIRST_LINE,
    PromptFacts,
    turn_skills,
    withheld_tools,
)
from dotagent.agent.progress import Alert, ask_note, ladder_for, nudge_note, replan_note, restriction_for
from dotagent.agent.prompt import AgentBrief, build_system_prompt, collect_prompt_inputs, started_note
from dotagent.agent.templates import TEMPLATES
from dotagent.codemode.tool import build_code_run_tools
from dotagent.config import load_default_config
from dotagent.core.errors import ToolInputError
from dotagent.opencode.bridge import INSTRUCTIONS
from dotagent.server import REVIEW_SOURCE, UI_SOURCE
from dotagent.tools import meta as meta_tools
from dotagent.tools.context import ToolContext
from dotagent.tools.meta import build_meta_tools
from dotagent.tools.web import build_web_tools


def _ctx() -> ToolContext:
    """What a refused call of web_fetch reads of its run: the browser, which masks the values it holds."""
    browser = SimpleNamespace(mask_held=lambda thread_id, error: None, held_back=lambda thread_id, text: text)
    runtime = SimpleNamespace(config=load_default_config())
    return cast(ToolContext, SimpleNamespace(browser=browser, thread_id="thr_1", runtime=runtime))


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


async def test_a_secrets_card_is_kept_without_a_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    # A code comes back in words and a saved value is read by a later run's commands, so research and other
    # shell-less runs keep ask_secret; only a review (and a helper, elsewhere) is offered none (item 4100).
    monkeypatch.setattr("dotagent.agent.loop.kept_token", lambda: None)
    assert "ask_secret" not in await _withheld(UI_SOURCE, frozenset({"ask_secret", "read_file"}))
    assert "ask_secret" in await _withheld(REVIEW_SOURCE, frozenset({"ask_secret", "read_file"}))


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
    # Item 4097's words name the mode a foreign field belongs to; item 4100's add every mode's fields where the
    # mode's own refusal names only its own.
    assert (
        "belongs to mode" in said or '"crawl" url, scope, max_pages and max_depth; "fields" sources and fields' in said
    )


async def test_a_null_for_another_modes_field_is_a_field_not_given() -> None:
    tool = build_web_tools()[-1]
    prepared = await tool.prepare(
        {"mode": None, "url": "https://acme.example/", "max_pages": None, "sources": None},
        _ctx(),  # type: ignore[arg-type]
    )
    assert prepared is not None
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
    # Item 4097's words name a tool only as one the run may be listed with, never as given.
    assert "besides your own" not in INSTRUCTIONS and "Where they are listed" in INSTRUCTIONS
    release_qa = next(template for template in TEMPLATES if "Walk the steps" in template.instructions)
    assert "ask_user" not in release_qa.instructions


def _prompt(approvals: str, goal_mode: bool) -> str:
    inputs = collect_prompt_inputs(
        "task",
        "delegate",
        "balanced",
        approvals,
        "wait",
        False,
        goal_mode,
        Path("/tmp/work"),
        (),
        0,  # type: ignore[arg-type]
        ["shell", "finish", "web_search", "web_fetch"],
        (),
        0,
        (),
        None,
        (),
        (),
        None,
        "full",
    )
    return build_system_prompt(inputs)


def test_a_helper_in_goal_mode_is_not_told_to_ask_with_finish_and_attach_is_not_dots_own_chrome() -> None:
    prompt = _prompt("yolo", True)
    # A helper's finish questions are refused, so the goal words offer none (item 4100).
    assert "a decision in questions" not in prompt and "needs_from_user" not in prompt
    # In attach mode the Chrome web_fetch reads in is the owner's, not Dot's own.
    assert "Dot's own Chrome by web_fetch" not in prompt
    # Voice's two waits a yolo run was not told: a release and a deletion. Free mode reads yolo's line, so its
    # own line does not repeat the waits; it states the differences (sandbox, secret egress), and Plan first
    # keeps its waits.
    assert "a message, post, release or deletion waits" in prompt
    assert "voice" not in FREE_MODE_LINE and "sandbox still holds" in FREE_MODE_LINE
    assert "carries a secret out" in FREE_MODE_LINE
    assert "Plan first stands" in FREE_MODE_PLAN_FIRST_LINE
    assert "a message, post, release or deletion waits too" in FREE_MODE_PLAN_FIRST_LINE


def test_the_ask_rung_needs_ask_user_offered() -> None:
    # can_ask is gated on ask_user actually offered in the loop; the ladder and restriction hold the same line.
    assert "ask" not in ladder_for(True, False)
    assert restriction_for("ask", False) == frozenset({"finish"})
    assert "ask_user" not in (restriction_for("replan", False) or frozenset())
    alert = Alert(level=1, rung="replan", pattern="repeat", detail="The same call again.")
    assert "ask the user" not in replan_note(alert, False)


def _inputs(tools: list[str], mode: str = "task", source: str = "ui", style: str = "full", team: tuple = ()) -> object:
    return collect_prompt_inputs(
        mode,
        source,
        "balanced",
        "ask",
        "wait",
        False,
        False,
        Path("/tmp/work"),
        (),
        0,  # type: ignore[arg-type]
        tools,
        (),
        0,
        (),
        None,
        team,
        (),
        None,
        style,  # type: ignore[arg-type]
    )


def test_vault_accounts_and_team_lines_name_only_offered_tools() -> None:
    logins_only = build_system_prompt(_inputs(["browser_logins", "finish"]))  # type: ignore[arg-type]
    assert "browser_logins lists" in logins_only and "browser_fill_login" not in logins_only
    assert "browser_create_login" not in logins_only
    fill_only = build_system_prompt(_inputs(["browser_fill_login", "finish"]))  # type: ignore[arg-type]
    assert "browser_fill_login fills" in fill_only and "browser_logins" not in fill_only
    create_only = build_system_prompt(_inputs(["browser_create_login", "finish"]))  # type: ignore[arg-type]
    assert "browser_create_login make" in create_only and "browser_logins" not in create_only
    accounts = build_system_prompt(_inputs(["mail_search", "finish"]))  # type: ignore[arg-type]
    assert "draft_message" not in accounts and "mail_draft" not in accounts
    mate = AgentBrief(name="Ada", role="research", instructions="", made_by_dot=False, team="crew")
    team = build_system_prompt(_inputs(["message_agent", "create_agent", "assign_work", "finish"], team=(mate,)))  # type: ignore[arg-type]
    assert "create_team" not in team and "work_orders" not in team and "review_work" not in team


def test_a_delegated_run_without_a_terminal_is_not_told_to_use_one() -> None:
    note = started_note(_inputs(["finish"], source="delegate"))  # type: ignore[arg-type]
    assert "terminal_open" not in note
    with_terminal = started_note(_inputs(["finish", "terminal_open"], source="delegate"))  # type: ignore[arg-type]
    assert "terminal_open" in with_terminal


def test_research_captcha_and_memory_words_hold() -> None:
    tools = ["browser_open", "browser_captcha", "browser_handoff", "memory", "memory_search", "finish"]
    prompt = build_system_prompt(_inputs(tools, mode="research"))  # type: ignore[arg-type]
    assert "browser_captcha" in prompt and "click_at" not in prompt and "drag_at" not in prompt
    assert "action update" not in prompt and "action forget" not in prompt
    lean_bot = build_system_prompt(_inputs(["browser_open", "finish"], style="lean"))  # type: ignore[arg-type]
    assert "browser_captcha" not in lean_bot


async def test_a_chat_ask_user_unanswered_does_not_say_call_finish(monkeypatch: pytest.MonkeyPatch) -> None:
    async def no_replace(question: str, ctx: object) -> None:
        return None

    async def denied(*args: object) -> object:
        return SimpleNamespace(status="denied", note="")

    monkeypatch.setattr(meta_tools, "_replace_asked_again", no_replace)
    tool = next(each for each in build_meta_tools() if each.spec.name == "ask_user")
    assert "ask_secret" not in tool.spec.description
    ctx = cast(
        ToolContext,
        SimpleNamespace(
            mode="chat",
            questions="wait",
            run_id="run_1",
            run_tools=frozenset({"ask_user"}),
            runtime=SimpleNamespace(approvals=SimpleNamespace(request=denied)),
            gate=SimpleNamespace(add_words=lambda words: None),
        ),
    )
    prepared = await tool.prepare({"question": "Which one?", "wait": True}, ctx)
    result = await prepared.run(ctx)
    assert "call finish" not in result.text and "end your reply" in result.text
    # A secret question in a run with no card is refused without naming the absent tool.
    secret = await tool.prepare({"question": "What is your password?", "wait": True}, ctx)
    refused = await secret.run(ctx)
    assert "ask_secret" not in refused.text


def test_each_provider_path_shows_the_model_what_holds() -> None:
    """One captured text per provider path (item 4100): a Plan-first run in free mode is not presented as yolo on
    any path, and a chat is told no finish on any path."""
    from dotagent.agent.prompt import prompt_sections
    from dotagent.claude_code.run import system_prompt as claude_code_prompt
    from dotagent.opencode.run import harness_text, instruction_entries

    tools = ["finish", "ask_user", "ask_secret", "read_file"]
    inputs = _inputs(tools)
    dot_loop = build_system_prompt(inputs) + FREE_MODE_PLAN_FIRST_LINE  # type: ignore[arg-type]
    claude_code = claude_code_prompt(dot_loop, "door", tools, Path("/tmp/work"))
    opencode = "\n".join(
        instruction_entries(
            prompt_sections(inputs), FREE_MODE_PLAN_FIRST_LINE, harness_text("door", tools, Path("/tmp/work"))
        ).values()  # type: ignore[arg-type]
    )
    for told in (dot_loop, claude_code, opencode):
        assert "Plan first stands" in told and "approvals above are yolo" not in told
    chat_tools = ["ask_user", "ask_secret", "read_file"]
    chat = _inputs(chat_tools, mode="chat")
    chat_dot = build_system_prompt(chat)  # type: ignore[arg-type]
    chat_claude = claude_code_prompt(chat_dot, "door", chat_tools, Path("/tmp/work"))
    chat_opencode = "\n".join(
        instruction_entries(prompt_sections(chat), "", harness_text("door", chat_tools, Path("/tmp/work"))).values()  # type: ignore[arg-type]
    )
    for told in (chat_dot, chat_claude, chat_opencode):
        assert "call finish" not in told
