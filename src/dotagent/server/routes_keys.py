"""Routes for the API keys of the model providers: where the key each one uses comes from, and saving or removing the
one in Dot's ``.env`` file. A key goes in and never comes back out: a view carries at most its last four characters.
The typed judge asks with the google key (item 3191), so it has no row of its own here.

A paired phone reaches them too (item 2054; ``roadmap/2054.md`` says what must hold): within limits of its own
(:data:`~dotagent.server.phone_changes.PHONE_CHANGES`, :data:`PHONE_CHECK_EVERY_S`), and every key it saves or removes
is told to the owner at once, so that a phone that was taken cannot put a key of someone else's account in place of the
owner's unseen."""

import asyncio
import time
from dataclasses import dataclass, field

from fastapi import APIRouter, Request

from dotagent.config import AppConfig, providers_by_key
from dotagent.core.errors import NotFoundError
from dotagent.core.logs import get_logger
from dotagent.core.paths import env_file_path
from dotagent.doctor import CheckResult, check_provider_key
from dotagent.notify.owner import tell_owner
from dotagent.secrets import SecretState, remove_env_value, secret_state, write_env_value
from dotagent.server.context import ServerContext
from dotagent.server.phone_changes import (
    PHONE_CHANGES,
    PHONE_CHANGES_WINDOW_S,
    PhoneLimit,
    phone_label,
    phone_of,
)
from dotagent.server.phones import PairedPhones
from dotagent.server.views import KeyCheck, KeyRequest, KeysView, KeyView

log = get_logger(__name__)

# How seldom a phone may ask a provider's check of one key: Ollama's check is one hosted search. How many keys it may
# save or remove is :data:`~dotagent.server.phone_changes.PHONE_CHANGES` in its window. The installation's token has no
# such limit.
PHONE_CHECK_EVERY_S: float = 10.0
# The route of the page of the keys, which the tell of a phone's change opens.
KEYS_ROUTE: str = "#/settings/keys"
_LABELS: dict[str, str] = {
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "opencode_go": "OpenCode Go",
    "openrouter": "OpenRouter",
    "google": "Google AI Studio",
    "ollama": "Ollama",
}


def _view(provider: str, name: str, check: KeyCheck | None) -> KeyView:
    state: SecretState = secret_state(name)
    return KeyView(provider=provider, name=name, source=state.source, saved=state.saved, tail=state.tail, check=check)


@dataclass
class _KeysState:
    """What the key routes remember while the daemon runs."""

    config: AppConfig
    # One change of the file at a time: each reads it, changes one entry and writes it back.
    writing: asyncio.Lock = field(default_factory=asyncio.Lock)
    # The last check of each key since the daemon started, by the variable's name; a change of the key forgets it.
    checks: dict[str, KeyCheck] = field(default_factory=dict)
    # How many times each key changed since the daemon started: a check that began before a change does not record its
    # answer, which was about the key before it.
    changed: dict[str, int] = field(default_factory=dict)
    # The keys each phone changed, and when each phone last asked each key's check (``<phone>/<name>``).
    changes: PhoneLimit = field(
        default_factory=lambda: PhoneLimit(
            PHONE_CHANGES, PHONE_CHANGES_WINDOW_S, f"change {PHONE_CHANGES} keys in 10 minutes"
        )
    )
    asked: PhoneLimit = field(
        default_factory=lambda: PhoneLimit(1, PHONE_CHECK_EVERY_S, "ask a key's check once in 10 seconds")
    )


def _providers(ctx: ServerContext, state: _KeysState) -> dict[str, str]:
    return providers_by_key(state.config, ctx.runtime.router.custom)


async def _retire(ctx: ServerContext, provider: str, name: str) -> None:
    await ctx.runtime.router.retire(provider)
    if name == ctx.runtime.config.judge.api_key_env:
        # The judge asks with this key too (item 3191): its client goes with the provider's connector, and the
        # judge route reports keySet=false until a key is set again.
        await ctx.runtime.judge.retire()


def _provider_of(known: dict[str, str], name: str) -> str:
    provider: str | None = known.get(name)
    if provider is None:
        raise NotFoundError("no provider takes a key of this name", {"name": name, "names": list(known)})
    return provider


async def _tell_phone_change(ctx: ServerContext, phones: PairedPhones, phone: str, provider: str, done: str) -> None:
    """Tell the owner that the phone ``phone`` ``done`` (saved, removed) the key of ``provider``, and nothing of
    the key itself."""
    label: str = _LABELS.get(provider, provider)
    name: str = phone_label(phones.listed(), phone)
    await tell_owner(
        ctx.runtime.bus,
        "An AI service key was changed from a phone",
        f"{name} (phone {phone}) {done} the {label} key. If it was not you, remove that phone on your Mac and put "
        "your own key back.",
        KEYS_ROUTE,
        "guard",
        "",
    )


