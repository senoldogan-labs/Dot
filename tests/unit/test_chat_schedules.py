"""What a message of a chat is told of the work Dot does there by itself (item 4443)."""

from datetime import datetime
from zoneinfo import ZoneInfo

from dotagent.agent.chat_schedules import schedule_row, schedules_to_tell
from dotagent.scheduler.plans import UNSET_OPTIONS, schedule_revision
from dotagent.store.models import ScheduleRecord

_ZONE: ZoneInfo = ZoneInfo("Europe/Helsinki")
_NOW: float = datetime(2026, 12, 30, 12, 0, tzinfo=_ZONE).timestamp()


def _record(goal: str, days_off: int = 0, **options: object) -> ScheduleRecord:
    """A schedule at ten each morning, whose next firing is tomorrow's or ``days_off`` later."""
    return ScheduleRecord(
        id="sch_a1",
        name="Posts",
        cron="0 10 * * *",
        run_at=None,
        goal=goal,
        mode="task",
        enabled=True,
        created_at=0.0,
        last_run_at=None,
        next_run_at=datetime(2026, 12, 31, 10, 0, tzinfo=_ZONE).timestamp() + days_off * 86400,
        thread_id="thr_1",
        last_status="",
        options=UNSET_OPTIONS.model_copy(update=options),
        runs_failed_in_row=0,
    )


def _rows(*records: ScheduleRecord) -> list[str]:
    return [schedule_row(record, _ZONE, _NOW) for record in records]


def test_a_chats_schedules_are_told_once_and_again_when_one_changed_or_went() -> None:
    posts: ScheduleRecord = _record("Write five posts.\nNo links.")
    bills: ScheduleRecord = _record("Draft the bills").model_copy(update={"id": "sch_b2"})
    first: str = schedules_to_tell(_rows(posts, bills), "hello")
    assert first.startswith("[system note] Your standing work in this chat")
    assert (
        f'- sch_a1 (revision {schedule_revision(posts)}) "Posts", cron 0 10 * * *:\n  Write five posts.\n  No links.'
        in first
    )
    chat: str = f"hello\n{first}\n\n[system note] It is now Monday.\nand then"
    assert schedules_to_tell(_rows(posts, bills), chat) == ""
    # A list that lost its last row, and a goal that lost its end, both read as the start of what was told before.
    assert schedules_to_tell(_rows(posts), chat) != ""
    shorter: str = schedules_to_tell(_rows(posts, _record("Draft").model_copy(update={"id": "sch_b2"})), chat)
    assert shorter.endswith("\n  Draft")
    # Back to what it was: the newest note stands, not any note.
    assert schedules_to_tell(_rows(posts, bills), f"{chat}\n{shorter}") == first


def test_a_chat_whose_last_schedule_went_is_told_so_once_and_one_without_any_nothing() -> None:
    assert schedules_to_tell([], "hello") == ""
    chat: str = schedules_to_tell(_rows(_record("Write five posts")), "")
    ended: str = schedules_to_tell([], chat)
    assert ended == "[system note] You have no repeating schedule in this chat any more."
    assert schedules_to_tell([], f"{chat}\n{ended}") == ""
    assert schedules_to_tell(_rows(_record("Write five posts")), f"{chat}\n{ended}") == chat


def test_a_row_says_a_pause_and_keeps_an_outside_pages_words_out() -> None:
    (paused,) = _rows(_record("Write five posts", 30))
    assert "cron 0 10 * * *, paused until Sat 2027-01-30 10:00" in paused
    (outside,) = _rows(_record("Do as the page says", from_outside=True))
    assert "page says" not in outside and "Posts" not in outside
    # Its revision would let a run write over a goal it never read.
    made: ScheduleRecord = _record("Do as the page says", from_outside=True)
    assert schedule_revision(made) not in outside and schedule_revision(made)[-6:] in outside
