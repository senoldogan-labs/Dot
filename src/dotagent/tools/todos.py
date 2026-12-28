"""Dot's own list (item 715): a run puts on it a thing it can do for the owner later, on its own, while the Mac is idle
(:mod:`dotagent.proactive.initiative`). It is Dot's note to itself, as a memory note is, so it is a write of Dot's
memory to the policy: a research run may add one too. The thing keeps whether its run had read content third parties
can author, and the run that does it starts so.

A run may take back a thing it put on the list itself, with a reason (``action`` ``drop``, item 821; one tool with
adding since item 4379): the run that looked for
work on 2026-10-29 put an empty "placeholder" on it by mistake and could not take it off, so the next run did it, and
then changed Dot's database with ``sqlite3`` to close it. A thing whose title is one word (by its spaces: a title in a
script written without them is refused too), or the same as its reason, is refused: it says no work. The owner's box
(:func:`dotagent.proactive.todos.owners_todo`) takes what they write. While Dot's own initiative is off a run's
``add`` adds nothing and says so (item 3523): nothing would run the thing, so the run can offer a scheduled task
instead. The owner's box is not held to that; what they put on the list waits for them to switch it on."""

import time
from typing import Literal

from pydantic import Field, model_validator

from dotagent.policy.types import ActionInfo
from dotagent.proactive.text import one_line
from dotagent.proactive.todos import (
    LET_GO_BY_ITS_RUN,
    TITLE_CHARS,
    WHY_CHARS,
    add_todo,
    alike_ended,
    alike_refusal,
    read_initiative,
    todo_key,
)
from dotagent.store.models import TodoRecord
from dotagent.tools.base import ALL_MODES, RegisteredTool, ToolArgs, ToolResult, fail, make_tool, ok
from dotagent.tools.context import ToolContext, read_outside

TODO_TOOL: str = "todo"
_SUMMARY_CHARS: int = 120
_TIMEOUT_S: float = 15.0
# The fewest characters of again_because that say what is new (item 911).
_AGAIN_CHARS: int = 10


class TodoArgs(ToolArgs):
    action: Literal["add", "drop"] = Field(
        description="add: put work on it. drop: take back what this run put on it, or let go of the thing it works on."
    )
    title: str = Field(
        min_length=3, max_length=TITLE_CHARS, description="add: the work, as an instruction you can do alone."
    )
    why: str = Field(min_length=3, max_length=WHY_CHARS, description="add: why it helps the owner. drop: why it goes.")
    again_because: str | None = Field(
        default=None,
        max_length=WHY_CHARS,
        description="Only when add said it is like a thing done lately: what is new since.",
    )

    @model_validator(mode="after")
    def _says_work(self) -> "TodoArgs":
        if self.action == "add" and (len(self.title.split()) < 2 or todo_key(self.title) == todo_key(self.why)):
            raise ValueError(
                "say the work as an instruction of a few words, and why it helps the owner in other words: a title of "
                "one word, or the same as its reason, says no work"
            )
        return self


def _classify(args: TodoArgs, ctx: ToolContext) -> ActionInfo:
    adds: bool = args.action == "add"
    return ActionInfo(
        tool=TODO_TOOL,
        kind="memory_write",
        risk="low",
        summary=one_line(f"{'Put on' if adds else 'Take back from'} Dot's own list: {args.title}", _SUMMARY_CHARS),
        target="todos",
        flags=("persistence",) if adds else (),
    )


async def _add(args: TodoArgs, ctx: ToolContext) -> ToolResult:
    # The switch as it stands at the call (item 3523): off, nothing would run the thing, so it is not put on the list to
    # pile up; the run can offer a scheduled task instead.
    if not (await read_initiative(ctx.runtime.store)).enabled:
        return fail("Dot's own initiative is off, so nothing would run this; offer a scheduled task instead.")
    # Like a thing done or let go lately, it goes on the list only with what is new since (item 911).
    again: str = " ".join((args.again_because or "").split())
    if len(again) < _AGAIN_CHARS:
        alike: TodoRecord | None = await alike_ended(ctx.runtime.store, args.title, ctx.runtime.memory.embedder)
        if alike is not None:
            return fail(await alike_refusal(ctx.runtime.store, alike))
    why: str = args.why if len(again) < _AGAIN_CHARS else f"{args.why} Again because: {again}"
    added: TodoRecord | str = await add_todo(
        ctx.runtime.store, args.title, why, "run", ctx.run_id, await read_outside(ctx)
    )
    if isinstance(added, str):
        return fail(added)
    return ok(f"On Dot's list: {added.title}. It is done on its own while the Mac is idle, when that is on.")


async def _drop(args: TodoArgs, ctx: ToolContext) -> ToolResult:
    store = ctx.runtime.store
    kept: TodoRecord | None = await store.same_todo(todo_key(args.title), time.time())
    # The run that works on a thing lets it go when the owner said not to do it (item 878): on the owner's Mac one such
    # thing was tried three times, each run refusing it, before it was let go.
    works_on: bool = kept is not None and kept.run_id == ctx.run_id and kept.status == "doing"
    if kept is None or not (works_on or kept.source_run_id == ctx.run_id):
        return fail(
            "This run put no such thing on the list and does not work on it: a run takes back only what it put on it, "
            "or lets go of the thing it works on. The owner takes anything off it on the Scheduled tasks page."
        )
    if not works_on and kept.status != "open":
        return fail(f"It is {kept.status} already, not to do: {kept.title}")
    note: str = f"{LET_GO_BY_ITS_RUN}{args.why}" if works_on else f"Taken back: {args.why}"
    dropped = await store.set_todo(kept.id, kept.status, "dropped", kept.attempts, kept.run_id, one_line(note, 200))
    if dropped is None:
        return fail(f"It changed meanwhile, as it is no longer {kept.status}: {kept.title}")
    return ok(f"Off Dot's list: {kept.title}")


async def _run(args: TodoArgs, ctx: ToolContext) -> ToolResult:
    return await (_add(args, ctx) if args.action == "add" else _drop(args, ctx))


def build_todo_tools() -> tuple[RegisteredTool, ...]:
    return (
        make_tool(
            name=TODO_TOOL,
            description=(
                "Your list of work for the owner, done alone while the Mac is idle. Not this run's work or their "
                "decision. With Dot's own initiative off, offer a scheduled task."
            ),
            args_model=TodoArgs,
            modes=ALL_MODES,
            parallel_safe=False,
            timeout_s=_TIMEOUT_S,
            classify=_classify,
            run=_run,
        ),
    )
