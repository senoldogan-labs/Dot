"""What a call of an MCP server's tool came to (item 4184: kept apart from
:mod:`dotagent.mcp.types`, which the store reaches, so importing the store
pulls in no MCP library)."""

from mcp.types import CallToolResult

from dotagent.core.types import FrozenModel
from dotagent.mcp.elicitation import ElicitationRecord


class McpAnswer(FrozenModel):
    """What a call of a server's tool came to: its result, and the requests for input the server made while it ran,
    each with Dot's answer (item 2330), in the order they came."""

    result: CallToolResult
    elicitations: tuple[ElicitationRecord, ...]