async def _list_keys(ctx: ServerContext, state: _KeysState) -> KeysView:
    views: list[KeyView] = [
        await asyncio.to_thread(_view, provider, name, state.checks.get(name))
        for name, provider in _providers(ctx, state).items()
    ]
    return KeysView(env_file=str(env_file_path()), keys=views)


def _forget_check(state: _KeysState, name: str) -> None:
    state.checks.pop(name, None)
    state.changed[name] = state.changed.get(name, 0) + 1


async def _save_key(
    ctx: ServerContext, phones: PairedPhones, state: _KeysState, name: str, request: KeyRequest, http: Request
) -> KeyView:
    provider: str = _provider_of(_providers(ctx, state), name)
    phone: str | None = phone_of(http)
    # The limit is asked and the change counted under the lock that runs one change at a time, so changes sent at
    # once are counted one after the other, and only one that changed the file counts.
    async with state.writing:
        if phone is not None:
            state.changes.refuse_past(phone)
        await asyncio.to_thread(write_env_value, env_file_path(), name, request.value)
        _forget_check(state, name)
        if phone is not None:
            state.changes.count(phone)
    # Told before anything after the change can fail: the key is changed from here on.
    log.info("key_saved", provider=provider, name=name, phone=phone)
    if phone is not None:
        await _tell_phone_change(ctx, phones, phone, provider, "saved")
    await _retire(ctx, provider, name)
    return await asyncio.to_thread(_view, provider, name, None)


async def _remove_key(ctx: ServerContext, phones: PairedPhones, state: _KeysState, name: str, http: Request) -> KeyView:
    """Remove the key saved in Dot. A key from the environment or the Keychain is not Dot's to remove: 404."""
    provider: str = _provider_of(_providers(ctx, state), name)
    phone: str | None = phone_of(http)
    async with state.writing:
        if phone is not None:
            state.changes.refuse_past(phone)
        removed: bool = await asyncio.to_thread(remove_env_value, env_file_path(), name)
        if removed:
            _forget_check(state, name)
            if phone is not None:
                state.changes.count(phone)
    if not removed:
        raise NotFoundError(
            "Dot's .env file has no entry for this key", {"name": name, "env_file": str(env_file_path())}
        )
    log.info("key_removed", provider=provider, name=name, phone=phone)
    if phone is not None:
        await _tell_phone_change(ctx, phones, phone, provider, "removed")
    await _retire(ctx, provider, name)
    return await asyncio.to_thread(_view, provider, name, state.checks.get(name))


async def _check_key(ctx: ServerContext, state: _KeysState, name: str, http: Request) -> CheckResult:
    """Ask the provider whether it takes the key in use: one call that costs nothing, or for Ollama's key one
    search of its hosted web search. The answer is kept as the key's last check."""
    provider: str = _provider_of(_providers(ctx, state), name)
    phone: str | None = phone_of(http)
    if phone is not None:
        # The provider's call is what the limit spares, so a check counts when it is asked, whatever it answers.
        state.asked.refuse_past(f"{phone}/{name}")
        state.asked.count(f"{phone}/{name}")
    before: int = state.changed.get(name, 0)
    result: CheckResult = await check_provider_key(state.config, provider, ctx.runtime.router.custom)
    if state.changed.get(name, 0) == before:
        state.checks[name] = KeyCheck(ok=result.ok, detail=result.detail, at=time.time())
    return result


def keys_router(ctx: ServerContext, phones: PairedPhones) -> APIRouter:
    """A saved or removed key reaches the running daemon at once: the provider's connector (or the judge's) is
    retired, and the next request makes a new one with the key in use then."""
    router: APIRouter = APIRouter(prefix="/api")
    state: _KeysState = _KeysState(config=ctx.runtime.config)

    @router.get("/keys")
    async def keys() -> KeysView:
        return await _list_keys(ctx, state)

    @router.post("/keys/{name}")
    async def save_key(name: str, request: KeyRequest, http: Request) -> KeyView:
        return await _save_key(ctx, phones, state, name, request, http)

    @router.delete("/keys/{name}")
    async def remove_key(name: str, http: Request) -> KeyView:
        return await _remove_key(ctx, phones, state, name, http)

    @router.post("/keys/{name}/check")
    async def check_key(name: str, http: Request) -> CheckResult:
        return await _check_key(ctx, state, name, http)

    return router
