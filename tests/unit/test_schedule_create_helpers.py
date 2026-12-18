"""Pure helpers split out of ``_create_tool`` (item 3321): goal cards, schedule requests, event payloads and replies."""

from zoneinfo import ZoneInfo

from dotagent.scheduler import DAEMON_NOTE
from dotagent.scheduler.plans import UNSET_OPTIONS, render_schedule, schedule_timing
from dotagent.store.models import ChatChoices, OwnerWord, RunMade, RunRecord, ScheduleCommand, ScheduleRecord
from dotagent.tools.schedule import CreateArgs, create_request, created_reply, goal_create_action, schedule_made_event

_ZONE: ZoneInfo = ZoneInfo("Europe/Berlin")
_GOAL: str = "Summarize the morning notes and save them."
_CHOICES: ChatChoices = ChatChoices(
    mode="research", model="ollama:qwen3:8b", effort=None, speed="standard", approvals="ask", goal_mode=False
)
_RUN: RunRecord = RunRecord(
    id="run-1",
    thread_id="thr-1",
    goal="Plan the week",
    mode="chat",
    model="opencode_go:deepseek-v4.1-flash",
    status="running",
    created_at=1_760_000_000.0,
    finished_at=None,
    result="",
    steps=0,
    input_tokens=0,
    output_tokens=0,
    parent_run_id=None,
    source="ui",
    effort="max",
    speed="fast",
    once=None,
    approvals="yolo",
    goal_mode=True,
    agent_id=None,
    rewindable=False,
)


def _record(*, cron: str | None, run_at: float | None) -> ScheduleRecord:
    return ScheduleRecord(
        id="sch_1a2b3c4d5e",
        name="Morning",
        cron=cron,
        run_at=run_at,
        goal=_GOAL,
        mode="task",
        enabled=True,
        created_at=1_760_000_000.0,
        last_run_at=None,
        next_run_at=1_760_086_400.0,
        thread_id="thr-1",
        last_status="",
        options=UNSET_OPTIONS,
        runs_failed_in_row=0,
    )


def test_goal_create_action_handles_plain_precheck_and_watch_schedules() -> None:
    default_mode: str = "this chat's mode"
    plain = goal_create_action(CreateArgs.model_validate({"name": "Morning", "goal": _GOAL, "cron": "0 9 * * *"}), "9a")
    assert (plain.tool, plain.risk, plain.flags) == ("schedule_create", "medium", ("persistence",))
    assert plain.summary == f'Schedule "Morning" (9a, {default_mode}): {_GOAL}'
    research = CreateArgs.model_validate({"name": "Morning", "goal": _GOAL, "cron": "0 9 * * *", "mode": "research"})
    assert goal_create_action(research, "9a").summary == f'Schedule "Morning" (9a, research): {_GOAL}'
    checked = CreateArgs.model_validate({"name": "Morning", "goal": _GOAL, "cron": "0 9 * * *", "precheck": "drop.sh"})
    assert goal_create_action(checked, "9a").summary == (
        f'Schedule "Morning" (9a, {default_mode}): {_GOAL} (runs only if its check says so: drop.sh)'
    )
    watched = CreateArgs.model_validate({"name": "Morning", "goal": _GOAL, "cron": "0 9 * * *", "watch": ["mail"]})
    assert goal_create_action(watched, "9a").summary == (
        f'Schedule "Morning" (9a, {default_mode}): {_GOAL} (runs only when changed: mail)'
    )


def test_create_request_builds_goal_and_command_schedules() -> None:
    made_by_run: RunMade = RunMade(owner_words=(OwnerWord(kind="typed", text="Check mail daily."),), spoken=True)
    goal_args = CreateArgs.model_validate({"name": "Morning", "goal": _GOAL, "cron": "0 9 * * *", "watch": ["mail"]})
    request = create_request(goal_args, _RUN, _CHOICES, None, made_by_run, from_outside=True)
    assert (request.name, request.goal, request.cron, request.at, request.mode) == (
        "Morning",
        _GOAL,
        "0 9 * * *",
        None,
        "research",
    )
    assert (request.options.model, request.options.from_outside, request.options.command) == (
        "ollama:qwen3:8b",
        True,
        None,
    )
    assert (request.options.watch, request.options.precheck, request.options.made_by_run) == (
        ("mail",),
        None,
        made_by_run,
    )
    cmd_args = CreateArgs.model_validate(
        {"name": "Digest", "command": "./digest.sh", "cwd": "/tmp", "timeout_s": 60, "cron": "0 9 * * *"}
    )
    cmd: ScheduleCommand = ScheduleCommand(command="./digest.sh", cwd="/tmp", timeout_s=60)
    cmd_req = create_request(cmd_args, _RUN, _CHOICES, cmd, RunMade(owner_words=()), from_outside=False)
    assert (cmd_req.mode, cmd_req.options.command) == ("task", cmd)
    assert cmd_req.goal == "Run the command in /tmp, killed after 60 s: ./digest.sh"


def test_schedule_made_event_and_created_reply() -> None:
    repeating: ScheduleRecord = _record(cron="0 9 * * *", run_at=None)
    assert schedule_made_event(repeating, _ZONE) == {
        "schedule_id": "sch_1a2b3c4d5e",
        "name": "Morning",
        "cron": "0 9 * * *",
        "run_at": None,
        "when": "cron 0 9 * * *",
    }
    once: ScheduleRecord = _record(cron=None, run_at=1_760_000_000.0)
    assert schedule_made_event(once, _ZONE)["when"] == schedule_timing(once, _ZONE)
    assert created_reply(repeating, _ZONE, is_command=True) == (
        f"Scheduled: {render_schedule(repeating, _ZONE)}\nEach time runs the command with no model, in this chat, "
        f"under its approvals; its exit code and output are kept as the task's answer. {DAEMON_NOTE}"
    )
    assert created_reply(repeating, _ZONE, is_command=False) == (
        f"Scheduled: {render_schedule(repeating, _ZONE)}\nEach run goes on in this chat, with its model, reasoning "
        f"level, speed, approvals and goal mode. {DAEMON_NOTE}"
    )
