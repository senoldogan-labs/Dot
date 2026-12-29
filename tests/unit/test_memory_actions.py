"""The notes are two tools (item 2775): ``memory_search`` reads them, and ``memory`` writes them with three actions, the
saving, correcting and forgetting of notes, which were ``memory_save``, ``memory_update`` and ``memory_forget``. A
call is held to the limits of its action, judged by the name of the action it was, and refused with the words that
tell what it can send when it is wrong; an agent allowed only to read the notes is not allowed to write them."""

from types import SimpleNamespace
from typing import Any, cast

import pytest

from dotagent.agent.executor import call_traits
from dotagent.core.errors import InvalidValueError, ToolInputError
from dotagent.server.routes_agents import _checked
from dotagent.server.views import AgentRequest
from dotagent.tools.base import RegisteredTool
from dotagent.tools.context import ToolContext
from dotagent.tools.memory import MEMORY_ACTIONS, MEMORY_TOOL, allowed_memory_actions, build_memory_tools
from dotagent.tools.registry import (
    ACTION_GRANTS,
    RENAMED_TOOLS,
    current_tool_names,
    offered_tool_names,
    with_action_grants,
)
from dotagent.tools.team import agent_tools

_TOOLS: dict[str, RegisteredTool] = {tool.spec.name: tool for tool in build_memory_tools(600)}
_TOOL: RegisteredTool = _TOOLS[MEMORY_TOOL]
_SEARCH: RegisteredTool = _TOOLS["memory_search"]


def _context(mode: str) -> ToolContext:
    return cast(ToolContext, SimpleNamespace(mode=mode, agent_id=None))


def _agent_context(tools: tuple[str, ...]) -> ToolContext:
    """A chat run of an agent whose saved list is ``tools``."""

    async def get_agent(agent_id: str) -> SimpleNamespace:
        return SimpleNamespace(id=agent_id, tools=tools)

    async def get_memory(memory_id: str) -> SimpleNamespace:
        return SimpleNamespace(id=memory_id, content="The owner liked coffee.", tags=())

    store = SimpleNamespace(get_agent=get_agent)
    memory = SimpleNamespace(store=SimpleNamespace(get_memory=get_memory))
    runtime = SimpleNamespace(store=store, memory=memory)
    return cast(ToolContext, SimpleNamespace(mode="chat", agent_id="agt_1", runtime=runtime))


def test_the_notes_are_a_read_tool_and_a_write_tool() -> None:
    assert [tool.spec.name for tool in build_memory_tools(600)] == ["memory_search", "memory"]


def test_the_schema_lists_the_write_actions_and_every_field_of_every_action() -> None:
    properties: dict[str, Any] = cast(dict[str, Any], _TOOL.spec.parameters["properties"])
    assert set(properties) == {"action", "content", "tags", "valid_days", "subject", "kind", "memory_id"}
    assert properties["action"]["enum"] == list(MEMORY_ACTIONS) == ["save", "update", "forget"]
    assert _TOOL.spec.parameters["required"] == ["action"]


def test_the_description_names_the_limit_of_a_note_once() -> None:
    assert _TOOL.spec.description.count("at most 600 characters") == 1


@pytest.mark.parametrize("action", ["save", "update", "forget"])
def test_a_write_is_held_to_the_limits_of_its_action(action: str) -> None:
    traits = call_traits(_TOOL, {"action": action})
    assert (traits.parallel_safe, traits.timeout_s, traits.retry) == (False, 60.0, False)


def test_a_search_runs_beside_other_calls() -> None:
    assert _SEARCH.parallel_safe


@pytest.mark.asyncio
async def test_an_action_there_is_not_is_refused_with_the_actions_there_are() -> None:
    for asked in ({"action": "delete"}, {"action": "search", "query": "tea"}, {}):
        with pytest.raises(ToolInputError, match="action must be one of save, update, forget") as refused:
            await _TOOL.prepare(asked, _context("chat"))
        assert "Nothing was run" in refused.value.message


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("arguments", "said"),
    [
        ({"action": "save", "content": "The owner likes tea.", "memory_id": "mem_abcd1234"}, "memory_id"),
        ({"action": "forget", "memory_id": "mem_abcd1234", "content": "The owner likes tea."}, "content"),
        ({"action": "update", "memory_id": "mem_abcd1234", "content": "The owner likes tea."}, "tags"),
        ({"action": "save"}, "content"),
    ],
)
async def test_a_field_of_another_action_or_a_field_missing_is_refused_before_anything_runs(
    arguments: Any, said: str
) -> None:
    with pytest.raises(ToolInputError, match=said):
        await _TOOL.prepare(arguments, _context("chat"))


@pytest.mark.asyncio
async def test_an_action_is_judged_by_the_name_the_tool_had_so_that_rules_and_the_audit_read_as_before() -> None:
    saved = await _TOOL.prepare({"action": "save", "content": "The owner likes tea."}, _context("chat"))
    found = await _SEARCH.prepare({"query": "tea"}, _context("chat"))
    assert (saved.action.tool, saved.action.kind) == ("memory_save", "memory_write")
    assert (found.action.tool, found.action.kind) == ("memory_search", "memory_read")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments",
    [
        {"action": "update", "memory_id": "mem_abcd1234", "content": "A new note.", "tags": []},
        {"action": "forget", "memory_id": "mem_abcd1234"},
    ],
)
async def test_a_research_run_keeps_notes_but_changes_none(arguments: Any) -> None:
    with pytest.raises(ToolInputError, match="not available in research mode"):
        await _TOOL.prepare(arguments, _context("research"))
    assert _TOOL.modes == {"task", "chat", "research"}


