"""Tool contract: validated arguments, a classified action, and a result the model can read."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from pydantic import BaseModel, BeforeValidator, ConfigDict, JsonValue, ValidationError

from dotagent.core.errors import ToolExecutionError, ToolInputError
from dotagent.core.outcomes import StepTally
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.types import ImageData, ToolSpec
from dotagent.policy.types import ActionInfo
from dotagent.store.models import RunMode
from dotagent.tools.context import ToolContext
from dotagent.tools.schema import tool_parameters_schema

ALL_MODES: frozenset[RunMode] = frozenset({"task", "chat", "research"})
ACTING_MODES: frozenset[RunMode] = frozenset({"task", "chat"})
TASK_MODES: frozenset[RunMode] = frozenset({"task", "research"})


class ToolArgs(BaseModel):
    """Base for tool argument models: unknown fields are rejected so typos surface immediately."""

    model_config = ConfigDict(extra="forbid")


def at_most(bound: float) -> BeforeValidator:
    """A number past ``bound`` read as ``bound`` (item 879), for a field whose bound only keeps a call short: a wait
    or how many results. On the owner's Mac a model asked 120 s of a 60 s wait or 50 of 20 notes, and each call was
    refused and sent again for nothing. Never for an amount, a count of actions or anything the bound protects."""

    def cap(value: object) -> object:
        if isinstance(value, int | float) and not isinstance(value, bool) and value > bound:
            return bound
        return value

    return BeforeValidator(cap)


class ToolResult(FrozenModel):
    """What the model reads back. ``untrusted`` marks text that other people or programs can author (what an
    application shows on the screen): the run counts it as untrusted input from then on.

    ``images`` are what a model is shown. ``shown_images``, when set, are what is kept for the owner instead: a
    browser screenshot whose model picture carries ref marks and whose kept picture does not. ``steered`` marks an
    error result that is Dot's rule turning the call another way (:class:`dotagent.core.errors.ToolSteer`, item 1722),
    not a failure."""

    text: str
    images: tuple[ImageData, ...]
    is_error: bool
    untrusted: bool = False
    shown_images: tuple[ImageData, ...] = ()
    # What the steps of an act call came to, counted (item 1744): ``None`` for every other call.
    tally: StepTally | None = None
    # Whether a write read its file back from disk and found the very bytes it wrote (item 2568): the write's own record
    # that it held, so it leaves no act for a later look to prove. Set by that read-back alone, never by a tool's name.
    read_back: bool = False
    # A write that changed its file on disk but whose read-back did not show the bytes it meant (item 2568): a failed
    # call that still leaves its file act open, so the run must look at the file before it ends done.
    unheld_write: bool = False
    # An owner question a tool actually left or got an answer to, not one refused by the broker.
    owner_question_shown: bool = False
    steered: bool = False
    # A call the tool or the policy said no to (item 2245): the model reads it as an error, but nothing failed at its
    # work — the call did not run, and the run neither retries it nor finds a way around it. ``clears_on`` names the
    # tool whose success buys that same call one more try — a scan refused for having no scope, whose tool says to
    # register the scope and scan again — once and only once, and empty for one nothing short of a new run buys.
    refused: bool = False
    clears_on: str = ""


def ok(text: str) -> ToolResult:
    return ToolResult(text=text, images=(), is_error=False)


def fail(text: str) -> ToolResult:
    return ToolResult(text=text, images=(), is_error=True)


def refuse(text: str, clears_on: str = "") -> ToolResult:
    """A call the tool or the policy says no to (item 2245): the model reads it as an error it must not retry, and it is
    not a failure of the work — the call did not run. The first refusal is an answer, with the way forward it names; the
    same call refused a second time ends the run. ``clears_on`` names the tool whose success buys that same call one
    more try, once and only once."""
    return ToolResult(text=text, images=(), is_error=True, refused=True, clears_on=clears_on)


def ok_with_images(text: str, images: tuple[ImageData, ...], shown: tuple[ImageData, ...] = ()) -> ToolResult:
    return ToolResult(text=text, images=images, is_error=False, shown_images=shown)


def mark_untrusted(result: ToolResult) -> ToolResult:
    """The same result, flagged as carrying content that a third party can write."""
    return result.model_copy(update={"untrusted": True})


def text_room(output_chars: int, headroom: int) -> int:
    """The characters of page or window text that one result of ``output_chars`` carries next to ``headroom`` for the
    rest of it, and never less than half the result: a small model window shortens the text instead of leaving none
    (item 156)."""
    return max(output_chars // 2, output_chars - headroom)


@dataclass(frozen=True)
class PreparedCall:
    """A call whose arguments validated: the classified action plus the coroutine that performs it.

    ``action`` is the step as everything that records or shows it reads it. ``weighed`` is the same step as the run and
    the page wrote it, for a tool that masks ``action`` (the browser and web tools take the values a login filled out of
    its summary and target, item 621): the owner's rules are matched against it, so that a rule fits a step alike
    whether or not a word in it is the password. ``None`` for a tool whose action is as it was classified."""

    action: ActionInfo
    run: Callable[[ToolContext], Awaitable[ToolResult]]
    weighed: ActionInfo | None = None


@dataclass(frozen=True)
class CallTraits:
    """What the executor holds a call to: whether it may run beside the calls next to it, its own time limit and
    whether a failed one is tried once more (a read only)."""

    parallel_safe: bool
    timeout_s: float
    retry: bool


@dataclass(frozen=True)
class RegisteredTool:
    """A tool. ``traits`` is for a tool whose arguments choose between kinds of work with different limits
    (``web_fetch``'s ``mode``, item 2773): it answers for the raw arguments of a call, and ``parallel_safe`` and
    ``timeout_s`` are then the widest of its kinds; a tool without it is held to those two for every call."""

    spec: ToolSpec
    modes: frozenset[RunMode]
    parallel_safe: bool
    timeout_s: float
    prepare: Callable[[JsonObject, ToolContext], Awaitable[PreparedCall]]
    traits: Callable[[JsonObject], CallTraits] | None = None


type ErrorPath = tuple[int | str, ...]


def _properties_of(node: JsonValue) -> JsonObject:
    """The field schemas of an object schema; empty for anything else."""
    if isinstance(node, dict):
        properties: JsonValue = node.get("properties")
        if isinstance(properties, dict):
            return properties
    return {}


def _fields_at(schema: JsonObject, path: ErrorPath) -> list[str] | None:
    """The field names of the object that ``path`` (field names and list positions) reaches from the root of the
    schema; ``None`` when the path ends at something that is not an object with known fields."""
    node: JsonValue = schema
    for part in path:
        if not isinstance(node, dict):
            return None
        node = node.get("items") if isinstance(part, int) else _properties_of(node).get(part)
    if isinstance(node, dict) and isinstance(node.get("properties"), dict):
        return list(_properties_of(node))
    return None


def _owner_path(location: ErrorPath) -> ErrorPath:
    """The object an error is about: the one that holds the bad field, or the object itself when a check of the
    whole object failed."""
    return location[:-1] if location and isinstance(location[-1], str) else location


def _path_label(path: ErrorPath) -> str:
    """``steps[]`` for ``("steps", 3)``: the valid fields are the same for every list item."""
    return "".join("[]" if isinstance(part, int) else f".{part}" for part in path).removeprefix(".")


def _valid_field_hints(locations: list[ErrorPath], schema: JsonObject) -> list[str]:
    """One line per object that has an error, naming the fields that object accepts."""
    hints: dict[str, str] = {}
    for location in locations:
        owner: ErrorPath = _owner_path(location)
        label: str = _path_label(owner)
        fields: list[str] | None = _fields_at(schema, owner)
        if fields is None or label in hints:
            continue
        listed: str = ", ".join(fields) if fields else "(none)"
        hints[label] = f"Valid fields of {label}: {listed}." if label else f"Valid parameters: {listed}."
    return list(hints.values())


def describe_validation_error(tool_name: str, exc: ValidationError, schema: JsonObject) -> str:
    """What the model reads when its arguments are refused: each problem, then the fields that each object with a
    problem accepts, so a wrong name inside a nested step is answered with the names of a step. Arguments are checked
    before anything runs, so the message says that no step of a refused batch was done."""
    problems: list[str] = []
    locations: list[ErrorPath] = []
    for error in exc.errors():
        locations.append(error["loc"])
        problems.append(f"{'.'.join(str(part) for part in error['loc']) or '(arguments)'}: {error['msg']}")
    return " ".join(
        [
            f"Invalid arguments for {tool_name}: {'; '.join(problems)}.",
            *_valid_field_hints(locations, schema),
            "Nothing was run: send the whole call again, corrected.",
        ]
    )


def _build[A: ToolArgs](
    name: str,
    description: str,
    args_model: type[A],
    modes: frozenset[RunMode],
    parallel_safe: bool,
    timeout_s: float,
    classify: Callable[[A, ToolContext], Awaitable[ActionInfo]],
    run: Callable[[A, ToolContext, ActionInfo], Awaitable[ToolResult]],
) -> RegisteredTool:
    schema: JsonObject = tool_parameters_schema(args_model)

    async def prepare(raw: JsonObject, ctx: ToolContext) -> PreparedCall:
        try:
            args: A = args_model.model_validate(raw)
        except ValidationError as exc:
            raise ToolInputError(describe_validation_error(name, exc, schema), {"tool": name, "received": raw}) from exc
        action: ActionInfo = await classify(args, ctx)

        async def execute(context: ToolContext) -> ToolResult:
            return await run(args, context, action)

        return PreparedCall(action=action, run=execute)

    return RegisteredTool(
        spec=ToolSpec(name=name, description=description, parameters=schema),
        modes=modes,
        parallel_safe=parallel_safe,
        timeout_s=timeout_s,
        prepare=prepare,
    )


def make_tool[A: ToolArgs](
    name: str,
    description: str,
    args_model: type[A],
    modes: frozenset[RunMode],
    parallel_safe: bool,
    timeout_s: float,
    classify: Callable[[A, ToolContext], ActionInfo],
    run: Callable[[A, ToolContext], Awaitable[ToolResult]],
) -> RegisteredTool:
    """A tool whose action can be classified from its arguments alone."""

    async def classify_now(args: A, ctx: ToolContext) -> ActionInfo:
        return classify(args, ctx)

    async def run_authorized(args: A, ctx: ToolContext, authorized: ActionInfo) -> ToolResult:
        return await run(args, ctx)

    return _build(name, description, args_model, modes, parallel_safe, timeout_s, classify_now, run_authorized)


def _described(action: ActionInfo) -> JsonObject:
    flags: list[JsonValue] = list(action.flags)
    return {"summary": action.summary, "flags": flags}


def make_path_tool[A: ToolArgs](
    name: str,
    description: str,
    args_model: type[A],
    modes: frozenset[RunMode],
    parallel_safe: bool,
    timeout_s: float,
    classify: Callable[[A, ToolContext], ActionInfo],
    run: Callable[[A, ToolContext, ActionInfo], Awaitable[ToolResult]],
) -> RegisteredTool:
    """A tool whose action is classified from its arguments and the files they name as they are on disk. It is
    classified again as it starts, with no wait between that and ``run``, and refused when that differs from the action
    that was authorised: a link moved while the call waited for its approval, or a path that became one, would have it
    work on a file it was not allowed to. ``run`` receives the action that was authorised, so that what it acts on is
    what was checked (its ``target``, or the ``bundle`` it named) and not a path resolved again."""

    async def classify_now(args: A, ctx: ToolContext) -> ActionInfo:
        return classify(args, ctx)

    return make_live_path_tool(name, description, args_model, modes, parallel_safe, timeout_s, classify_now, run)


def make_live_path_tool[A: ToolArgs](
    name: str,
    description: str,
    args_model: type[A],
    modes: frozenset[RunMode],
    parallel_safe: bool,
    timeout_s: float,
    classify: Callable[[A, ToolContext], Awaitable[ActionInfo]],
    run: Callable[[A, ToolContext, ActionInfo], Awaitable[ToolResult]],
) -> RegisteredTool:
    """As :func:`make_path_tool`, for a classification that itself waits or takes time -- judging a command line on
    a worker thread, so the loop goes on meanwhile (item 4211). It is still classified again as it starts and
    refused when that differs from the action that was authorised."""

    async def run_authorized(args: A, ctx: ToolContext, authorized: ActionInfo) -> ToolResult:
        now: ActionInfo = await classify(args, ctx)
        if now != authorized:
            raise ToolExecutionError(
                "the call was not run: what it names changed while it waited (a path leads elsewhere now, or the page "
                "is another); call the tool again",
                {"tool": name, "authorized": _described(authorized), "now": _described(now)},
            )
        return await run(args, ctx, authorized)

    return _build(name, description, args_model, modes, parallel_safe, timeout_s, classify, run_authorized)


def make_live_tool[A: ToolArgs](
    name: str,
    description: str,
    args_model: type[A],
    modes: frozenset[RunMode],
    parallel_safe: bool,
    timeout_s: float,
    classify: Callable[[A, ToolContext], Awaitable[ActionInfo]],
    run: Callable[[A, ToolContext], Awaitable[ToolResult]],
) -> RegisteredTool:
    """A tool that must inspect live state (a page, a window), or take time judging what it is about to do on a
    worker thread (a command line, item 4211), to classify it."""

    async def run_authorized(args: A, ctx: ToolContext, authorized: ActionInfo) -> ToolResult:
        return await run(args, ctx)

    return _build(name, description, args_model, modes, parallel_safe, timeout_s, classify, run_authorized)


def make_reviewed_tool[A: ToolArgs](
    name: str,
    description: str,
    args_model: type[A],
    modes: frozenset[RunMode],
    parallel_safe: bool,
    timeout_s: float,
    classify: Callable[[A, ToolContext], Awaitable[ActionInfo]],
    run: Callable[[A, ToolContext, ActionInfo], Awaitable[ToolResult]],
) -> RegisteredTool:
    """A tool that looks again, as it runs, at what it was authorised for: the screen before each of its steps, or the
    page, the login or the note its action names. ``run`` receives the action that was authorised up front; it asks
    ``ctx.gate`` again for any step that turns out to be riskier than that, and refuses one whose target changed."""
    return _build(name, description, args_model, modes, parallel_safe, timeout_s, classify, run)
