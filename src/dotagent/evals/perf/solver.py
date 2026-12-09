"""The offline stand-in for a model in the timing harness (item 3031): it plays a task's reference plan, but reads each
page as a model does. An act step names its target by role and accessible name, and the solver finds the ref of that
element in the last snapshot the run was shown (taking a snapshot first when the last result held none), so that the
same plan runs against a page whose refs differ. It has no model wait, so a run on it measures what Dot itself spends:
the tools and the loop around them. It is a harness proof, never a measurement of a model (docs/development.md)."""

import re
from collections.abc import Sequence

from pydantic import JsonValue

from dotagent.core.errors import EvalError
from dotagent.core.types import JsonObject
from dotagent.evals.perf.types import Act, ActStep, Finish, Op, Open
from dotagent.llm.types import ChatRequest, DeltaSink, Message, ModelInfo, ModelReply, ToolCall, Usage
from dotagent.tools.meta import FINISH_TOOL

# The tools whose result is the page as it is now, with the refs of its elements.
_READS: frozenset[str] = frozenset({"browser_open", "browser_snapshot"})
_INPUT_TOKENS: int = 1000
_OUTPUT_TOKENS: int = 50


def ref_in(page: str, target: str) -> str | None:
    """The ref of the element ``target`` (``textbox "Full name"``) in the snapshot text ``page``, or ``None``."""
    match: re.Match[str] | None = re.search(rf"{re.escape(target)}[^\n]*?\[ref=([^\]]+)\]", page)
    return None if match is None else match.group(1)


def _last_tool(messages: Sequence[Message]) -> Message | None:
    for message in reversed(messages):
        if message.role == "tool":
            return message
    return None


class SnapshotSolver:
    """Answers each model call with the next step of its plan. A call after the plan's end, or a target the page does
    not show even in a fresh snapshot, is an error that fails the run and says so."""

    def __init__(self, name: str) -> None:
        self._name: str = name
        self._site: str = ""
        self._plan: tuple[Op, ...] = ()
        self._next: int = 0
        self._served: int = 0

    def use(self, site: str, plan: Sequence[Op]) -> None:
        """Start ``plan`` on the site at ``site``, for the next run; the solver is registered once for a whole home."""
        self._site = site
        self._plan = tuple(plan)
        self._next = 0

    @property
    def name(self) -> str:
        return self._name

    def _call(self, tool: str, arguments: JsonObject) -> ModelReply:
        self._served += 1
        call: ToolCall = ToolCall(id=f"call_{self._served}", name=tool, arguments=arguments)
        return ModelReply(
            model="solver",
            text="",
            thinking="",
            tool_calls=(call,),
            usage=Usage(input_tokens=_INPUT_TOKENS, output_tokens=_OUTPUT_TOKENS, cached_tokens=0),
            finish="tool_calls",
            raw_finish="tool_calls",
            raw=(),
        )

    def _steps(self, steps: Sequence[ActStep], page: str) -> list[JsonValue] | None:
        """The steps as an act call takes them, or ``None`` when one target is not in ``page``."""
        found: list[JsonValue] = []
        for step in steps:
            item: JsonObject = {"action": step.action}
            if step.target is not None:
                ref: str | None = ref_in(page, step.target)
                if ref is None:
                    return None
                item["ref"] = ref
            if step.text is not None:
                item["text"] = step.text
            if step.expect_text is not None:
                item["expect_text"] = step.expect_text
            found.append(item)
        return found

    def _act(self, act: Act, request: ChatRequest) -> ModelReply:
        last: Message | None = _last_tool(request.messages)
        seen: list[JsonValue] | None = (
            self._steps(act.steps, last.content) if last is not None and last.tool_name in _READS else None
        )
        if seen is not None:
            self._next += 1
            return self._call("browser_act", {"steps": seen})
        if last is not None and last.tool_name == "browser_snapshot":
            raise EvalError("the solver's target is not on the page", {"steps": [step.target for step in act.steps]})
        return self._call("browser_snapshot", {})

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if self._next >= len(self._plan):
            raise EvalError("the solver's plan has no step left", {"steps": len(self._plan)})
        op: Op = self._plan[self._next]
        match op:
            case Open():
                self._next += 1
                return self._call("browser_open", {"url": f"{self._site}{op.path}"})
            case Act():
                return self._act(op, request)
            case Finish():
                self._next += 1
                return self._call(FINISH_TOOL, {"answer": op.answer, "success": True})

    async def model_info(self, model: str) -> ModelInfo:
        return ModelInfo(id=model, vision=False, tools=True, thinking=False, efforts=(), free=False)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return (await self.model_info("solver"),)

    async def aclose(self) -> None:
        return None
