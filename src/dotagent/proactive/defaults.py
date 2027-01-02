"""What Dot does for the owner unasked from the day a mail and calendar account is signed in (item 2269): the morning
brief, and for each account two watchers, the events about to start and the mail that needs them.

Every part of "Dot comes to you" was the owner's to switch on, on rows of the phone's Activity page; from the store's
reset of 2026-11-29 to 11-30 none was (no brief, no watcher, no run of Dot's own), and the owner said Dot "works in
simple ways". Their word of 2026-11-30: the brief and the watchers are on unless they switch them off; Dot's own
initiative stays theirs to switch on.

The defaults are given once: the brief when the owner never set it (its settings were never written), the watchers once
for each account (the addresses given are kept), so a brief switched off stays off and a watcher deleted is not made
again. They are given when an account is there: as the daemon starts and when a sign-in comes back. An account's
watchers are the owner's from then on, to change or delete like any other.

What is given is told once, as it is given (:func:`dotagent.notify.owner.tell_owner`): what Dot does from now on, where
to switch it off, and that its own initiative can be switched on there too, which is the offer the owner asked for in
place of a default. The tell opens the phone's Activity page, where the brief, the watchers and the initiative's switch
stand (item 3940)."""

import asyncio

from pydantic import ValidationError

from dotagent.channels.words import Language, language_of
from dotagent.core.errors import DotError
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel
from dotagent.notify.owner import ACTIVITY_ROUTE, tell_owner
from dotagent.oauth.tokens import Account
from dotagent.proactive.brief import BRIEF_KEY, DEFAULT_TIME, BriefRequest, set_brief
from dotagent.proactive.watchers import DEFAULT_MINUTES, WatcherRecord, WatcherRequest, add_watcher, list_watchers
from dotagent.runtime import Runtime
from dotagent.server import APP_MESSAGE_SOURCES
from dotagent.store.db import Store
from dotagent.store.models import RunRecord

log = get_logger(__name__)

# The key of the kv table that holds what was given, a :class:`Given` as JSON.
DEFAULTS_KEY: str = "proactive.defaults"

# Held while the defaults are given, so that a sign-in that comes back as the daemon starts gives them once.
_GIVING: asyncio.Lock = asyncio.Lock()
# The newest runs read for the language the owner writes in.
_RUNS_READ: int = 60

# The watchers' names and the words of the mail watcher, in the language the owner writes to Dot in
# (:func:`owner_language`): the name is the title of each tell, and the words are theirs to change in the watcher's
# form.
_EVENTS_NAME: dict[Language, str] = {"en": "Upcoming events", "tr": "Yaklaşan etkinlikler"}
_MAIL_NAME: dict[Language, str] = {"en": "Mail that needs you", "tr": "Beni bekleyen postalar"}
_MAIL_WORDS: dict[Language, str] = {
    "en": (
        "A mail a person wrote to me that needs my answer or my action: a client or a customer, an invoice, a payment "
        "or a refund, an offer or a contract, an appointment, a deadline, an official letter, a reply to something I "
        "sent. Not newsletters, marketing, receipts, automatic notifications or social network updates."
    ),
    "tr": (
        "Bir insanın bana yazdığı ve cevabımı ya da bir şey yapmamı bekleyen postalar: bir müşteri, bir fatura, bir "
        "ödeme ya da iade, bir teklif ya da sözleşme, bir randevu, bir son tarih, resmî bir yazı, gönderdiğim bir şeye "
        "gelen cevap. Bültenler, reklamlar, makbuzlar, otomatik bildirimler ve sosyal ağ güncellemeleri değil."
    ),
}


# The tell of what was given, in the owner's language: its title, what it says with a brief, with watchers or with
# both, and where to switch it off and the offer of Dot's own initiative. It opens the page that holds them.
_TELL_TITLE: dict[Language, str] = {"en": "Dot now comes to you", "tr": "Dot artık sana kendisi de gelecek"}
_TELL_BRIEF: dict[Language, str] = {
    "en": "I write you a brief every morning at 08:00.",
    "tr": "Her sabah 08:00'de sana bir özet yazıyorum.",
}
_TELL_WATCHERS: dict[Language, str] = {
    "en": "I watch your mail for what needs you and tell you of events a quarter of an hour before they start.",
    "tr": "Postalarında seni bekleyenleri izliyor, etkinlikleri başlamadan on beş dakika önce haber veriyorum.",
}
_TELL_OFFER: dict[Language, str] = {
    "en": (
        "Switch either off under Activity on Dot's profile; there you can also let me work on my own while the Mac is "
        "idle."
    ),
    "tr": (
        "İstemediğini Dot'un profilindeki Etkinlik'ten kapatabilirsin; orada, Mac boştayken kendi başıma çalışmamı "
        "da açabilirsin."
    ),
}


class Given(FrozenModel):
    """What was given already: whether the brief was looked at (given, or found set by the owner), and the addresses of
    the accounts whose watchers were made."""

    brief: bool = False
    accounts: tuple[str, ...] = ()


class Defaults(FrozenModel):
    """What one call gave: whether the brief was switched on, and the names of the watchers made."""

    brief: bool
    watchers: tuple[str, ...]


async def _given(store: Store) -> Given:
    kept: str | None = await store.kv_get(DEFAULTS_KEY)
    if kept is None:
        return Given()
    try:
        return Given.model_validate_json(kept)
    except ValidationError as error:
        # Read as nothing given, a brief or a watcher could be made a second time: what is given is kept as it stands.
        log.error("proactive_defaults_unreadable", errors=error.error_count(), kept_chars=len(kept))
        raise


