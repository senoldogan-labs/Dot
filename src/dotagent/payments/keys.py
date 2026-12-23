"""The public keys that prove a payment's yes (item 2339), kept in ``payment_keys.json`` of Dot's home, which the
agent neither reads nor writes (``runtime._guarded_files``): each paired phone's Face ID key, and the passkeys of the
web UI, each usable once a paired phone confirmed it after Face ID.

Who may add a Face ID key (item 2342, the security review of item 2339): a phone's key is no proof of the owner, since
the installation's token pairs a phone. So only the first Face ID key ever is trusted on first use; once one was, every
later key waits (``pending``) until a registered key's Face ID approves it, over :func:`key_message`, and the trust is
never opened again, a removed phone's key included (``established``). While no phone's key is registered, so that no
phone can approve a waiting one, the owner trusts it in Dot Pair after Touch ID or the Mac's password (item 3947), and
so they do a key registered already under the id its phone had before it was paired again. Dot Pair writes this file
itself, as the daemon cannot tell it from any other holder of the installation's token, so no route does it. Whoever
changes the file, Dot Pair or the daemon, holds :func:`keys_lock_path` meanwhile.

:class:`PaymentKeys` is the adapter over the file (blocking: call it off the event loop); :class:`PaymentVerifier`
judges a proof against it.
"""

import asyncio
import fcntl
import hashlib
import os
import secrets
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from pydantic import Field

from dotagent.core.errors import InvalidValueError, NotFoundError, PhoneRefused
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel
from dotagent.payments.proof import (
    PaymentProof,
    passkey_asserts,
    passkey_message,
    passkey_public_key,
    payment_challenge,
    payment_message,
    phone_public_key,
    signed_by,
)
from dotagent.store.models import ApprovalRecord

log = get_logger(__name__)

_ID_BYTES: int = 9
_LOCK_MODE: int = 0o600
# The machine code of the refusal of a yes whose phone's key Dot does not trust yet (item 3947), which Dot Next reads.
FACE_ID_NOT_TRUSTED: str = "face_id_not_trusted"
FACE_ID_NOT_TRUSTED_WORDS: str = (
    "this phone's Face ID is not trusted yet: approve it on the phone that approves your payments, or, if no other "
    "phone does, open Dot Pair on your Mac and trust this phone"
)


class Passkey(FrozenModel):
    """A passkey of the web UI: ``id`` Dot's own, ``credential_id`` WebAuthn's (base64url), its public key (base64 of a
    SubjectPublicKeyInfo), the relying party and the origin it was made for, its label, when it was made, and the phone
    that confirmed it (``None`` until one did: it answers nothing until then)."""

    id: str
    credential_id: str = Field(min_length=1, max_length=1024)
    public_key: str = Field(min_length=1, max_length=4096)
    rp_id: str
    origin: str
    label: str
    created_at: float
    confirmed_by: str | None


class PendingKey(FrozenModel):
    """A Face ID key a paired phone sent after a key was trusted: it answers nothing until a registered key's Face ID
    approves it, or, while none is registered or the same key is under another phone's id, the owner trusts it in Dot
    Pair (item 3947)."""

    phone_id: str
    public_key: str
    added_at: float


class KeysFile(FrozenModel):
    """The file's content: each paired phone's Face ID key (base64 of its X9.63 point), by the phone's id; the keys
    that wait for an approval; the passkeys; and whether a key was ever trusted, after which none is trusted on first
    use again."""

    phones: dict[str, str]
    passkeys: list[Passkey]
    pending: list[PendingKey] = Field(default_factory=list)
    established: bool = False


def key_message(phone_id: str, public_key: str) -> bytes:
    """What a registered key signs to approve the key ``public_key`` of the phone ``phone_id``: the phone and the
    SHA-256 of the key's base64, so that one approval answers that key alone."""
    return f"dot-payment-key:{phone_id}:{hashlib.sha256(public_key.encode()).hexdigest()}".encode()


def mcp_add_message(phone_id: str, nonce: str, expires_at: int, name: str, address: str) -> bytes:
    """What a phone's Face ID key signs to add ``name`` at ``address`` (item 3511): phone, one-use nonce, expiry,
    and the SHA-256 of the name and address, so one yes answers that add alone."""
    scope: str = hashlib.sha256(f"{name}\n{address}".encode()).hexdigest()
    return f"dot-mcp-add:v1:{phone_id}:{nonce}:{expires_at}:{scope}".encode()


def plugin_server_message(at: int, digest: str) -> bytes:
    """What a phone's Face ID key signs to approve a plugin's MCP server (item 3735): the second it was signed and the
    digest of what the owner was shown, so one yes answers that alone."""
    return f"dot-plugin-server:v1:{at}:{digest}".encode()


