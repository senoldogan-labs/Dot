"""Item 4098: what a failed call tells the model."""

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from dotagent.agent.executor import ToolOutcome, execute_calls
from dotagent.agent.loop import _turned_on
from dotagent.core.types import JsonObject
from dotagent.llm.call_markup import reply_without_call_markup, written_call_only
from dotagent.llm.types import ModelReply, ToolCall, ToolSpec, Usage, invalid_arguments
from dotagent.llm.wire import parse_tool_arguments
from dotagent.policy.types import ActionInfo
from dotagent.tools.base import PreparedCall, RegisteredTool, ToolResult, ok
from dotagent.tools.context import ToolContext
from dotagent.tools.registry import ToolRegistry

RAN: list[str] = []


def _tool(name: str, required: tuple[str, ...] = (), result: ToolResult | None = None) -> RegisteredTool:
    async def prepare(raw: JsonObject, ctx: ToolContext) -> PreparedCall:
        async def run(context: ToolContext) -> ToolResult:
            RAN.append(name)
            return result if result is not None else ok(f"{name} ran")

        return PreparedCall(
            action=ActionInfo(tool=name, kind="read", risk="safe", summary=name, target="", flags=()), run=run
        )

    return RegisteredTool(
        spec=ToolSpec(
            name=name,
            description=name,
            parameters={"type": "object", "properties": {}, "required": list(required)},
        ),
        modes=frozenset({"task"}),
        parallel_safe=False,
        timeout_s=5.0,
        prepare=prepare,
    )


class _Bus:
    def __init__(self) -> None:
        self.narrating = asyncio.Lock()

    async def emit(self, *args: object) -> None:
        return None


class _Store:
    async def save_images(self, images: object) -> list[str]:
        return []

    async def events_of_kind(self, *args: object) -> list[object]:
        return []


class _Gate:
    tainted = False

    def __init__(self, refuse: bool = False) -> None:
        self.refuse = refuse

    async def authorize_recorded(self, *args: object, **kwargs: object) -> object:
        if self.refuse:
            from dotagent.core.errors import PolicyDenied

            raise PolicyDenied("no", {})
        return SimpleNamespace(note="", decision=None, allowance=None, counted=None)

    async def wait_free(self) -> float:
        return 0.0

    def observe(self, action: object) -> None:
        return None

    def taint(self) -> None:
        return None


def _ctx(registry: ToolRegistry, gate: _Gate) -> ToolContext:
    runtime = SimpleNamespace(
        bus=_Bus(),
        store=_Store(),
        registry=registry,
        peers=SimpleNamespace(conflict=lambda *a: None, take=lambda *a: None, saw=lambda *a: None),
        approvals=SimpleNamespace(take_allowance=lambda *a: None),
    )
    return ToolContext(
        runtime=runtime,  # type: ignore[arg-type]
        browser=SimpleNamespace(),  # type: ignore[arg-type]
        run_id="r1",
        agent_id=None,
        thread_id="t1",
        mode="task",
        approvals="supervised",
        questions="ask",
        workspace=Path("."),
        gate=gate,  # type: ignore[arg-type]
        cancel=asyncio.Event(),
        output_chars=4000,
        facts=SimpleNamespace,  # type: ignore[arg-type,return-value]
    )


async def _run(
    calls: list[ToolCall],
    tools: list[RegisteredTool],
    hidden: dict[str, str] | None = None,
    gate: _Gate | None = None,
    offered: tuple[str, ...] = (),
    cut_last: bool = False,
) -> list[ToolOutcome]:
    RAN.clear()
    registry = ToolRegistry(tools={tool.spec.name: tool for tool in tools})
    used_gate = gate or _Gate()
    return await execute_calls(
        calls,
        registry,
        hidden or {},
        offered,
        cut_last,
        _ctx(registry, used_gate),
        used_gate,
        1,
        lambda o: None,  # type: ignore[arg-type]
    )


def _call(name: str, arguments: JsonObject, call_id: str = "1") -> ToolCall:
    return ToolCall(id=call_id, name=name, arguments=arguments)


@pytest.mark.parametrize("raw", ["", "  "])
async def test_empty_arguments_run_a_tool_with_no_required_argument(raw: str) -> None:
    outcomes = await _run([_call("ping", parse_tool_arguments(raw))], [_tool("ping")])
    assert RAN == ["ping"] and not outcomes[0].result.is_error


async def test_empty_arguments_fail_naming_the_missing_required_argument() -> None:
    outcomes = await _run([_call("read_it", {})], [_tool("read_it", ("path", "offset"))])
    assert RAN == []
    assert outcomes[0].result.is_error
    assert "path" in outcomes[0].result.text and "offset" in outcomes[0].result.text


