"""One disposable local protocol session: render what the SDK actually sends, with no network or model."""

import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from dotagent.tools.mcp_result import render_call_result

_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "mcp_fixture_server.py"


async def test_real_stdio_session_keeps_both_answer_forms_and_survives_an_error(tmp_path: Path) -> None:
    params = StdioServerParameters(command=sys.executable, args=[str(_FIXTURE)])
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        bad = await session.call_tool("explode", {"reason": "fixture"})
        error = await render_call_result("local", "explode", bad, 800, 256, 70, "proof", tmp_path)
        assert error.is_error and error.untrusted and "Error executing tool explode" in error.text
        scalar = await session.call_tool("add", {"a": 2, "b": 3})
        mixed = await render_call_result("local", "add", scalar, 800, 256, 70, "proof", tmp_path)
        assert mixed.text.splitlines()[1:-1] == ["5", '{"result":5}'] and mixed.untrusted and not mixed.is_error
        record = await session.call_tool("counts", {})
        once = await render_call_result("local", "counts", record, 800, 256, 70, "proof", tmp_path)
        assert json.loads("\n".join(once.text.splitlines()[1:-1])) == {"apples": 3, "pears": 5}
        picture = await session.call_tool("picture", {})
        image = await render_call_result("local", "picture", picture, 800, 256, 70, "proof", tmp_path)
        assert len(image.images) == 1 and image.text.splitlines()[1:-1] == ["[image 1: 8x8px]"]
