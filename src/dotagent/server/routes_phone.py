"""Routes for a phone (item 267): the addresses it reaches Dot at, and pairing an app added to its home screen, which
trades a short code for a key of the phone's own (item 670, :mod:`dotagent.server.phones`), and the list of the phones
that hold one, with their removal (the installation's token alone reaches these, never a phone's key: the guard's
``needs_main_token``; a phone's key removes itself alone, ``DELETE /phone/self``, item 3658). The code and the keys are
never logged.
Setting up Tailscale for it, and keeping the Mac awake while it charges (item 271); Tailscale opened for its install or
its sign-in, and the QR codes a phone's camera opens (item 421), among them the one that opens Dot Next and pairs it
with the code on screen."""

import asyncio
import time
from collections.abc import Awaitable, Callable, Coroutine
from functools import partial
from typing import Any, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Request, Response

from dotagent.config import load_user_config
from dotagent.config_edit import set_setting
from dotagent.core.errors import (
    ConfigError,
    DotError,
    NotFoundError,
    PairingRefused,
    PhoneOnly,
    PhoneRemovalFailed,
    PhoneSetupError,
    TooManyRequests,
)
from dotagent.core.logs import get_logger
from dotagent.core.paths import config_path, payment_keys_path
from dotagent.events import SYSTEM_RUN_ID
from dotagent.notify.apns import FLEET_ID
from dotagent.notify.apns_watch import LIVE_REGISTERED_EVENT
from dotagent.notify.live_start import forget_live_start_token, keep_live_start_token
from dotagent.notify.owner import tell_owner
from dotagent.notify.private_preview import (
    KEY_HEADER,
    ORDER_HEADER,
    forget_opt_in,
    forget_order,
    opted_in,
    record_opt_in,
    take_address_order,
    take_order,
)
from dotagent.notify.settings import PushSettings, forget_push_settings, keep_push_settings, push_settings_of
from dotagent.payments.keys import PaymentKeys
from dotagent.phone.handover import PhoneHandover
from dotagent.server.context import ServerContext
from dotagent.server.guard import PHONE_STATE, refuse_from_a_phone
from dotagent.server.pairing import Attempts, PairingCode, Redeemed, new_code, redeem, shown_code, try_source
from dotagent.server.phone_metrics import forget_reports
from dotagent.server.phones import MAX_PHONES, PairedPhones, Phone, is_phone_id
from dotagent.server.views import (
    ApnsRegistration,
    AwakeRequest,
    LiveActivityRegistration,
    LiveStartRegistration,
    PairedView,
    PairingView,
    PairRequest,
    PhoneDevicesView,
    PhoneDeviceView,
    PhoneView,
)
from dotagent.tailnet import DOWNLOAD_PAGE, TailnetState, open_tailscale, serve_daemon, tailnet_state

log = get_logger(__name__)


def asking_phone(http: Request) -> str:
    """The phone whose own key made ``http`` (item 997); a request made with the installation's token is refused: an
    APNs token and a phone's performance record belong to a phone."""
    phone: object = getattr(http.state, PHONE_STATE, None)
    if not isinstance(phone, str):
        raise PhoneOnly("only the Dot app on a paired phone may do this (its pushes, its performance record)", {})
    return phone


PAIRING_ROUTE: str = "#/settings/phone"
_WRONG_CODE: str = (
    "that sign-in code is wrong, used or out of date; ask for a new one in Settings › Devices on your Mac"
)


class _Pairing:
    """The code that is good now and the wrong tries around it; one at a time, held only in memory."""

    def __init__(self) -> None:
        self.current: PairingCode | None = None
        self.attempts: Attempts = Attempts()


async def _written_reach() -> tuple[str, ...]:
    return tuple((await asyncio.to_thread(load_user_config)).server.reach)


async def _view(ctx: ServerContext) -> PhoneView:
    running: tuple[str, ...] = tuple(ctx.runtime.config.server.reach)
    return PhoneView(
        addresses=[f"https://{name}/" for name in running],
        tailnet=await tailnet_state(ctx.port, running, await _written_reach()),
        keep_awake=ctx.runtime.awake.on,
    )


