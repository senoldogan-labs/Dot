"""Helper models: the models a run may ask for advice or hand a part of its work to (``[models] helpers``), and the
standby models it moves to when its own model cannot answer (``[models] standby``).

A model is available when its provider has the key it needs (a local Ollama server needs none) and the router has not
paused the model after an error that says it cannot answer for a while (:func:`dotagent.llm.router.pause_for`).
"""

import asyncio
import time
from collections.abc import Collection, Mapping, Sequence
from glob import glob
from pathlib import Path

from dotagent.config import CustomProviderConfig, ProvidersConfig
from dotagent.core.errors import ConfigError
from dotagent.core.text import until_text
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.router import ModelRouter, Pause, parse_model_ref, unavailable_reason
from dotagent.llm.types import KNOWN_PROVIDERS, WHOLE_RUN_AGENTS
from dotagent.secrets import secret_state

# A helper model could not answer the question a run asked it.
HELPER_UNAVAILABLE_EVENT: str = "helper_unavailable"
# A run moved to a standby model because its own model could not answer.
MODEL_SWITCHED_EVENT: str = "model_switched"
# A schedule's firing ran at another reasoning level than the schedule had, which its model does not offer, and the
# schedule keeps the new one (item 1307).
SCHEDULE_EFFORT_EVENT: str = "schedule_effort_changed"
_NO_KEY: str = "no key"
# Why OpenCode's agent and the Claude plan take over no step: each works a whole run in its own program, and no step
# of Dot's own loop can be asked of it (llm/types.py WHOLE_RUN_AGENTS).
_WHOLE_RUN: str = "it works whole runs only, and cannot take over a step"


class Unavailable(FrozenModel):
    """A model that cannot be used now: why, and until when (seconds since the epoch) when it is paused."""

    model: str
    reason: str
    until: float | None


class Roster(FrozenModel):
    """Configured models in their order (as ``provider:model`` labels, each once), split into the ones that are
    available now and the others."""

    available: tuple[str, ...]
    unavailable: tuple[Unavailable, ...]


def roster_for(models: Sequence[str], keyed: Collection[str], paused: Mapping[str, Pause]) -> Roster:
    """Split ``models``: a model is available when its provider is in ``keyed`` and the model is not in ``paused``
    (by its label)."""
    available: list[str] = []
    unavailable: list[Unavailable] = []
    for label in dict.fromkeys(parse_model_ref(model).label for model in models):
        provider: str = parse_model_ref(label).provider
        pause: Pause | None = paused.get(label)
        if provider in WHOLE_RUN_AGENTS:
            unavailable.append(Unavailable(model=label, reason=_WHOLE_RUN, until=None))
        elif provider not in keyed:
            unavailable.append(Unavailable(model=label, reason=_NO_KEY, until=None))
        elif pause is not None:
            unavailable.append(Unavailable(model=label, reason=pause.reason, until=pause.until))
        else:
            available.append(label)
    return Roster(available=tuple(available), unavailable=tuple(unavailable))


def _key_name(providers: ProvidersConfig, provider: str) -> str | None:
    """The API key that ``provider`` cannot answer without; ``None`` for Ollama, whose local server needs none, and for
    Antigravity, whose login ``_has_key`` looks for itself."""
    match provider:
        case "ollama":
            return None
        case "antigravity":
            return None
        case "openai":
            return providers.openai.api_key_env
        case "opencode_go":
            return providers.opencode_go.api_key_env
        case "anthropic":
            return providers.anthropic.api_key_env
        case "openrouter":
            return providers.openrouter.api_key_env
        case "google":
            return providers.google.api_key_env
        case _:
            raise ConfigError("unknown provider", {"provider": provider})


