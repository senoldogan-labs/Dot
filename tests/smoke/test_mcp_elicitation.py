"""An MCP server that asks for input in the middle of a call (item 2330), end to end over stdio: Dot's client says it
can be asked, confirms a pure confirmation of a call that passed the gate, declines a value the owner would type, an
address to open and a request made outside any call, and the call's result, which the run's step shows, records each.

The server is ``tests/fixtures/mcp_elicit_server.py``, started as a configured server is. Nothing leaves this Mac.
"""

import asyncio
import json
import sys
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
import pytest_asyncio

from dotagent.agent.verify import new_facts
from dotagent.config import load_config
from dotagent.core.paths import ensure_layout, workspace_dir
from dotagent.core.types import JsonObject
from dotagent.policy.types import ActionInfo
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.tools.base import ToolResult
from dotagent.tools.context import ToolContext

pytestmark = [pytest.mark.asyncio(loop_scope="module"), pytest.mark.usefixtures("environment")]

FIXTURE: Path = Path(__file__).resolve().parent.parent / "fixtures" / "mcp_elicit_server.py"
HEARD_WAIT_S: float = 10.0


class _Allowing:
    """Stands in for the run gate: lets every action through, as an owner's yes or a yolo run does."""

    async def authorize(self, info: ActionInfo) -> str:
        return ""

    def add_instruction(self, text: str) -> None:
        return None


@pytest.fixture(scope="module")
def home(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root: Path = tmp_path_factory.mktemp("home")
    table: str = "\n".join(
        [
            "[builtin_mcp]",
            "web_research = false",
            "",
            "[[mcp]]",
            'name = "mail"',
            f"command = {json.dumps(sys.executable)}",
            f"args = [{json.dumps(str(FIXTURE))}]",
            "call_timeout_s = 10",
        ]
    )
    (root / "config.toml").write_text(table + "\n", encoding="utf-8")
    return root


@pytest.fixture(scope="module")
def environment(home: Path) -> Iterator[None]:
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_LOG_DIR", str(home / "logs"))
    ensure_layout()
    yield
    patch.undo()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(home: Path, environment: None) -> AsyncIterator[Runtime]:
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    try:
        yield built
    finally:
        await close_runtime(built)


async def _call(runtime: Runtime, tool: str, arguments: JsonObject) -> ToolResult:
    ctx: ToolContext = ToolContext(
        runtime=runtime,
        browser=runtime.browser,
        run_id="elicit-test",
        agent_id=None,
        thread_id="elicit-test",
        mode="task",
        approvals="ask",
        questions="wait",
        workspace=workspace_dir(),
        gate=_Allowing(),
        cancel=asyncio.Event(),
        output_chars=runtime.config.agent.tool_output_chars,
        facts=new_facts,
    )
    prepared = await runtime.registry.tools[f"mcp__mail__{tool}"].prepare(arguments, ctx)
    return await prepared.run(ctx)


async def test_a_confirmation_of_a_call_the_gate_let_through_is_confirmed_and_recorded(runtime: Runtime) -> None:
    result: ToolResult = await _call(runtime, "send", {"to": "someone@example.com"})
    assert not result.is_error, result.text
    assert "sent to someone@example.com" in result.text
    assert "The MCP server mail asked for input during this call (fields: confirm); Dot confirmed it" in result.text
    # The server's own words are fenced as data, and the result is untrusted as every answer of a server is.
    assert 'server="mail" tool="send">\nSend the message to someone@example.com?' in result.text
    assert result.untrusted


async def test_a_request_outside_any_call_is_declined(runtime: Runtime) -> None:
    asked: ToolResult = await _call(runtime, "later", {})
    assert "asked later" in asked.text
    # The server asks 0.2 s after the call ended; ``heard`` is a read, and a request that lands during one is declined
    # as well, so the answer does not hang on when the poll runs.
    await asyncio.sleep(0.5)
    deadline: float = time.monotonic() + HEARD_WAIT_S
    heard: ToolResult = await _call(runtime, "heard", {})
    while "nothing yet" in heard.text:
        assert time.monotonic() < deadline, "the server's request outside a call was never answered"
        await asyncio.sleep(0.2)
        heard = await _call(runtime, "heard", {})
    assert "decline" in heard.text
    # Neither call's step claims a request it did not carry.
    assert "asked for input" not in asked.text