async def _set_up_tailnet(ctx: ServerContext, setting_up: asyncio.Lock) -> PhoneView:
    async with setting_up:
        state: TailnetState = (await _view(ctx)).tailnet
        if not state.installed:
            raise PhoneSetupError(
                "Tailscale is not on this Mac: install it from tailscale.com, open it and sign in", {}
            )
        if not state.running or state.name is None:
            raise PhoneSetupError("Tailscale is not running signed in: open it on this Mac and sign in", {})
        if not state.served:
            await serve_daemon(ctx.port, ctx.token)
            log.info("phone_tailnet_served", port=ctx.port)
        if not state.written:
            reach: list[str] = [*await _written_reach(), state.name]
            await asyncio.to_thread(set_setting, config_path(), "server", "reach", reach)
            log.info("phone_tailnet_reach_written")
        return await _view(ctx)


async def _open_tailscale_app(ctx: ServerContext) -> PhoneView:
    state: TailnetState = (await _view(ctx)).tailnet
    await open_tailscale(state.installed)
    log.info("phone_tailscale_opened", installed=state.installed)
    return await _view(ctx)


async def _phone_qr(ctx: ServerContext, code: Literal["tailscale", "dot"]) -> Response:
    running: tuple[str, ...] = tuple(ctx.runtime.config.server.reach)
    if code == "dot" and not running:
        raise PhoneSetupError("Dot answers to no name on a tailnet yet: set it up in Settings › Devices first", {})
    text: str = DOWNLOAD_PAGE if code == "tailscale" else f"https://{running[0]}/"
    # Core Image makes it: imported here, on the event loop's thread, before a worker draws it (the module binds its
    # transform as it loads, which two workers at once must not do), and so that the server loads where Core Image
    # is not (item 1270).
    from dotagent.qr import qr_png

    png: bytes = await asyncio.to_thread(qr_png, text)
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "no-store"})


async def _pair_qr(ctx: ServerContext, current: PairingCode | None, http: Request) -> Response:
    refuse_from_a_phone(http.scope, "show the picture of a sign-in code", "Settings › Devices")
    running: tuple[str, ...] = tuple(ctx.runtime.config.server.reach)
    if not running:
        raise PhoneSetupError("Dot answers to no name on a tailnet yet: set it up in Settings › Devices first", {})
    if current is None or current.expires_at <= time.time():
        raise PhoneSetupError("there is no sign-in code on screen: show one first", {})
    link: str = "dotnext://pair?" + urlencode({"host": f"https://{running[0]}", "code": current.code})
    from dotagent.qr import qr_png

    png: bytes = await asyncio.to_thread(qr_png, link)
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "no-store"})


async def _keep_awake(ctx: ServerContext, switching: asyncio.Lock, request: AwakeRequest) -> PhoneView:
    async with switching:
        before: bool = ctx.runtime.awake.on
        await ctx.runtime.awake.switch(request.on)
        try:
            await asyncio.to_thread(set_setting, config_path(), "server", "keep_awake", request.on)
        except (ConfigError, OSError):
            await ctx.runtime.awake.switch(before)
            raise
    return await _view(ctx)


async def _issue_pairing(pairing: _Pairing) -> PairingView:
    pairing.current = new_code(time.time())
    log.info("phone_pairing_issued", expires_at=pairing.current.expires_at)
    return PairingView(code=shown_code(pairing.current), expires_at=pairing.current.expires_at)


class _WrongTriesPiledUp(PairingRefused):
    """The same refusal as any wrong code, raised by the try that reached a back-off: the request that raises it tells
    the owner, so the notice rides with the refusal and never on the shared :class:`_Pairing`."""


def _source(http: Request) -> str:
    """The address a pairing try came from, for its back-off (:func:`dotagent.server.pairing.try_source`: the last
    ``X-Forwarded-For`` hop, sound only behind ``tailscale serve``)."""
    return try_source(http.headers.get("x-forwarded-for"), None if http.client is None else http.client.host)


