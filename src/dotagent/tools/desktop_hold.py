"""Bind a desktop mutation to the ownership generation it was prepared in, before any approval wait."""

from dataclasses import replace

from dotagent.core.types import JsonObject
from dotagent.desktop.remote_hold import DesktopInputPaused
from dotagent.tools.base import PreparedCall, RegisteredTool, ToolResult
from dotagent.tools.context import ToolContext


def planned_input(tool: RegisteredTool) -> RegisteredTool:
    async def prepare(raw: JsonObject, ctx: ToolContext) -> PreparedCall:
        hold = ctx.runtime.desktop.remote_hold
        epoch = hold.ticket()
        call = await tool.prepare(raw, ctx)
        # The pace rows already taken back for this prepared call (item 4142), so a second refusal of the same
        # call cannot take the same place back twice.
        taken_back: set[int] = set()

        async def run(context: ToolContext) -> ToolResult:
            entered = False
            try:
                with hold.plan(epoch):
                    entered = True
                    return await call.run(context)
            except DesktopInputPaused:
                # Refused at the door, before the call started (item 4142): nothing went out, so the pace the
                # gate counted for this call goes back, once. A pause from inside the call keeps it counted, as
                # something may have gone out, and a payment's spend never goes back this way.
                counted = context.counted
                if (
                    not entered
                    and counted is not None
                    and counted.pace_row is not None
                    and counted.pace_row not in taken_back
                ):
                    taken_back.add(counted.pace_row)
                    await context.runtime.store.uncount_step(counted.model_copy(update={"spend_row": None}))
                raise

        return replace(call, run=run)

    return replace(tool, prepare=prepare)
