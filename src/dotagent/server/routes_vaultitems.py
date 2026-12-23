"""Routes of Dot's own vault (item 621), Settings › Vault: the list of the logins, cards and contacts the owner saved,
one item, and saving, changing and removing them (one or several at once); the eye, which shows one secret part to this
Mac's own page; that page's note that it shows a value (item 3772); an import of the logins of a CSV export; and a
card's photo, read on this Mac.

What a ``GET`` answers holds no secret: the database's records, which never do. ``POST`` and ``PUT`` take the values
(the models of the requests hold them as ``SecretStr``, so that no repr, log line or error shows one), ``DELETE`` and
``POST …/remove`` remove the Keychain items as well as the records. The eye is ``POST …/reveal``, answered to a
request that names this Mac's own address alone (as 1Password's connect is,
:func:`dotagent.server.routes_accounts.on_this_mac`) and never kept. What the API says of a failure names what failed
and never a value; the text of an import and the picture of a card are read in memory and dropped."""

import asyncio
import base64
import binascii
import time
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import Field, SecretStr

from dotagent.core.errors import InvalidValueError, VaultRefused
from dotagent.core.types import FrozenModel
from dotagent.server.context import ServerContext
from dotagent.server.guard import DOT_PAIR, mac_only_context
from dotagent.server.routes_accounts import on_this_mac
from dotagent.store.models import VaultRecord
from dotagent.vault.items import ITEM_DRAFT, ImportReport, Removal
from dotagent.vault.ocr import MOST_BYTES, CardPhoto, read_card_photo
from dotagent.vault.shown import NOTE_HELD_MOST_S, note_shown

# The most answers to a page's note held at once.
_NOTES_HELD: int = 16
# The most characters of a CSV export one import takes, and of a card's photo in base64.
_MOST_CSV_CHARS: int = 8_000_000
_MOST_PHOTO_CHARS: int = MOST_BYTES * 4 // 3 + 16
# The most items one removal takes: as many as an import's rows.
_MOST_REMOVED: int = 20_000


class VaultList(FrozenModel):
    """Every item of the vault, and how many there are of each kind."""

    items: list[VaultRecord]
    counts: dict[str, int]


class Removed(FrozenModel):
    id: str


class RemoveRequest(FrozenModel):
    """The ids of the items to remove: the ticked rows of the page."""

    ids: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(min_length=1, max_length=_MOST_REMOVED)


class RevealRequest(FrozenModel):
    """The secret part the owner pressed the eye of: a login's ``password`` or ``notes``, a card's ``number``,
    ``expiry``, ``code`` or ``name``."""

    part: str = Field(min_length=1, max_length=20)


class Revealed(FrozenModel):
    """The one part asked for, to this Mac's page, once."""

    value: str


class ShownNote(FrozenModel):
    """This Mac's page says it shows a value of the vault: how long to hold the answer, and never the value."""

    answer_after_s: float = Field(ge=0, le=NOTE_HELD_MOST_S)


class ImportRequest(FrozenModel):
    """The text of a CSV export: it holds passwords in plain text, so it is a ``SecretStr`` and is read in memory."""

    csv: SecretStr = Field(max_length=_MOST_CSV_CHARS)


class PhotoRequest(FrozenModel):
    """A photo of a card, in base64."""

    image: SecretStr = Field(min_length=1, max_length=_MOST_PHOTO_CHARS)


def _on_the_mac(request: Request) -> None:
    if not on_this_mac(request):
        raise VaultRefused(
            "see a saved password in Dot Pair on your Mac: a secret of the vault is shown on this Mac alone",
            mac_only_context(DOT_PAIR),
        )


async def _listing(ctx: ServerContext) -> VaultList:
    return VaultList(items=await ctx.runtime.vault_items.items(), counts=await ctx.runtime.vault_items.counts())


async def _items(ctx: ServerContext) -> VaultList:
    return await _listing(ctx)


async def _create(ctx: ServerContext, body: ITEM_DRAFT) -> VaultRecord:
    return await ctx.runtime.vault_items.create(body)


async def _import_logins(ctx: ServerContext, body: ImportRequest) -> ImportReport:
    return await ctx.runtime.vault_items.import_logins(body.csv.get_secret_value())


async def _remove_many(ctx: ServerContext, body: RemoveRequest) -> Removal:
    return await ctx.runtime.vault_items.remove_many(body.ids)


async def _item(ctx: ServerContext, item_id: str) -> VaultRecord:
    return await ctx.runtime.vault_items.item(item_id)


