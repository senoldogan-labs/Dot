"""Private task notifications: a key per paired phone, kept only while this daemon is up, and the fact that the phone
opted in, which is kept across a restart (item 3024)."""

import asyncio
import base64
import binascii
import hashlib
import os
import struct
from dataclasses import dataclass
from typing import Literal

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from dotagent.core.errors import InvalidValueError, RegistrationOutrun
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.store.db import Store

KEY_HEADER: str = "x-dot-preview-v1"
# The place of a device post among those of its phone: each carries a higher number than the one before (item 3725).
ORDER_HEADER: str = "x-dot-post-order"
_ORDER_DIGITS: int = 16
_INFO: bytes = b"dot/phone/alert/v1"

type Outcome = Literal["done", "image", "failed", "waiting", "blocked", "partial", "unverified"]


class ShownStep(FrozenModel):
    """The step of an approval the lock screen may answer (item 3726): the phone offers Allow once only on a
    notification that shows ``summary``, and only for ``approval``."""

    approval: str
    summary: str


class TaskPreview(FrozenModel):
    bot: str
    outcome: Outcome
    step: ShownStep | None = None


@dataclass(frozen=True, repr=False)
class _Enrollment:
    device: str
    key: bytes


# The kv row that says a phone turned private previews on, by its id. It holds no key and no text: only that the phone
# asked for nothing detailed on its lock screen, which must hold after a restart until the phone enrolls again.
_OPT_IN_PREFIX: str = "phone.private_preview."
_ORDER_PREFIX: str = "phone.post_order."
# The same by the push address (its hash): one app on one iPhone, whatever pairing it posts under (item 3657).
_ADDRESS_ORDER_PREFIX: str = "phone.address_order."


async def keep_opt_in(store: Store, phone: str) -> None:
    """Remember that ``phone`` turned private previews on."""
    await store.kv_set(f"{_OPT_IN_PREFIX}{phone}", "1")


async def forget_opt_in(store: Store, phone: str) -> bool:
    """Forget that ``phone`` opted in: it turned previews off, or it was removed."""
    return await store.kv_delete(f"{_OPT_IN_PREFIX}{phone}")


async def take_order(store: Store, phone: str, sent: str | None) -> None:
    """Hold a device post of ``phone`` to its place ``sent`` (:data:`ORDER_HEADER`): one that a later post has passed on
    the way, given up by the phone and delivered late, is refused, so that an old "previews are off" never undoes the
    choice made since (item 3725). A post of an older app carries no place and is taken as it comes. Called with
    :attr:`PreviewKeys.registering` held, before anything of the post is kept."""
    if sent is None:
        return
    if not (sent.isascii() and sent.isdigit() and len(sent) <= _ORDER_DIGITS):
        raise InvalidValueError("the place of this device post is not a number", {"order": sent[:_ORDER_DIGITS]})
    last: str | None = await store.kv_get(f"{_ORDER_PREFIX}{phone}")
    if last is not None and int(sent) <= int(last):
        raise RegistrationOutrun("a later registration of this phone is kept", {"order": int(sent), "kept": int(last)})
    await store.kv_set(f"{_ORDER_PREFIX}{phone}", sent)


async def take_address_order(store: Store, device_token: str, sent: str | None) -> None:
    """Hold a device post to its place ``sent`` among those of the push address ``device_token``, whatever pairing made
    them (item 3657): the address is one app on one iPhone, which numbers its posts across the pairings it had, so an
    earlier one is its old pairing's, late, and would take the address from the pairing in use or bring it back after
    the iPhone let go of this Mac. Called as :func:`take_order` is, which has checked ``sent``."""
    if sent is None:
        return
    key: str = f"{_ADDRESS_ORDER_PREFIX}{hashlib.sha256(device_token.encode()).hexdigest()}"
    last: str | None = await store.kv_get(key)
    if last is not None and int(sent) <= int(last):
        raise RegistrationOutrun("a later post of this iPhone is kept", {"order": int(sent), "kept": int(last)})
    await store.kv_set(key, sent)