def phone_signed(content: KeysFile, phone_id: str, message: bytes, signature: str) -> bool:
    """Whether ``signature`` is the registered Face ID key of ``phone_id`` over ``message`` (a pending key is none)."""
    raw: str | None = content.phones.get(phone_id)
    key = None if raw is None else phone_public_key(raw)
    return key is not None and signed_by(key, message, signature)


def key_waits(content: KeysFile, phone_id: str) -> bool:
    """Whether Dot does not trust the Face ID key of ``phone_id`` yet (item 3947): the key it sent waits, or no phone's
    key is registered at all (pure). It only words a refusal: what is refused is :func:`phone_signed`'s to say."""
    return not content.phones or any(key.phone_id == phone_id for key in content.pending)


def untrusted_face_id() -> PhoneRefused:
    """The refusal of a phone's Face ID yes while :func:`key_waits` for its key."""
    return PhoneRefused(FACE_ID_NOT_TRUSTED_WORDS, {"code": FACE_ID_NOT_TRUSTED})


# A hand-off's yes says the owner did the step themselves: Dot pays nothing on it.
_HANDOFF: str = "handoff"


def is_payment(record: ApprovalRecord) -> bool:
    """Whether a yes to the card ``record`` lets Dot pay: its step carries the policy's ``financial`` flag and the card
    is no hand-off (whose yes says the owner did it themselves, so Dot pays nothing)."""
    flags: object = record.args.get("flags")
    return isinstance(flags, list) and "financial" in flags and record.severity != _HANDOFF


def keys_lock_path(path: Path) -> Path:
    """The lock that whoever changes the keys file at ``path`` holds, the daemon and Dot Pair alike (item 3947)."""
    return path.with_name(f"{path.name}.lock")


