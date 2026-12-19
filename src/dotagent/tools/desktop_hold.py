"""Bind a desktop mutation to the ownership generation it was prepared in, before any approval wait."""

from dataclasses import replace

from dotagent.core.types import JsonObject
from dotagent.tools.base import PreparedCall, RegisteredTool, ToolResult
from dotagent.tools.context import ToolContext


def planned_input(tool: RegisteredTool) -> RegisteredTool:
    async def prepare(raw: JsonObject, ctx: ToolContext) -> PreparedCall:
        hold = ctx.runtime.desktop.remote_hold
        epoch = hold.ticket()
        call = await tool.prepare(raw, ctx)

        async def run(context: ToolContext) -> ToolResult:
            with hold.plan(epoch):
                return await call.run(context)

        return replace(call, run=run)

    return replace(tool, prepare=prepare)