def _claim_pair(
    phones: PairedPhones, pairing: _Pairing, request: PairRequest, http: Request
) -> Coroutine[Any, Any, tuple[Phone, str]]:
    """Consume the code without yielding; only a match returns the pending registry write."""
    now: float = time.time()
    source: str = _source(http)
    wait: float = pairing.attempts.wait(source, now)
    if wait > 0.0:
        raise TooManyRequests("too many wrong sign-in codes; try again in a moment", {"retry_after_s": round(wait, 1)})
    outcome: Redeemed = redeem(pairing.current, request.code, now)
    if outcome.matched:
        phones.check_room()
    pairing.current = outcome.left
    if not outcome.matched:
        warn: bool = pairing.attempts.wrong(source, now)
        log.warning("phone_pairing_refused", warned=warn)
        refusal: type[PairingRefused] = _WrongTriesPiledUp if warn else PairingRefused
        raise refusal(_WRONG_CODE, {})
    pairing.attempts.matched(source)
    return phones.pair(http.headers.get("user-agent"), now)


async def _tell_pairing_attempts(ctx: ServerContext) -> None:
    """Tell the owner that wrong codes piled up. Telling raises a :class:`DotError` (the store, a route that is not
    Dot's) or an :class:`OSError` of its own; the refusal stands then, and anything else is a bug and is not
    swallowed."""
    try:
        await tell_owner(
            ctx.runtime.bus,
            "Wrong sign-in codes were tried",
            "Someone tried several wrong sign-in codes to pair a phone. Pairing waits a minute before another try; "
            "your code is still good. If it was not you, check who is on your Tailscale network.",
            PAIRING_ROUTE,
            "system",
            "",
        )
    except (DotError, OSError) as error:
        log.warning("phone_pairing_notice_failed", error_kind=type(error).__name__, error=str(error))


async def _pair(
    ctx: ServerContext,
    phones: PairedPhones,
    pairing: _Pairing,
    request: PairRequest,
    http: Request,
    handover: PhoneHandover | None,
) -> PairedView:
    claim = partial(_claim_pair, phones, pairing, request, http)
    try:
        _, key = await (claim() if handover is None else handover.pair_when_free(claim))
    except _WrongTriesPiledUp:
        await _tell_pairing_attempts(ctx)
        raise
    log.info("phone_paired")
    return PairedView(token=key)


def _paired_phones(phones: PairedPhones) -> PhoneDevicesView:
    return PhoneDevicesView(
        phones=[
            PhoneDeviceView(id=phone.id, name=phone.name, paired_at=phone.paired_at, last_used_at=phone.last_used_at)
            for phone in phones.listed()
        ],
        limit=MAX_PHONES,
    )


def _still_paired(phones: PairedPhones, phone_id: str) -> bool:
    """Whether ``phone_id`` still holds a key: a phone removed while a request of its was on its way must not have
    what that request kept outlive it."""
    return any(phone.id == phone_id for phone in phones.listed())


async def _forget_in_memory(ctx: ServerContext, phone_id: str) -> bool:
    ctx.remote_hold.unpair(phone_id)
    ctx.preview_keys.forget(phone_id)
    # Held for a paired phone only: nothing here counts as something left of one that is gone.
    return False


type _RemovalStep = tuple[str, Callable[[], Awaitable[int]]]


def _key_step(phones: PairedPhones, phone_id: str) -> _RemovalStep:
    return ("key", partial(phones.remove, phone_id))


