"""What a model can do (images, reasoning labels, sampling) and how the neutral effort maps onto its labels."""

from collections.abc import Iterable

from pydantic import JsonValue

from dotagent.core.errors import ConfigError, ProviderError
from dotagent.core.types import FrozenModel
from dotagent.llm.types import ChatRequest, Effort, Message, ModelInfo

# Meaning of every reasoning label on one scale, so a neutral effort can be matched to the closest label of a model.
# ``none`` is the word OpenAI uses for ``off``; ``on`` stands for the default amount of thinking of a plain switch.
_LABEL_RANK: dict[str, int] = {
    "none": 0,
    "off": 0,
    "minimal": 1,
    "low": 2,
    "on": 3,
    "medium": 3,
    "high": 4,
    "xhigh": 5,
    "max": 6,
}
_NEUTRAL_OF_LABEL: dict[str, Effort] = {
    "none": "off",
    "off": "off",
    "on": "on",
    "minimal": "minimal",
    "low": "low",
    "medium": "medium",
    "high": "high",
    "xhigh": "xhigh",
    "max": "max",
}
_SWITCH: tuple[Effort, ...] = ("off", "on")


class ModelTraits(FrozenModel):
    """Static facts about one model.

    ``efforts`` are its reasoning labels (fewer than two means there is no choice); ``thinking_toggle`` marks models
    whose Messages route takes an explicit thinking switch.
    """

    vision: bool
    max_output_tokens: int
    efforts: tuple[str, ...]
    reasoning: bool
    thinking_toggle: bool
    temperature: bool


def label_rank(label: str) -> int:
    rank: int | None = _LABEL_RANK.get(label)
    if rank is None:
        known: list[JsonValue] = [*sorted(_LABEL_RANK)]
        raise ConfigError("unknown reasoning effort label", {"label": label, "known": known})
    return rank


def is_known_label(label: str) -> bool:
    return label in _LABEL_RANK


def neutral_effort(label: str) -> Effort:
    """A provider's label as a neutral effort (OpenAI's ``none`` is ``off``)."""
    level: Effort | None = _NEUTRAL_OF_LABEL.get(label)
    if level is None:
        known: list[JsonValue] = [*sorted(_LABEL_RANK)]
        raise ConfigError("unknown reasoning effort label", {"label": label, "known": known})
    return level


def effort_ladder(labels: Iterable[str]) -> tuple[Effort, ...]:
    """The labels as neutral efforts, each once, lowest first."""
    levels: set[Effort] = {neutral_effort(label) for label in labels}
    return tuple(sorted(levels, key=label_rank))


def choose_effort(ladder: tuple[str, ...], effort: Effort) -> str | None:
    """The label of ``ladder`` closest to the neutral ``effort``; ``None`` when the model offers no choice.

    ``off`` picks the lowest label, ``max`` the highest, and the others the nearest by meaning; of two as near the
    lower is taken, the cheaper (item 1307: the one rule for a run's calls, a standby model's level and a schedule's
    firing). A plain switch (``off``, ``on``) is a ladder like another: ``medium`` is ``on``, ``minimal`` is ``off``.
    """
    if len(ladder) < 2:
        return None
    ordered: list[str] = sorted(ladder, key=label_rank)
    if effort == "off":
        return ordered[0]
    if effort == "max":
        return ordered[-1]
    target: int = label_rank(effort)
    return min(ordered, key=lambda label: (abs(label_rank(label) - target), label_rank(label)))


def effective_effort(ladder: tuple[Effort, ...], effort: Effort) -> Effort | None:
    """The level of a model's neutral ``ladder`` that ``effort`` selects; ``None`` when the model offers no choice."""
    chosen: str | None = choose_effort(ladder, effort)
    return None if chosen is None else neutral_effort(chosen)


def efforts_of(traits: ModelTraits) -> tuple[Effort, ...]:
    """The levels a model offers: its thinking switch, its labels, or none."""
    if traits.thinking_toggle:
        return _SWITCH
    return effort_ladder(traits.efforts) if traits.reasoning else ()


def info_from_traits(model: str, traits: ModelTraits, free: bool) -> ModelInfo:
    return ModelInfo(
        id=model,
        vision=traits.vision,
        tools=True,
        thinking=traits.reasoning,
        efforts=efforts_of(traits),
        free=free,
    )


def _without_pictures(message: Message) -> Message:
    """``message`` with its pictures left out and the omission said where they stood, as a history trimmed for a
    model that cannot see says it (item 3463)."""
    count: int = len(message.images)
    note: str = f"[{count} picture{'s' if count != 1 else ''} omitted: this model cannot see pictures]"
    content: str = f"{message.content}\n{note}" if message.content else note
    return message.model_copy(update={"images": (), "content": content})


def sent_as_model_can(request: ChatRequest, tools: bool | None, vision: bool | None) -> ChatRequest:
    """``request`` as a model that can do ``tools``/``vision`` may be sent it (item 4121); ``None`` is not known.

    A model known not to call tools refuses a call that needs them, before anything is sent: dropping the tools
    would leave a plain answer standing for work that was never done, where the loop likewise refuses such a model
    for a task. A model known not to see pictures is sent none, with the omission said in the message, as the loop
    already leaves a blind model's pictures out. What is not known is sent as before: a list that could not be
    read, or a server too old to say, must not break a model that works.
    """
    if request.tools and tools is False:
        raise ProviderError(
            f"{request.model} cannot call tools, so the tools this call needs were not sent to it. "
            "Choose a model that calls tools.",
            {"model": request.model},
        )
    if vision is not False or not any(message.images for message in request.messages):
        return request
    messages: tuple[Message, ...] = tuple(
        _without_pictures(message) if message.images else message for message in request.messages
    )
    return request.model_copy(update={"messages": messages})
