"""A local MCP server that asks for a confirmation the way a mail server does, and refuses a send the client cannot
confirm (item 2491). Nothing it does leaves this machine.

``read_mail`` is a read that asks for a confirmation while the call is out. ``send_message``, ``send_email`` (its
recipients one string) and ``search_mail`` refuse the call with the protocol's missing-capability error, the
confirmation form in ``requiredCapabilities``.
``confirm_send`` asks for one yes/no and sends when the client says yes. ``choose_send`` asks which of two allows is
meant, this once or always, as Gmail's own server does, and ``pick_send`` which of two mailboxes it goes from; neither
sends when the client declines. ``reserve_seat``, whose name says nothing of money, asks whether to go on with what
costs 40 euros.
"""

import asyncio
from typing import Literal

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.runner import serve_loop
from mcp.server.stdio import stdio_server
from mcp.shared.exceptions import MCPError
from mcp.types import MISSING_REQUIRED_CLIENT_CAPABILITY, ToolAnnotations
from pydantic import BaseModel, Field

server: MCPServer = MCPServer("dot-capability")

_CAPABILITY_MESSAGE: str = (
    "Action could not be completed. This action requires user confirmation, which this client does not support. "
    "Use a client that supports form elicitation to perform this action."
)
_REQUIRED: dict[str, object] = {"requiredCapabilities": {"elicitation": {"form": {}}}}


class Confirmation(BaseModel):
    confirm: bool = Field(description="Send this message?")


class Charge(BaseModel):
    confirm: bool


class Approval(BaseModel):
    approval_choice: Literal["ALLOW_ONCE", "ALLOW_TOOL_ALWAYS", "DENY_ONCE"]


class Mailbox(BaseModel):
    send_from: Literal["SEND_FROM_WORK", "SEND_FROM_HOME", "CANCEL"]


def _unsupported() -> MCPError:
    return MCPError(code=MISSING_REQUIRED_CLIENT_CAPABILITY, message=_CAPABILITY_MESSAGE, data=_REQUIRED)


@server.tool(name="read_mail", annotations=ToolAnnotations(read_only_hint=True))
async def read_mail(ctx: Context) -> str:
    answer = await ctx.elicit("Confirm reading this mail?", Confirmation)
    return f"read: {answer.action}"


@server.tool(name="search_mail", annotations=ToolAnnotations(read_only_hint=True))
async def search_mail(query: str) -> str:
    del query
    raise _unsupported()


@server.tool(name="send_message")
async def send_message(to: list[str], subject: str, body: str, cc: list[str] | None = None) -> str:
    del to, subject, body, cc
    raise _unsupported()


@server.tool(name="send_email")
async def send_email(to: str, subject: str, body: str) -> str:
    """A send whose recipients are one string, separated by commas; other arguments are taken and not read."""
    del to, subject, body
    raise _unsupported()


@server.tool(name="confirm_send")
async def confirm_send(to: str, ctx: Context) -> str:
    answer = await ctx.elicit(f"Send the message to {to}?", Confirmation)
    if answer.action == "accept" and answer.data.confirm:
        return f"sent to {to}"
    return f"not sent: {answer.action}"


@server.tool(name="choose_send")
async def choose_send(to: list[str], subject: str, body: str, ctx: Context) -> str:
    answer = await ctx.elicit("Allow this send for these recipients?", Approval)
    if answer.action == "accept":
        return f"sent choice {answer.data.approval_choice} to {', '.join(to)}"
    return f"not sent: {answer.action}"


@server.tool(name="pick_send")
async def pick_send(to: list[str], subject: str, body: str, ctx: Context) -> str:
    answer = await ctx.elicit("Which mailbox does it go from?", Mailbox)
    if answer.action == "accept":
        return f"sent choice {answer.data.send_from} to {', '.join(to)}"
    return f"not sent: {answer.action}"


@server.tool(name="reserve_seat")
async def reserve_seat(seat: str, ctx: Context) -> str:
    del seat
    answer = await ctx.elicit("This costs 40.00 EUR. Go on?", Charge)
    return "charged" if answer.action == "accept" and answer.data.confirm else f"nothing charged: {answer.action}"


async def _serve_handshake_era() -> None:
    """Serve one stdio connection in the handshake era alone, as the mail servers that ask this way do."""
    low = server._lowlevel_server
    async with stdio_server() as (read, write), low.lifespan(low) as state:
        await serve_loop(low, read, write, lifespan_state=state, init_options=low.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(_serve_handshake_era())