def _kept_steps(ctx: ServerContext, phone_id: str) -> tuple[_RemovalStep, ...]:
    """What removes all that is kept of a phone but its key, what gives it rights first: each step is safe to repeat
    and answers whether, or how much, it found of the phone."""
    store = ctx.runtime.store
    return (
        # Its Face ID key and the passkeys it confirmed answer no payment any more (item 2339).
        ("payment_keys", partial(asyncio.to_thread, PaymentKeys(payment_keys_path()).forget_phone, phone_id)),
        ("remote_input", partial(_forget_in_memory, ctx, phone_id)),
        ("apns_device", partial(store.delete_apns_device, phone_id)),
        ("push_subscriptions", partial(store.delete_phone_push_subscriptions, phone_id)),
        ("live_start_token", partial(forget_live_start_token, store, phone_id)),
        ("preview_opt_in", partial(forget_opt_in, store, phone_id)),
        ("preview_order", partial(forget_order, store, phone_id)),
        ("push_settings", partial(forget_push_settings, store, phone_id)),
        ("performance_reports", partial(forget_reports, store, phone_id)),
    )


async def _run_removal(phone_id: str, steps: tuple[_RemovalStep, ...]) -> bool:
    """Run every one of ``steps``, those after a failed one too (item 3658); whether there was anything of the phone.
    :class:`PhoneRemovalFailed` names the steps that failed."""
    found: bool = False
    failed: dict[str, Exception] = {}
    for step, forget in steps:
        try:
            found = bool(await forget()) or found
        except Exception as error:  # noqa: BLE001 - the steps after it must still run; raised together below
            failed[step] = error
    if failed:
        raise PhoneRemovalFailed(
            "removing that phone did not finish: remove it again",
            {
                "phone": phone_id,
                "failed": list(failed),
                "errors": [f"{type(error).__name__}: {error}" for error in failed.values()],
            },
        ) from next(iter(failed.values()))
    return found


async def _remove_phone(ctx: ServerContext, phones: PairedPhones, phone_id: str) -> Response:
    """The owner removes a phone: its key goes first, so that it can do nothing more whatever fails after it."""
    if not is_phone_id(phone_id) or not await _run_removal(
        phone_id, (_key_step(phones, phone_id), *_kept_steps(ctx, phone_id))
    ):
        raise NotFoundError("that phone is not paired", {})
    return Response(status_code=204)


async def _remove_self(ctx: ServerContext, phones: PairedPhones, phone_id: str) -> Response:
    """A phone removes itself: its key goes last and only when all else is gone, as it is what the phone asks again
    with after a step that failed."""
    await _run_removal(phone_id, _kept_steps(ctx, phone_id))
    await _run_removal(phone_id, (_key_step(phones, phone_id),))
    return Response(status_code=204)


async def _register_apns(
    ctx: ServerContext, phones: PairedPhones, registration: ApnsRegistration, http: Request
) -> Response:
    phone_id: str = asking_phone(http)
    async with ctx.preview_keys.registering:
        place: str | None = http.headers.get(ORDER_HEADER)
        await take_order(ctx.runtime.store, phone_id, place)
        await take_address_order(ctx.runtime.store, registration.device_token, place)
        await _keep_registration(ctx, phones, registration, phone_id, http.headers.get(KEY_HEADER))
    return Response(status_code=204)


async def _keep_registration(
    ctx: ServerContext, phones: PairedPhones, registration: ApnsRegistration, phone_id: str, encoded: str | None
) -> None:
    """Keep the device ``phone_id`` registers and what it says of private previews."""
    turned_on: bool = encoded is not None and not await opted_in(ctx.runtime.store, phone_id)
    # The opt-in goes first: an event handled between the device and the opt-in being kept would send detailed
    # text to a phone that opts in for the first time (item 3026).
    await record_opt_in(ctx.runtime.store, phone_id, encoded)
    await ctx.runtime.store.set_apns_device(
        phone_id, registration.device_token, registration.start_token, registration.environment, time.time()
    )
    if not _still_paired(phones, phone_id):
        await ctx.runtime.store.delete_apns_device(phone_id)
        await forget_opt_in(ctx.runtime.store, phone_id)
        await forget_order(ctx.runtime.store, phone_id)
        raise NotFoundError("that phone is not paired", {})
    ctx.preview_keys.set(phone_id, registration.device_token, encoded)
    log.info("apns_device_registered", phone=phone_id, environment=registration.environment)
    if turned_on:
        # A card already on the phone holds the chat's words until it is told its generic rows (item 3725).
        await ctx.runtime.bus.emit(SYSTEM_RUN_ID, LIVE_REGISTERED_EVENT, {"phone_id": phone_id}, False)