async def _change(ctx: ServerContext, item_id: str, body: ITEM_DRAFT) -> VaultRecord:
    return await ctx.runtime.vault_items.update(item_id, body)


async def _remove(ctx: ServerContext, item_id: str) -> Removed:
    await ctx.runtime.vault_items.remove(item_id)
    return Removed(id=item_id)


async def _reveal(ctx: ServerContext, item_id: str, body: RevealRequest, request: Request) -> Revealed:
    _on_the_mac(request)
    value: str = (await ctx.runtime.vault_items.reveal(item_id, body.part)).get_secret_value()
    # A secret may be on the screen from here: a screenshot of the Mac leaves out Dot's own windows for a while.
    note_shown()
    return Revealed(value=value)


async def _shown(body: ShownNote, request: Request, held: asyncio.Semaphore) -> None:
    """Mark the screen, and hold the answer while ``held`` has room: a page's dialog has one note under way, so many
    at once are no page's, and must not pile up in the server."""
    _on_the_mac(request)
    note_shown()
    if held.locked():
        return
    async with held:
        await asyncio.sleep(body.answer_after_s)


async def _card_photo(body: PhotoRequest) -> CardPhoto:
    try:
        image: bytes = base64.b64decode(body.image.get_secret_value(), validate=True)
    except (binascii.Error, ValueError) as error:
        raise InvalidValueError("the picture could not be read: send a photo of the card", {}) from error
    return await read_card_photo(image, date.fromtimestamp(time.time()))


def _register_item_routes(router: APIRouter, ctx: ServerContext) -> None:
    """Register the list, save, import and remove-several routes, in their original order."""

    @router.get("/items")
    async def items() -> VaultList:
        """The vault's items by label, with their counts: no secret among them."""
        return await _items(ctx)

    @router.post("/items")
    async def create(body: ITEM_DRAFT) -> VaultRecord:
        """Save a login, a card or a contact: its secrets in the Keychain, its record in the database."""
        return await _create(ctx, body)

    @router.post("/items/import")
    async def import_logins(body: ImportRequest) -> ImportReport:
        """Save the logins of a CSV export of a password manager. The text is read in memory and dropped."""
        return await _import_logins(ctx, body)

    @router.post("/items/remove")
    async def remove_many(body: RemoveRequest) -> Removal:
        """Remove several items, their Keychain items and their records; an id the vault does not hold is passed
        over."""
        return await _remove_many(ctx, body)


def _register_one_item_routes(router: APIRouter, ctx: ServerContext) -> None:
    """Register the one-item read, change, remove and reveal routes, in their original order."""

    @router.get("/items/{item_id}")
    async def item(item_id: str) -> VaultRecord:
        return await _item(ctx, item_id)

    @router.put("/items/{item_id}")
    async def change(item_id: str, body: ITEM_DRAFT) -> VaultRecord:
        """Change an item: what the request leaves out stays as it is."""
        return await _change(ctx, item_id, body)

    @router.delete("/items/{item_id}")
    async def remove(item_id: str) -> Removed:
        """Remove an item: its Keychain item and its record."""
        return await _remove(ctx, item_id)

    @router.post("/items/{item_id}/reveal")
    async def reveal(item_id: str, body: RevealRequest, request: Request) -> Revealed:
        """Show one secret part of an item to the owner who pressed the eye: to this Mac's own page alone."""
        return await _reveal(ctx, item_id, body, request)


def _register_shown_route(router: APIRouter) -> None:
    """Register the page's note that it shows a value."""
    held: asyncio.Semaphore = asyncio.Semaphore(_NOTES_HELD)

    @router.post("/shown", status_code=204)
    async def shown(body: ShownNote, request: Request) -> None:
        """This Mac's page shows a value of the vault: screenshots, looks and the live screen leave Dot's windows out
        for a while. The page asks again as this answers, for as long as it shows it. Whatever holds the installation's
        token on this Mac may send it, a run too: all it can do is keep Dot from looking at its own windows."""
        await _shown(body, request, held)


def _register_card_photo_route(router: APIRouter) -> None:
    """Register the card photo route, after the item routes as before."""

    @router.post("/card-photo")
    async def card_photo(body: PhotoRequest) -> CardPhoto:
        """The number, expiry and name that Vision reads in a card's photo, on this Mac: for the dialog to fill in and
        the owner to check."""
        return await _card_photo(body)


def vault_items_router(ctx: ServerContext) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api/vault")
    _register_item_routes(router, ctx)
    _register_one_item_routes(router, ctx)
    _register_shown_route(router)
    _register_card_photo_route(router)
    return router