def _has_key(providers: ProvidersConfig, custom: Mapping[str, CustomProviderConfig], provider: str) -> bool:
    """Whether ``provider`` has what it answers with. A custom provider (item 1949) of ``custom``, the ones in use, has
    its key, or takes none; one no longer in use (removed in Settings while a setting still named it) has nothing."""
    own: CustomProviderConfig | None = custom.get(provider)
    if own is not None:
        return own.api_key_env == "" or secret_state(own.api_key_env).source is not None
    if provider not in KNOWN_PROVIDERS:
        return False
    if provider == "antigravity":
        # No key: the login the Antigravity client keeps on this Mac is what the route answers with, and a roster that
        # switched to a model of a missing login would die on its first call.
        pattern: str = str(Path(providers.antigravity.credentials_file).expanduser())
        return bool(glob(pattern)) if any(char in pattern for char in "*?[") else Path(pattern).is_file()
    key: str | None = _key_name(providers, provider)
    return key is None or secret_state(key).source is not None


def _keyed(
    providers: ProvidersConfig, custom: Mapping[str, CustomProviderConfig], names: frozenset[str]
) -> frozenset[str]:
    """Blocking: the Keychain is read by a subprocess when neither the environment nor the env file has a key."""
    return frozenset(name for name in names if _has_key(providers, custom, name))


async def keyed_providers(
    providers: ProvidersConfig, custom: Mapping[str, CustomProviderConfig], models: Sequence[str]
) -> frozenset[str]:
    """The providers of ``models`` that have the key they need, from wherever Dot reads keys."""
    names: frozenset[str] = frozenset(
        provider
        for provider in (parse_model_ref(model).provider for model in models)
        if provider not in WHOLE_RUN_AGENTS
    )
    if not names:
        return names
    return await asyncio.to_thread(_keyed, providers, custom, names)


async def current_roster(router: ModelRouter, providers: ProvidersConfig, models: Sequence[str]) -> Roster:
    """``models`` as they stand now: with the keys of their providers and the pauses of ``router``."""
    keyed: frozenset[str] = await keyed_providers(providers, router.custom, models)
    return roster_for(models, keyed, router.paused(time.time()))


def paused_model(router: ModelRouter, model: str, now: float) -> Unavailable | None:
    """``model`` (a label) as unavailable while ``router`` has it paused at ``now``, with why and until when; ``None``
    when it is not paused. Dot's own work on the main model asks first and leaves a paused one out (item 240): a call
    to it would spend the connector's retries on an answer its provider has refused already."""
    pause: Pause | None = router.paused(now).get(model)
    return None if pause is None else Unavailable(model=model, reason=pause.reason, until=pause.until)


def unavailable_after(router: ModelRouter, model: str, error: Exception) -> Unavailable | None:
    """What ``error``, raised by a call to ``model`` (a label), made of the model: unavailable until the end of its
    pause, or ``None`` when the error says nothing about the model being unable to answer."""
    reason: str | None = unavailable_reason(error)
    if reason is None:
        return None
    pause: Pause | None = router.paused(time.time()).get(model)
    return Unavailable(model=model, reason=reason, until=None if pause is None else pause.until)


def unavailable_text(entry: Unavailable, now: float) -> str:
    """``anthropic:claude-opus-5-5 (quota exhausted until 14:05)``"""
    if entry.until is None:
        return f"{entry.model} ({entry.reason})"
    return f"{entry.model} ({entry.reason} until {until_text(entry.until, now)})"


def roster_text(roster: Roster, now: float) -> str:
    """The models of ``roster`` for a tool result: the available ones, then the others with why."""
    available: str = ", ".join(roster.available) if roster.available else "none"
    if not roster.unavailable:
        return f"available: {available}"
    others: str = ", ".join(unavailable_text(entry, now) for entry in roster.unavailable)
    return f"available: {available}; cannot answer now: {others}"


def unavailable_event_data(entry: Unavailable) -> JsonObject:
    """The ``helper_unavailable`` event of a helper that could not answer."""
    return {"model": entry.model, "reason": entry.reason, "until": entry.until}