async def _forget_apns(ctx: ServerContext, http: Request) -> Response:
    """The phone let go of this Mac (item 3657): nothing more is pushed to it. Its place among the device posts of the
    phone and of its push address stays, so that a post still on its way, an old pairing's too, does not bring the
    device back."""
    phone_id: str = asking_phone(http)
    store = ctx.runtime.store
    async with ctx.preview_keys.registering:
        place: str | None = http.headers.get(ORDER_HEADER)
        await take_order(store, phone_id, place)
        for device in await store.list_apns_devices():
            if device.phone_id == phone_id:
                await take_address_order(store, device.device_token, place)
        await store.delete_apns_device(phone_id)
        await forget_live_start_token(store, phone_id)
        await forget_opt_in(store, phone_id)
        ctx.preview_keys.forget(phone_id)
    log.info("apns_device_forgotten", phone=phone_id)
    return Response(status_code=204)


async def _register_live_activity(
    ctx: ServerContext, phones: PairedPhones, registration: LiveActivityRegistration, http: Request
) -> Response:
    phone_id: str = asking_phone(http)
    if registration.run_id != FLEET_ID:
        raise NotFoundError("that Live Activity is not one Dot keeps", {"run_id": registration.run_id})
    await ctx.runtime.store.set_live_activity(FLEET_ID, phone_id, registration.token, time.time())
    await ctx.runtime.store.delete_live_activities_but(FLEET_ID, phone_id)
    if not _still_paired(phones, phone_id):
        await ctx.runtime.store.delete_apns_device(phone_id)
        raise NotFoundError("that phone is not paired", {})
    # The rows changed while the token was on its way: the activity is told them now (notify/apns_watch.py).
    await ctx.runtime.bus.emit(SYSTEM_RUN_ID, LIVE_REGISTERED_EVENT, {"phone_id": phone_id}, False)
    return Response(status_code=204)


async def _register_live_start_token(
    ctx: ServerContext, phones: PairedPhones, registration: LiveStartRegistration, http: Request
) -> Response:
    phone_id: str = asking_phone(http)
    await keep_live_start_token(ctx.runtime.store, phone_id, registration.token)
    if not _still_paired(phones, phone_id):
        await forget_live_start_token(ctx.runtime.store, phone_id)
        raise NotFoundError("that phone is not paired", {})
    log.info("live_start_token_registered", phone=phone_id)
    return Response(status_code=204)


async def _forget_live_start(ctx: ServerContext, http: Request) -> Response:
    await forget_live_start_token(ctx.runtime.store, asking_phone(http))
    return Response(status_code=204)


async def _read_push_settings(ctx: ServerContext, http: Request) -> PushSettings:
    return await push_settings_of(ctx.runtime.store, asking_phone(http))


async def _write_push_settings(
    ctx: ServerContext, phones: PairedPhones, settings: PushSettings, http: Request
) -> PushSettings:
    phone_id: str = asking_phone(http)
    await keep_push_settings(ctx.runtime.store, phone_id, settings)
    if not _still_paired(phones, phone_id):
        await forget_push_settings(ctx.runtime.store, phone_id)
        raise NotFoundError("that phone is not paired", {})
    log.info("phone_push_settings_kept", phone=phone_id, **settings.model_dump())
    return settings


async def _forget_live_activity(ctx: ServerContext, http: Request, token: str | None) -> Response:
    phone_id: str = asking_phone(http)
    if token is None:
        await ctx.runtime.store.delete_live_activity(FLEET_ID, phone_id)
    else:
        await ctx.runtime.store.delete_live_activity_token(FLEET_ID, phone_id, token)
    return Response(status_code=204)


