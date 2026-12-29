"""The set of tools a run can use, filtered by run mode."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from dotagent.core.errors import ConfigError
from dotagent.llm.types import ToolSpec
from dotagent.store.models import RunMode
from dotagent.tools.base import RegisteredTool

# Tools that became a part of another (items 2773 and 4408). A list of tools saved before (an agent's) still names the
# old one: it is read as the tool that has its work now.
RENAMED_TOOLS: dict[str, str] = {
    "web_crawl": "web_fetch",
    "web_extract": "web_fetch",
    "todo_add": "todo",
    "todo_drop": "todo",
    "read_agent_chat": "read_chat",
}
# Tools that became one action of another (item 2775), by the tool that has the action now. A saved list keeps the old
# name as a grant of that action alone (``dotagent.tools.memory.allowed_memory_actions`` reads it as a call is
# prepared): rewritten to the tool it would grant every action. The run is offered the tool. ``memory_search`` is not
# one: it is the read tool still, and allows no write.
ACTION_GRANTS: dict[str, str] = {
    "memory_save": "memory",
    "memory_update": "memory",
    "memory_forget": "memory",
    # ``scope`` (item 4377; ``dotagent.tools.scope.allowed_scope_actions`` reads them).
    "scope_add": "scope",
    "scope_list": "scope",
    # ``schedule_change`` (item 4384): the old tool set what a schedule runs first, and its name grants that alone.
    "schedule_watch": "schedule_change",
}
# Tools that are gone (items 4395, 4399 and 4408). A bot's saved list may still name one: it stays in the list and
# offers nothing, so that a change to the bot is not refused for it.
REMOVED_TOOLS: frozenset[str] = frozenset(
    {"browser_action_run", "browser_action_save", "consult", "track_coding_work", "react"}
)


def current_tool_names(names: Iterable[str]) -> tuple[str, ...]:
    """``names`` with each renamed tool (:data:`RENAMED_TOOLS`) as the tool it is now, each name once; a grant of one
    action (:data:`ACTION_GRANTS`) is kept as it is."""
    return tuple(dict.fromkeys(RENAMED_TOOLS.get(name, name) for name in names))


def offered_tool_names(names: Iterable[str]) -> tuple[str, ...]:
    """The tools a run bounded to the saved list ``names`` is offered: :func:`current_tool_names` with the tool each
    grant of one action is an action of."""
    current: tuple[str, ...] = current_tool_names(names)
    return tuple(dict.fromkeys((*current, *(ACTION_GRANTS[name] for name in current if name in ACTION_GRANTS))))


def with_action_grants(names: Iterable[str]) -> tuple[str, ...]:
    """``names`` with the grant of every action of each tool they name in full (``memory`` grants ``memory_save``,
    ``memory_update`` and ``memory_forget``), for a bound a narrower list is held within."""
    held: tuple[str, ...] = tuple(names)
    return tuple(dict.fromkeys((*held, *(grant for grant, tool in ACTION_GRANTS.items() if tool in held))))


@dataclass(frozen=True)
class ToolRegistry:
    tools: dict[str, RegisteredTool]


def build_registry(groups: Sequence[Sequence[RegisteredTool]]) -> ToolRegistry:
    """Merge tool groups; a name that appears twice is a configuration error."""
    merged: dict[str, RegisteredTool] = {}
    for group in groups:
        for tool in group:
            name: str = tool.spec.name
            if name in merged:
                raise ConfigError("two tools share a name", {"name": name})
            merged[name] = tool
    return ToolRegistry(tools=merged)


def tools_for_mode(registry: ToolRegistry, mode: RunMode) -> tuple[RegisteredTool, ...]:
    return tuple(tool for tool in registry.tools.values() if mode in tool.modes)


def specs_for_mode(registry: ToolRegistry, mode: RunMode) -> tuple[ToolSpec, ...]:
    return tuple(tool.spec for tool in tools_for_mode(registry, mode))
