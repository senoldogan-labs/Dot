"""The keys and passwords the owner said to keep from a secret card (item 4079), which a later chat is given without
typing them again. The record of each, with no value in it, is in the store's ``kv`` table, as the signed-in accounts
are (:mod:`dotagent.oauth.accounts`); its value is in the Mac's Keychain (:mod:`dotagent.vault.secretstore`) under the
account ``key-<id>``. One key for one name. A run is given one only through ``ask_secret``, where the gate decides as it
does for a saved login (``vault_fill``); it is then held for the chat as a card's value is, marked with the key's id.

A value is masked (:func:`dotagent.secrets.hold_saved`) for as long as it is saved: a runtime reads them all as it
opens, in the background, and a run does not start before that read ended (:meth:`SavedKeys.masked`). A Keychain that
does not give one is logged without a value and asked again when the key is used. Nothing here logs or raises with a
value."""

import asyncio
import secrets
import time
from collections.abc import Callable, Sequence

from pydantic import SecretStr, TypeAdapter, ValidationError

from dotagent.agent.held_secrets import (
    SecretAnswer,
    SecretKind,
    forget_key_holds,
    mark_held,
    masked_parts,
    save_secrets,
)
from dotagent.core.errors import NotFoundError, StoreError
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.secrets import hold_saved, release_saved
from dotagent.store.db import Store
from dotagent.vault.secretstore import MOST_CHARS, SecretStore, VaultStoreError, fits

log = get_logger(__name__)

_RECORDS_KEY: str = "vault.saved_keys"
_VALUE_PART: str = "value"
# The most characters of plain text one item of the Keychain holds: what a card tells its client. A text with line ends,
# quotes or letters outside ASCII takes more room, so :func:`keychain_holds` decides for the value itself.
KEEP_MAX_CHARS: int = MOST_CHARS // 4 * 3 - len('{"value":""}')


class SavedKey(FrozenModel):
    """A kept key, without its value. ``name`` is the environment variable a command reads it as, ``label`` the words
    of the card it was saved on; ``last_used_at`` and ``last_used_thread_id`` when and to which chat it was last
    given."""

    id: str
    name: str
    label: str
    kind: SecretKind
    created_at: float
    last_used_at: float
    last_used_thread_id: str


_RECORDS: TypeAdapter[list[SavedKey]] = TypeAdapter(list[SavedKey])


def account_of(key_id: str) -> str:
    """The Keychain account of the key ``key_id``."""
    return f"key-{key_id}"


def keychain_holds(value: str) -> bool:
    """Whether one item of the Keychain takes ``value``, as it is held: without the spaces around it."""
    return fits({_VALUE_PART: SecretStr(value.strip())})


def _records_of(kept: str | None) -> list[SavedKey]:
    if kept is None:
        return []
    try:
        return _RECORDS.validate_json(kept)
    except ValidationError as error:
        context: JsonObject = {"errors": error.error_count()}
        raise StoreError("the list of saved keys in the store could not be read", context) from error


