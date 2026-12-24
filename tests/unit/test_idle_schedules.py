"""The offer to run a schedule only when something changed (item 2362): what a run read, told from its tool calls; which
schedules the offer is made for and with which sources; and what the owner's dismissal and tap leave, on a store kept in
a dictionary."""

from collections.abc import Callable
from typing import cast

import pytest

from dotagent.core.errors import NotFoundError, StoreError
from dotagent.core.types import JsonObject
from dotagent.scheduler.idle import (
    LOOKED,
    IdleState,
    IdleSuggestion,
    RunEnd,
    ToolCall,
    dismiss,
    end_of,
    fitting_sources,
    forget_idle,
    idle_suggestions,
    read_idle,
    suggestion_of,
    taken,
    with_end,
)
from dotagent.store.db import Store
from dotagent.store.models import ScheduleCommand, ScheduleOptions, ScheduleRecord

FEED: str = "https://example.com/jobs.rss"


def _options() -> ScheduleOptions:
    return ScheduleOptions(
        model=None,
        effort=None,
        speed=None,
        approvals=None,
        goal_mode=None,
        timezone=None,
        history_runs=None,
        same_chat=None,
        stop_after_failures=None,
        notify=None,
        agent_id=None,
        made_by_run=None,
    )


def _record(schedule_id: str) -> ScheduleRecord:
    return ScheduleRecord(
        id=schedule_id,
        name=f"Schedule {schedule_id}",
        cron="0 */2 * * *",
        run_at=None,
        goal="Look for replies and tell me what is new.",
        mode="task",
        enabled=True,
        created_at=0.0,
        last_run_at=None,
        next_run_at=None,
        thread_id=None,
        last_status="",
        options=_options(),
        runs_failed_in_row=0,
    )


def _call(tool: str, args: JsonObject) -> ToolCall:
    return ToolCall(tool=tool, args=args)


def _mail_run(index: int, nothing_new: bool) -> RunEnd:
    calls: list[ToolCall] = [
        _call("shell", {"command": "cat growth-log.md"}),
        _call("mail_search", {"query": "newer_than:3h"}),
        _call("finish", {"answer": "x"}),
    ]
    return end_of(f"run_{index}", nothing_new, calls, True)


def _ends(quiet: int, looked: int) -> IdleState:
    state: IdleState = IdleState()
    for index in range(looked):
        state = with_end(state, _mail_run(index, index < quiet))
    return state


class _Store:
    """The few calls of the store the offer makes: its schedules and its keys."""

    def __init__(self, schedules: list[ScheduleRecord]) -> None:
        self.schedules: dict[str, ScheduleRecord] = {record.id: record for record in schedules}
        self.kv: dict[str, str] = {}

    async def list_schedules(self) -> list[ScheduleRecord]:
        return list(self.schedules.values())

    async def get_schedule(self, schedule_id: str) -> ScheduleRecord:
        if schedule_id not in self.schedules:
            raise NotFoundError("no such schedule", {"schedule_id": schedule_id})
        return self.schedules[schedule_id]

    async def kv_get(self, key: str) -> str | None:
        return self.kv.get(key)

    async def kv_update(self, key: str, update: Callable[[str | None], str]) -> str:
        self.kv[key] = update(self.kv.get(key))
        return self.kv[key]

    async def kv_delete(self, key: str) -> None:
        self.kv.pop(key, None)


def test_what_a_run_read_is_told_from_its_tool_calls() -> None:
    read: RunEnd = end_of(
        "run_1",
        True,
        [
            _call("read_file", {"path": "log.md"}),
            _call("browser_open", {"url": FEED}),
            _call("web_fetch", {"url": FEED}),
            _call("browser_snapshot", {}),
            _call("mail_read", {"id": "m1"}),
        ],
        True,
    )
    assert (read.mail, read.pages, read.other) == (True, (FEED,), False)
    for tool, args in (
        ("web_search", {"query": "jobs"}),
        ("calendar_events", {}),
        ("browser_fill_login", {"site": "zone"}),
        ("browser_act", {"ref": "e3", "action": "click"}),
        ("browser_eval", {"script": "1"}),
        ("delegate", {"goal": "look"}),
        ("mcp__gmail__list_drafts", {}),
        ("safari_read", {}),
        ("desktop_read", {}),
        ("apple_script", {"script": 'tell application "Mail" to get messages'}),
        ("phone_calendar_events", {}),
        ("a_tool_added_later", {}),
        ("browser_open", {"url": "file:///etc/hosts"}),
    ):
        assert end_of("run_2", True, [_call(tool, args)], True).other, tool
    # Tools that read nothing outside, or whose reads are not looked into, say nothing of the run's sources.
    inside: RunEnd = end_of(
        "run_4",
        True,
        [
            _call("shell", {"command": "cat log.md"}),
            _call("read_file", {"path": "x"}),
            _call("memory_search", {}),
        ],
        True,
    )
    assert (inside.mail, inside.pages, inside.other) == (False, (), False)
    # A run whose calls were not all read may have read anything.
    assert end_of("run_3", True, [_call("mail_search", {})], False).other


