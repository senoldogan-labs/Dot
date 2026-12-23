"""The morning brief and an account's watchers are on unless the owner switched them off (item 2269): given once, when
a mail and calendar account is signed in; a brief the owner set, a watcher they made and one they deleted stay theirs.
No model is called and nothing leaves the Mac."""

import dataclasses
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from structlog.testing import capture_logs

from dotagent.config import load_default_config
from dotagent.core.errors import InvalidValueError
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.notify.owner import OWNER_TOLD_EVENT, OwnerTold
from dotagent.oauth.tokens import Account
from dotagent.proactive.brief import BRIEF_NAME, BriefRequest, BriefView, brief_view, set_brief
from dotagent.proactive.defaults import (
    DEFAULTS_KEY,
    Defaults,
    give_defaults,
    give_defaults_safely,
    owner_language,
)
from dotagent.proactive.watchers import (
    MOST_WATCHERS,
    WatcherRecord,
    WatcherRequest,
    add_watcher,
    list_watchers,
    remove_watcher,
)
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.store.models import ScheduleRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio

_ADA: Account = Account(provider="google", address="ada@gmail.com", connected_at=1.0)
_WORK: Account = Account(provider="microsoft", address="ada@work.example", connected_at=2.0)


class _Accounts:
    """The accounts signed in, as a list: what the defaults read of ``Accounts``."""

    def __init__(self) -> None:
        self.signed: list[Account] = []

    async def accounts(self) -> list[Account]:
        return list(self.signed)


@asynccontextmanager
async def _dot() -> AsyncIterator[tuple[Runtime, _Accounts]]:
    with scratch_home() as home, eval_environment(home, {}):
        built: Runtime = await open_runtime(eval_config(load_default_config()), await read_login_env(10.0, ()))
        accounts: _Accounts = _Accounts()
        try:
            yield dataclasses.replace(built, accounts=accounts), accounts  # type: ignore[arg-type]
        finally:
            await close_runtime(built)


def _kinds(watchers: tuple[WatcherRecord, ...], address: str) -> list[str]:
    return sorted(item.kind for item in watchers if item.account == address)


async def test_nothing_is_given_until_an_account_is_signed_in_and_then_once() -> None:
    async with _dot() as (runtime, accounts):
        assert await give_defaults(runtime, 100.0) == Defaults(brief=False, watchers=())
        assert await runtime.store.kv_get(DEFAULTS_KEY) is None
        assert not (await brief_view(runtime)).enabled and await list_watchers(runtime.store) == ()
        accounts.signed.append(_ADA)
        async with runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as told:
            given: Defaults = await give_defaults(runtime, 200.0)
            assert given == Defaults(brief=True, watchers=("Upcoming events", "Mail that needs you"))
            # Told once, as it is given: what Dot does from now on, where to switch it off, and that its own
            # initiative can be switched on there; a tap opens the page of those switches.
            tell: OwnerTold = OwnerTold.model_validate(told.queue.get_nowait().data)
            assert (tell.title, tell.url, tell.kind) == ("Dot now comes to you", "#/activity", "system")
            assert "a brief every morning at 08:00" in tell.text and "I watch your mail" in tell.text
            assert "let me work on my own while the Mac is idle" in tell.text
            # A second call gives nothing more and tells nothing.
            assert await give_defaults(runtime, 250.0) == Defaults(brief=False, watchers=())
            assert told.queue.empty()
        # The brief is a schedule that is on, at its default time every day; it only reads.
        brief: BriefView = await brief_view(runtime)
        assert (brief.enabled, brief.time, brief.days) == (True, "08:00", "every")
        [schedule] = [record for record in await runtime.store.list_schedules() if record.name == BRIEF_NAME]
        assert isinstance(schedule, ScheduleRecord) and schedule.mode == "research" and schedule.enabled
        # The account's two watchers: the calendar tells with no model, the mail by the owner's words; both only tell.
        watchers: tuple[WatcherRecord, ...] = await list_watchers(runtime.store)
        assert _kinds(watchers, _ADA.address) == ["calendar", "mail"]
        assert {item.action for item in watchers} == {"tell"} and all(item.enabled for item in watchers)
        mail: WatcherRecord = next(item for item in watchers if item.kind == "mail")
        assert "needs my answer or my action" in mail.words and "Not newsletters" in mail.words
        # A second call gives nothing more.
        assert await give_defaults(runtime, 300.0) == Defaults(brief=False, watchers=())
        assert len(await list_watchers(runtime.store)) == 2