class SavedKeys:
    """The kept keys of one runtime: the records in ``store``, the values in ``keychain``. Its writes go one at a time,
    so that a key is never given to a chat while it is being deleted."""

    def __init__(self, store: Store, keychain: SecretStore) -> None:
        self._store: Store = store
        self._keychain: SecretStore = keychain
        self._writing: asyncio.Lock = asyncio.Lock()
        self._masking: asyncio.Task[None] | None = None
        # The names each run was already answered about with the saved keys it may ask by instead.
        self._hinted: set[tuple[str, str]] = set()

    async def keys(self) -> list[SavedKey]:
        """Every kept key, by name."""
        return sorted(_records_of(await self._store.kv_get(_RECORDS_KEY)), key=lambda key: key.name)

    def first_hint(self, run_id: str, names: Sequence[str]) -> bool:
        """Whether the run has yet to hear of the saved keys for one of ``names``; from now on it has for them all."""
        fresh: set[tuple[str, str]] = {(run_id, name) for name in names} - self._hinted
        self._hinted |= fresh
        return bool(fresh)

    async def keep(self, answer: SecretAnswer, thread_id: str) -> SavedKey:
        """Keep the value the chat ``thread_id`` was just given for ``answer.name``, replacing the saved key of that
        name, and mark the chat's hold as the key's, so that deleting the key ends it too."""
        value: str = answer.value.strip()
        now: float = time.time()
        async with self._writing:
            old: SavedKey | None = next((key for key in await self.keys() if key.name == answer.name), None)
            saved: SavedKey = SavedKey(
                id=secrets.token_hex(8) if old is None else old.id,
                name=answer.name,
                label=answer.label[:200],
                kind=answer.kind,
                created_at=now if old is None else old.created_at,
                last_used_at=now,
                last_used_thread_id=thread_id,
            )
            await self._keychain.put(account_of(saved.id), {_VALUE_PART: SecretStr(value)})
            hold_saved(saved.id, *masked_parts(value, saved.kind))
            await self._change(lambda kept: [*(key for key in kept if key.name != saved.name), saved])
            await asyncio.to_thread(mark_held, thread_id, saved.name, value, saved.id)
        log.info("saved_key_kept", key_id=saved.id, name=saved.name, replaced=old is not None)
        return saved

    async def use(self, key_ids: Sequence[str], thread_id: str) -> list[SavedKey]:
        """Hold the values of the keys ``key_ids`` for the chat ``thread_id``, as a card's values are held, and return
        those keys; one deleted meanwhile is left out. All or none: a value the Keychain does not give raises
        :class:`~dotagent.vault.secretstore.VaultStoreError` with nothing held."""
        async with self._writing:
            found: list[SavedKey] = [key for key in await self.keys() if key.id in key_ids]
            if not found:
                return []
            answers: list[SecretAnswer] = [
                SecretAnswer(name=key.name, label=key.label, kind=key.kind, value=await self._value(key), key_id=key.id)
                for key in found
            ]
            await asyncio.to_thread(save_secrets, thread_id, answers)
            now: float = time.time()
            used: dict[str, SavedKey] = {
                key.id: key.model_copy(update={"last_used_at": now, "last_used_thread_id": thread_id}) for key in found
            }
            await self._change(lambda kept: [used.get(key.id, key) for key in kept])
        log.info("saved_key_used", names=[key.name for key in found], thread_id=thread_id)
        return list(used.values())

    async def remove(self, key_id: str) -> SavedKey:
        """Delete the key: its value in the Keychain, its record, and every chat's hold that came from it. A Keychain
        that refuses leaves it all as it was."""
        async with self._writing:
            found: SavedKey | None = next((key for key in await self.keys() if key.id == key_id), None)
            if found is None:
                raise NotFoundError("there is no saved key with this id", {"id": key_id[:80]})
            await self._keychain.remove(account_of(found.id))
            await self._change(lambda kept: [key for key in kept if key.id != found.id])
            await asyncio.to_thread(forget_key_holds, found.id)
            release_saved(found.id)
        log.info("saved_key_removed", key_id=found.id, name=found.name)
        return found

    def mask_in_background(self) -> "asyncio.Task[None]":
        """Read every kept value and mask it, once for this runtime; the task that does it."""
        if self._masking is None:
            self._masking = asyncio.create_task(self._mask_all(), name="saved-key-masks")
        return self._masking

    async def masked(self) -> None:
        """Return once the values kept when the runtime opened are masked, or the Keychain did not give them."""
        # Shielded: a run stopped while it waits must not end the read the other runs wait on.
        await asyncio.shield(self.mask_in_background())

    async def aclose(self) -> None:
        if self._masking is not None:
            self._masking.cancel()
            await asyncio.gather(self._masking, return_exceptions=True)

    async def _mask_all(self) -> None:
        try:
            keys: list[SavedKey] = await self.keys()
        except StoreError as error:
            # Every run waits for this read: records that cannot be read end the use of the keys, which says so when it
            # is asked for, and not the work of a Mac that may never use one.
            log.error("saved_keys_unreadable", error=error.message)
            return
        # At once, so that a Keychain nobody answers holds the first run for one wait, not one for each key.
        await asyncio.gather(*(self._mask_one(key) for key in keys))

    async def _mask_one(self, key: SavedKey) -> None:
        try:
            await self._value(key)
        except VaultStoreError as error:
            log.warning("saved_key_not_masked", key_id=key.id, name=key.name, error=error.message)

    async def _value(self, key: SavedKey) -> str:
        """The value of ``key`` from the Keychain, masked from now on."""
        parts: dict[str, SecretStr] | None = await self._keychain.get(account_of(key.id))
        if parts is None or _VALUE_PART not in parts:
            raise VaultStoreError(
                f"the saved key ${key.name} has no value in the Keychain: call ask_secret again with replace=true to "
                "ask the user for it",
                {"name": key.name},
            )
        value: str = parts[_VALUE_PART].get_secret_value()
        hold_saved(key.id, *masked_parts(value, key.kind))
        return value

    async def _change(self, change: Callable[[list[SavedKey]], list[SavedKey]]) -> None:
        def update(kept: str | None) -> str:
            return _RECORDS.dump_json(change(_records_of(kept))).decode("utf-8")

        await self._store.kv_update(_RECORDS_KEY, update)