@pytest.mark.asyncio
async def test_a_research_run_may_save_and_search() -> None:
    save = await _TOOL.prepare({"action": "save", "content": "The owner likes tea."}, _context("research"))
    search = await _SEARCH.prepare({"query": "tea"}, _context("research"))
    assert (save.action.kind, search.action.kind) == ("memory_write", "memory_read")


def test_a_list_of_tools_saved_before_is_offered_the_tool_that_has_the_work_now_and_keeps_its_grants() -> None:
    assert ACTION_GRANTS == {
        "memory_save": "memory",
        "memory_update": "memory",
        "memory_forget": "memory",
        "scope_add": "scope",
        "scope_list": "scope",
        "schedule_watch": "schedule_change",
    }
    # The saved list keeps the old names: each is a grant of its action alone.
    assert current_tool_names(["read_file", "memory_forget", "memory_save"]) == (
        "read_file",
        "memory_forget",
        "memory_save",
    )
    assert offered_tool_names(["read_file", "memory_save"]) == ("read_file", "memory_save", "memory")


def test_an_agent_allowed_only_to_search_the_notes_is_not_allowed_to_write_them() -> None:
    assert "memory_search" not in ACTION_GRANTS and "memory_search" not in RENAMED_TOOLS
    assert offered_tool_names(["read_file", "memory_search"]) == ("read_file", "memory_search")


def test_a_saved_agent_keeps_its_grant_of_one_action() -> None:
    request = AgentRequest(
        name="Scout",
        role="Looks things up.",
        instructions="",
        effort=None,
        approvals=None,
        tools=["read_file", "memory_save"],
    )
    checked = _checked(request, frozenset({"read_file", "memory", "memory_search"}))
    assert checked.tools == ["read_file", "memory_save"]
    assert allowed_memory_actions(tuple(checked.tools or ())) == {"save"}


def test_a_saved_agent_that_names_a_tool_that_is_gone_can_still_be_changed() -> None:
    # Item 4399: the phone sends the saved list with every change of a bot, and `consult` was in most ready-made ones.
    request = AgentRequest(
        name="Scout",
        role="Looks up.",
        instructions="",
        effort=None,
        approvals=None,
        tools=["read_file", "browser_action_run", "browser_action_save", "consult", "track_coding_work", "react"],
    )
    assert _checked(request, frozenset({"read_file"})).tools == request.tools
    with pytest.raises(InvalidValueError, match="no_such_tool"):
        _checked(request.model_copy(update={"tools": ["no_such_tool"]}), frozenset({"read_file"}))


def test_a_maker_allowed_to_save_a_note_hands_on_no_other_write() -> None:
    maker: frozenset[str] = frozenset(with_action_grants(current_tool_names(["read_file", "memory_save"])))
    assert agent_tools(["memory_save"], maker) == ("memory_save",)
    with pytest.raises(ToolInputError, match="memory_forget"):
        agent_tools(["memory_forget"], maker)
    with pytest.raises(ToolInputError, match="memory"):
        agent_tools(["memory"], maker)
    # A maker that has the whole tool hands on any one of its actions.
    whole: frozenset[str] = frozenset(with_action_grants(["memory"]))
    assert agent_tools(["memory_forget"], whole) == ("memory_forget",)


def test_a_list_made_when_the_writes_were_three_tools_grants_the_actions_it_named_and_no_more() -> None:
    assert allowed_memory_actions(()) is None
    assert allowed_memory_actions(("read_file", "memory")) is None
    assert allowed_memory_actions(("read_file", "memory_save")) == {"save"}
    assert allowed_memory_actions(("memory_update", "memory_forget")) == {"update", "forget"}
    assert allowed_memory_actions(("read_file", "memory_search")) == frozenset()


@pytest.mark.asyncio
async def test_an_agent_allowed_only_to_save_a_note_cannot_rewrite_or_forget_one() -> None:
    ctx = _agent_context(("read_file", "memory_save"))
    saved = await _TOOL.prepare({"action": "save", "content": "The owner likes tea."}, ctx)
    assert saved.action.tool == "memory_save"
    for arguments in (
        {"action": "update", "memory_id": "mem_abcd1234", "content": "A new note.", "tags": []},
        {"action": "forget", "memory_id": "mem_abcd1234"},
    ):
        with pytest.raises(ToolInputError, match="may use the actions save only"):
            await _TOOL.prepare(arguments, ctx)


@pytest.mark.asyncio
async def test_an_agent_whose_list_names_memory_may_use_every_action() -> None:
    rewrite = {"action": "update", "memory_id": "mem_abcd1234", "content": "A new note.", "tags": []}
    updated = await _TOOL.prepare(rewrite, _agent_context(("memory",)))
    assert updated.action.tool == "memory_update"
