"""The keys that prove a payment's yes (item 2339, :mod:`dotagent.payments`): a paired phone registers its Face ID
key, the web UI registers a passkey, and a paired phone confirms a passkey after Face ID. Only a phone's own key
registers a phone's key or confirms a passkey (:func:`dotagent.server.routes_phone.asking_phone`): the installation's
token, which a run on the Mac may read, makes no key that answers a payment."""

import asyncio
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Request, Response
from pydantic import Field

from dotagent.core.errors import InvalidValueError
from dotagent.core.paths import payment_keys_path
from dotagent.core.types import FrozenModel
from dotagent.notify.owner import tell_owner
from dotagent.payments.keys import KeysFile, Passkey, PaymentKeys, PendingKey
from dotagent.server.context import ServerContext
from dotagent.server.routes_phone import asking_phone

_KEY_CHARS: int = 4096
_LABEL_CHARS: int = 80


class PhoneKeyBody(FrozenModel):
    """A phone's Face ID key: base64 of the X9.63 point of its Secure Enclave key."""

    public_key: str = Field(min_length=1, max_length=_KEY_CHARS)


class PasskeyBody(FrozenModel):
    """A passkey the web UI made: its credential id (base64url) and public key (base64 of ``getPublicKey()``)."""

    credential_id: str = Field(min_length=1, max_length=1024)
    public_key: str = Field(min_length=1, max_length=_KEY_CHARS)
    label: str = Field(max_length=_LABEL_CHARS)


class ConfirmBody(FrozenModel):
    """A phone's signature, after Face ID, over ``dot-passkey:<id>``."""

    signature: str = Field(min_length=1, max_length=_KEY_CHARS)


class PaymentKeysView(FrozenModel):
    """The phones with a Face ID key, the keys that wait for one's approval, the passkeys (confirmed or waiting for a
    phone), and what became of the key a phone just sent (``None`` for any other answer)."""

    phones: list[str]
    pending: list[PendingKey]
    passkeys: list[Passkey]
    sent: Literal["trusted", "same", "pending"] | None


class ApproveKeyBody(FrozenModel):
    """A registered phone's Face ID signature over ``dot-payment-key:<phone>:<sha256 of the key>``."""

    signature: str = Field(min_length=1, max_length=_KEY_CHARS)


# What a phone that already approves payments is told when another asks to (item 2342).
_NEW_KEY_TITLE: str = "A new device asks to approve payments"
_NEW_KEY_TEXT: str = (
    "A paired device sent a Face ID key for payments. It approves nothing until you approve it with Face ID in Dot "
    "Next › Settings › Devices. If you did not pair a new device, remove it in Dot Pair on your Mac."
)


def _view(content: KeysFile, sent: Literal["trusted", "same", "pending"] | None) -> PaymentKeysView:
    return PaymentKeysView(phones=sorted(content.phones), pending=content.pending, passkeys=content.passkeys, sent=sent)


def payments_router(ctx: ServerContext) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")
    keys: PaymentKeys = PaymentKeys(payment_keys_path())

    @router.get("/payments/keys")
    async def payment_keys() -> PaymentKeysView:
        return _view(await asyncio.to_thread(keys.read), None)

    @router.post("/phone/payment-key")
    async def set_phone_key(body: PhoneKeyBody, http: Request) -> PaymentKeysView:
        """This phone's Face ID key, sent with its own key: trusted on first use only while no key ever was, else it
        waits for a registered key's Face ID, and the owner is told (item 2342)."""
        sent = await asyncio.to_thread(keys.set_phone, asking_phone(http), body.public_key)
        if sent == "pending":
            await tell_owner(ctx.runtime.bus, _NEW_KEY_TITLE, _NEW_KEY_TEXT, "#/settings/phone", "system", "")
        return _view(await asyncio.to_thread(keys.read), sent)

    @router.post("/payments/phone-keys/{phone_id}/approve")
    async def approve_phone_key(phone_id: str, body: ApproveKeyBody, http: Request) -> PaymentKeysView:
        """A phone whose key is registered approves another's waiting key with its Face ID; 422 when the signature
        does not hold."""
        await asyncio.to_thread(keys.approve_key, phone_id, asking_phone(http), body.signature)
        return _view(await asyncio.to_thread(keys.read), None)

    @router.post("/payments/passkeys")
    async def add_passkey(body: PasskeyBody, http: Request) -> Passkey:
        """A passkey made in the web UI, for the relying party the page is served under; it answers nothing until a
        paired phone confirms it."""
        origin: str | None = http.headers.get("origin")
        if origin is None:
            raise InvalidValueError("a passkey is added from Dot's page, which sends its origin", {})
        host: str | None = urlsplit(origin).hostname
        if host is None:
            raise InvalidValueError("the page's origin names no host", {"origin": origin})
        return await asyncio.to_thread(keys.add_passkey, body.credential_id, body.public_key, host, origin, body.label)

    @router.post("/payments/passkeys/{passkey_id}/confirm")
    async def confirm_passkey(passkey_id: str, body: ConfirmBody, http: Request) -> Passkey:
        """A paired phone confirms the passkey after Face ID; 422 when its signature does not hold."""
        return await asyncio.to_thread(keys.confirm_passkey, passkey_id, asking_phone(http), body.signature)

    @router.delete("/payments/passkeys/{passkey_id}", status_code=204)
    async def remove_passkey(passkey_id: str) -> Response:
        await asyncio.to_thread(keys.remove_passkey, passkey_id)
        return Response(status_code=204)

    return router
