"""A local record of what happened to a single tool call, not part of any provider's messages."""

from typing import Annotated, Literal

from pydantic import Field, ValidationError

from dotagent.core.types import FrozenModel
from dotagent.llm.types import Message

type _Name = Annotated[str, Field(min_length=1, strict=True)]
type _Index = Annotated[int, Field(ge=0, strict=True)]
type ToolDisposition = Literal["success", "error", "omitted"]


# Old releases round-trip these existing fields even on a tool result. Raw provider replay is
# assistant-only; this local origin is deliberately not a legal provider:model reference.
_ORIGIN = "dot/tool-result/v1"


class ToolReceipt(FrozenModel):
    """The dispatcher's outcome, scoped to one run, step and slot within that step's calls.
    A provider may reuse call IDs; neither an ID nor the name identifies an invocation by itself.
    Omitted means dispatch explicitly left this call out, not that a historical result is missing.
    """

    run_id: _Name
    step: _Index
    slot: _Index
    call_id: _Name
    tool_name: _Name
    outcome: ToolDisposition


def _owns(message: Message, receipt: ToolReceipt) -> bool:
    return message.role == "tool" and (message.tool_call_id, message.tool_name) == (receipt.call_id, receipt.tool_name)


def read_receipt(message: Message) -> ToolReceipt | None:
    """An old, foreign, malformed or mismatched record has no known disposition. Never consult output text."""
    if message.role != "tool" or message.raw_origin != _ORIGIN or len(message.raw) != 1:
        return None
    try:
        receipt = ToolReceipt.model_validate(message.raw[0], strict=True)
    except ValidationError:
        return None
    return receipt if _owns(message, receipt) else None


def with_receipt(message: Message, receipt: ToolReceipt) -> Message:
    """Attach the dispatcher's facts once, without changing visible content or copying arguments/results into raw."""
    if not _owns(message, receipt) or message.raw or message.raw_origin is not None:
        raise ValueError("A receipt needs its own, unstamped tool result")
    return message.model_copy(update={"raw": (receipt.model_dump(mode="json"),), "raw_origin": _ORIGIN})