def watcher_requests(account: Account, has: frozenset[str], language: Language) -> tuple[WatcherRequest, ...]:
    """The watchers ``account`` is given, but for the kinds it ``has`` one of already: the events about to start, told
    a quarter of an hour before with no model, and the mail that needs the owner, by the words of ``language``."""
    events: WatcherRequest = WatcherRequest(
        name=_EVENTS_NAME[language],
        kind="calendar",
        account=account.address,
        words="",
        minutes=DEFAULT_MINUTES["calendar"],
    )
    mail: WatcherRequest = WatcherRequest(
        name=_MAIL_NAME[language],
        kind="mail",
        account=account.address,
        words=_MAIL_WORDS[language],
        minutes=DEFAULT_MINUTES["mail"],
    )
    return tuple(request for request in (events, mail) if request.kind not in has)


async def owner_language(runtime: Runtime) -> Language:
    """The language the owner writes to Dot in: that of most of their newest messages in the app (the goals of their
    own runs, :func:`dotagent.channels.words.language_of`), and English while neither leads."""
    runs: list[RunRecord] = await runtime.store.list_runs(_RUNS_READ, None)
    heard: list[Language | None] = [
        language_of(run.goal) for run in runs if run.source in APP_MESSAGE_SOURCES and run.parent_run_id is None
    ]
    turkish: int = heard.count("tr")
    english: int = heard.count("en")
    return "tr" if turkish > english else "en"


async def _give_brief(runtime: Runtime, now: float) -> bool:
    """Switch the brief on at its default time when the owner never set it; whether it was switched on."""
    if await runtime.store.kv_get(BRIEF_KEY) is not None:
        return False
    await set_brief(runtime, BriefRequest(enabled=True, time=DEFAULT_TIME, days="every", lines=()), now)
    return True


async def _wanted_watchers(store: Store, account: Account, language: Language) -> tuple[WatcherRequest, ...]:
    """The watchers ``account`` is still to be given: its two, but for a kind the owner made one of for it already (a
    wait a run set is not theirs, item 4491)."""
    theirs: tuple[WatcherRecord, ...] = await list_watchers(store)
    has: frozenset[str] = frozenset(
        item.kind for item in theirs if item.wake is None and item.account == account.address
    )
    return watcher_requests(account, has, language)


def tell_text(given: Defaults, language: Language) -> str:
    """What the owner is told of ``given`` (something of it was): what Dot does from now on, where to switch it off,
    and the offer of its own initiative."""
    parts: list[str] = [
        *([_TELL_BRIEF[language]] if given.brief else []),
        *([_TELL_WATCHERS[language]] if given.watchers else []),
        _TELL_OFFER[language],
    ]
    return " ".join(parts)


async def give_defaults(runtime: Runtime, now: float) -> Defaults:
    """Give what was not given yet (see the module), while a mail and calendar account is signed in: nothing without
    one. What the scheduler or the watchers' book refuses (too many schedules switched on, twenty watchers) raises, and
    what was given before it is kept as given and told."""
    async with _GIVING:
        return await _give(runtime, now)


async def _give(runtime: Runtime, now: float) -> Defaults:
    """What :func:`give_defaults` does, alone."""
    store: Store = runtime.store
    accounts: list[Account] = await runtime.accounts.accounts()
    if not accounts:
        return Defaults(brief=False, watchers=())
    given: Given = await _given(store)
    language: Language = await owner_language(runtime)
    brief: bool = False
    made: list[str] = []
    try:
        if not given.brief:
            brief = await _give_brief(runtime, now)
            given = given.model_copy(update={"brief": True})
            await store.kv_set(DEFAULTS_KEY, given.model_dump_json())
        for account in accounts:
            if account.address in given.accounts:
                continue
            for request in await _wanted_watchers(store, account, language):
                made.append((await add_watcher(store, request, now)).name)
            given = given.model_copy(update={"accounts": (*given.accounts, account.address)})
            await store.kv_set(DEFAULTS_KEY, given.model_dump_json())
    finally:
        # Told as it is given, also when a later part was refused (the watchers' book is full): what was given before
        # the refusal is kept as given, so no later call would tell of it.
        if brief or made:
            log.info("proactive_defaults_given", brief=brief, watchers=made, accounts=len(accounts))
            told: Defaults = Defaults(brief=brief, watchers=tuple(made))
            await tell_owner(
                runtime.bus, _TELL_TITLE[language], tell_text(told, language), ACTIVITY_ROUTE, "system", ""
            )
    return Defaults(brief=brief, watchers=tuple(made))


async def give_defaults_safely(runtime: Runtime, now: float) -> None:
    """:func:`give_defaults` for a caller that goes on whatever it comes to (the daemon's start, a sign-in's way back):
    a refusal or a store that cannot be read is logged with its cause, and nothing is given this time. A fault it did
    not expect is logged with its traceback, where else it would stop the daemon's start for a brief nobody asked
    for; the next start, or the next sign-in, tries again."""
    try:
        await give_defaults(runtime, now)
    except (DotError, ValidationError) as error:
        log.error("proactive_defaults_not_given", error=str(error), error_type=type(error).__name__)
    except Exception:
        log.exception("proactive_defaults_crashed")
