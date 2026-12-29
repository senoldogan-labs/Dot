"""The tools an agent's runs are bounded to (item 86): the ones its record names and the core ones every agent keeps,
or none at all for Dot and an agent that names none. One rule, read by Dot's own loop, a run handed to another
program's agent, and a command schedule (item 2323), which runs only for an agent whose tools hold the shell."""

from dotagent.store.db import Store
from dotagent.store.models import AgentRecord
from dotagent.tools.meta import ASK_SECRET_TOOL, ASK_USER_TOOL, FINISH_TOOL, USE_TOOLS_TOOL
from dotagent.tools.office import AGENTS_NOW_TOOL, CHATS_TOOL, READ_CHAT_TOOL, SEND_TO_CHAT_TOOL
from dotagent.tools.recall import RECALL_TOOL
from dotagent.tools.registry import offered_tool_names
from dotagent.tools.search_chats import SEARCH_CHATS_TOOL

# The tools every agent keeps whatever its list says (item 86): the ones that end a run, ask, and turn groups on.
# Every agent sees the others and reads their chats too (item 890), whatever tools its role names.
AGENT_CORE_TOOLS: tuple[str, ...] = (
    FINISH_TOOL,
    ASK_USER_TOOL,
    ASK_SECRET_TOOL,
    USE_TOOLS_TOOL,
    AGENTS_NOW_TOOL,
    # The chats of this Mac, found and read (item 953), so that an agent knows where a thing was talked about.
    CHATS_TOOL,
    READ_CHAT_TOOL,
    # What was said in any chat, found by its words (item 1740).
    SEARCH_CHATS_TOOL,
    # A note to the run at work in another chat (item 957), so that the agents talk across their chats.
    SEND_TO_CHAT_TOOL,
    # The ids a compaction note names are read back with it (item 924), whatever tools the agent's role names.
    RECALL_TOOL,
)
# The tool a command schedule's firing runs its command through (item 2323).
SHELL_TOOL: str = "shell"


def bounded_tools(agent: AgentRecord | None) -> frozenset[str] | None:
    """The tools the runs of ``agent`` are bounded to, with the core ones; ``None`` when they are not bounded: Dot's
    (``agent`` None) and an agent whose record names no tools."""
    if agent is None or not agent.tools:
        return None
    return frozenset(offered_tool_names(agent.tools)) | frozenset(AGENT_CORE_TOOLS)


async def agent_tools(store: Store, agent_id: str | None) -> frozenset[str] | None:
    """The tools the agent ``agent_id`` is bounded to (:func:`bounded_tools`); ``None`` for Dot and an agent not
    bounded."""
    return bounded_tools(None if agent_id is None else await store.get_agent(agent_id))


def runs_commands(bounded: frozenset[str] | None) -> bool:
    """Whether an agent bounded to ``bounded`` may run a command schedule (item 2323): its tools hold the shell."""
    return bounded is None or SHELL_TOOL in bounded


async def agent_runs_commands(store: Store, agent_id: str | None) -> bool:
    """Whether the agent ``agent_id`` (``None``: Dot) may run a command schedule, by the bounds its runs are held to."""
    return runs_commands(await agent_tools(store, agent_id))
