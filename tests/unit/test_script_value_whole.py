"""A page script's value reaches code whole (item 4408): the cut to the browser's snapshot limit left the JSON of three
``code_run``s broken in the middle. A model's own call keeps the limit of what a model reads."""

import json
from types import SimpleNamespace
from typing import cast

import pytest

from dotagent.browser.types import ScriptRun
from dotagent.config import AppConfig, load_default_config
from dotagent.desktop.remote_hold import RemoteHold
from dotagent.tools.base import PreparedCall, RegisteredTool, ToolResult
from dotagent.tools.browser import build_browser_tools
from dotagent.tools.context import ToolContext

_URL: str = "https://example.com/list"
_CONFIG: AppConfig = load_default_config()
_VALUE: str = json.dumps(["row"] * 2500)


class _Browser:
    """A page whose script gives back a long list."""

    def current_url(self, thread_id: str) -> str:
        return _URL

    def held_back(self, thread_id: str, text: str) -> str:
        return text

    async def run_script_on(self, *_asked: object) -> ScriptRun:
        return ScriptRun(end="value", text=_VALUE, url=_URL, surprise=None, seconds=0.1)


@pytest.mark.parametrize(
    ("output_chars", "whole"),
    [(_CONFIG.code.result_chars, True), (_CONFIG.agent.tool_output_chars, False)],
    ids=["code", "model"],
)
async def test_a_scripts_value_is_cut_for_a_model_and_not_for_code(output_chars: int, whole: bool) -> None:
    ctx: ToolContext = cast(
        ToolContext,
        SimpleNamespace(
            thread_id="thr_1",
            approvals="yolo",
            browser=_Browser(),
            output_chars=output_chars,
            runtime=SimpleNamespace(config=_CONFIG, desktop=SimpleNamespace(remote_hold=RemoteHold(lambda *_: False))),
        ),
    )
    tool: RegisteredTool = next(tool for tool in build_browser_tools() if tool.spec.name == "browser_eval")
    prepared: PreparedCall = await tool.prepare({"script": "rows"}, ctx)
    result: ToolResult = await prepared.run(ctx)
    assert result.untrusted
    assert (_VALUE in result.text) is whole
    assert whole or len(result.text) <= output_chars