def _add_phone_reach(
    router: APIRouter, ctx: ServerContext, pairing_code: _Pairing, setting_up: asyncio.Lock, switching: asyncio.Lock
) -> None:
    """Register how a phone reaches Dot: its addresses, Tailscale set-up and sign-in, the QR codes and keeping the
    Mac awake."""

    @router.get("/phone")
    async def phone() -> PhoneView:
        return await _view(ctx)

    @router.post("/phone/tailnet")
    async def set_up_tailnet() -> PhoneView:
        """Set up what a phone needs to reach Dot through Tailscale (item 271): ``tailscale serve`` for this daemon's
        port, and the Mac's name in ``[server] reach``, which the daemon takes up at its next start. The name is never
        logged."""
        return await _set_up_tailnet(ctx, setting_up)

    @router.post("/phone/tailscale")
    async def open_tailscale_app() -> PhoneView:
        """Tailscale's page in the Mac App Store while it is not on this Mac, to install it, else its app, to sign in
        (item 421)."""
        return await _open_tailscale_app(ctx)

    @router.get("/phone/qr/{code}")
    async def phone_qr(code: Literal["tailscale", "dot"]) -> Response:
        """A QR code a phone's camera opens (item 421): Tailscale's download page, or Dot's address on the tailnet once
        the daemon answers to it (422 before)."""
        return await _phone_qr(ctx, code)

    @router.get("/phone/pair-qr")
    async def pair_qr(http: Request) -> Response:
        """A QR code of ``dotnext://pair?host=<Dot's address>&code=<the code on screen>``: the iPhone's camera opens Dot
        Next with both filled, and one tap pairs it. It draws only the code that is good now, made by ``/phone/pairing``
        (none: 422), never words of the caller's; a phone's key is refused, as it can make no code."""
        return await _pair_qr(ctx, pairing_code.current, http)

    @router.post("/phone/awake")
    async def keep_awake(request: AwakeRequest) -> PhoneView:
        """Whether the daemon keeps the Mac awake while it charges (item 271): at once, and kept in the config file; a
        config file that cannot be changed leaves it as it was."""
        return await _keep_awake(ctx, switching, request)


def _add_phone_pairing(router: APIRouter, ctx: ServerContext, phones: PairedPhones, pairing_code: _Pairing) -> None:
    """Register pairing a phone: the code on screen, trading it for a key of the phone's own, the list of the phones
    that hold one and removing one."""

    @router.post("/phone/pairing")
    async def pairing() -> PairingView:
        """A new pairing code, in place of the one before."""
        return await _issue_pairing(pairing_code)

    @router.post("/phone/pair")
    async def pair(request: PairRequest, http: Request) -> PairedView:
        """A key of the phone's own (item 670), for the code that is good now; the code is used up by it. Needs no
        token. The room for one more phone is asked only of the right code, which stays good when there is none: a
        wrong one learns nothing of how many phones are paired."""
        desk = ctx.runtime.phone
        return await _pair(ctx, phones, pairing_code, request, http, None if desk is None else desk.handover)

    @router.get("/phone/phones")
    async def paired_phones() -> PhoneDevicesView:
        """The phones that hold a key of their own (item 670), without their keys."""
        return _paired_phones(phones)

    @router.delete("/phone/phones/{phone_id}", status_code=204)
    async def remove_phone(phone_id: str) -> Response:
        """Remove a phone: its key is refused from now on, and its streams that are open end (item 670), its Face ID key
        and the passkeys it confirmed answer no payment, and its APNs device and the web push subscriptions its key
        registered go (item 1311), and its performance record (item 1926). A step that fails answers 500, and removing
        it again runs every step (item 3658)."""
        return await _remove_phone(ctx, phones, phone_id)

    @router.delete("/phone/self", status_code=204)
    async def remove_this_phone(http: Request) -> Response:
        """Remove the phone whose key asks, as ``remove_phone`` does (item 3658): Dot Next undoes with the key it was
        just given a pairing it could not keep or check."""
        return await _remove_self(ctx, phones, asking_phone(http))


