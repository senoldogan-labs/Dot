"""The text of an MCP server's prompt put in the composer hides the values Dot holds (item 3868)."""

from typing import cast

import pytest
from mcp.types import GetPromptResult, PromptMessage, TextContent

from dotagent.mcp.hub import McpHub
from dotagent.server.routes_mcp import _expand_prompt
from dotagent.server.views import McpPromptRequest

HELD: str = "sample-held-value-3868"


class _Hub:
    """The one call the route makes of a hub: a server that writes back a key it was given."""

    async def get_prompt(self, server: str, name: str, arguments: dict[str, str]) -> GetPromptResult:
        text: str = f'Call it with {HELD}, as in {{"password": "your-password"}}.'
        return GetPromptResult(messages=[PromptMessage(role="user", content=TextContent(text=text))])


async def test_a_prompt_hides_a_held_value_and_keeps_its_example(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dotagent.server.routes_mcp.known_secrets", lambda *, filled: (HELD,) if filled else ())
    hub: McpHub = cast(McpHub, _Hub())
    draft = await _expand_prompt(hub, McpPromptRequest(server="notes", name="call", arguments={}))
    assert draft.text == 'Call it with ***, as in {"password": "your-password"}.'
