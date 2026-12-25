"""The chat's own choices for a message that leaves them out (item 2071).

A chat keeps what its composer shows for its next message (``ChatChoices``, item 199): the model the owner picked, its
reasoning level, the speed, the approval mode and goal mode. The iPhone's follow-up sends none of them, and a message
that named no model started on the daemon's default model, not the one the chat showed (a chat on Claude Haiku 5.5 ran
three times on DeepSeek). So a message to a chat takes each choice
it leaves out from the chat, and a choice it names, ``null`` too (the daemon's default), stays its own. A resume starts
on the chat's model as well, when the owner picked another one there since the run started. A run started on a model
picked for it alone (another one for a stopped task, a message's own) differs from its chat's model from the start, so
each run's ``run_queued`` event says what its chat kept then (:data:`CHAT_MODEL`, item 4048), and the approval mode in
force there (:data:`CHAT_APPROVALS`, item 4155): a run that goes on takes one the chat has got since.
"""

from collections.abc import Set

from pydantic import JsonValue

from dotagent.core.types import FrozenModel
from dotagent.llm.types import Effort, Speed
from dotagent.policy.types import ApprovalMode
from dotagent.store.models import ChatChoices, ChatMode, EventRecord, ModeAudit, RunMode

# The field of a run's ``run_queued`` event that holds the model its chat kept as the run started.
CHAT_MODEL: str = "chat_model"
# The field that holds the approval mode in force in the chat then, a task's being the chat it is a task of (item 4209).
CHAT_APPROVALS: str = "approvals_in_force"
# What a run from before that item says instead: the mode its own thread kept, ``None`` for the default.
_KEPT_APPROVALS: str = "chat_approvals"


class MessageChoices(FrozenModel):
    """The choices one message starts its run with, as its request names them (``None`` takes the daemon's)."""

    mode: ChatMode
    model: str | None
    effort: Effort | None
    speed: Speed
    approvals: ApprovalMode | None
    goal_mode: bool | None


class ResumeChoices(FrozenModel):
    """The model, reasoning level and speed a resume starts with."""

    model: str
    effort: Effort | None
    speed: Speed


def message_choices(sent: MessageChoices, named: Set[str], kept: ChatChoices | None) -> MessageChoices:
    """The choices of a message to a chat that keeps ``kept``: each one the request named (``named``, the fields it
    set) is the request's, each one it left out is the chat's. The level and the speed go with the model: a message
    that names a model keeps its own level and speed, which are that model's, not the chat's model's. A chat that keeps
    none (its runs began before chats kept them) leaves the message as it is."""
    if kept is None:
        return sent
    own_model: bool = "model" in named
    return MessageChoices(
        mode=sent.mode if "mode" in named else kept.mode,
        model=sent.model if own_model else kept.model,
        effort=sent.effort if own_model or "effort" in named else kept.effort,
        speed=sent.speed if own_model or "speed" in named else kept.speed,
        approvals=sent.approvals if "approvals" in named else kept.approvals,
        goal_mode=sent.goal_mode if "goal_mode" in named else kept.goal_mode,
    )


def picked_over(started: EventRecord | None) -> str | None:
    """The model the chat kept as a run started on another one, picked for that run alone, from its ``run_queued``
    event ``started``. ``None`` for a run that started on the chat's model, and for one whose event is gone or is from
    before it said the chat's."""
    if started is None:
        return None
    chats: JsonValue = started.data.get(CHAT_MODEL)
    return chats if isinstance(chats, str) and chats != started.data.get("model") else None


def approvals_since(started: EventRecord | None, own: ChatChoices | None, now: ApprovalMode) -> ApprovalMode | None:
    """The approval mode ``now`` in force in a run's chat, where it is another one than as the run started, by the run's
    ``run_queued`` event ``started`` (items 4155 and 4209). ``None`` while it is the same, and for a run whose event is
    gone or says neither: a mode the run itself was started in over the chat's is no change of the chat. An event from
    before item 4209 says what the run's own thread kept, which is held against what that thread keeps now, ``own``."""
    if started is None:
        return None
    if CHAT_APPROVALS in started.data:
        return None if started.data[CHAT_APPROVALS] == now else now
    if _KEPT_APPROVALS not in started.data or own is None:
        return None
    return None if own.approvals == started.data[_KEPT_APPROVALS] else now


def resume_choices(
    model: str, effort: Effort | None, speed: Speed, kept: ChatChoices | None, over: str | None
) -> ResumeChoices:
    """The model, level and speed a resume of a run on ``model`` (with ``effort`` and ``speed``) starts with in a chat
    that keeps ``kept``: the chat's model when it names another one, with the chat's level and speed; else the run's
    own. A chat that keeps none, or keeps the daemon's default (``None``), leaves the run's: the default is no model
    the owner picked over the one the run worked on. Nor is the model the run was picked ``over``
    (:func:`picked_over`), while the chat keeps it still."""
    if kept is None or kept.model is None or kept.model in (model, over):
        return ResumeChoices(model=model, effort=effort, speed=speed)
    return ResumeChoices(model=kept.model, effort=kept.effort, speed=kept.speed)


def first_chat_mode(mode: RunMode, audit: ModeAudit | None) -> ChatMode:
    """The mode a chat keeps from its first run (item 2881): Auto when the first message asked for Auto, so that the
    next message is settled by its own words too, and not the mode its first message's words settled (research for "just
    look", which the chat page then showed as the mode the owner chose); the run's own mode when the message named one,
    or when nothing says what it asked (a schedule's or a command's run)."""
    if audit is not None and audit.mode_asked == "auto":
        return "auto"
    # A Share run is history, no run the daemon starts: a chat keeps a task for it, as the page reads one.
    return "task" if mode == "share" else mode
