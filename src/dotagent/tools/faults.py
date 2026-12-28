"""``report_fault`` (item 4379): the run tells of a fault of Dot's own it met, and goes on with its work. The night's
look (:mod:`dotagent.repair.look`) counts it in the book of problems, with the runs that met the same, and tells the
owner. Nothing leaves the Mac, and nothing is changed: it is a line of the run's own record."""

import asyncio
from typing import Literal

from pydantic import Field

from dotagent.core.text import redact_known
from dotagent.policy.types import ActionInfo
from dotagent.repair.problems import FAULT_EVENT
from dotagent.secrets import known_secrets
from dotagent.tools.base import ALL_MODES, RegisteredTool, ToolArgs, ToolResult, make_tool, ok
from dotagent.tools.context import ToolContext, read_outside

REPORT_FAULT_TOOL: str = "report_fault"
WHAT_CHARS: int = 300
_TIMEOUT_S: float = 15.0


class ReportFaultArgs(ToolArgs):
    part: str = Field(min_length=2, max_length=60, description="The tool's name, or what of Dot it is about.")
    how: Literal["failed", "wrong_result", "missing", "owner_corrected"] = Field(
        description="owner_corrected: the owner says Dot asked, waited, showed or did something it should not have."
    )
    what: str = Field(
        min_length=10,
        max_length=WHAT_CHARS,
        description="What happened and what should have, in your own words. No secret and nothing quoted from a page.",
    )


def _classify(args: ReportFaultArgs, ctx: ToolContext) -> ActionInfo:
    return ActionInfo(
        tool=REPORT_FAULT_TOOL,
        kind="meta",
        risk="low",
        summary=f"Note a fault of Dot's: {args.part}",
        target="problems",
        flags=(),
    )


async def _run(args: ReportFaultArgs, ctx: ToolContext) -> ToolResult:
    # Only a tool's own name goes into the problem's title: the title is told by a push, and what a page wrote may stand
    # behind any other word (item 983).
    known: bool = args.part in ctx.runtime.registry.tools
    # Masked as the call's own arguments are in its event: this is a second copy of the model's words.
    held: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
    what: str = args.what if known else f"{args.part}: {args.what}"
    await ctx.runtime.bus.emit(
        ctx.run_id,
        FAULT_EVENT,
        {
            "part": args.part if known else "Dot",
            "how": args.how,
            "what": redact_known(what, held),
            "outside": await read_outside(ctx),
        },
        True,
    )
    return ok("Noted in the book of Dot's own problems. Go on with the work.")


def build_fault_tools() -> tuple[RegisteredTool, ...]:
    return (
        make_tool(
            name=REPORT_FAULT_TOOL,
            description=(
                "Note a fault of Dot, then go on: a tool that failed or was wrong, one you lack, or the owner "
                "correcting how Dot asked, waited or worked. Wanted, once per fault. Not a site's or a "
                "command's own failure."
            ),
            args_model=ReportFaultArgs,
            modes=ALL_MODES,
            parallel_safe=True,
            timeout_s=_TIMEOUT_S,
            classify=_classify,
            run=_run,
        ),
    )