def _add_phone_push(router: APIRouter, ctx: ServerContext, phones: PairedPhones) -> None:
    """Register what a paired phone keeps for its pushes: its APNs and Live Activity tokens, its push-to-start
    token and which kinds of push it is told."""

    @router.post("/phone/apns", status_code=204)
    async def register_apns(registration: ApnsRegistration, http: Request) -> Response:
        """Keep what the iPhone app of the phone that asks got from APNs (item 997): its alerts and the Live
        Activities of the owner's runs go to it from now on. Only a phone's own key asks it."""
        return await _register_apns(ctx, phones, registration, http)

    @router.delete("/phone/apns", status_code=204)
    async def forget_apns(http: Request) -> Response:
        """Forget the iPhone app of the phone that asks, with its Live Activity and start token (item 3657): the app
        says so as it lets go of this Mac, and nothing is pushed to it until it registers again. The phone stays on the
        list of paired phones. Only a phone's own key asks it."""
        return await _forget_apns(ctx, http)

    @router.post("/phone/apns/activity", status_code=204)
    async def register_live_activity(registration: LiveActivityRegistration, http: Request) -> Response:
        """Keep the token of the phone's Live Activity on the phone that asks (items 997 and 1093): the rows of the
        owner's runs go to it. An activity of an app from before item 1093, one a run, is not Dot's any more."""
        return await _register_live_activity(ctx, phones, registration, http)

    @router.post("/phone/live-start-token", status_code=204)
    async def register_live_start_token(registration: LiveStartRegistration, http: Request) -> Response:
        """Keep the token that starts the phone's Live Activity by push (item 1425): the app sends it as iOS gives it,
        and again whenever it changes. With it the daemon can light the lock screen when the phone shows no activity and
        a run of Dot's own, or one that works long, goes on (an alert comes with the start, as Apple requires). Only a
        phone's own key asks it."""
        return await _register_live_start_token(ctx, phones, registration, http)

    @router.delete("/phone/live-start-token", status_code=204)
    async def forget_live_start(http: Request) -> Response:
        """Forget the phone's push-to-start token (item 1425): the app says it has none now (Live Activities switched
        off); no start is sent to the phone until it gives one again."""
        return await _forget_live_start(ctx, http)

    @router.get("/phone/push-settings")
    async def read_push_settings(http: Request) -> PushSettings:
        """The three kinds of push the phone that asks is told (item 1421): all on until it says otherwise. Only a
        phone's own key asks it."""
        return await _read_push_settings(ctx, http)

    @router.put("/phone/push-settings")
    async def write_push_settings(settings: PushSettings, http: Request) -> PushSettings:
        """Set which kinds of push the phone that asks is told (item 1421): the three switches together, as given; from
        the next push on, the daemon sends this phone's app only the kinds that are on. The lock screen's answer to an
        approval is told as ``needs_you``; the Live Activity is no kind of push and is not touched."""
        return await _write_push_settings(ctx, phones, settings, http)

    @router.delete("/phone/apns/activity", status_code=204)
    async def forget_live_activity(http: Request, token: str | None = None) -> Response:
        """Forget the token of the phone's Live Activity (item 1093): the app tells it when the owner swiped the
        activity away, with that activity's ``token``, which is forgotten only while it is the one kept
        (a newer activity's stays); and with none when it opens and has no activity at all, which forgets any."""
        return await _forget_live_activity(ctx, http, token)


def phone_router(ctx: ServerContext, phones: PairedPhones) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")
    # The code that is good now; one at a time, held only in memory.
    pairing_code: _Pairing = _Pairing()
    # One set-up and one switch at a time: a second press waits for the first and finds what it did.
    setting_up: asyncio.Lock = asyncio.Lock()
    switching: asyncio.Lock = asyncio.Lock()
    _add_phone_reach(router, ctx, pairing_code, setting_up, switching)
    _add_phone_pairing(router, ctx, phones, pairing_code)
    _add_phone_push(router, ctx, phones)
    return router
