"""A failed call of a server is told apart from an empty or short result (item 3634): the words that say so are Dot's,
outside the fence, so a server cannot write them into a result nor leave them out of an error."""

from pathlib import Path

import pytest
from mcp.types import CallToolResult, TextContent

from dotagent.tools.mcp_result import render_call_result

LIMIT: int = 2000


async def _render(text: str | None, failed: bool, work: Path) -> str:
    content: list[TextContent] = [] if text is None else [TextContent(type="text", text=text)]
    reply: CallToolResult = CallToolResult(content=content, is_error=failed)
    result = await render_call_result("fixture", "count", reply, LIMIT, 256, 70, "nnnnnn", work)
    assert result.is_error is failed and len(result.text) <= LIMIT + 300
    return result.text


@pytest.mark.parametrize("text", ["0", None, "row\n" * 2000])
async def test_the_model_reads_that_a_call_failed(text: str | None, tmp_path: Path) -> None:
    good: str = await _render(text, False, tmp_path / "good")
    bad: str = await _render(text, True, tmp_path / "bad")
    assert good.startswith("<mcp_content ")
    first, rest = bad.split("\n", 1)
    assert "FAILED" in first and rest.startswith("<mcp_content ")
