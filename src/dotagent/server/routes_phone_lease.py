"""The handover of the owner's iPhone to a run (item 2334, :mod:`dotagent.phone.handover`): ``GET /api/phone/lease``
says who holds the phone and which question waits, ``POST /api/phone/lease/{id}`` answers that question, and ``DELETE
/api/phone/lease`` takes the phone back.

An answer is taken only from a paired phone's own key (:func:`dotagent.server.routes_phone.asking_phone`), never the
installation's token, which a run on the Mac may read: no run hands the phone to itself. Dot Next sends Allow only
after Face ID. Taking the phone back is open to either key: it only ends a hold.
"""

import asyncio
import time

from fastapi import APIRouter, Request
from pydantic import Field

from dotagent.config_edit import set_setting
from dotagent.core.errors import NotFoundError, PhoneRefused
from dotagent.core.paths import config_path, payment_keys_path
from dotagent.core.types import FrozenModel
from dotagent.payments.keys import PaymentKeys, handover_message, phone_signed, take_message
from dotagent.phone.desk import PhoneDesk
from dotagent.phone.types import PhoneLease, TakeAsk, TakeRule
from dotagent.server.context import ServerContext
from dotagent.server.routes_phone import asking_phone
from dotagent.store.models import ThreadRecord


class HeldView(FrozenModel):
    """The run that holds the phone, how many seconds it has left and how it was given."""

    run_id: str
    left_s: int
    given: str


class AskedView(FrozenModel):
    """The question that waits: its id, the run and its chat's title, how long, and whether the run read outside
    content (the owner sees it before they allow)."""

    ask_id: str
    run_id: str
    thread_id: str
    chat: str
    minutes: int
    tainted: bool


class LeaseView(FrozenModel):
    """``enabled`` is whether ``[phone]`` is on; ``take`` the owner's setting."""

    enabled: bool
    take: TakeRule | None
    held: HeldView | None
    asked: AskedView | None


class LeaseAnswer(FrozenModel):
    """The owner's answer; an Allow carries the phone's Face ID signature over ``dot-handover:<ask id>`` (item 2342)."""

    allow: bool
    signature: str = Field(default="", max_length=4096)


class TakeSetting(FrozenModel):
    """The rule, with the phone's Face ID signature over ``dot-take:<rule>:<at>``, ``at`` a Unix second of now."""

    take: TakeRule
    at: int
    signature: str = Field(min_length=1, max_length=4096)


# How far the second a rule's signature names may be from the daemon's: a signature is taken within this and once
# (``spent``, kept as long as it could still be fresh), so a captured one cannot be sent again.
_TAKE_SKEW_S: int = 300
_NOT_THE_OWNER: str = (
    "this needs the Face ID of a phone that approves payments (Dot Next asks it); a paired phone's key alone is not "
    "the owner"
)


async def _asked_view(ctx: ServerContext, ask: TakeAsk) -> AskedView:
    """The waiting question as the phone sees it, with its chat's title."""
    thread: ThreadRecord = await ctx.runtime.store.get_thread(ask.thread_id)
    return AskedView(
        ask_id=ask.id,
        run_id=ask.run_id,
        thread_id=ask.thread_id,
        chat=thread.title,
        minutes=ask.minutes,
        tainted=ask.tainted,
    )


def _desk(ctx: ServerContext) -> PhoneDesk:
    """The phone desk, or a 404 when ``[phone]`` is off."""
    desk: PhoneDesk | None = ctx.runtime.phone
    if desk is None:
        raise NotFoundError("the iPhone is off: [phone] enabled is false", {})
    return desk


async def _signed(keys: PaymentKeys, phone: str, message: bytes, signature: str) -> bool:
    """Whether the registered Face ID key of ``phone`` signed ``message`` (item 2342)."""
    return phone_signed(await asyncio.to_thread(keys.read), phone, message, signature)


def _held_view(desk: PhoneDesk, lease: PhoneLease | None) -> HeldView | None:
    """The hold as the phone sees it, or ``None`` when no run holds the phone."""
    if lease is None:
        return None
    return HeldView(
        run_id=lease.run_id,
        left_s=max(0, int(lease.until - desk.now())),
        given=lease.given,
    )


async def _lease_view(ctx: ServerContext) -> LeaseView:
    """Who holds the phone and which question waits, expiring a hold whose time is up."""
    desk: PhoneDesk | None = ctx.runtime.phone
    if desk is None:
        return LeaseView(enabled=False, take=None, held=None, asked=None)
    # A hold whose time is up ends here too (item 2494): the phone asks while it shows the hold.
    await desk.handover.expire()
    ask: TakeAsk | None = desk.handover.waiting
    return LeaseView(
        enabled=True,
        take=desk.config.take,
        held=_held_view(desk, desk.handover.lease),
        asked=None if ask is None else await _asked_view(ctx, ask),
    )