async def test_a_broken_or_refused_off_group_call_turns_nothing_on() -> None:
    hidden = {"browser_open": "browser"}
    broken = await _run([_call("browser_open", invalid_arguments("{no"))], [_tool("browser_open", ("url",))], hidden)
    assert "on now" not in broken[0].result.text
    assert _turned_on(broken, ["browser_open"], hidden, frozenset()) == ()
    missing = await _run([_call("browser_open", {})], [_tool("browser_open", ("url",))], hidden)
    assert "on now" not in missing[0].result.text
    assert _turned_on(missing, ["browser_open"], hidden, frozenset()) == ()
    refused = await _run(
        [_call("browser_open", {"url": "x"})], [_tool("browser_open", ("url",))], hidden, gate=_Gate(refuse=True)
    )
    assert "on now" not in refused[0].result.text
    assert _turned_on(refused, ["browser_open"], hidden, frozenset()) == ()


async def test_a_let_through_off_group_call_turns_its_group_on() -> None:
    hidden = {"browser_open": "browser"}
    outcomes = await _run([_call("browser_open", {"url": "x"})], [_tool("browser_open", ("url",))], hidden)
    assert "on now" in outcomes[0].result.text
    assert _turned_on(outcomes, ["browser_open"], hidden, frozenset()) == ("browser",)


async def test_an_unknown_tool_lists_only_the_tools_offered_this_run() -> None:
    tools = [_tool("offered_one"), _tool("group_off_one"), _tool("never_offered")]
    outcomes = await _run([_call("nope", {})], tools, offered=("offered_one",))
    assert "offered_one" in outcomes[0].result.text
    assert "group_off_one" not in outcomes[0].result.text
    assert "never_offered" not in outcomes[0].result.text


async def test_a_cut_reply_runs_non_last_calls_but_not_the_last() -> None:
    tools = [_tool("first"), _tool("last")]
    outcomes = await _run([_call("first", {}, "1"), _call("last", {}, "2")], tools, cut_last=True)
    assert RAN == ["first"]
    assert outcomes[1].result.is_error and "cut" in outcomes[1].result.text


@pytest.mark.parametrize(
    "text",
    [
        '<tool_call>{"name": "read_it", "arguments": {"path": "x"}}</tool_call>',
        '<function_calls><invoke name="read_it"><parameter name="path">x</parameter></invoke></function_calls>',
        '{"name": "read_it", "arguments": {"path": "x"}}',
        '```json\n{"tool": "read_it", "parameters": {"path": "x"}}\n```',
        '{"tool_calls": [{"id": "1", "type": "function", "function": {"name": "read_it", "arguments": "{}"}}]}',
        '[TOOL_CALLS] [{"name": "read_it", "arguments": {}}]',
        '<invoke name="read_it"></invoke>\n<invoke name="read_it"></invoke>',
        # Item 4148: no closing tag, but what follows goes on as a call, whole or cut short, or the reply ends there.
        "<tool_call>",
        "<tool_call>\n",
        "<tool_call>{",
        "<function_calls>",
        "<function_calls><invo",
        "<function_calls><invoke name",
        '<invoke name="read_it">',
        "<function=read_it>",
        '<tool_call>{"name": "read_it", "arguments": {"path": "x"}}',
        '<tool_call>{"name": "read_it", "arguments": {"path": "x"}',
        '<function_calls><invoke name="read_it"><parameter name="path">x</parameter>',
        '<function_calls><invoke name="read_it"><parameter name="path">a < b</parameter></invoke>',
        "<tool_call>\n<function=read_it>\n<parameter=path>\nx\n</parameter>\n</function>",
        '<invoke name="read_it"><parameter name="path">' + "a" * 100_000 + " < b",
    ],
)
def test_a_call_written_as_text_alone_is_known(text: str) -> None:
    assert written_call_only(text, {"read_it"})


@pytest.mark.parametrize(
    "text",
    [
        "Here is the answer.",
        '{"name": "Ada"}',
        '{"tool_calls": []}',
        '{"tool_calls": ["a", "b"]}',
        "<tool_call>{}</tool_call>\n\nHere is what I found: two files.",
        "<function_calls> opens a call. It ends with </function_calls>, and this is prose.",
        '{"name": "other", "input": {"a": 1}}',
        "Use <tool_call> to call a tool, like this: <tool_call>{}</tool_call>",
        # Item 4148: a sentence beginning with the literal tag is not a call.
        "<tool_call> is the tag some models write a call in.",
        '<invoke name="read_it"> opens a call in some formats.',
        "<function_calls> is a wrapper some models write calls in.",
        "<function_calls><invoke> are the two tags that open a call.",
        "<tool_call>{name, arguments} is the shape of a call.",
        "```\n```",
    ],
)
def test_prose_is_not_a_written_call(text: str) -> None:
    assert not written_call_only(text, {"read_it"})


def test_a_dsml_call_alone_marks_the_reply() -> None:
    bar = "\uff5cDSML\uff5c"
    reply = ModelReply(
        model="m",
        text=f'<{bar}tool_calls><{bar}invoke name="finish"></{bar}invoke></{bar}tool_calls>',
        thinking="",
        tool_calls=(),
        usage=Usage(input_tokens=0, output_tokens=0, cached_tokens=0),
        finish="stop",
        raw_finish="stop",
        raw=(),
    )
    cleaned = reply_without_call_markup(reply)
    assert cleaned.text == "" and cleaned.written_call