def test_the_sources_fit_what_every_run_read_and_nothing_else() -> None:
    mail: list[RunEnd] = [_mail_run(index, True) for index in range(LOOKED)]
    assert fitting_sources(mail) == (("mail",), "mail")
    pages: list[RunEnd] = [
        end_of(
            f"run_{index}",
            True,
            [_call("browser_open", {"url": FEED}), _call("web_fetch", {"url": f"{FEED}?p=2"})],
            True,
        )
        for index in range(LOOKED)
    ]
    assert fitting_sources(pages) == ((FEED, f"{FEED}?p=2"), "page")
    # One run that read mail beside pages, one that read nothing outside, one that signed in: no source stands for it.
    mixed: RunEnd = end_of("run_m", True, [_call("mail_search", {}), _call("browser_open", {"url": FEED})], True)
    assert fitting_sources([*mail[:5], mixed]) is None
    assert fitting_sources([*mail[:5], end_of("run_n", True, [], True)]) is None
    assert fitting_sources([*pages[:5], end_of("run_s", True, [_call("browser_logins", {})], True)]) is None
    # More pages than a schedule can watch.
    many: list[RunEnd] = [
        end_of(f"run_{index}", True, [_call("browser_open", {"url": f"https://example.com/{index}"})], True)
        for index in range(LOOKED)
    ]
    assert fitting_sources(many) is None


def test_a_schedule_whose_runs_keep_finding_nothing_new_is_offered_its_source() -> None:
    record: ScheduleRecord = _record("sch_mail")
    offer: IdleSuggestion | None = suggestion_of(record, _ends(5, 6))
    assert offer == IdleSuggestion(
        schedule_id="sch_mail", name="Schedule sch_mail", quiet=5, looked=6, sources=("mail",), kind="mail"
    )
    assert suggestion_of(record, _ends(4, 6)) is not None
    # Three of six found something: the runs are worth their cost.
    assert suggestion_of(record, _ends(3, 6)) is None
    # Fewer than six runs say too little.
    assert suggestion_of(record, _ends(5, 5)) is None


def test_the_row_keeps_the_newest_runs_only() -> None:
    state: IdleState = _ends(6, 6)
    for index in range(3):
        state = with_end(state, _mail_run(100 + index, False))
    assert len(state.ends) == LOOKED
    assert [end.run_id for end in state.ends][-3:] == ["run_100", "run_101", "run_102"]
    assert suggestion_of(_record("sch_mail"), state) is None


@pytest.mark.parametrize("change", [{"enabled": False}, {"cron": None, "run_at": 1.0}])
def test_no_offer_for_a_schedule_switched_off_or_that_runs_once(change: dict[str, object]) -> None:
    record: ScheduleRecord = _record("sch_mail").model_copy(update=change)
    assert suggestion_of(record, _ends(6, 6)) is None


@pytest.mark.parametrize(
    "option",
    [
        {"watch": ("github",)},
        {"precheck": "inbox.sh"},
        {"command": ScheduleCommand(command="ls", cwd=None, timeout_s=60)},
    ],
)
def test_no_offer_for_a_schedule_that_watches_checks_or_runs_a_command(option: dict[str, object]) -> None:
    record: ScheduleRecord = _record("sch_mail")
    changed: ScheduleRecord = record.model_copy(update={"options": record.options.model_copy(update=option)})
    assert suggestion_of(changed, _ends(6, 6)) is None


async def test_a_dismissed_offer_is_not_made_again_and_a_taken_one_starts_its_row_again() -> None:
    fake: _Store = _Store([_record("sch_mail"), _record("sch_busy")])
    store: Store = cast(Store, fake)
    fake.kv["scheduler.idle.sch_mail"] = _ends(6, 6).model_dump_json()
    fake.kv["scheduler.idle.sch_busy"] = _ends(2, 6).model_dump_json()
    assert [offer.schedule_id for offer in await idle_suggestions(store)] == ["sch_mail"]
    await taken(store, "sch_mail")
    assert (await read_idle(store, "sch_mail")).ends == ()
    assert await idle_suggestions(store) == ()
    fake.kv["scheduler.idle.sch_mail"] = _ends(6, 6).model_dump_json()
    await dismiss(store, "sch_mail")
    assert (await read_idle(store, "sch_mail")).dismissed
    assert await idle_suggestions(store) == ()
    # More runs that find nothing new do not bring a dismissed offer back.
    fake.kv["scheduler.idle.sch_mail"] = with_end(
        await read_idle(store, "sch_mail"), _mail_run(200, True)
    ).model_dump_json()
    assert await idle_suggestions(store) == ()
    with pytest.raises(NotFoundError):
        await dismiss(store, "sch_gone")
    await forget_idle(store, "sch_mail")
    assert await read_idle(store, "sch_mail") == IdleState()
    # A row that cannot be read is said, never taken for an empty one.
    fake.kv["scheduler.idle.sch_mail"] = '{"ends": "?"}'
    with pytest.raises(StoreError, match="cannot be read"):
        await idle_suggestions(store)
