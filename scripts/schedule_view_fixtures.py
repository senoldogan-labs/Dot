"""Export real schedule replies for the phone's contract test: uv run python scripts/schedule_view_fixtures.py."""

import argparse
from pathlib import Path

from dotagent.scheduler.notes import ScheduleNote
from dotagent.server.views import ScheduleAgent, ScheduleView
from dotagent.store.models import AgentLook, ScheduleCommand, ScheduleOptions, ScheduleRecord

FIXTURES = Path(__file__).resolve().parents[1] / "ios/DotEngine/Tests/Fixtures/Schedules"


def minimal() -> ScheduleView:
    options = ScheduleOptions(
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
    record = ScheduleRecord(
        id="routine",
        name="Check status",
        cron="0 9 * * *",
        run_at=None,
        goal="Check status",
        mode="task",
        enabled=True,
        created_at=1_700_000_000,
        last_run_at=None,
        next_run_at=1_700_038_800,
        thread_id=None,
        last_status="never",
        options=options,
        runs_failed_in_row=0,
    )
    return ScheduleView(
        record=record,
        when="Every morning",
        next_local="2023-11-15 09:00",
        last_local=None,
        run_at_input=None,
        zone="UTC",
        agent=None,
        brief=False,
    )


def full() -> ScheduleView:
    options = ScheduleOptions(
        model="local:test",
        effort="high",
        speed="standard",
        approvals="ask",
        goal_mode=False,
        timezone="Europe/Helsinki",
        history_runs=0,
        same_chat=False,
        stop_after_failures=0,
        notify="never",
        agent_id="reader",
        watch=("mail",),
        command=ScheduleCommand(command="echo done", cwd="/tmp", timeout_s=4),
        made_by_run=None,
    )
    record = ScheduleRecord(
        id="check",
        name="Status",
        cron=None,
        run_at=1_700_000_010,
        goal="Check status",
        mode="task",
        enabled=False,
        created_at=1_700_000_000,
        last_run_at=1_700_000_010,
        next_run_at=None,
        thread_id="check-chat",
        last_status="done",
        options=options,
        runs_failed_in_row=0,
    )
    agent = ScheduleAgent(
        id="reader",
        name="Reader",
        look=AgentLook(shape="circle", expression="neutral", colour="ink"),
        approvals="ask",
        paused_at=1_700_000_011,
    )
    return ScheduleView(
        record=record,
        when="Once",
        next_local=None,
        last_local="2023-11-15 00:13",
        run_at_input="2023-11-15T00:13",
        zone="Europe/Helsinki",
        agent=agent,
        brief=False,
        ran_once=True,
        last_result="done",
        notes=(ScheduleNote(at=1_700_000_005, status="skipped: the previous task was still going"),),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=FIXTURES)
    out: Path = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    for name, view in (("minimal", minimal()), ("full", full())):
        wire = view.model_dump_json(by_alias=True, indent=2)
        (out / f"schedule-{name}.json").write_text(wire + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
