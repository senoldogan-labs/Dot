"""Where the seconds and the tokens of the model calls go: what a call is for, which run it belongs to and what it cost.

:class:`dotagent.llm.router.ModelRouter` measures every call it sends and hands it to the recorder it was built with.
"""

from collections.abc import Awaitable, Callable
from typing import Literal

from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.types import CallRank

log = get_logger(__name__)

# What a model call is for: a step of a run, the summary of a compaction, a judgement of the main model (an approval
# in auto mode, the goal check, the progress consultant's second opinion, a rule drafted from the owner's
# words), a description of images for a model that cannot see (of a tool's result or of an attachment), a side
# question (/btw), or a question of the run to one of its helper models (the consult tool).
type CallPurpose = Literal[
    "step",
    "compaction",
    "review",
    "goal_check",
    "progress",
    "playbook",
    "rule_draft",
    "extract",
    "vision",
    "attachment",
    "aside",
    # The recap of a run for its page (item 536), written by the main model from the run's record.
    "recap",
    "consult",
    "memory",
    # The blind judge of two answers to one goal in ``dotx eval ablate``.
    "ablation_judge",
    # What the calls recorded before item 2726 were for, which no call is any more: the lessons, the owner's lines
    # that Dot wrote, and the roles of the harness's improvement loop. Kept so that the calls recorded before read.
    "lessons",
    "owner",
    "harness_propose",
    "harness_task",
    "harness_compose",
    "harness_select",
    "harness_experience",
    # A watcher's question of the main model, whether one new mail or notification is one the owner wants to hear of
    # (item 571).
    "watch",
    # Whether a message sent to a chat at work is a request of its own (item 915).
    "busy",
    # Which task of a chat with several a message sent there belongs to (item 2012).
    "route",
    # The review of a plugin the scout found for the gallery (item 710).
    "scout",
    # Which free agents could help an agent at work (item 896); none is asked since item 1836, kept so that the
    # calls recorded before read.
    "offer",
    # The notes of a meeting, which Dot no longer takes (item 2712); kept so that the calls recorded before read.
    "meeting",
    # A picture made by a picture model (``generate_image``'s photo path): its tokens are the picture's.
    "image",
    # Dot's first words in a chat (item 2018): one line of the main model while the run starts.
    "first_words",
    # A new chat's title (item 2261): one line of the main model as the chat's first run starts.
    "chat_title",
    # The live line's words (item 2555): a few words of the main model of what a run is doing, as its step changes.
    "work_words",
    # The manager's review of the team (item 2068): one call with no tool but its answer's.
    "team_review",
    # A new bot's instructions, written from its name and its brief by the instructions writer (item 2150).
    "bot_instructions",
    # The ready-made bots that fit a need the owner described, and a one-job bot for it (item 2684): one fast call.
    "template_match",
    # What a message of the owner's tells of them (item 4367): one call beside its run.
    "notice",
]

# The calls no run waits for: words that dress a chat while its work goes on. A page asks for a recap, not a run.
_ASIDE: frozenset[CallPurpose] = frozenset({"first_words", "chat_title", "work_words", "recap", "notice"})


def rank_of(purpose: CallPurpose) -> CallRank:
    """Where a call for ``purpose`` stands when its provider has no place free (item 3892)."""
    return "aside" if purpose in _ASIDE else "work"


CALL_EVENT: str = "model_call"
# What a call that a stop or its caller's timeout cut off records as its error.
CANCELLED: str = "cancelled"


class CallOrigin(FrozenModel):
    """Who makes a model call: the run it belongs to (``None`` outside any run) and what it is for."""

    run_id: str | None
    purpose: CallPurpose


class ModelCall(FrozenModel):
    """One model call as it was measured. ``model`` is the ``provider:model`` reference; ``error`` is the type of the
    error a failed call raised, :data:`CANCELLED` for a call that was cut off and ``None`` for a call that answered. A
    call that did not answer used no tokens that a provider reported. ``first_token_seconds`` is how long the first
    word of the reply took to come (item 404), ``None`` when none came: the prompt's processing, which a provider's
    cache of the prompt's start shortens."""

    run_id: str | None
    purpose: CallPurpose
    model: str
    session_key: str
    seconds: float
    first_token_seconds: float | None
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    error: str | None
    # What the provider wrote to its cache (item 1742): 0 for a provider that reports none; counted inside the input.
    cache_write_tokens: int = 0
    cache_write_1h_tokens: int = 0
    # What Dot sent and how large it took it to be (item 3654), against ``input_tokens``, what the provider counted: the
    # bytes of the request's body (``None`` where Dot sends none itself, as through a command line tool), Dot's estimate
    # of the prompt before its calibration (``None`` for a call nothing estimated), and whether the provider refused the
    # call as longer than its window.
    request_bytes: int | None = None
    estimated_tokens: int | None = None
    over_window: bool = False


CallRecorder = Callable[[ModelCall], Awaitable[None]]


def call_event_data(call: ModelCall) -> JsonObject:
    """The ``model_call`` event of a call: what it was for, on which model, its seconds and its tokens."""
    return {
        "purpose": call.purpose,
        "model": call.model,
        "seconds": round(call.seconds, 3),
        "first_token_seconds": None if call.first_token_seconds is None else round(call.first_token_seconds, 3),
        "input_tokens": call.input_tokens,
        "output_tokens": call.output_tokens,
        "cached_tokens": call.cached_tokens,
        "cache_write_tokens": call.cache_write_tokens,
        "cache_write_1h_tokens": call.cache_write_1h_tokens,
        "request_bytes": call.request_bytes,
        "estimated_tokens": call.estimated_tokens,
        "over_window": call.over_window,
        "error": call.error,
    }


async def log_model_call(call: ModelCall) -> None:
    """The recorder of a router that serves no run (the commands that list models or check keys): the call is logged."""
    log.info(CALL_EVENT, run_id=call.run_id, session_key=call.session_key, **call_event_data(call))