async def _answer_lease(
    ctx: ServerContext, keys: PaymentKeys, ask_id: str, body: LeaseAnswer, http: Request
) -> LeaseView:
    """Take the owner's answer only from a paired phone, an Allow only with its Face ID signature."""
    phone: str = asking_phone(http)
    if body.allow and not await _signed(keys, phone, handover_message(ask_id), body.signature):
        raise PhoneRefused(_NOT_THE_OWNER, {"ask": ask_id})
    _desk(ctx).handover.answer(ask_id, body.allow, phone)
    return await _lease_view(ctx)


def _forget_spent(spent: dict[str, float], now: float) -> None:
    """Forget spent rule signatures too old to still be fresh."""
    for old, at in tuple(spent.items()):
        if now - at > 2 * _TAKE_SKEW_S:
            del spent[old]


def _claim_spent(spent: dict[str, float], phone: str, body: TakeSetting, now: float) -> str:
    """Hold what a rule's signature signed while it is judged, refusing a stale or spent one."""
    # Kept by what was signed, not by the signature's bytes, which ECDSA lets be written more than one way; held
    # while the signature is judged, so that two sends at once cannot both pass, and let go when it does not hold,
    # so that a forged one cannot use up the owner's.
    signed_what: str = f"{phone}:{body.take}:{body.at}"
    if abs(now - body.at) > _TAKE_SKEW_S or signed_what in spent:
        raise PhoneRefused(_NOT_THE_OWNER, {"take": body.take})
    spent[signed_what] = now
    return signed_what


async def _set_take(
    ctx: ServerContext, keys: PaymentKeys, spent: dict[str, float], body: TakeSetting, http: Request
) -> LeaseView:
    """Write the owner's take rule only for a paired phone's fresh, unspent Face ID signature."""
    phone: str = asking_phone(http)
    now: float = time.time()
    _forget_spent(spent, now)
    signed_what: str = _claim_spent(spent, phone, body, now)
    if not await _signed(keys, phone, take_message(body.take, body.at), body.signature):
        del spent[signed_what]
        raise PhoneRefused(_NOT_THE_OWNER, {"take": body.take})
    desk: PhoneDesk = _desk(ctx)
    await asyncio.to_thread(set_setting, config_path(), "phone", "take", body.take)
    desk.set_take(body.take)
    return await _lease_view(ctx)


async def _take_back(ctx: ServerContext) -> LeaseView:
    """End the hold and answer a waiting question no."""
    await _desk(ctx).handover.take_back()
    return await _lease_view(ctx)


def _add_lease_state(router: APIRouter, ctx: ServerContext) -> None:
    """Register ``GET /phone/lease``."""

    @router.get("/phone/lease")
    async def lease_state() -> LeaseView:
        return await _lease_view(ctx)


def _add_answer(router: APIRouter, ctx: ServerContext, keys: PaymentKeys) -> None:
    """Register ``POST /phone/lease/{ask_id}``."""

    @router.post("/phone/lease/{ask_id}")
    async def answer(ask_id: str, body: LeaseAnswer, http: Request) -> LeaseView:
        """The owner's answer from a paired phone; 404 when no such question waits (answered, or its run gave up)."""
        return await _answer_lease(ctx, keys, ask_id, body, http)


def _add_set_take(router: APIRouter, ctx: ServerContext, keys: PaymentKeys, spent: dict[str, float]) -> None:
    """Register ``PUT /phone/take``."""

    @router.put("/phone/take")
    async def set_take(body: TakeSetting, http: Request) -> LeaseView:
        """The owner's ``[phone] take``, written to their config and used from the next hold on. Only a paired
        phone's key may change it (Dot Next asks Face ID first): a run that reads the installation's token could
        otherwise set the phone to be taken unasked."""
        return await _set_take(ctx, keys, spent, body, http)


def _add_take_back(router: APIRouter, ctx: ServerContext) -> None:
    """Register ``DELETE /phone/lease``."""

    @router.delete("/phone/lease")
    async def take_back() -> LeaseView:
        """The owner takes the phone back: the hold ends and a question that waits is answered no."""
        return await _take_back(ctx)


def phone_lease_router(ctx: ServerContext) -> APIRouter:
    """The phone lease routes, registered in their original order."""
    router: APIRouter = APIRouter(prefix="/api")
    keys: PaymentKeys = PaymentKeys(payment_keys_path())
    # What a rule's signatures signed (phone, rule, second), by when it was taken (item 2342): each is taken once.
    spent: dict[str, float] = {}
    _add_lease_state(router, ctx)
    _add_answer(router, ctx, keys)
    _add_set_take(router, ctx, keys, spent)
    _add_take_back(router, ctx)
    return router
