"""Which calls, read from a run's events, keep it from going on by itself after the Claude plan's reset (item 4209)."""

import pytest

from dotagent.agent.resume import plan_limit_held_tools
from dotagent.core.types import JsonObject
from dotagent.store.models import EventRecord
from dotagent.tools.files import build_file_tools
from dotagent.tools.web import build_web_tools

_TOOLS = {tool.spec.name: tool for tool in (*build_file_tools(), *build_web_tools())}
_NESTED: dict[str, str] = {"via": "code", "parent_call_id": "c0"}


def _start(tool: str, call_id: str = "c1", run_id: str = "run", **more: str) -> tuple[str, str, JsonObject]:
    return "tool_call", run_id, {"call_id": call_id, "tool": tool, "args": {}, "timeout_s": 60.0, **more}


def _result(tool: str, call_id: str = "c1", run_id: str = "run", **more: str) -> tuple[str, str, JsonObject]:
    return "tool_result", run_id, {"call_id": call_id, "tool": tool, "ok": True, **more}


@pytest.mark.parametrize(
    ("told", "held"),
    [
        pytest.param([_start("shell"), _result("shell")], [], id="ended"),
        pytest.param([_start("shell")], ["shell"], id="cut"),
        pytest.param([_start("shell", run_id="helper"), _result("shell")], ["shell"], id="a helper's, cut"),
        pytest.param([_start("shell"), _result("web_fetch")], ["shell"], id="another tool's result"),
        pytest.param([_start("shell"), _start("shell"), _result("shell")], ["shell"], id="one of two of one id"),
        pytest.param([_start("shell", **_NESTED), _result("shell")], ["shell"], id="a nested one, cut"),
        pytest.param([_start("read_file")], [], id="a file read"),
        # What a search sends out is in its query, which its event may show masked.
        pytest.param([_start("web_search")], ["web_search"], id="a search"),
        pytest.param([_start("mcp__files__read_file")], ["mcp__files__read_file"], id="a server's read"),
    ],
)
def test_a_call_that_may_have_gone_out_holds_the_run(told: list[tuple[str, str, JsonObject]], held: list[str]) -> None:
    events = [
        EventRecord(id=number, run_id=run_id, ts=0.0, kind=kind, data=data)
        for number, (kind, run_id, data) in enumerate(told, 1)
    ]
    assert plan_limit_held_tools((), events, _TOOLS) == held