class PaymentKeys:
    """The keys file at ``path``."""

    def __init__(self, path: Path) -> None:
        self._path: Path = path

    def read(self) -> KeysFile:
        if not self._path.exists():
            return KeysFile(phones={}, passkeys=[], pending=[], established=False)
        content: KeysFile = KeysFile.model_validate_json(self._path.read_text(encoding="utf-8"))
        # A file item 2339 wrote has phones or passkeys and no ``established``: trust was given then, and is never
        # opened again, so removing its phones does not hand the first key to whoever asks next (the security review's
        # second round).
        # A passkey no phone confirmed gave no trust: it alone leaves the first phone trusted on first use.
        if not content.established and (
            content.phones or any(key.confirmed_by is not None for key in content.passkeys)
        ):
            return content.model_copy(update={"established": True})
        return content

    @contextmanager
    def _changing(self) -> Iterator[None]:
        """Hold the file's lock until the block ends: a change reads the file and writes it whole, so two at once (two
        requests, or one and Dot Pair) take turns and both keep their change."""
        descriptor: int = os.open(keys_lock_path(self._path), os.O_RDWR | os.O_CREAT, _LOCK_MODE)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            os.close(descriptor)

    def _write(self, content: KeysFile) -> None:
        temporary: Path = self._path.with_name(f".{self._path.name}.{secrets.token_hex(4)}")
        temporary.write_text(content.model_dump_json(indent=2), encoding="utf-8")
        os.chmod(temporary, 0o600)
        os.replace(temporary, self._path)

    def set_phone(self, phone_id: str, public_key: str) -> Literal["trusted", "same", "pending"]:
        """Take ``public_key`` as the Face ID key the paired phone ``phone_id`` sent: trusted on first use when no key
        was ever trusted (``trusted``), already its own (``same``), or else kept waiting for a registered key's Face ID
        (``pending``, replacing what that phone sent before)."""
        if phone_public_key(public_key) is None:
            raise InvalidValueError("the phone's key is not a P-256 public key", {"phone": phone_id})
        with self._changing():
            content: KeysFile = self.read()
            if content.phones.get(phone_id) == public_key:
                return "same"
            if not content.established and not content.phones:
                self._write(content.model_copy(update={"phones": {phone_id: public_key}, "established": True}))
                log.info("payment_phone_key_trusted_first", phone=phone_id)
                return "trusted"
            waiting: list[PendingKey] = [key for key in content.pending if key.phone_id != phone_id]
            waiting.append(PendingKey(phone_id=phone_id, public_key=public_key, added_at=time.time()))
            self._write(content.model_copy(update={"pending": waiting}))
        log.warning("payment_phone_key_pending", phone=phone_id)
        return "pending"

    def approve_key(self, phone_id: str, endorser: str, signature: str) -> None:
        """Trust the waiting key of ``phone_id`` on the Face ID signature of the registered key of ``endorser`` over
        :func:`key_message`; :class:`InvalidValueError` when it does not hold."""
        with self._changing():
            content: KeysFile = self.read()
            waiting: PendingKey | None = next((key for key in content.pending if key.phone_id == phone_id), None)
            if waiting is None:
                raise NotFoundError("no key of that phone waits", {"phone": phone_id})
            if not phone_signed(content, endorser, key_message(phone_id, waiting.public_key), signature):
                if key_waits(content, endorser):
                    raise InvalidValueError(FACE_ID_NOT_TRUSTED_WORDS, {"code": FACE_ID_NOT_TRUSTED})
                raise InvalidValueError("the approving phone's Face ID signature does not hold", {"phone": phone_id})
            self._write(
                content.model_copy(
                    update={
                        "phones": {**content.phones, phone_id: waiting.public_key},
                        "pending": [key for key in content.pending if key.phone_id != phone_id],
                    }
                )
            )
        log.info("payment_phone_key_approved", phone=phone_id, by=endorser)

    def forget_phone(self, phone_id: str) -> bool:
        """A removed phone's key goes, and so does every passkey it confirmed; whether there was anything of it."""
        with self._changing():
            content: KeysFile = self.read()
            phones: dict[str, str] = {key: value for key, value in content.phones.items() if key != phone_id}
            kept: list[Passkey] = [passkey for passkey in content.passkeys if passkey.confirmed_by != phone_id]
            waiting: list[PendingKey] = [key for key in content.pending if key.phone_id != phone_id]
            left: KeysFile = content.model_copy(update={"phones": phones, "passkeys": kept, "pending": waiting})
            if left == content:
                return False
            self._write(left)
        return True

    def add_passkey(self, credential_id: str, public_key: str, rp_id: str, origin: str, label: str) -> Passkey:
        """A passkey the web UI made, waiting for a paired phone's confirmation."""
        if passkey_public_key(public_key) is None:
            raise InvalidValueError("the passkey's key is not an ES256 (P-256) public key", {"label": label})
        passkey: Passkey = Passkey(
            id=f"pk_{secrets.token_urlsafe(_ID_BYTES)}",
            credential_id=credential_id,
            public_key=public_key,
            rp_id=rp_id,
            origin=origin,
            label=label,
            created_at=time.time(),
            confirmed_by=None,
        )
        with self._changing():
            content: KeysFile = self.read()
            self._write(content.model_copy(update={"passkeys": [*content.passkeys, passkey]}))
        log.info("payment_passkey_added", passkey=passkey.id, rp_id=rp_id)
        return passkey

    def confirm_passkey(self, passkey_id: str, phone_id: str, signature: str) -> Passkey:
        """Confirm the passkey ``passkey_id`` by the signature of the paired phone ``phone_id``'s Face ID key over
        :func:`passkey_message`; :class:`InvalidValueError` when it does not hold."""
        with self._changing():
            content: KeysFile = self.read()
            found: Passkey | None = next((key for key in content.passkeys if key.id == passkey_id), None)
            if found is None:
                raise NotFoundError("no such passkey", {"passkey": passkey_id})
            if not phone_signed(content, phone_id, passkey_message(passkey_id), signature):
                if key_waits(content, phone_id):
                    raise InvalidValueError(FACE_ID_NOT_TRUSTED_WORDS, {"code": FACE_ID_NOT_TRUSTED})
                raise InvalidValueError("the phone's Face ID signature does not hold", {"passkey": passkey_id})
            confirmed: Passkey = found.model_copy(update={"confirmed_by": phone_id})
            self._write(
                content.model_copy(
                    update={"passkeys": [confirmed if key.id == passkey_id else key for key in content.passkeys]}
                )
            )
        log.info("payment_passkey_confirmed", passkey=passkey_id, phone=phone_id)
        return confirmed

    def remove_passkey(self, passkey_id: str) -> None:
        with self._changing():
            content: KeysFile = self.read()
            self._write(content.model_copy(update={"passkeys": [k for k in content.passkeys if k.id != passkey_id]}))


def proves(content: KeysFile, record: ApprovalRecord, proof: PaymentProof) -> bool:
    """Whether ``proof`` answers the payment card ``record``, by the keys ``content`` holds (pure)."""
    if proof.kind == "phone":
        raw: str | None = content.phones.get(proof.key_id)
        key = None if raw is None else phone_public_key(raw)
        return key is not None and signed_by(key, payment_message(record.id), proof.signature)
    passkey: Passkey | None = next(
        (k for k in content.passkeys if k.credential_id == proof.key_id and k.confirmed_by is not None), None
    )
    if passkey is None:
        return False
    found = passkey_public_key(passkey.public_key)
    return found is not None and passkey_asserts(
        found, proof, payment_challenge(record.id), passkey.rp_id, (passkey.origin,)
    )


async def phone_key_waits(keys: PaymentKeys, phone_id: str) -> bool:
    """:func:`key_waits` by the keys file as it stands (read off the event loop)."""
    return key_waits(await asyncio.to_thread(keys.read), phone_id)


async def payment_proven(keys: PaymentKeys, record: ApprovalRecord, proof: PaymentProof) -> bool:
    """Whether ``proof`` answers the payment card ``record``, by the keys the owner registered (the file is read off
    the event loop)."""
    content: KeysFile = await asyncio.to_thread(keys.read)
    return proves(content, record, proof)