async def forget_order(store: Store, phone: str) -> bool:
    """Forget the place of the last device post of ``phone``, which was removed; whether one was kept."""
    return await store.kv_delete(f"{_ORDER_PREFIX}{phone}")


async def opted_in(store: Store, phone: str) -> bool:
    """Whether ``phone`` turned private previews on, even when its key is not here (the daemon restarted since)."""
    return await store.kv_get(f"{_OPT_IN_PREFIX}{phone}") is not None


class PreviewKeys:
    """The same registry is held by the registration routes and the APNs watch. No key goes on disk."""

    def __init__(self) -> None:
        self._keys: dict[str, _Enrollment] = {}
        # Held while a device post is kept, so that two of one phone are kept one after the other (item 3725).
        self.registering: asyncio.Lock = asyncio.Lock()

    def enrolled(self) -> bool:
        return bool(self._keys)

    def enrolled_phone(self, phone: str) -> bool:
        """Whether ``phone`` turned private previews on, whatever token it now has."""
        return phone in self._keys

    def set(self, phone: str, device: str, encoded: str | None) -> None:
        self.forget(phone)
        if encoded is None or len(encoded) != 44:
            return
        try:
            key: bytes = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            return
        if len(key) == 32:
            self._keys[phone] = _Enrollment(device, key)

    def forget(self, phone: str) -> None:
        self._keys.pop(phone, None)

    def forget_device(self, phone: str, device: str) -> None:
        """Forget the key ``phone`` enrolled with the token ``device``, not one it enrolled with another since."""
        if self.key_for(phone, device) is not None:
            self.forget(phone)

    def key_for(self, phone: str, device: str) -> bytes | None:
        key: _Enrollment | None = self._keys.get(phone)
        return key.key if key is not None and key.device == device else None


async def record_opt_in(store: Store, phone: str, encoded: str | None) -> None:
    """Take what a phone's registration says of private previews into the opt-in kept on disk (the key stays in
    memory, set once the device is kept: :meth:`PreviewKeys.set`). A phone that sent the key header, whatever it holds,
    asked for nothing detailed on its lock screen, and a restart must not undo that (item 3024); a registration without
    the header is the phone turning previews off. The route calls it before it keeps the device, so an event handled
    in between cannot send detailed text to a phone that opts in for the first time (item 3026)."""
    if encoded is None:
        await forget_opt_in(store, phone)
    else:
        await keep_opt_in(store, phone)


def _aad(phone: str, route: str, issued: int) -> bytes:
    parts: tuple[bytes, ...] = (_INFO, phone.encode(), route.encode(), str(issued).encode())
    return b"".join(struct.pack(">I", len(part)) + part for part in parts)


def sealed_preview(preview: TaskPreview, key: bytes, phone: str, route: str, now: int) -> JsonObject:
    """AES-GCM authenticated to the intended phone, alert route and issue time. The key is alert-specific."""
    derived: bytes = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_INFO).derive(key)
    nonce: bytes = os.urandom(12)
    clear: bytes = preview.model_dump_json(exclude_none=True).encode()
    sealed: bytes = AESGCM(derived).encrypt(nonce, clear, _aad(phone, route, now))
    return {"v": 1, "at": now, "box": base64.b64encode(nonce + sealed).decode("ascii")}


def private_alert(payload: JsonObject, preview: TaskPreview, key: bytes, phone: str, now: int) -> JsonObject:
    aps = payload.get("aps")
    route = payload.get("route")
    if not isinstance(aps, dict) or not isinstance(route, str):
        return payload
    # Keep the original localized copy so a locked phone or older build can still show the alert.
    return {
        **payload,
        "aps": {**aps, "mutable-content": 1},
        "preview": sealed_preview(preview, key, phone, route, now),
    }