async def test_what_the_owner_switched_off_or_deleted_is_not_given_again_and_a_new_account_gets_its_own() -> None:
    async with _dot() as (runtime, accounts):
        accounts.signed.append(_ADA)
        await give_defaults(runtime, 100.0)
        # The owner switches the brief off and deletes the mail watcher: both stay as they left them.
        await set_brief(runtime, BriefRequest(enabled=False, time="08:00", days="every", lines=()), 150.0)
        mail: WatcherRecord = next(item for item in await list_watchers(runtime.store) if item.kind == "mail")
        await remove_watcher(runtime.store, mail.id)
        accounts.signed.append(_WORK)
        given: Defaults = await give_defaults(runtime, 200.0)
        assert given == Defaults(brief=False, watchers=("Upcoming events", "Mail that needs you"))
        assert not (await brief_view(runtime)).enabled
        watchers: tuple[WatcherRecord, ...] = await list_watchers(runtime.store)
        assert _kinds(watchers, _ADA.address) == ["calendar"]
        assert _kinds(watchers, _WORK.address) == ["calendar", "mail"]


async def test_a_brief_the_owner_set_and_a_watcher_they_made_are_left_as_they_are() -> None:
    async with _dot() as (runtime, accounts):
        accounts.signed.append(_ADA)
        # Before any default: the owner set the brief (off, at another time) and made their own mail watcher.
        await set_brief(runtime, BriefRequest(enabled=False, time="06:30", days="weekdays", lines=()), 50.0)
        own: WatcherRequest = WatcherRequest(
            name="Landlord", kind="mail", account=_ADA.address, words="my landlord", minutes=5
        )
        await add_watcher(runtime.store, own, 60.0)
        given: Defaults = await give_defaults(runtime, 100.0)
        assert given == Defaults(brief=False, watchers=("Upcoming events",))
        brief: BriefView = await brief_view(runtime)
        assert (brief.enabled, brief.time, brief.days) == (False, "06:30", "weekdays")
        assert [item.name for item in await list_watchers(runtime.store)] == ["Landlord", "Upcoming events"]


async def test_the_watchers_are_named_in_the_language_the_owner_writes_in() -> None:
    async with _dot() as (runtime, accounts):
        assert await owner_language(runtime) == "en"
        for goal in ("Takvimimde yarın ne var, bakar mısın?", "Şu faturayı ödedim mi?", "Check the build."):
            thread = await runtime.store.create_thread(goal, UI_SOURCE)
            await runtime.store.create_run(
                thread.id, goal, "task", SCRIPTED_MODEL, None, UI_SOURCE, "medium", "standard", None, "ask", False,
                None, None,
            )  # fmt: skip
        assert await owner_language(runtime) == "tr"
        accounts.signed.append(_ADA)
        given: Defaults = await give_defaults(runtime, 100.0)
        assert given.watchers == ("Yaklaşan etkinlikler", "Beni bekleyen postalar")
        mail: WatcherRecord = next(item for item in await list_watchers(runtime.store) if item.kind == "mail")
        assert mail.words.startswith("Bir insanın bana yazdığı")


async def test_what_was_given_before_a_refusal_is_told() -> None:
    """The watchers' book is full: the brief was switched on before the refusal and is kept as given, so it is told
    now (no later call would tell of it)."""
    async with _dot() as (runtime, accounts):
        accounts.signed.append(_ADA)
        for number in range(MOST_WATCHERS):
            own: WatcherRequest = WatcherRequest(
                name=f"Notifications {number}", kind="github", account="", words="", minutes=5
            )
            await add_watcher(runtime.store, own, 10.0)
        async with runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as told:
            with pytest.raises(InvalidValueError):
                await give_defaults(runtime, 100.0)
            tell: OwnerTold = OwnerTold.model_validate(told.queue.get_nowait().data)
            assert "a brief every morning at 08:00" in tell.text and "I watch your mail" not in tell.text
            assert (await brief_view(runtime)).enabled
            # The brief is not given, and not told, a second time; the account's watchers are tried again.
            with pytest.raises(InvalidValueError):
                await give_defaults(runtime, 200.0)
            assert told.queue.empty()


async def test_a_fault_while_giving_stops_neither_the_daemons_start_nor_a_sign_in() -> None:
    """The defaults are nobody's request: whatever giving them comes to, its caller goes on."""

    class _Broken(_Accounts):
        async def accounts(self) -> list[Account]:
            raise RuntimeError("the keychain did not answer")

    async with _dot() as (runtime, _):
        broken: Runtime = dataclasses.replace(runtime, accounts=_Broken())  # type: ignore[arg-type]
        with capture_logs() as logs:
            await give_defaults_safely(broken, 100.0)
        assert [entry["event"] for entry in logs] == ["proactive_defaults_crashed"]
        assert await runtime.store.kv_get(DEFAULTS_KEY) is None
