"""Item 4054: a long chat stops paying for the same note under every message. How a run was started is told again
only when it differs from the newest such note the chat holds, and the note after a goal says which day it is, not only
the hour."""

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from dotagent.agent.prompt import PromptInputs, clock_note, collect_prompt_inputs, started_note, started_to_tell
from dotagent.scheduler import SCHEDULE_SOURCE
from dotagent.server import UI_SOURCE


def _started(source: str) -> str:
    inputs: PromptInputs = collect_prompt_inputs(
        "task", source, "aggressive", "yolo", "wait", False, False, Path("/tmp/work"), [], 0,
        ["shell", "finish"], [], 0, [], None, [], (), None, "full",
    )  # fmt: skip
    return started_note(inputs)


def _under(started: str) -> str:
    """A run's stored note as the loop writes it: how it was started, then the time of day."""
    return f"{started}\n\n[system note] It is now Thursday 2026-12-24 09:00 EET."


def test_how_a_run_was_started_is_told_once_until_it_changes() -> None:
    app: str = _started(UI_SOURCE)
    schedule: str = _started(SCHEDULE_SOURCE)
    assert app != schedule
    # The first run of a chat is told; the second, started the same way, is not told again.
    assert started_to_tell(app, ["Find three leads."]) == app
    assert started_to_tell(app, ["Find three leads.", _under(app), "And write to the first."]) == ""
    # Started differently, it is told whole; and back in the app after a schedule, it is told again, since the
    # newest note above the message is the schedule's, not the app's older one.
    assert started_to_tell(schedule, [_under(app)]) == schedule
    assert started_to_tell(app, [_under(app), _under(schedule)]) == app
    # A note a summary folded away is not in the history, so it is told again.
    assert started_to_tell(app, ["A summary of the chat so far."]) == app


def test_the_note_after_a_goal_says_the_day_as_well_as_the_hour() -> None:
    now: datetime = datetime(2026, 12, 24, 6, 54, tzinfo=ZoneInfo("Europe/Helsinki"))
    assert clock_note(now) == "[system note] It is now Thursday 2026-12-24 06:54 EET."
