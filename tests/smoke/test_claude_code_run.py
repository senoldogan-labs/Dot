"""A run on the owner's Claude plan (item 1013), end to end with a stand-in ``claude`` (``tests/fixtures/
claude_standin.py``) on a real runtime, manager, bridge and gate: the program is started with the flags that keep the
model to Dot's tools, an environment without Dot's variables and a 0600 MCP config file in a private folder, removed
once the run ends; it reaches the chat's door over HTTP with that file, and each call it makes goes through the run's
gate as a call of Dot's own loop (a write into the workspace's ``.claude`` folder refused, one into the workspace
done); the run ends done with the program's answer and keeps its session for the chat. A program whose model has a tool
that is not Dot's, and a plan whose window is used up, end the run failed with why. No model is called."""

import asyncio
import contextlib
import dataclasses
import json
import os
import re
import stat
import sys
import time
from collections.abc import AsyncIterator, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
import pytest_asyncio
from structlog.testing import capture_logs

from dotagent.agent.attachments import StoredAttachment
from dotagent.agent.chat_schedules import schedule_row
from dotagent.agent.handover import ChatSession, read_chat, write_chat
from dotagent.agent.loop import AgentRun
from dotagent.agent.manager import RunManager, message_words
from dotagent.agent.owed import OUTCOME_REMINDER_EVENT
from dotagent.agent.prompt import PromptInputs
from dotagent.agent.review import GoalRequest, GoalVerdict
from dotagent.agent.rewind import rewind_chat
from dotagent.claude_code import cut as cut_module
from dotagent.claude_code import renew as renew_module
from dotagent.claude_code import run as run_module
from dotagent.claude_code.cut import EndedTogether
from dotagent.claude_code.renew import write_note_ahead
from dotagent.claude_code.run import chat_path
from dotagent.config import load_config
from dotagent.core.errors import FailSafeTriggered, InvalidValueError, ProviderError, RunConflict
from dotagent.core.paths import claude_code_dir, env_file_path, failsafe_path
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, Message, ModelReply, assistant_message, user_message
from dotagent.memory.service import SavedMemory, save_memory, update_memory_note, words_only
from dotagent.notify.push import PushMessage, push_message
from dotagent.opencode.bridge import Door, ToolBridge
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.scheduler.notices import said_nothing_new
from dotagent.scheduler.plans import UNSET_OPTIONS, ScheduleRequest, create_schedule
from dotagent.scheduler.runner import Scheduler
from dotagent.server import CLI_SOURCE, UI_SOURCE
from dotagent.server.context import ServerContext
from dotagent.server.routes_threads import _delete_threads
from dotagent.server.views import DeleteThreadsRequest
from dotagent.skills.types import Skill
from dotagent.store.db import Store
from dotagent.store.endings import PARTIAL, PREFIX_EMERGENCY_STOP, classify_ending
from dotagent.store.models import (
    WORKING_STATUSES,
    AgentRecord,
    EventRecord,
    RunPicks,
    RunRecord,
    ScheduleRecord,
    ThreadRecord,
)
from dotagent.tools import waits as waits_module
from dotagent.tools.base import PreparedCall, RegisteredTool, ToolResult
from dotagent.tools.context import OwnerWords, ToolContext

pytestmark = pytest.mark.asyncio(loop_scope="module")

STAND_IN: Path = Path(__file__).resolve().parents[1] / "fixtures" / "claude_standin.py"
MODEL: str = "claude_code:sonnet"
_SCRIPTED: str = parse_model_ref(SCRIPTED_MODEL).provider


@dataclass(frozen=True)
class Room:
    runtime: Runtime
    manager: RunManager
    record: Path


def _lay_out(root: Path) -> tuple[Path, Path, Path, Path]:
    """Dot's home with its config, the folder the stand-in writes to, the ``claude`` Dot starts (the stand-in, told
    where to write what it was started with) and Claude Code's state folder, whose state file says which account is
    signed in (no secret in it)."""
    home: Path = root / "home"
    home.mkdir()
    # No embedding service, as on CI: no test reaches one, and a run's notes are recalled by their words.
    (home / "config.toml").write_text(
        "[browser]\nheadless = true\n\n[agent]\ngoal_mode = false\n\n[memory]\nembed_enabled = false",
        encoding="utf-8",
    )
    record: Path = root / "record"
    record.mkdir()
    program: Path = root / "bin" / "claude"
    program.parent.mkdir()
    program.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{STAND_IN}" "{record}" "$@"\n', encoding="utf-8")
    program.chmod(0o755)
    state: Path = root / "claude-state"
    state.mkdir()
    (state / ".claude.json").write_text(
        json.dumps({"oauthAccount": {"emailAddress": "owner@example.org", "organizationName": "Owner"}}),
        encoding="utf-8",
    )
    return home, record, program, state


def _json(path: Path) -> dict[str, object]:
    loaded: object = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def room(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Room]:
    root: Path = Path(await asyncio.to_thread(os.path.realpath, tmp_path_factory.mktemp("claude-code")))
    home, record, program, state = await asyncio.to_thread(_lay_out, root)
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_LOG_DIR", str(root / "logs"))
    patch.setenv("DOT_CHROME_DIR", str(root / "chrome"))
    patch.setenv("DOT_CLAUDE", str(program))
    patch.setenv("CLAUDE_CONFIG_DIR", str(state))
    # What the owner's login shell sets, and this process does not have: a secret, and a proxy that asks a password.
    login: Path = root / "login"
    await asyncio.to_thread(login.mkdir)
    await asyncio.to_thread(
        (login / ".zprofile").write_text,
        "export GPG_PASSPHRASE=made-up HTTPS_PROXY=http://me:made-up@127.0.0.1:9\n",
        encoding="utf-8",
    )
    patch.setenv("ZDOTDIR", str(login))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    manager: RunManager = RunManager(built)
    try:
        yield Room(runtime=built, manager=manager, record=record)
    finally:
        await manager.shutdown()
        await close_runtime(built)
        patch.undo()


async def _run(room: Room, goal: str) -> RunRecord:
    started: RunRecord = await room.manager.start(
        goal, "task", MODEL, None, "test", None, None, "standard", None, "auto", False, ()
    )
    return await room.manager.wait(started.id)


async def test_a_run_goes_whole_to_claude_code_and_its_calls_go_through_the_gate(room: Room) -> None:
    ended: RunRecord = await _run(room, "Write a note in the workspace.")
    assert ended.status == "done", ended.result
    workspace: Path = room.runtime.workspace
    # The call into the workspace's .claude folder was refused by the gate; the one into the workspace went through.
    assert ".claude: refused: Not allowed: auto-review refused this action (secret_access)" in ended.result
    assert "notes: written" in ended.result
    assert not await asyncio.to_thread((workspace / ".claude" / "settings.json").exists)
    assert await asyncio.to_thread((workspace / "notes.txt").read_text, encoding="utf-8") == "from claude"
    results: list[EventRecord] = await room.runtime.store.events_of_kind(ended.id, "tool_result", 10)
    # Item 1694: the model worked and ended its turn without finish, so it was told to call it, as Dot's own loop
    # tells its own; it finished with its answer.
    assert [(event.data["tool"], event.data["ok"]) for event in results] == [
        ("write_file", False),
        ("write_file", True),
        ("read_file", True),
        ("finish", True),
    ]
    assert all(event.data["decision"] is not None or not event.data["ok"] for event in results)
    steps: list[EventRecord] = await room.runtime.store.events_of_kind(ended.id, "assistant", 10)
    assert [event.data["tool_calls"] for event in steps] == [["write_file", "read_file"], [], ["finish"], []]
    assert steps[0].data["input_tokens"] == 120 and steps[0].data["cached_tokens"] == 20
    # Each step is a model call of the plan too (item 2303), timed from when the model was asked, with its tokens.
    calls: list[EventRecord] = await room.runtime.store.events_of_kind(ended.id, "model_call", 20)
    plan: list[EventRecord] = [event for event in calls if event.data["purpose"] == "step"]
    assert len(plan) == len(steps)
    assert all(event.data["model"] == ended.model and event.data["error"] is None for event in plan)
    assert (plan[0].data["input_tokens"], plan[0].data["cached_tokens"]) == (120, 20)
    for event in plan:
        first: object = event.data["first_token_seconds"]
        whole: object = event.data["seconds"]
        assert isinstance(first, float) and isinstance(whole, float) and 0 <= first <= whole

    # The plan's models were asked for first (item 1367): with the telemetry the list comes over, nothing else of the
    # program's own traffic.
    listed: dict[str, object] = await asyncio.to_thread(_json, room.record / "listed.json")
    # The daemon's own switch for its voice models' runtime (item 4420) stands in what its programs inherit.
    assert listed["env"] == {
        "ORT_DISABLE_TELEMETRY": "1",
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "DISABLE_AUTOUPDATER": "1",
        "DISABLE_ERROR_REPORTING": "1",
        "DISABLE_BUG_COMMAND": "1",
    }
    assert "--input-format" in listed["args"] and "--mcp-config" not in listed["args"]  # type: ignore[operator]  # JSON
    started: dict[str, object] = await asyncio.to_thread(_json, room.record / "started.json")
    args: list[str] = started["args"]  # type: ignore[assignment]  # what the stand-in wrote
    for flag, value in (
        ("--input-format", "stream-json"),
        ("--output-format", "stream-json"),
        ("--model", "sonnet"),
        ("--tools", "ToolSearch"),
        ("--setting-sources", ""),
        ("--permission-mode", "dontAsk"),
        ("--permission-prompts", "none"),
    ):
        assert args[args.index(flag) + 1] == value
    for flag in (
        "--include-partial-messages",
        "--replay-user-messages",
        "--verbose",
        "--strict-mcp-config",
        "--disable-slash-commands",
    ):
        assert flag in args
    door: str = args[args.index("--allowedTools") + 1]
    # One door's name for every chat (item 1052), so that the tools head every prompt the same and its cache is read.
    assert door == "mcp__dot,ToolSearch" and "--resume" not in args
    assert "--dangerously-skip-permissions" not in args
    env: list[str] = started["env"]  # type: ignore[assignment]
    assert not [name for name in env if name.startswith(("DOT_", "GIT_")) or name == "ANTHROPIC_API_KEY"]
    # The login shell's secret is kept from it and the proxy it reaches Anthropic through is not; a command of a run
    # gets neither (item 3840).
    assert "HTTPS_PROXY" in env and "GPG_PASSPHRASE" not in env
    assert not {"HTTPS_PROXY", "GPG_PASSPHRASE"} & room.runtime.shell_env.keys()
    assert started["env_values"] == {
        "DISABLE_AUTOUPDATER": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "HOME": os.environ["HOME"],
    }
    assert started["cwd"] == str(workspace)
    assert started["config_mode"] == stat.S_IRUSR | stat.S_IWUSR and started["folder_mode"] == stat.S_IRWXU
    # The config file and its folder are gone with the run, and the secret was never an argument.
    config_file: Path = Path(str(started["config_file"]))
    assert config_file.is_relative_to(claude_code_dir()) and not await asyncio.to_thread(config_file.parent.exists)
    assert not any("Bearer" in arg for arg in args)
    # The chat keeps its session, which its next run resumes.
    kept: dict[str, object] = await asyncio.to_thread(_json, chat_path(ended.thread_id))
    assert kept["session_id"] == "ses-standin-1"


async def test_a_finish_that_did_not_succeed_ends_the_run_failed_with_what_it_needs(room: Room) -> None:
    """Item 1076: a run on the plan ended done whatever it said, with nothing under what it needs, so the page never
    said "Waiting on you" and a schedule's failure was never told. Its finish now ends it as Dot's own loop's does."""
    started: RunRecord = await room.manager.start(
        "Pay the bill; it needs a code.", "task", MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    async with asyncio.timeout(30):
        ended: RunRecord = await room.manager.wait(started.id)
    assert ended.status == "failed" and ended.result == "The bank asks for a code.", ended.result
    (finished,) = await room.runtime.store.events_of_kind(ended.id, "run_finished", 5)
    assert finished.data["needs"] == "The code the bank sent to your phone."
    # The chat keeps the finish's answer, not the empty line the program wrote after it, for the chat's next run.
    replies: list[str] = [
        m.content for m in await room.runtime.store.load_messages(ended.thread_id, 0) if m.role == "assistant"
    ]
    assert replies[-1] == "The bank asks for a code.", replies


async def test_a_plan_the_owner_asked_for_answered_as_text_ends_partly_done(room: Room) -> None:
    """Item 2581: a plan the owner asked for is owed as a page; the finish that answered it as text is sent back once,
    as in Dot's own loop, and the run that finishes so again ends partly done, its answer kept whole."""
    started: RunRecord = await room.manager.start(
        "Please make a short plan for the move.",
        "task",
        MODEL,
        None,
        UI_SOURCE,
        None,
        None,
        "standard",
        None,
        "yolo",
        False,
        (),
    )
    async with asyncio.timeout(30):
        ended: RunRecord = await room.manager.wait(started.id)
    assert ended.status == "failed" and ended.end_reason == PARTIAL, (ended.status, ended.end_reason, ended.result)
    assert ended.result == "Plan:\n1. Pack.\n2. Move.\n3. Unpack."
    reminders: list[EventRecord] = await room.runtime.store.events_of_kind(ended.id, OUTCOME_REMINDER_EVENT, 5)
    assert len(reminders) == 1
    (finished,) = await room.runtime.store.events_of_kind(ended.id, "run_finished", 5)
    assert finished.data["outcomes"] == {
        "version": 1,
        "checks": [{"id": f"owed_page_{ended.id}", "kind": "page", "state": "missing", "evidence": []}],
    }


async def test_a_hold_keeps_the_run_waiting_for_the_owners_next_message(
    room: Room, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 1076: a ✋ was sent to the program as words, and the run ended with the turn. Now it holds the run, as in
    Dot's own loop: the run stays at work after the turn, waiting, until the owner writes, and the pages are told."""
    rested: asyncio.Event = asyncio.Event()
    wait_next = run_module._Follow._next

    async def waiting(follow: run_module._Follow) -> object:
        # The run asks for what comes next with a turn ended behind it and the ✋ still on: it came to rest held.
        if follow.quiet.held_since is not None and follow.quiet.resting_since is not None:
            rested.set()
        return await wait_next(follow)

    monkeypatch.setattr(run_module._Follow, "_next", waiting)
    started: RunRecord = await room.manager.start(
        "Please talk with me.", "task", MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    await asyncio.sleep(0.3)
    room.manager.tell(started.id, "The owner reacted ✋: hold on.", "hold")
    async with asyncio.timeout(30):
        await rested.wait()
    assert started.id in room.manager.active_run_ids() and room.manager.holding(started.id)
    held = await room.runtime.store.events_of_kind(started.id, "reaction_hold", 5)
    assert len(held) == 1
    replies: int = await _replies(room, started.id)
    room.manager.note(started.id, "A helper reports: the file is ready.", False, None, None)
    await asyncio.sleep(1.0)
    assert room.manager.holding(started.id) and await _replies(room, started.id) == replies
    assert await room.runtime.store.events_of_kind(started.id, "reaction_hold_ended", 5) == []
    room.manager.steer(started.id, "Go on now.", ())
    async with asyncio.timeout(30):
        ended: RunRecord = await room.manager.wait(started.id)
    assert ended.status == "done", ended.result
    (let_go,) = await room.runtime.store.events_of_kind(started.id, "reaction_hold_ended", 5)
    assert let_go.data["reason"] == "message"


async def _writes_at_length(room: Room, goal: str) -> RunRecord:
    """A run whose model is in the middle of a reply that takes 12 s (item 4313)."""
    for name in ("taken.json", "writing"):
        await asyncio.to_thread((room.record / name).unlink, True)
    started: RunRecord = await room.manager.start(
        goal, "task", MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    async with asyncio.timeout(15):
        while not await asyncio.to_thread((room.record / "writing").exists):  # noqa: ASYNC110  # another program's file
            await asyncio.sleep(0.05)
    await asyncio.sleep(0.5)
    return started


async def _said_in(room: Room, run_id: str) -> list[object]:
    return [step.data["text"] for step in await room.runtime.store.events_of_kind(run_id, "assistant", 50)]


async def test_messages_sent_while_the_model_writes_are_read_at_once_and_the_work_goes_on(room: Room) -> None:
    """Item 4313, the owner on 26 December: a second message waited until the model had written its reply, 7 s at the
    median and 82 s at worst; and a second or third one must not make Dot drop its work. Each ends the reply at work,
    whose half words are not kept, and is read next with the line that says the work goes on."""
    started: RunRecord = await _writes_at_length(room, "Please write at length.")
    sent: float = time.monotonic()
    room.manager.steer(started.id, "Now write at length about the harbour.", ())
    while not await asyncio.to_thread((room.record / "taken.json").exists):
        assert time.monotonic() - sent < 4.0, "the first message was not read at once"
        await asyncio.sleep(0.05)
    room.manager.steer(started.id, "And say when the tide turns.", ())
    async with asyncio.timeout(30):
        ended: RunRecord = await room.manager.wait(started.id)
    assert time.monotonic() - sent < 8.0
    assert (ended.status, ended.result) == ("done", "Both done after 2.")
    first, second = json.loads(await asyncio.to_thread((room.record / "taken.json").read_text))
    assert first.startswith("Now write at length about the harbour.\n\n[system note] This came while you were at work.")
    assert second.startswith("And say when the tide turns.\n\n[system note]")
    assert await _said_in(room, started.id) == ["Both done after 2."]
    stored: list[str] = [message.content for message in await room.runtime.store.load_messages(started.thread_id, 0)]
    assert "And say when the tide turns." in stored  # the owner's words alone


async def test_a_program_that_cannot_be_asked_reads_the_message_once_its_reply_is_written(room: Room) -> None:
    started: RunRecord = await _writes_at_length(room, "Please write at length, older program.")
    room.manager.steer(started.id, "And say when the tide turns.", ())
    async with asyncio.timeout(40):
        ended: RunRecord = await room.manager.wait(started.id)
    assert (ended.status, ended.result) == ("done", "Both done after 1.")
    written, answer = await _said_in(room, started.id)
    assert str(written).endswith("word119 ") and answer == "Both done after 1."


async def test_a_run_ends_with_its_finish_and_does_not_wait_for_the_programs_closing_words(room: Room) -> None:
    """Item 4393: Claude Code asks its model once more after a finish, for words the chat never shows."""
    began: float = time.monotonic()
    ended: RunRecord = await _finished(room, await _start(room, "When does the tide turn: finish and linger."))
    assert (ended.status, ended.result, ended.steps) == ("done", "The tide turns at six.", 1)
    assert time.monotonic() - began < 7.0
    assert "Dot ended it; the user did not interrupt you" in await asyncio.to_thread(
        (room.record / "finish.txt").read_text
    )


async def test_an_older_programs_closing_words_are_waited_for_and_not_shown(room: Room) -> None:
    ended: RunRecord = await _finished(
        room, await _start(room, "When does the tide turn: finish and linger, older program.")
    )
    assert (ended.status, ended.result, ended.steps) == ("done", "The tide turns at six.", 2)
    assert await _said_in(room, ended.id) == ["Here it is.", ""]


async def test_a_stop_right_after_a_message_stops_the_run(room: Room) -> None:
    started: RunRecord = await _writes_at_length(room, "Please write at length.")
    room.manager.steer(started.id, "Now write at length about the harbour.", ())
    room.manager.cancel(started.id)
    async with asyncio.timeout(10):
        stopped: RunRecord = await room.manager.wait(started.id)
    assert stopped.status == "cancelled"


async def test_a_reaction_while_held_waits_for_the_owners_word(room: Room, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 4288: a 👎 on a held run is kept and read when the owner lets the work go on; it starts no turn of the
    program by itself, as a helper's report does not (item 4188)."""
    rested: asyncio.Event = asyncio.Event()
    wait_next = run_module._Follow._next

    async def waiting(follow: run_module._Follow) -> object:
        if follow.quiet.held_since is not None and follow.quiet.resting_since is not None:
            rested.set()
        return await wait_next(follow)

    monkeypatch.setattr(run_module._Follow, "_next", waiting)
    started: RunRecord = await room.manager.start(
        "Please talk with me.", "task", MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    await asyncio.sleep(0.3)
    room.manager.tell(started.id, "The owner reacted ✋: hold on.", "hold")
    async with asyncio.timeout(30):
        await rested.wait()
    replies: int = await _replies(room, started.id)
    room.manager.tell(started.id, "The owner reacted 👎: that is not right.", "note")
    await asyncio.sleep(1.0)
    assert room.manager.holding(started.id) and await _replies(room, started.id) == replies
    assert await room.runtime.store.events_of_kind(started.id, "reaction_hold_ended", 5) == []
    room.manager.steer(started.id, "Go on now.", ())
    async with asyncio.timeout(30):
        ended: RunRecord = await room.manager.wait(started.id)
    assert ended.status == "done", ended.result
    messages: list[Message] = await room.runtime.store.load_messages(started.thread_id, 0)
    assert any("that is not right" in message.content for message in messages)


async def test_the_owners_message_ends_a_wait_of_dots_once_and_the_program_takes_it_in_after_it(
    room: Room, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 1685: the program takes a message in at the end of the tool call at work (measured on Claude Code
    2.1.331), and a ``wait_until`` of a minute held the owner's words until it ran out. Their message now ends the wait
    at once, with words that tell the model to read it; a second wait before the program took it in runs its course."""
    pausing: asyncio.Event = asyncio.Event()
    pause = waits_module._pause

    async def paused(seconds: float, owner: OwnerWords | None) -> None:
        pausing.set()
        await pause(seconds, owner)

    monkeypatch.setattr(waits_module, "_pause", paused)
    async with room.runtime.bus.subscribe(None) as heard:
        started: RunRecord = await room.manager.start(
            "Please wait for the owner.", "task", MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
        )
        # The message comes while the first wait is between two of its checks.
        async with asyncio.timeout(30):
            await pausing.wait()
        steered: float = time.monotonic()
        room.manager.steer(started.id, "Stop waiting, the build is broken.", ())
        async with asyncio.timeout(30):
            while True:
                event: EventRecord = await heard.queue.get()
                if event.run_id == started.id and event.kind == "tool_result":
                    break
    assert time.monotonic() - steered < 10.0
    async with asyncio.timeout(30):
        ended: RunRecord = await room.manager.wait(started.id)
    assert ended.status == "done", ended.result
    first, second = json.loads(await asyncio.to_thread((room.record / "waits.json").read_text, encoding="utf-8"))
    assert first.startswith("The owner wrote while you waited; their message follows this result."), first
    assert "The condition had not held after" in first and "not there yet" in first
    assert "did not hold within 0.05 min" in second, second
    results: list[EventRecord] = await room.runtime.store.events_of_kind(ended.id, "tool_result", 10)
    # Item 1694: the turn ended without finish after the waits, so the run was told to call it, and did.
    assert [(event.data["tool"], event.data["ok"]) for event in results] == [
        ("wait_until", True),
        ("wait_until", False),
        ("finish", True),
    ]


async def test_on_the_plan_a_helpers_report_ends_one_wait(room: Room, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 4406: the plan's own count of what the program has not read ends a wait on a report too; every wait that
    slept through one in 30 days was on the plan."""
    pausing: asyncio.Event = asyncio.Event()
    pause = waits_module._pause

    async def paused(seconds: float, owner: OwnerWords | None) -> None:
        pausing.set()
        await pause(seconds, owner)

    monkeypatch.setattr(waits_module, "_pause", paused)
    started: RunRecord = await room.manager.start(
        "Please wait for the owner.", "task", MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    async with asyncio.timeout(30):
        await pausing.wait()
        room.manager.note(started.id, "The helper says: the build is green.", False, "run_h", None)
        ended: RunRecord = await room.manager.wait(started.id)
    assert ended.status == "done", ended.result
    first, second = json.loads(await asyncio.to_thread((room.record / "waits.json").read_text, encoding="utf-8"))
    assert first.startswith("A helper ended while you waited; its report follows this result."), first
    assert "No other helper works in this chat now." in first and "not there yet" in first
    assert "did not hold within 0.05 min" in second, second


async def test_the_emergency_stop_a_tool_meets_ends_the_run_as_one(room: Room) -> None:
    """Item 1076: a call of Dot's tool runs in the bridge's task, so the emergency stop it met (the pointer in a corner
    of the screen) went to Claude Code as a failed call and the run went on. Now it ends the run as the emergency
    stop."""
    registry = room.runtime.registry
    shell: RegisteredTool = registry.tools["shell"]

    async def stopped(arguments: JsonObject, ctx: ToolContext) -> PreparedCall:
        prepared: PreparedCall = await shell.prepare(arguments, ctx)

        async def corner(_: ToolContext) -> ToolResult:
            raise FailSafeTriggered("the pointer is in a corner of the screen", {})

        return dataclasses.replace(prepared, run=corner)

    registry.tools["shell"] = dataclasses.replace(shell, prepare=stopped)
    try:
        started: RunRecord = await room.manager.start(
            "Run the slow command.", "task", MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
        )
        async with asyncio.timeout(30):
            ended: RunRecord = await room.manager.wait(started.id)
    finally:
        registry.tools["shell"] = shell
    assert ended.status == "cancelled" and ended.result.startswith(PREFIX_EMERGENCY_STOP), ended.result


async def _replies(room: Room, run_id: str) -> int:
    """How many steps of the model the run has stored: a reply after a finish shows no words (item 1125)."""
    steps: list[EventRecord] = await room.runtime.store.events_of_kind(run_id, "assistant", 50)
    return len(steps)


async def test_a_finish_then_a_message_ends_as_the_reply_after_it(room: Room) -> None:
    """Item 1076's pre-push review: a finish before the owner's next message does not decide the run's end once the
    model worked on after it. The model finishes needing a code, the owner holds the run and writes the code, and the
    model uses it and answers plainly: the run ends done with that answer, not failed with the old one."""
    started: RunRecord = await room.manager.start(
        "Pay it: finish then talk.", "task", MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    await asyncio.sleep(0.3)
    room.manager.tell(started.id, "The owner reacted ✋: hold on.", "hold")
    # Held once its turn, the finish among it, has ended.
    deadline: float = time.monotonic() + 30
    while not (room.manager.holding(started.id) and await _replies(room, started.id) >= 2):
        assert time.monotonic() < deadline, "the run never came to rest held"
        await asyncio.sleep(0.1)
    room.manager.steer(started.id, "Here is the code: 8087.", ())
    async with asyncio.timeout(30):
        ended: RunRecord = await room.manager.wait(started.id)
    assert ended.status == "done" and ended.result == "Heard you again.", ended.result


async def test_a_call_after_a_finish_drops_what_the_finish_said(room: Room) -> None:
    """Item 1076's pre-push review: Dot's own runs end at a finish, but the program's turn can go on after it. The
    model finishes saying it paid, then checks and writes that the payment was declined: the run ends with that, not
    with the finish's answer. The words after that call stream as any step's do (item 2574): the finish they follow no
    longer stands."""
    async with room.runtime.bus.subscribe_kinds(frozenset({"delta"})) as deltas:
        started: RunRecord = await room.manager.start(
            "Pay it: finish then check.", "task", MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
        )
        async with asyncio.timeout(30):
            ended: RunRecord = await room.manager.wait(started.id)
    assert ended.result == "The payment was declined after all.", ended.result
    streamed: str = ""
    while not deltas.queue.empty():
        event: EventRecord = deltas.queue.get_nowait()
        if event.run_id == ended.id and event.data["kind"] == "text":
            streamed += str(event.data["text"])
    assert streamed == "The payment was declined after all.", streamed
    # Nor does the finish's "nothing new" keep the end from the phone.
    assert not await said_nothing_new(room.runtime.store, ended.id)


async def test_a_finish_that_rewords_the_reply_before_it_names_that_step_as_restated(room: Room) -> None:
    """Item 3503: the model answers in a plain reply after its work, is told to call finish (item 1694), and its finish
    says the answer in other words. The run's end names the reply's step as restated, as Dot's own loop does (item
    620), so the phone and the web drop the streamed reply and show the answer once; no run on the plan said it (0 of
    1,494 on the owner's Mac, 2026-12-06 to 12-19), and the phone showed the answer twice."""
    ended: RunRecord = await _run(room, "Write a note, then finish in other words.")
    assert ended.status == "done" and ended.result.startswith("All finished:"), ended.result
    steps: list[EventRecord] = await room.runtime.store.events_of_kind(ended.id, "assistant", 10)
    replied: list[int] = [int(str(step.data["step"])) for step in steps if str(step.data["text"]).startswith("Done.")]
    assert len(replied) == 1, [step.data for step in steps]
    finished: list[EventRecord] = await room.runtime.store.events_of_kind(ended.id, "run_finished", 1)
    assert finished[0].data.get("restated") == replied, finished[0].data


async def test_a_finish_in_goal_mode_goes_to_the_goal_check_which_sends_the_run_back(
    room: Room, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 1694, the audit of 2026-11-24: Dot's own loop sent 11 % of its checked runs back to work, a run on the plan
    none, as its finish was never checked. In goal mode the finish now goes to the goal check with the run's record (its
    calls, its answer): a "continue" sends the model back with the check's reason, and its next finish is checked again;
    the run ends as the check settles it."""
    asked: list[GoalRequest] = []
    verdicts: list[GoalVerdict] = [
        GoalVerdict(decision="continue", reason="The answer does not say how you checked.", unproven_steps=()),
        GoalVerdict(decision="achieved", reason="It says it now.", unproven_steps=()),
    ]

    async def check(request: GoalRequest) -> GoalVerdict:
        asked.append(request)
        return verdicts[len(asked) - 1]

    monkeypatch.setattr(run_module, "_checker_of", lambda agent: check)
    started: RunRecord = await room.manager.start(
        "How are you: finish then restate.",
        "task",
        MODEL,
        None,
        "test",
        None,
        None,
        "standard",
        None,
        "yolo",
        True,
        (),
    )
    async with asyncio.timeout(30):
        ended: RunRecord = await room.manager.wait(started.id)
    assert ended.status == "done" and ended.result == "I'm well, thank you!", ended.result
    assert [request.answer for request in asked] == ["I am well, thanks.", "I'm well, thank you!"]
    assert "ASSISTANT CALLS finish" in asked[0].digest
    checks: list[EventRecord] = await room.runtime.store.events_of_kind(ended.id, "goal_check", 10)
    assert [(event.data["decision"], event.data["final"]) for event in checks] == [
        ("continue", False),
        ("achieved", True),
    ]
    first: str = await asyncio.to_thread((room.record / "first.json").read_text, encoding="utf-8")
    assert "The goal check does not accept this ending yet" not in first


async def test_a_goal_the_check_finds_blocked_tells_the_owner_it_is_blocked(
    room: Room, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2516: a run on the plan whose goal check finds the goal cannot be reached from here ends with
    ``goal_blocked`` on its ``run_finished``, as one of Dot's own loop does, so that the owner's phone is told the task
    is blocked. Before, the end the check settled was rebuilt field by field and the flag was lost."""

    async def check(request: GoalRequest) -> GoalVerdict:
        return GoalVerdict(decision="blocked", reason="The service it needs is down.", unproven_steps=())

    monkeypatch.setattr(run_module, "_checker_of", lambda agent: check)
    started: RunRecord = await room.manager.start(
        "How are you: finish then restate.",
        "task",
        MODEL,
        None,
        "test",
        None,
        None,
        "standard",
        None,
        "yolo",
        True,
        (),
    )
    async with asyncio.timeout(30):
        ended: RunRecord = await room.manager.wait(started.id)
    assert ended.status == "failed", ended.result
    (finished,) = await room.runtime.store.events_of_kind(ended.id, "run_finished", 5)
    assert finished.data.get("goal_blocked") is True, finished.data
    notice: PushMessage | None = push_message(finished, ended)
    assert notice is not None and notice.title == "A task is blocked", notice


async def test_a_stop_ends_the_call_of_dots_tool_at_work_for_the_program(room: Room) -> None:
    """Item 1076: a call of Dot's tool runs in the bridge's task, not the run's; a Stop that ends the program cuts it
    all the same (its request is cancelled as the program goes), which this keeps: stopped while its command sleeps,
    the command never writes."""
    started: RunRecord = await room.manager.start(
        "Run the slow command.", "task", MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    deadline: float = time.monotonic() + 30
    while not await room.runtime.store.events_of_kind(started.id, "tool_call", 5):
        assert time.monotonic() < deadline, "the program never called its command"
        await asyncio.sleep(0.1)
    await asyncio.sleep(0.5)
    room.manager.cancel(started.id)
    async with asyncio.timeout(30):
        ended: RunRecord = await room.manager.wait(started.id)
    assert ended.status == "cancelled", ended.result
    # The command slept 2 s before it would write: well past that, nothing was written.
    await asyncio.sleep(3)
    assert not await asyncio.to_thread((room.runtime.workspace / "late.txt").exists)


async def test_a_model_given_a_tool_that_is_not_dots_ends_the_run_failed_at_once(room: Room) -> None:
    ended: RunRecord = await _run(room, "Use the extra tools.")
    assert ended.status == "failed"
    assert "more than Dot's tools" in ended.result and "Bash" in ended.result
    assert not await asyncio.to_thread(chat_path(ended.thread_id).exists)


async def test_a_used_up_plan_ends_the_run_failed_with_when_it_resets(room: Room) -> None:
    """Item 1762: the run's line in the daemon's log is a warning, not an error: the plan's window is no defect of
    Dot's, and the repair night reads the log's errors as defects."""
    with capture_logs() as logs:
        ended: RunRecord = await _run(room, "Hit the limit.")
    assert ended.status == "failed"
    assert "usage limit is reached (five hour window)" in ended.result and "resets at 2030-" in ended.result
    (failed,) = [line for line in logs if line["event"] == "run failed"]
    assert failed["log_level"] == "warning" and failed["kind"] == "plan_limit", failed


async def _say_in(room: Room, thread_id: str | None, goal: str) -> RunRecord:
    started: RunRecord = await room.manager.start(
        goal, "task", MODEL, thread_id, "test", None, None, "standard", None, "auto", False, ()
    )
    return await room.manager.wait(started.id)


async def _first_said(room: Room) -> tuple[list[str], str]:
    """The arguments the newest program was started with, and the text of its first message."""
    started: dict[str, object] = await asyncio.to_thread(_json, room.record / "started.json")
    first: str = await asyncio.to_thread((room.record / "first.json").read_text, encoding="utf-8")
    return started["args"], json.loads(first)[0]["text"]  # type: ignore[return-value]  # what the stand-in wrote


async def test_a_kept_session_that_may_hold_what_the_run_read_is_marked_at_the_plans_limit(
    room: Room, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4155: a run read outside content, a new session began in it and met the limit before it took anything in.
    The chat's file stays with the session before, which holds what was read: the run that goes on by itself after the
    reset resumed it as a clean one."""
    first: RunRecord = await _say_in(room, None, "Write a note in the workspace.")
    before: dict[str, object] = await asyncio.to_thread(_json, chat_path(first.thread_id))
    assert before["tainted"] is False

    def untouched(error: BaseException, follow: run_module._Follow | None, resumed: ChatSession | None) -> bool:
        assert follow is not None
        follow.agent.gate.taint()
        return True

    monkeypatch.setattr(run_module, "_untouched_at_limit", untouched)
    assert (await _say_in(room, first.thread_id, "Hit the limit.")).status == "failed"
    kept: dict[str, object] = await asyncio.to_thread(_json, chat_path(first.thread_id))
    assert kept == {**before, "tainted": True}


async def test_the_first_run_of_a_chat_keeps_its_session_at_the_plans_limit(room: Room) -> None:
    """Item 4059: a chat that had no session yet keeps the one its limited run worked in."""
    limited: RunRecord = await _say_in(room, None, "Hit the limit.")
    assert limited.status == "failed", limited.result
    kept: dict[str, object] = await asyncio.to_thread(_json, chat_path(limited.thread_id))
    assert (kept["session_id"], kept["seen"], kept["stopped"]) == ("ses-standin-1", 2, False), kept


_NOT_HELD: str = "did not take every step of that run itself"


async def test_a_resumed_run_is_not_told_to_look_again_at_what_its_own_session_holds(room: Room) -> None:
    """Item 4059: every resumed run was told that the earlier run's steps were not in its session, also when the very
    session that took them was resumed."""
    limited: RunRecord = await _say_in(room, None, "Hit the limit.")
    again: RunRecord = await room.manager.wait((await room.manager.resume(limited.id)).id)
    args, said = await _first_said(room)
    assert "--resume" in args and _NOT_HELD not in said, said
    # Another model did the run it goes on from: the session holds none of that run's steps.
    other: RunRecord = await room.manager.wait((await room.manager.resume_on(again.id, "claude_code:opus")).id)
    args, said = await _first_said(room)
    assert "--resume" in args and _NOT_HELD in said, said
    # The session on file never took the run's message in (it failed before the program did): told all the same.
    held: ChatSession | None = await asyncio.to_thread(read_chat, chat_path(other.thread_id))
    assert held is not None
    await asyncio.to_thread(write_chat, chat_path(other.thread_id), held.model_copy(update={"run_id": "run_older"}))
    other = await room.manager.wait((await room.manager.resume(other.id)).id)
    args, said = await _first_said(room)
    assert "--resume" in args and _NOT_HELD in said, said
    # No session is resumed: a run that failed let it go.
    signed_out: RunRecord = await _say_in(room, other.thread_id, "You are signed out.")
    await room.manager.wait((await room.manager.resume(signed_out.id)).id)
    args, said = await _first_said(room)
    assert "--resume" not in args and _NOT_HELD in said, said


async def _stopped_once_said(room: Room, goal: str, kind: str, words: str) -> RunRecord:
    """A run of ``goal`` the owner stops once an event of ``kind`` holds ``words``."""
    started: RunRecord = await _start(room, goal)
    deadline: float = time.monotonic() + 30
    while not any(words in str(event.data) for event in await room.runtime.store.events_of_kind(started.id, kind, 9)):
        assert time.monotonic() < deadline, f"the run never left an event of {kind} with {words!r}"
        await asyncio.sleep(0.05)
    room.manager.cancel(started.id)
    stopped: RunRecord = await _finished(room, started, 30)
    assert stopped.status == "cancelled", stopped.result
    return stopped


async def _told_after(room: Room, stopped: RunRecord) -> str:
    """What the program is told first of the owner's next message in the chat of ``stopped``."""
    following: RunRecord = await room.manager.start(
        "Write a note in the workspace.",
        "task",
        MODEL,
        stopped.thread_id,
        CLI_SOURCE,
        None,
        None,
        "standard",
        None,
        "auto",
        False,
        (),
    )
    await _finished(room, following)
    _args, said = await _first_said(room)
    return said


async def test_a_session_begun_in_the_middle_of_a_run_is_not_taken_to_hold_its_earlier_steps(
    room: Room, ends: EndedTogether, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4187: a run that had to begin a new session in its middle and was then stopped kept that session under its
    own id, so the next message was told nothing, though the session never took the run's earlier steps."""
    await _continuing(room, monkeypatch, 2)
    _forget_starts(room)
    goal: str = "Please die by sigkill and refuse the resume and the new session waits."
    stopped: RunRecord = await _stopped_once_said(room, goal, "assistant", "Picking up where it was cut.")
    kept: ChatSession | None = await asyncio.to_thread(read_chat, chat_path(stopped.thread_id))
    assert kept is not None and kept.run_id == stopped.id and kept.session_id == _starts(room)[-1]["session"]
    assert _NOT_HELD in await _told_after(room, stopped)


async def test_a_stopped_run_leaves_its_session_to_the_chats_next_message(room: Room) -> None:
    """Item 2434, the owner's report of 2026-12-02: a run on the plan he stopped let its session go, so his next message
    started a new session, which ran ``ls`` and ``cd`` again to find the work the stopped one had done. The stopped run
    keeps the session with what it took in: the next message resumes it, told that the stopped goal is no longer in
    force, and the session is not sent the earlier messages again, but for the one the owner wrote that it never took
    in."""
    started: RunRecord = await room.manager.start(
        "Run the slow command.", "task", MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    deadline: float = time.monotonic() + 30
    while not await room.runtime.store.events_of_kind(started.id, "tool_call", 5):
        assert time.monotonic() < deadline, "the program never called its command"
        await asyncio.sleep(0.1)
    # The program reads its input again only once the command's call returns: it never takes this message in.
    room.manager.steer(started.id, "Also look at the disk.", ())
    while not await room.runtime.store.events_of_kind(started.id, "steer", 5):
        assert time.monotonic() < deadline, "the message never reached the run"
        await asyncio.sleep(0.05)
    room.manager.cancel(started.id)
    async with asyncio.timeout(30):
        stopped: RunRecord = await room.manager.wait(started.id)
    assert stopped.status == "cancelled", stopped.result
    # It took in the goal and its notes and made one call (item 4061), and never took in the message after them.
    kept: dict[str, object] = await asyncio.to_thread(_json, chat_path(stopped.thread_id))
    assert kept.pop("mark")
    assert kept == {
        "session_id": "ses-standin-1",
        "seen": 4,
        "stopped": True,
        "tainted": False,
        "tokens": 120,
        "summary": None,
        "begun_midrun": False,
        "run_id": stopped.id,
    }
    following: RunRecord = await room.manager.start(
        "Write a note in the workspace.",
        "task",
        MODEL,
        stopped.thread_id,
        "test",
        None,
        None,
        "standard",
        None,
        "auto",
        False,
        (),
    )
    ended: RunRecord = await room.manager.wait(following.id)
    assert ended.status == "done", ended.result
    resumed: dict[str, object] = await asyncio.to_thread(_json, room.record / "started.json")
    args: list[str] = resumed["args"]  # type: ignore[assignment]  # what the stand-in wrote
    assert args[args.index("--resume") + 1] == "ses-standin-1"
    first: str = await asyncio.to_thread((room.record / "first.json").read_text, encoding="utf-8")
    # What it never took in comes first, then the note, before the new message.
    said: str = json.loads(first)[0]["text"]
    assert said.startswith("Earlier in this conversation") and "owner: Also look at the disk." in said
    assert "Now:\n\n[system note] Your previous task in this conversation was stopped before it finished" in said
    assert "Run the slow command" not in said
    # It ended clean, the chat heard whole: the stopped run's goal, notes and call, the message, then this run's goal,
    # notes, three calls with their results and the answer.
    kept = await asyncio.to_thread(_json, chat_path(stopped.thread_id))
    assert kept.pop("mark")
    assert kept == {
        "session_id": "ses-standin-1",
        "seen": len(await room.runtime.store.load_messages(stopped.thread_id, 0)),
        "stopped": False,
        "tainted": False,
        "tokens": 120,
        "summary": None,
        "begun_midrun": False,
        "run_id": ended.id,
    }


async def test_a_kept_session_claude_code_no_longer_has_is_met_with_a_new_one(room: Room, ends: EndedTogether) -> None:
    """Item 2434: a chat keeps its session across stops now, and Claude Code may no longer have it (or refuse what a cut
    left in it). Such a first program ended the run failed, "Claude Code ended before it answered"; the run now goes on
    at once in a new session, sent the chat whole, with no continuation counted."""
    earlier: RunRecord = await _run(room, "Write a note in the workspace.")
    assert earlier.status == "done", earlier.result
    _forget_starts(room)
    with capture_logs() as logs:
        started: RunRecord = await room.manager.start(
            "Please note my old session is gone and write a note in the workspace.",
            "task",
            MODEL,
            earlier.thread_id,
            "test",
            None,
            None,
            "standard",
            None,
            "auto",
            False,
            (),
        )
        ended: RunRecord = await _finished(room, started)
    assert ended.status == "done", ended.result
    assert [one["resume"] for one in _starts(room)] == ["ses-standin-1", None]
    (refused,) = [line for line in logs if line["event"] == "claude_code_resume_refused"]
    assert "No conversation found" in refused["said"]
    assert not await _continued_events(room, ended.id)
    first: str = await asyncio.to_thread((room.record / "first.json").read_text, encoding="utf-8")
    assert "Earlier in this conversation" in first and "Write a note in the workspace." in first
    kept: dict[str, object] = await asyncio.to_thread(_json, chat_path(ended.thread_id))
    assert kept.pop("mark")
    assert kept == {
        "session_id": "ses-standin-1",
        "seen": len(await room.runtime.store.load_messages(ended.thread_id, 0)),
        "stopped": False,
        "tainted": False,
        "tokens": 120,
        "summary": None,
        "begun_midrun": False,
        "run_id": ended.id,
    }


_SKILL: str = "weekly-report"
_SKILL_STEPS: str = "MARKER-weekly-report-steps: one line a project, the late ones first."


def _write_skill(home: Path) -> None:
    folder: Path = home / "skills" / _SKILL
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        f'---\nname: {_SKILL}\ndescription: "Write the weekly report as the owner likes it."\n---\n'
        f"# The weekly report\n\n{_SKILL_STEPS}\n",
        encoding="utf-8",
    )


async def test_a_picked_skill_reaches_claude_code_in_the_first_message(room: Room) -> None:
    """Item 1022: a message sent with skills picked on a model of the owner's Claude plan was refused before it ran;
    the skill's instructions now come in the program's first message, as Dot's own loop gives them."""
    await asyncio.to_thread(_write_skill, Path(os.environ["DOT_HOME"]))
    picks: RunPicks = RunPicks(plugins=(), skills=(_SKILL,), plan_first=False)
    started: RunRecord = await room.manager.start_picked(
        "Write a note in the workspace.",
        "task",
        MODEL,
        None,
        "test",
        None,
        None,
        "standard",
        None,
        "auto",
        False,
        (),
        picks,
        owner_words=message_words("Write a note in the workspace.", "test"),
    )
    ended: RunRecord = await room.manager.wait(started.id)
    assert ended.status == "done", ended.result
    assert ended.goal == "Write a note in the workspace."
    first: str = await asyncio.to_thread((room.record / "first.json").read_text, encoding="utf-8")
    assert _SKILL_STEPS in first and "The owner picked the skills below for this message." in first
    chips: list[EventRecord] = await room.runtime.store.events_of_kind(ended.id, "picks", 10)
    assert [event.data["skills"] for event in chips] == [[_SKILL]]


async def test_a_run_on_the_plan_is_told_dots_own_system_prompt_and_the_skills_of_its_goal(room: Room) -> None:
    """Item 1691, the audit of 2026-11-24: a run on the plan was told 3.9 KB of its own, without how to work, the plan,
    trust and safety, the skills or what Dot learned, and no skill was ever used in 124 runs. It is now told the
    prompt Dot's own loop builds, whole, with the skills listed, then what the harness changes; under its message how
    it was started, as Dot's own loop hands it."""
    await asyncio.to_thread(_write_skill, Path(os.environ["DOT_HOME"]))
    ended: RunRecord = await _run(room, "Write a note in the workspace.")
    assert ended.status == "done", ended.result
    started: dict[str, object] = await asyncio.to_thread(_json, room.record / "started.json")
    args: list[str] = started["args"]  # type: ignore[assignment]  # what the stand-in wrote
    # In a 0600 file of the run's private folder, never in the arguments (the pre-push review of item 1691).
    prompt: str = str(started["prompt"])
    assert started["prompt_mode"] == stat.S_IRUSR | stat.S_IWUSR and "--append-system-prompt" not in args
    for said in (
        "# How to work",
        "write a short plan with update_plan",
        "# Trust and safety",
        "Bold in method, conservative in consequence.",
        f"- {_SKILL}: Write the weekly report as the owner likes it.",
        "# This run's harness",
        "mcp__dot__<tool>",
        # Item 2575: a plan goes on a page however short, in a run on the plan as in Dot's own loop.
        "# Pages in the conversation",
        "Put a plan or a ranked list on a page, a short one too",
    ):
        assert said in prompt, said
    assert "use_tools" not in prompt
    first: str = await asyncio.to_thread((room.record / "first.json").read_text, encoding="utf-8")
    assert "How this run was started" in first
    # Every skill the run has is in the prompt: nothing fits better than the rest, so none is repeated under the goal.
    assert "Skills that fit this message" not in first


async def test_a_run_on_the_plan_keeps_dots_plan_with_the_plans_tools(room: Room) -> None:
    """Item 1693: the plan's tools were Dot's own loop's alone, and no run on the plan had a plan (0 of 124, against
    22 % of the loop's runs). They are the door's: the plan the owner watches moves as the model writes and marks it."""
    ended: RunRecord = await _run(room, "Please plan the work.")
    assert ended.status == "done", ended.result
    assert "Plan recorded (0/1 done)" in ended.result and "Plan recorded (1/1 done)" in ended.result
    plans: list[EventRecord] = await room.runtime.store.events_of_kind(ended.id, "plan", 10)
    assert [[step["status"] for step in event.data["steps"]] for event in plans] == [["in_progress"], ["done"]]  # type: ignore[union-attr]  # the plan event's steps


async def test_plan_first_on_claude_code_is_refused_before_the_run(room: Room) -> None:
    """Plan first is Dot's own loop's plan and ask, which Claude Code does not run: refused, with what to do instead."""
    with pytest.raises(InvalidValueError, match="but not Plan first"):
        await room.manager.start_picked(
            "Write a note in the workspace.",
            "task",
            MODEL,
            None,
            "test",
            None,
            None,
            "standard",
            None,
            "auto",
            False,
            (),
            RunPicks(plugins=(), skills=(), plan_first=True),
            owner_words=message_words("Write a note in the workspace.", "test"),
        )


async def test_a_run_on_the_plan_is_handed_what_dot_remembers_of_its_goal(room: Room) -> None:
    """Item 1055: a run on the plan said it did not know what Dot's memory held. Its first message carries the notes
    recalled for its goal, as Dot's own loop hands them, and they count as used by the run."""
    # Saved by its words, as with embeddings off: no test reaches an embedding service, and the run's recall falls back
    # to the words when the service cannot be reached, as it does in the owner's Dot.
    saved: SavedMemory = await save_memory(
        words_only(room.runtime.memory),
        "The owner's Finnish level is B1, from the YKI test of 2026.",
        ["language"],
        None,
        None,
        None,
        False,
    )
    ended: RunRecord = await _run(room, "What is my Finnish level?")
    assert ended.status == "done", ended.result
    first: str = await asyncio.to_thread((room.record / "first.json").read_text, encoding="utf-8")
    assert "Finnish level is B1" in first and saved.record.id in first
    handed: list[EventRecord] = await room.runtime.store.events_of_kind(ended.id, "memories", 10)
    assert [event.data["ids"] for event in handed] == [[saved.record.id]]
    # The chat's next message goes on in the session, which heard the note: it is not handed again.
    started: RunRecord = await room.manager.start(
        "And my level in Swedish?",
        "task",
        MODEL,
        ended.thread_id,
        "test",
        None,
        None,
        "standard",
        None,
        "auto",
        False,
        (),
    )
    again: RunRecord = await room.manager.wait(started.id)
    assert again.status == "done", again.result
    # It counts as used, as in Dot's own loop, though its text is not sent again.
    used: list[EventRecord] = await room.runtime.store.events_of_kind(again.id, "memories", 10)
    assert [(event.data["ids"], event.data["fresh"]) for event in used] == [([saved.record.id], 0)]
    second: str = await asyncio.to_thread((room.record / "first.json").read_text, encoding="utf-8")
    assert saved.record.id not in second
    # A note changed since the session heard it comes again with its new text (the pre-push review of item 1055).
    await update_memory_note(
        words_only(room.runtime.memory),
        saved.record.id,
        "The owner's Finnish level is B2, from the YKI test of 2026.",
        ["language"],
    )
    started = await room.manager.start(
        "And my Finnish level now?",
        "task",
        MODEL,
        ended.thread_id,
        "test",
        None,
        None,
        "standard",
        None,
        "auto",
        False,
        (),
    )
    third: RunRecord = await room.manager.wait(started.id)
    assert third.status == "done", third.result
    changed: str = await asyncio.to_thread((room.record / "first.json").read_text, encoding="utf-8")
    assert "Finnish level is B2" in changed


async def test_a_run_on_the_plan_is_told_once_what_dot_does_by_itself_in_its_chat(room: Room) -> None:
    """Item 4443: under the owner's message, and again only when it changed; the kept session holds it."""
    store: Store = room.runtime.store
    chat: str = (await store.create_thread("Posts", UI_SOURCE)).id
    request = ScheduleRequest(
        name="Posts", goal="Write five posts", cron="0 10 * * *", at=None, mode="task", options=UNSET_OPTIONS
    )
    made = await create_schedule(
        store, room.runtime.config.scheduler, room.runtime.schedule_zone, request, time.time(), chat
    )

    async def notes() -> list[str]:
        """The notes under the chat's messages, once one more message was answered."""
        run: RunRecord = await room.manager.start(
            "Write a note.", "task", MODEL, chat, UI_SOURCE, None, None, "standard", None, "auto", False, ()
        )
        assert (await room.manager.wait(run.id)).status == "done"
        return [one.content for one in await store.load_messages(chat, 0) if "[system note] It is now" in one.content]

    row: str = schedule_row(made, room.runtime.schedule_zone, time.time())
    assert [row in note for note in await notes()] == [True]
    assert [row in note for note in await notes()] == [True, False]


async def test_the_program_starts_while_the_notes_are_found(room: Room, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 4337: the notes of a run took 1.2 s on a busy Mac, and the program was started only after them."""
    started: asyncio.Event = asyncio.Event()
    start, store = run_module._Launch.start, run_module.store_start

    async def seen(
        launch: run_module._Launch, resume: str | None, continuing: bool, fresh: bool = False
    ) -> run_module._Program:
        started.set()
        return await start(launch, resume, continuing, fresh)

    async def after_the_start(
        agent: AgentRun, goal: Message, carried: str, inputs: PromptInputs, skills: list[Skill]
    ) -> Message:
        async with asyncio.timeout(10):
            await started.wait()
        return await store(agent, goal, carried, inputs, skills)

    monkeypatch.setattr(run_module._Launch, "start", seen)
    monkeypatch.setattr(run_module, "store_start", after_the_start)
    ended: RunRecord = await _run(room, "What is my Finnish level?")
    assert ended.status == "done", ended.result


async def test_a_message_the_models_safeguards_flagged_ends_the_run_as_a_failure_a_try_does_not_help(
    room: Room,
) -> None:
    """Item 1761: a firing whose message Opus 5's safeguards flagged ended as a session that broke off, a failure that
    passes, so its schedule tried the same message on the same model again (21 times in the record). It lasts: the run
    ends failed saying to change the model or the task, and the schedule does not try it."""
    with capture_logs() as logs:
        ended: RunRecord = await _run_as(room, "Look at the flagged page.", "schedule")
    assert ended.status == "failed", ended.result
    # Item 2226: the provider's word on the task is no defect of Dot's, so the repair night must not read it as one.
    (failed,) = [line for line in logs if line["event"] == "run failed"]
    assert failed["log_level"] == "warning" and failed["kind"] == "lasting", failed
    assert ended.result.startswith("The model declined this task ("), ended.result
    assert "change the run's model or reword the task" in ended.result and "safeguards flagged" in ended.result
    (finished,) = await room.runtime.store.events_of_kind(ended.id, "run_finished", 5)
    error: object = finished.data["error"]
    assert isinstance(error, dict) and error["kind"] == "lasting" and error["context"]["model"] == MODEL


async def test_an_ended_sign_in_to_the_plan_says_to_sign_in_again_and_is_not_tried_again(room: Room) -> None:
    """Item 3753: the account file still names the account once its sign-in ended, so a run started and ended as a
    session that broke off, a failure that passes: a schedule tried it again and the chat showed the program's words."""
    ended: RunRecord = await _run_as(room, "Look at the signed out page.", "schedule")
    assert ended.status == "failed", ended.result
    assert "run 'claude' once in Terminal on the Mac and sign in again" in ended.result, ended.result
    (finished,) = await room.runtime.store.events_of_kind(ended.id, "run_finished", 5)
    error: object = finished.data["error"]
    assert isinstance(error, dict) and error["kind"] == "lasting"


def _short_bridge(monkeypatch: pytest.MonkeyPatch, left_out: str) -> None:
    """Fake the bridge's list: the door Dot's bridge answers a program with has all its tools but ``left_out``. (The
    bridge's server holds its ``_list`` from its first start, so the door each request finds is what is replaced.)"""
    whole = ToolBridge._door_of

    def short(self: ToolBridge, request: object) -> Door | None:
        door: Door | None = whole(self, request)
        if door is None:
            return None
        return dataclasses.replace(door, specs=tuple(spec for spec in door.specs if spec.name != left_out))

    monkeypatch.setattr(ToolBridge, "_door_of", short)


_NOTIFY_GOAL: str = "Send me a notification that the course starts at 16:00."


async def _run_as(room: Room, goal: str, source: str, thread_id: str | None = None) -> RunRecord:
    """``goal`` as a run of ``source`` (``schedule`` for a firing, ``test`` for one the owner asked), waited for."""
    started: RunRecord = await room.manager.start(
        goal, "task", MODEL, thread_id, source, None, None, "standard", None, "auto", False, ()
    )
    async with asyncio.timeout(30):
        return await room.manager.wait(started.id)


async def test_a_firing_whose_bridge_lists_no_notify_ends_failed_at_once_when_its_goal_asks_for_a_notification(
    room: Room, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 1400: a reminder ended done with "I couldn't send the notification: the Dot tools (including notify) are no
    longer available to me". The program is told what its bridge lists (here a list that lacks notify) and the run ends
    failed at once, before its model says a word, with the tool and the cause in its result; nothing was sent. The
    session is not kept, and the failure may pass: a schedule tries its task once more."""
    _short_bridge(monkeypatch, "notify")
    await asyncio.to_thread((room.record / "started.json").unlink, missing_ok=True)
    ended: RunRecord = await _run_as(room, _NOTIFY_GOAL, "schedule")
    assert ended.status == "failed", ended.result
    assert ended.result.startswith("Dot ended this task before it began: it needs Dot's notify tool, and Claude Code")
    assert "did not list it among the tools Dot's bridge gave it" in ended.result and "notify" not in ended.result[150:]
    # The program started and listed what the bridge gave it; no step of its model was taken.
    assert await asyncio.to_thread((room.record / "started.json").exists)
    assert await room.runtime.store.events_of_kind(ended.id, "assistant", 5) == []
    assert not await asyncio.to_thread(chat_path(ended.thread_id).exists)
    (finished,) = await room.runtime.store.events_of_kind(ended.id, "run_finished", 5)
    error: object = finished.data["error"]
    assert isinstance(error, dict) and error["kind"] == "passing" and error["context"]["why"] == "not_listed"


async def test_a_schedule_whose_run_lacks_notify_says_failed_in_its_row_and_why_in_its_history(room: Room) -> None:
    """Item 1400: before, the row of the schedule said ``done``. Dot's own list for the run leaves notify out (here the
    registry has none), the run ends failed before the program starts, the row says failed and counts it, and the
    History's line for the firing is the reason, which no try again follows: it needs a change."""
    registry = room.runtime.registry
    notify: RegisteredTool = registry.tools.pop("notify")
    scheduler: Scheduler = Scheduler(room.runtime, room.manager)
    await asyncio.to_thread((room.record / "started.json").unlink, missing_ok=True)
    try:
        options = UNSET_OPTIONS.model_copy(update={"model": MODEL})
        request: ScheduleRequest = ScheduleRequest(
            name="Course reminder", goal=_NOTIFY_GOAL, cron="30 15 * * *", at=None, mode="task", options=options
        )
        record: ScheduleRecord = await create_schedule(
            room.runtime.store, room.runtime.config.scheduler, room.runtime.schedule_zone, request, time.time(), None
        )
        run: RunRecord = await scheduler.fire_by_hand(record.id, time.time())
        async with asyncio.timeout(30):
            ended: RunRecord = await room.manager.wait(run.id)
            await scheduler.drain()
    finally:
        registry.tools["notify"] = notify
        await scheduler.stop()
    assert ended.status == "failed", ended.result
    assert ended.result.startswith(
        "Dot ended this task before it began: it needs Dot's notify tool, and this run was not"
    )
    assert "The tools Dot gives a task run (its mode and Settings decide them) do not include it." in ended.result
    row: ScheduleRecord = await room.runtime.store.get_schedule(record.id)
    assert row.last_status == "failed" and row.runs_failed_in_row == 1
    # The program never started, and nothing says the run will be tried again.
    assert not await asyncio.to_thread((room.record / "started.json").exists)
    assert await room.runtime.store.events_of_kind(ended.id, "schedule_retry", 5) == []
    (finished,) = await room.runtime.store.events_of_kind(ended.id, "run_finished", 5)
    error: object = finished.data["error"]
    assert isinstance(error, dict) and error["kind"] == "lasting"


async def test_an_agent_whose_tools_leave_out_notify_is_told_so_before_its_program_starts(room: Room) -> None:
    """Item 1400: an agent's own list of tools keeps the core ones (finish, ask_user, ...) and what it names, and notify
    is not core, so a reminder in its chat had no way to notify. The result names the agent and what to change, the
    chat keeps its session (the program never touched it), and the agent's other work goes on: a firing that only
    mentions notifications, and a run the owner asked, which they read."""
    store = room.runtime.store
    tools: list[str] = ["read_file", "write_file"]
    ada: AgentRecord = await store.create_agent("Ada", "Reminders", "", None, None, tools, None, None)
    chat: ThreadRecord = await store.create_thread("Ada's chat", "ui", agent_id=ada.id)
    first: RunRecord = await _run_as(room, "Write a note in the workspace.", "test", chat.id)
    assert first.status == "done", first.result
    assert await asyncio.to_thread(chat_path(chat.id).exists)
    await asyncio.to_thread((room.record / "started.json").unlink, missing_ok=True)
    ended: RunRecord = await _run_as(room, _NOTIFY_GOAL, "schedule", chat.id)
    assert ended.status == "failed", ended.result
    assert (
        "The tools of the agent Ada are a list of their own that leaves it out: add it to the agent's tools"
        in ended.result
    )
    assert not await asyncio.to_thread((room.record / "started.json").exists)
    assert await asyncio.to_thread(chat_path(chat.id).exists)
    for goal, source in (
        ("Review the push notification settings screen.", "schedule"),
        (_NOTIFY_GOAL, "test"),
    ):
        again: RunRecord = await _run_as(room, goal, source, chat.id)
        assert again.status == "done", (goal, source, again.result)


@pytest.fixture
def ends(monkeypatch: pytest.MonkeyPatch) -> Iterator[EndedTogether]:
    """The count of programs cut together (item 1580) as a test's own, with a window no test outlasts, so that the cuts
    of one test never join those of another in the line of the daemon's own."""
    together: EndedTogether = EndedTogether(window_s=60.0)
    monkeypatch.setattr(cut_module, "ENDED_TOGETHER", together)
    yield together
    together.flush()


async def _failed_context(room: Room, ended: RunRecord) -> dict[str, object]:
    """The context of the error that ended the run, as its ``run_finished`` event keeps it."""
    (finished,) = await room.runtime.store.events_of_kind(ended.id, "run_finished", 5)
    error: object = finished.data["error"]
    assert isinstance(error, dict) and error["kind"] == "passing", error
    context: object = error["context"]
    assert isinstance(context, dict)
    return context


@pytest.mark.parametrize(
    ("goal", "returncode", "named", "stderr_says"),
    [
        ("Please die by sigkill.", -9, "SIGKILL", ""),
        ("Please die by sigterm.", -15, "SIGTERM", ""),
        ("Please die with exit 1.", 1, None, "stand-in crashed: out of memory"),
    ],
)
async def test_a_program_that_ends_before_its_result_says_how_it_ended(
    room: Room,
    ends: EndedTogether,
    monkeypatch: pytest.MonkeyPatch,
    goal: str,
    returncode: int,
    named: str | None,
    stderr_says: str,
) -> None:
    """Item 1580: a program killed from outside ended its run with "Claude Code ended before it answered", its stderr
    empty and nothing else. The error's context and a log line now carry its exit code and signal, the end of its error
    stream, that it had said what the model has, the steps it took and the seconds since its last line. (Continuing the
    run is off here, item 1581's own tests have it on: the run ends with the cut, as it did.)"""
    await _continuing(room, monkeypatch, 0)
    with capture_logs() as logs:
        ended: RunRecord = await _run(room, goal)
    assert ended.status == "failed" and ended.result == "Claude Code ended before it answered", ended.result
    context: dict[str, object] = await _failed_context(room, ended)
    assert context["returncode"] == returncode and context["signal"] == named and context["exited"] is True
    assert context["inited"] is True and context["steps"] == 1
    assert re.fullmatch(r"ses-cut-[0-9a-f]{8}", str(context["claude_session"])), context["claude_session"]
    assert context["continued"] == 0 and "continue_cut = 0" in str(context["not_continued"])
    assert isinstance(context["stderr"], str) and stderr_says in context["stderr"]
    # The key the program printed in its crash is masked, as everything Dot stores or logs is.
    assert "sk-ant" not in context["stderr"] and ("***" in context["stderr"]) is (returncode == 1)
    assert isinstance(context["silent_s"], float) and 0 <= context["silent_s"] < 30
    assert isinstance(context["cut_at"], str) and len(context["cut_at"]) == len("10:44:04")
    cuts: list[dict[str, object]] = [line for line in logs if line["event"] == "claude_code_program_cut"]
    assert len(cuts) == 1 and cuts[0]["run_id"] == ended.id and cuts[0]["returncode"] == returncode
    assert cuts[0]["signal"] == named and cuts[0]["steps"] == 1 and "sk-ant" not in str(cuts[0]["stderr"])
    # The run's own line says the same: its context is in the log (item 1580), where the cause was missing before.
    failed: list[dict[str, object]] = [line for line in logs if line["event"] == "run failed"]
    assert failed and failed[0]["context"]["returncode"] == returncode  # type: ignore[index]  # a dict by the lines above


async def test_programs_cut_together_are_said_in_one_line(
    room: Room, ends: EndedTogether, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 1580: five programs ended within 20 ms of each other and nothing said so. Two runs whose programs are cut
    in the same window are one line, ``claude_code_programs_ended_together``, with their run ids and signals."""
    await _continuing(room, monkeypatch, 0)
    with capture_logs() as logs:
        first, second = await asyncio.gather(_run(room, "Please die by sigkill."), _run(room, "Please die by sigterm."))
        assert not [line for line in logs if line["event"] == "claude_code_programs_ended_together"]
        ends.flush()
    (line,) = [line for line in logs if line["event"] == "claude_code_programs_ended_together"]
    assert sorted(line["run_ids"]) == sorted([first.id, second.id])  # type: ignore[type-var]  # a list of ids
    assert sorted(line["signals"], key=str) == ["SIGKILL", "SIGTERM"]  # type: ignore[type-var]  # a list of names
    assert line["programs"] == 2


async def _continuing(room: Room, monkeypatch: pytest.MonkeyPatch, count: int, wait_s: float = 0.05) -> None:
    """How often a cut run is continued (``[providers.claude_code] continue_cut``) for this test, and how long Dot waits
    before it starts the program again (2 s and 10 s in the owner's Dot)."""
    provider = await room.runtime.router.provider("claude_code")
    monkeypatch.setattr(provider, "_config", provider.config.model_copy(update={"continue_cut": count}))
    monkeypatch.setattr(cut_module, "CONTINUE_AFTER_S", (wait_s, wait_s))


def _starts(room: Room) -> list[dict[str, object]]:
    """The programs the stand-in started, in order, each with the session it resumed (``None`` for a new one) and the
    one it is in."""
    path: Path = room.record / "starts.log"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _forget_starts(room: Room) -> None:
    for name in ("starts.log", "continued.json", "fresh-died"):
        (room.record / name).unlink(missing_ok=True)


async def _start(room: Room, goal: str, approvals: str = "yolo") -> RunRecord:
    return await room.manager.start(
        goal,
        "task",
        MODEL,
        None,
        "test",
        None,
        None,
        "standard",
        None,
        approvals,
        False,
        (),  # type: ignore[arg-type]
    )


async def _finished(room: Room, started: RunRecord, seconds: float = 60) -> RunRecord:
    async with asyncio.timeout(seconds):
        return await room.manager.wait(started.id)


async def _continued_events(room: Room, run_id: str) -> list[EventRecord]:
    return await room.runtime.store.events_of_kind(run_id, "claude_code_continued", 10)


@pytest.mark.parametrize(
    ("how", "returncode", "named"),
    [("sigkill", -9, "SIGKILL"), ("sigterm", -15, "SIGTERM"), ("exit 1", 1, None)],
)
async def test_a_cut_run_is_continued_in_place_and_ends_done(
    room: Room, ends: EndedTogether, monkeypatch: pytest.MonkeyPatch, how: str, returncode: int, named: str | None
) -> None:
    """Items 1581 and 1582: the program of a run is killed (or crashes) after a step, with nothing of Dot's doing. The
    run is not lost: Dot starts the program again with ``--resume`` of its session in the SAME run (one run record, its
    id, its events go on), tells it it was cut off and to look at the real state, and the run ends done."""
    await _continuing(room, monkeypatch, 2)
    _forget_starts(room)
    verb: str = "die with exit 1" if how == "exit 1" else f"die by {how}"
    with capture_logs() as logs:
        started: RunRecord = await _start(room, f"Please {verb} once.")
        ended: RunRecord = await _finished(room, started)
    assert ended.id == started.id and ended.status == "done" and ended.result == "Continued.", ended.result
    # The steps of both programs are the run's, and the chat has the one run.
    assert ended.steps == 2
    assert [run.id for run in await room.runtime.store.list_runs(10, ended.thread_id)] == [ended.id]
    starts: list[dict[str, object]] = _starts(room)
    assert [one["resume"] is not None for one in starts] == [False, True], starts
    assert starts[1]["resume"] == starts[0]["session"] == starts[1]["session"]
    (event,) = await _continued_events(room, ended.id)
    data: JsonObject = event.data
    assert (data["attempt"], data["of"], data["fresh_session"]) == (1, 2, False)
    assert data["returncode"] == returncode and data["signal"] == named and data["steps"] == 1
    assert data["inited"] is True and data["claude_session"] == starts[0]["session"]
    assert isinstance(data["cut_at"], str) and re.fullmatch(r"\d\d:\d\d:\d\d", data["cut_at"])
    steps: list[EventRecord] = await room.runtime.store.events_of_kind(ended.id, "assistant", 10)
    assert [step.data["step"] for step in steps] == [1, 2]
    for kind in ("run_started", "run_finished"):
        assert len(await room.runtime.store.events_of_kind(ended.id, kind, 10)) == 1, kind
    # The program that went on was told what happened, in the words of the brief.
    went_on: dict[str, object] = await asyncio.to_thread(_json, room.record / "continued.json")
    note: str = str(went_on["messages"][-1])  # type: ignore[index]  # a list of what it read
    assert f"was cut off at {data['cut_at']} by something outside this run" in note
    assert "may be lost" in note and "look at the real state" in note and "go on from where your plan says" in note
    assert "--resume" in went_on["args"]  # type: ignore[operator]  # the arguments it was started with
    # The run's log says it too, and the chat keeps the session at the clean end.
    assert [line["attempt"] for line in logs if line["event"] == "claude_code_run_continued"] == [1]
    kept: dict[str, object] = await asyncio.to_thread(_json, chat_path(ended.thread_id))
    assert kept["session_id"] == starts[0]["session"]


async def test_a_second_cut_ends_the_run_when_one_continuation_is_allowed(
    room: Room, ends: EndedTogether, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Items 1581 and 1582: ``continue_cut = 1``: the program that went on is cut too, and the run fails, with both
    exits in its context and what was done about the first."""
    await _continuing(room, monkeypatch, 1)
    _forget_starts(room)
    ended: RunRecord = await _finished(room, await _start(room, "Please die by sigkill."))
    assert ended.status == "failed" and ended.result == "Claude Code ended before it answered", ended.result
    assert len(_starts(room)) == 2
    context: dict[str, object] = await _failed_context(room, ended)
    assert context["continued"] == 1 and "as often as allowed" in str(context["not_continued"])
    cuts: object = context["cuts"]
    assert isinstance(cuts, list) and [cut["returncode"] for cut in cuts] == [-9, -9]  # type: ignore[index]
    assert len(await _continued_events(room, ended.id)) == 1
    assert not await asyncio.to_thread(chat_path(ended.thread_id).exists)


async def test_a_stop_while_dot_waits_to_start_the_program_again_ends_the_run_stopped(
    room: Room, ends: EndedTogether, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Items 1581 and 1582: the owner's Stop is never continued, and it cuts the wait short: the run ends cancelled at
    once and the program is not started again."""
    await _continuing(room, monkeypatch, 2, wait_s=30.0)
    _forget_starts(room)
    with capture_logs() as logs:
        started: RunRecord = await _start(room, "Please die by sigkill once.")
        deadline: float = time.monotonic() + 30
        while not any(line["event"] == "claude_code_program_cut" for line in logs):
            assert time.monotonic() < deadline, "the program was never cut"
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.3)
        room.manager.cancel(started.id)
        ended: RunRecord = await _finished(room, started, 10)
    assert ended.status == "cancelled", ended.result
    assert len(_starts(room)) == 1 and not await _continued_events(room, ended.id)
    # The chat keeps the cut session, stopped, with the goal and its notes it took in (item 2434).
    kept: dict[str, object] = await asyncio.to_thread(_json, chat_path(ended.thread_id))
    assert kept.pop("mark")
    assert kept == {
        "session_id": _starts(room)[0]["session"],
        "seen": 2,
        "stopped": True,
        "tainted": False,
        "tokens": 120,
        "summary": None,
        "begun_midrun": False,
        "run_id": ended.id,
    }


async def test_a_stop_that_comes_with_the_death_wins_and_nothing_is_continued(
    room: Room, ends: EndedTogether, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Items 1581 and 1582: a Stop racing the death. The run's stop is set as the program's exit is read (what the Stop
    sets that the task's own cancellation does not reach: the event the gate and the pumps read): the run ends stopped,
    not failed and not continued."""
    await _continuing(room, monkeypatch, 2)
    _forget_starts(room)
    real = run_module.exit_seen

    async def stopped_with_the_death(process: asyncio.subprocess.Process, wait_s: float = 2.0) -> int | None:
        for handle in room.manager._handles.values():
            handle.cancel.set()
        return await real(process, wait_s)

    monkeypatch.setattr(run_module, "exit_seen", stopped_with_the_death)
    ended: RunRecord = await _finished(room, await _start(room, "Please die by sigkill once."))
    assert ended.status == "cancelled", ended.result
    assert len(_starts(room)) == 1 and not await _continued_events(room, ended.id)


@contextlib.asynccontextmanager
async def _outward_shell(room: Room, free: bool, slow: bool) -> AsyncIterator[None]:
    """Dot's ``shell`` as an action the policy keeps for the owner (a message sent for them), slow or quick; with the
    owner's free mode on or off, which decides whether the gate asks about it."""
    registry = room.runtime.registry
    shell: RegisteredTool = registry.tools["shell"]

    async def sending(arguments: JsonObject, ctx: ToolContext) -> PreparedCall:
        prepared: PreparedCall = await shell.prepare(arguments, ctx)

        async def sent(_: ToolContext) -> ToolResult:
            await asyncio.sleep(30 if slow else 0)
            return ToolResult(text="sent", images=(), is_error=False)

        mail = prepared.action.model_copy(update={"kind": "message", "flags": ("message_send", "external_send")})
        return dataclasses.replace(prepared, action=mail, run=sent)

    registry.tools["shell"] = dataclasses.replace(shell, prepare=sending)
    room.runtime.approvals.switch_free(free)
    try:
        yield
    finally:
        room.runtime.approvals.switch_free(False)
        registry.tools["shell"] = shell


@pytest.mark.parametrize("free", [False, True])
async def test_a_call_that_may_have_sent_something_for_the_owner_is_not_continued(
    room: Room, ends: EndedTogether, monkeypatch: pytest.MonkeyPatch, free: bool
) -> None:
    """Items 1581 and 1582: the program is cut while a call of an action the policy keeps for the owner (a message or
    mail sent for them, a payment, a public post) is in flight: nobody knows whether it was sent, and a program told to
    go on could send it twice. The run ends failed with the full context, the call named; the owner's free mode, which
    asks nothing, changes nothing here."""
    await _continuing(room, monkeypatch, 2)
    _forget_starts(room)
    async with _outward_shell(room, free=free, slow=True):
        ended: RunRecord = await _finished(room, await _start(room, "Please die while sending."))
    assert ended.status == "failed" and ended.result == "Claude Code ended before it answered", ended.result
    assert len(_starts(room)) == 1 and not await _continued_events(room, ended.id)
    context: dict[str, object] = await _failed_context(room, ended)
    assert context["continued"] == 0 and context["signal"] == "SIGKILL"
    assert "outward action was in flight (shell)" in str(context["not_continued"])


@pytest.mark.parametrize(("goal", "count"), [("handing over.", 1), ("handing over a plan.", 2)])
async def test_a_program_cut_while_it_waits_for_a_helper_leaves_the_helper_at_work(
    room: Room, ends: EndedTogether, monkeypatch: pytest.MonkeyPatch, goal: str, count: int
) -> None:
    """Item 4406, for a call of ``delegate`` and for a plan whose steps go to helpers at once: three helpers with
    6,145 s of work between them were stopped in the second the program of the run that waited for them was killed from
    outside, and that run went on two seconds later without them."""
    await _continuing(room, monkeypatch, 2)
    _forget_starts(room)
    async with _shell_runs(room, _UNTIL_GO):
        ended: RunRecord = await _finished(room, await _start(room, f"Please die after {goal}"))
        assert ended.status == "done" and ended.result == "Continued.", ended.result
        assert len(await _continued_events(room, ended.id)) == 1
        helpers: list[RunRecord] = await room.runtime.store.list_child_runs(ended.id)
        assert [helper.status in WORKING_STATUSES for helper in helpers] == [True] * count
        told: list[Message] = await room.runtime.store.load_messages(ended.thread_id, 0)
        for helper in helpers:
            assert sum(f"(run {helper.id}) was not stopped and works on" in one.content for one in told) == 1
        # Their reports are not what is tried here: the owner's Stop of the chat ends the helpers the run left at work.
        assert sorted(await room.manager.stop_chat(ended.thread_id)) == sorted(helper.id for helper in helpers)


async def test_a_call_whose_result_the_model_read_does_not_stop_the_continuation(
    room: Room, ends: EndedTogether, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 1581: only what began since the model's last step counts as in flight. A message was sent, the model took
    the result in (a step began after it) and the program was cut later: the run goes on, which stays the model's to do
    with the real state in front of it."""
    await _continuing(room, monkeypatch, 2)
    _forget_starts(room)
    async with _outward_shell(room, free=True, slow=False):
        ended: RunRecord = await _finished(room, await _start(room, "Please die after sending."))
    assert ended.status == "done" and ended.result == "Continued.", ended.result
    assert len(_starts(room)) == 2 and len(await _continued_events(room, ended.id)) == 1


async def test_the_words_of_the_step_the_cut_interrupted_are_dropped_from_the_page(
    room: Room, ends: EndedTogether, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 1581: the program was cut in the middle of a step, after half a sentence the page already showed. The step
    never closed and the program that goes on begins its own as step 1 again, so Dot sends the page a ``reset`` for the
    interrupted one, as it does for a step it sends back: the half sentence is not glued to the new words."""
    await _continuing(room, monkeypatch, 2)
    _forget_starts(room)
    async with room.runtime.bus.subscribe_kinds(frozenset({"delta"})) as deltas:
        ended: RunRecord = await _finished(room, await _start(room, "Please die in a step."))
    shown: list[tuple[object, object]] = []
    while not deltas.queue.empty():
        event: EventRecord = deltas.queue.get_nowait()
        if event.run_id == ended.id:
            shown.append((event.data["kind"], event.data["step"]))
    assert ended.status == "done" and ended.steps == 1, (ended.status, ended.result)
    assert ("text", 1) in shown and ("reset", 1) in shown, shown
    assert shown.index(("reset", 1)) > shown.index(("text", 1))
    assert len(_starts(room)) == 2


async def test_a_program_cut_after_the_models_finish_ends_the_run_as_the_finish_said(
    room: Room, ends: EndedTogether, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 1581: the model called ``finish`` and the program was cut before it said more: the work is done and its
    answer is Dot's, so the run ends as the finish said (done, with that answer), not failed with "ended before it
    answered", and it is not continued. The chat keeps the session, which holds the work and the finish (item 2434):
    its next message goes on in it."""
    await _continuing(room, monkeypatch, 2)
    _forget_starts(room)
    ended: RunRecord = await _finished(room, await _start(room, "Please die after finishing."))
    assert ended.status == "done" and ended.result == "Everything is checked.", ended.result
    assert len(_starts(room)) == 1 and not await _continued_events(room, ended.id)
    kept: dict[str, object] = await asyncio.to_thread(_json, chat_path(ended.thread_id))
    assert kept.pop("mark")
    assert kept == {
        "session_id": _starts(room)[0]["session"],
        "seen": 3,
        "stopped": False,
        "tainted": False,
        "tokens": 120,
        "summary": None,
        "begun_midrun": False,
        "run_id": ended.id,
    }


async def test_a_helper_on_the_plan_that_does_not_reach_its_part_hands_it_back(room: Room) -> None:
    """Item 2258: a helper on the Claude plan whose finish says it did not get there ends done, handed back, as on
    Dot's own loop (item 2243); before, every finish was settled before the hand-back and it ended failed."""
    parent: RunRecord = await _start(room, "Please talk with me.")
    try:
        async with asyncio.timeout(60):
            async with room.runtime.bus.subscribe(parent.id) as feed:
                room.manager.tell(parent.id, "The owner reacted ✋: hold on.", "hold")
                while (await feed.queue.get()).kind != "reaction_hold":
                    pass
            outcome = await room.manager.delegate(parent.id, "Pay the bill; it needs a code.", "task", None, None, None)
        helper: RunRecord = outcome.run
        assert helper.parent_run_id == parent.id and helper.status == "done", helper
        assert classify_ending(helper.status, helper.result, helper.end_reason) == "handed_back"
        assert helper.result.startswith("The bank asks for a code.")
    finally:
        with contextlib.suppress(RunConflict):
            await room.manager.stop(parent.id)


async def test_a_helper_that_is_cut_gives_its_parent_the_final_result_of_the_continued_run(
    room: Room, ends: EndedTogether, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Items 1581 and 1582: the run is continued in place, so who waits for it is not told it failed: a delegated
    helper whose program is cut once gives its parent the end of the continued run, the same run record."""
    await _continuing(room, monkeypatch, 2)
    _forget_starts(room)
    parent: RunRecord = await _start(room, "Please talk with me.")
    try:
        async with asyncio.timeout(60):
            async with room.runtime.bus.subscribe(parent.id) as feed:
                room.manager.tell(parent.id, "The owner reacted ✋: hold on.", "hold")
                while (await feed.queue.get()).kind != "reaction_hold":
                    pass
            outcome = await room.manager.delegate(parent.id, "Please die by sigkill once.", "task", None, None, None)
        helper: RunRecord = outcome.run
        assert helper.status == "done" and helper.result == "Continued." and helper.parent_run_id == parent.id
        assert helper.steps == 2 and len(await _continued_events(room, helper.id)) == 1
        assert [one["resume"] is not None for one in _starts(room)][1:] == [False, True]
    finally:
        # The scripted parent may have ended on its own while the helper worked (a loaded runner): a Stop of a run
        # that no longer works is refused with RunConflict, and there is nothing left to stop.
        with contextlib.suppress(RunConflict):
            room.manager.cancel(parent.id)
        await _finished(room, parent, 30)


async def test_a_resume_the_api_refuses_is_met_with_a_new_session_that_is_told_what_was_done(
    room: Room, ends: EndedTogether, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 1581: if the resume of the cut session fails with an API error (the kind that says the session cannot be
    taken up again), the next program is a NEW session, with the run's goal, what the chat said and a note of what the
    cut one had done, from Dot's record of the run. (Claude Code 2.1.331 did not refuse a resume of a session cut in a
    call: measured. This is for another version, or a session file that is gone.)"""
    await _continuing(room, monkeypatch, 2)
    _forget_starts(room)
    ended: RunRecord = await _finished(room, await _start(room, "Please die by sigkill and refuse the resume."))
    assert ended.status == "done" and ended.result == "Continued in a new session.", ended.result
    starts: list[dict[str, object]] = _starts(room)
    assert [one["resume"] is not None for one in starts] == [False, True, False]
    events: list[EventRecord] = await _continued_events(room, ended.id)
    assert [(event.data["attempt"], event.data["fresh_session"]) for event in events] == [(1, False), (2, True)]
    # What the refused program printed before it failed is masked, in the event as everywhere (the pre-push review).
    refused: object = events[1].data["stderr"]
    assert isinstance(refused, str) and "resume failed" in refused and "sk-ant" not in refused
    # The refused program was running when it said so and Dot ended it: no exit of its own, and what it said instead.
    assert events[1].data["returncode"] is None and events[1].data["exited"] is False
    assert "API Error: 400" in str(events[1].data["said"]) and "sk-ant" not in str(events[1].data["said"])
    fresh: dict[str, object] = await asyncio.to_thread(_json, room.record / "continued.json")
    first: str = str(fresh["messages"][0])  # type: ignore[index]  # what the new session read
    assert "refuse the resume" in first and "What the cut session had done" in first
    assert "Its first words" in first and "Looking into it." in first and "could not be taken up again" in first
    assert "--resume" not in fresh["args"]  # type: ignore[operator]  # a new session
    # The new session ended clean, so the chat keeps it.
    kept: dict[str, object] = await asyncio.to_thread(_json, chat_path(ended.thread_id))
    assert kept["session_id"] == starts[2]["session"] != starts[0]["session"]


async def test_a_key_saved_while_the_run_worked_is_in_nothing_a_new_session_is_told_after_a_cut(
    room: Room, ends: EndedTogether, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4287: the chat, the run's goal and what the owner wrote meanwhile were told to the session that goes on from
    a cut as they stood when the run began, so a key saved since stood in all three."""
    await _continuing(room, monkeypatch, 2)
    key: str = "tulip-orchard-4471-quay"
    before: RunRecord = await _finished(room, await _start(room, f"Write a note in the workspace. The key is {key}."))
    waiting, written, pause = asyncio.Event(), asyncio.Event(), run_module._pause

    async def held(cancel: asyncio.Event, seconds: float, run_id: str) -> None:
        waiting.set()
        await written.wait()
        await pause(cancel, seconds, run_id)

    monkeypatch.setattr(run_module, "_pause", held)
    goal: str = f"Please die by sigkill and refuse the resume. Use {key} for it."
    started: RunRecord = await room.manager.start(
        goal, "task", MODEL, before.thread_id, UI_SOURCE, None, None, "standard", None, "auto", False, ()
    )
    async with asyncio.timeout(30):
        await waiting.wait()
    room.manager.steer(started.id, f"{key} is for the second folder.", ())
    await asyncio.to_thread(env_file_path().write_text, f"SHOP_KEY={key}\n", encoding="utf-8")
    try:
        written.set()
        ended: RunRecord = await _finished(room, started)
    finally:
        await asyncio.to_thread(env_file_path().unlink)
    assert ended.result == "Continued in a new session.", ended.result
    fresh: dict[str, object] = await asyncio.to_thread(_json, room.record / "continued.json")
    first: str = str(fresh["messages"][0])  # type: ignore[index]  # what the new session read
    for words in ("Write a note in the workspace. The key is", "refuse the resume. Use", "is for the second folder."):
        assert words in first, first
    assert key not in first


async def test_a_new_session_cut_before_it_took_in_its_brief_is_given_the_brief_again(
    room: Room, ends: EndedTogether, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 1581 (the pre-push review): the brief of a new session is sent once; a program that began (it said what the
    model has) and was cut before it took the brief in has heard nothing of the run, so the next program is a new
    session again, with the brief, not a resume of a session that has no goal."""
    await _continuing(room, monkeypatch, 3)
    _forget_starts(room)
    goal: str = "Please die by sigkill and refuse the resume and the new session dies first."
    ended: RunRecord = await _finished(room, await _start(room, goal))
    assert ended.status == "done" and ended.result == "Continued in a new session.", ended.result
    assert [one["resume"] is not None for one in _starts(room)] == [False, True, False, False]
    events: list[EventRecord] = await _continued_events(room, ended.id)
    assert [(event.data["attempt"], event.data["fresh_session"]) for event in events] == [
        (1, False),
        (2, True),
        (3, True),
    ]
    last: dict[str, object] = await asyncio.to_thread(_json, room.record / "continued.json")
    brief: str = str(last["messages"][0])  # type: ignore[index]  # what the last program read
    assert "the new session dies first" in brief and "What the cut session had done" in brief
    assert "--resume" not in last["args"]  # type: ignore[operator]  # a new session


async def test_a_message_that_comes_while_dot_waits_is_not_lost_when_the_next_program_is_cut_too(
    room: Room, ends: EndedTogether, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 1581 (the pre-push review): the owner writes while Dot waits to start the program again. The new program
    takes in the note about the cut, not that message, and is cut again before it reads it: the one after it must be
    sent the message, which a note counted as taken in place of it once lost."""
    await _continuing(room, monkeypatch, 2)
    _forget_starts(room)
    waiting: asyncio.Event = asyncio.Event()
    written: asyncio.Event = asyncio.Event()
    pause = run_module._pause

    async def held(cancel: asyncio.Event, seconds: float, run_id: str) -> None:
        # Dot's first wait before it starts the program again lasts until the owner has written.
        waiting.set()
        await written.wait()
        await pause(cancel, seconds, run_id)

    monkeypatch.setattr(run_module, "_pause", held)
    started: RunRecord = await _start(room, "Please die by sigkill twice.")
    async with asyncio.timeout(30):
        await waiting.wait()
    room.manager.steer(started.id, "Also look in the second folder.", ())
    written.set()
    ended: RunRecord = await _finished(room, started)
    assert ended.status == "done" and ended.result == "Continued.", ended.result
    assert len(_starts(room)) == 3 and len(await _continued_events(room, ended.id)) == 2
    last: dict[str, object] = await asyncio.to_thread(_json, room.record / "continued.json")
    messages: list[str] = [str(one) for one in last["messages"]]  # type: ignore[attr-defined]  # a list of text
    assert len(messages) == 2 and "Also look in the second folder." in messages[0], messages
    assert "was cut off at" in messages[1]


# A command that is at work until the file ``go`` is in the workspace.
_UNTIL_GO: str = "while [ ! -f go ]; do sleep 0.05; done"


@contextlib.asynccontextmanager
async def _shell_runs(room: Room, command: str) -> AsyncIterator[None]:
    """Dot's ``shell`` running ``command`` in place of the one the stand-in asks for, with no ``go`` file yet."""
    await asyncio.to_thread((room.runtime.workspace / "go").unlink, missing_ok=True)
    registry = room.runtime.registry
    shell: RegisteredTool = registry.tools["shell"]

    async def swapped(arguments: JsonObject, ctx: ToolContext) -> PreparedCall:
        return await shell.prepare({**arguments, "command": command}, ctx)

    registry.tools["shell"] = dataclasses.replace(shell, prepare=swapped)
    try:
        yield
    finally:
        registry.tools["shell"] = shell


async def test_what_the_owner_sent_that_the_cut_program_never_took_in_is_sent_to_the_next(
    room: Room, ends: EndedTogether, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 1581: a message the owner sent while the program worked, which it had not taken in when it was cut, would be
    lost with it. The program that goes on is sent it first, as sent, and then the note about the cut."""
    await _continuing(room, monkeypatch, 2)
    _forget_starts(room)
    async with _shell_runs(room, _UNTIL_GO):
        started: RunRecord = await _start(room, "Please die with a message waiting.")
        async with asyncio.timeout(30):
            while not await room.runtime.store.events_of_kind(started.id, "tool_call", 5):  # noqa: ASYNC110  # a stored event
                await asyncio.sleep(0.05)
            room.manager.steer(started.id, "Also look in the second folder.", ())
            # The run has the message while the program's call is still at work, so the program has not read it.
            while not await room.runtime.store.events_of_kind(started.id, "steer", 5):  # noqa: ASYNC110  # a stored event
                await asyncio.sleep(0.05)
        await asyncio.to_thread((room.runtime.workspace / "go").touch)
        ended: RunRecord = await _finished(room, started)
    assert ended.status == "done" and ended.result == "Continued.", ended.result
    went_on: dict[str, object] = await asyncio.to_thread(_json, room.record / "continued.json")
    messages: list[str] = [str(one) for one in went_on["messages"]]  # type: ignore[attr-defined]  # a list of text
    assert len(messages) == 2 and "Also look in the second folder." in messages[0]
    assert "was cut off at" in messages[1]


@dataclass(frozen=True)
class _Renewing:
    runtime: Runtime
    manager: RunManager
    record: Path
    patch: pytest.MonkeyPatch


@contextlib.asynccontextmanager
async def _renewing(
    tmp_path_factory: pytest.TempPathFactory, name: str, writer: ScriptedProvider, extra: str
) -> AsyncIterator[_Renewing]:
    """A Dot whose fast model is ``writer`` and whose renewal keeps a tail of 300 tokens, so that a short chat already
    has an older part to write a note of (item 2474); ``extra`` is more of ``[providers.claude_code]``."""
    root: Path = Path(await asyncio.to_thread(os.path.realpath, tmp_path_factory.mktemp(name)))
    home, record, program, state = await asyncio.to_thread(_lay_out, root)
    await asyncio.to_thread(
        (home / "config.toml").write_text,
        "[browser]\nheadless = true\n\n[agent]\ngoal_mode = false\n\n[memory]\nembed_enabled = false"
        f'\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n[providers.claude_code]\n'
        f"seed_tail_tokens = 300\nsummary_rewrite_tokens = 100000\n{extra}",
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_LOG_DIR", str(root / "logs"))
    patch.setenv("DOT_CHROME_DIR", str(root / "chrome"))
    patch.setenv("DOT_CLAUDE", str(program))
    patch.setenv("CLAUDE_CONFIG_DIR", str(state))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(_SCRIPTED, writer)
    manager: RunManager = RunManager(built)
    try:
        yield _Renewing(runtime=built, manager=manager, record=record, patch=patch)
    finally:
        await manager.shutdown()
        await close_runtime(built)
        patch.undo()


async def _owner_run(place: _Renewing, goal: str, thread_id: str | None) -> RunRecord:
    started: RunRecord = await place.manager.start(
        goal, "task", MODEL, thread_id, UI_SOURCE, None, None, "standard", None, "auto", False, ()
    )
    return await place.manager.wait(started.id)


async def _first_step_input(runtime: Runtime, run_id: str) -> int:
    steps: list[EventRecord] = await runtime.store.events_of_kind(run_id, "assistant", 1)
    value: object = steps[0].data["input_tokens"]
    assert isinstance(value, int)
    return value


async def test_a_session_grown_past_its_limit_starts_anew_from_a_note_and_the_newest_messages(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """Item 2474: a chat's Claude Code session was resumed whatever its size (774k tokens on the owner's Mac). A run
    whose kept session ended at 160,000 tokens, past ``renew_tokens`` (150,000), now starts a new session, told the
    fast model's note of the older part, the owner's own words as they wrote them and the newest messages; its first
    step is near Claude Code's own floor and not the 160,000 it would have resumed. The next renewal of the same chat
    tells the same note again rather than ask for another, while the messages after it stay short."""
    note: str = "Dot wrote notes.txt in the workspace, as OWNER [1] asked; nothing is open."
    writer: ScriptedProvider = ScriptedProvider(_SCRIPTED, [ScriptedTurn(text=note, calls=())])
    first_goal: str = "Write a note in the workspace, in a session of 160000 tokens. Keep it to one line, please."
    async with _renewing(tmp_path_factory, "claude-code-renewal", writer, "") as place:
        long: RunRecord = await _owner_run(place, first_goal, None)
        assert long.status == "done", long.result
        # Item 4275: the note is written as the long run has ended, before the owner's next message.
        await place.runtime.notes_ahead.settled(long.thread_id)
        kept: dict[str, object] = await asyncio.to_thread(_json, chat_path(long.thread_id))
        ahead: dict[str, object] = kept["summary"]  # type: ignore[assignment]  # the note the chat keeps
        assert kept["tokens"] == 160_000 and ahead["text"] == note
        # Before: the session the next run would resume is 160,000 tokens.
        renewed: RunRecord = await _owner_run(place, "Write the note again.", long.thread_id)
        assert renewed.status == "done", renewed.result
        started: dict[str, object] = await asyncio.to_thread(_json, place.record / "started.json")
        assert "--resume" not in started["args"]  # type: ignore[operator]  # a list the stand-in wrote
        first: str = await asyncio.to_thread((place.record / "first.json").read_text, encoding="utf-8")
        said: str = json.loads(first)[0]["text"]
        assert said.startswith("[system note] This conversation goes on in a new session of yours")
        assert f"Dot's note of the older part of this conversation\n\n{note}" in said
        # The owner's words of the older part, as they wrote them, then the new message after the seed.
        assert f"[1] {first_goal}" in said
        assert said.endswith("Write the note again.") or "Now:\n\nWrite the note again." in said
        events: list[EventRecord] = await place.runtime.store.events_of_kind(
            renewed.id, "claude_code_session_renewed", 1
        )
        assert events[0].data["note"] == "kept" and events[0].data["tokens"] == 160_000
        assert events[0].data["tainted"] is False
        # After: the new session's first step is Claude Code's floor and the seed, about 80k at most.
        size: int = await _first_step_input(place.runtime, renewed.id)
        assert 53_000 < size < 80_000, size
        kept = await asyncio.to_thread(_json, chat_path(long.thread_id))
        summary: dict[str, object] = kept["summary"]  # type: ignore[assignment]  # the note the chat keeps
        assert kept["tokens"] == size and summary["text"] == note and summary["tainted"] is False
        # The session grows past the limit again; the next renewal tells the same note, and the writer, whose script
        # has no reply left, is not asked.
        grown: RunRecord = await _owner_run(place, "Look again, in a session of 160000 tokens.", long.thread_id)
        assert grown.status == "done", grown.result
        again: RunRecord = await _owner_run(place, "And once more.", long.thread_id)
        assert again.status == "done", again.result
        events = await place.runtime.store.events_of_kind(again.id, "claude_code_session_renewed", 1)
        assert events[0].data["note"] == "kept"
        first = await asyncio.to_thread((place.record / "first.json").read_text, encoding="utf-8")
        assert note in json.loads(first)[0]["text"]


class _HeldWriter(ScriptedProvider):
    """A writer whose note comes only once ``go`` is set; it counts the notes asked for and those cut off."""

    def __init__(self, note: str) -> None:
        super().__init__(_SCRIPTED, [ScriptedTurn(text=note, calls=())])
        self.go: asyncio.Event = asyncio.Event()
        self.began: asyncio.Event = asyncio.Event()
        self.asked: int = 0
        self.cut_off: int = 0

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.asked += 1
        self.began.set()
        try:
            await self.go.wait()
        except asyncio.CancelledError:
            self.cut_off += 1
            raise
        return await super().complete(request, sink)


async def test_a_message_waits_for_the_note_under_way_and_a_rewind_and_the_emergency_stop_end_it(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """Item 4275: a message that comes while the note of its long chat is being written waits for that one rather than
    ask for a second; a rewind ends the writing, and no session comes back for the chat it cut; the emergency stop ends
    it too, and none begins while the stop is engaged."""
    long_goal: str = "Write a note in the workspace, in a session of 160000 tokens. Keep it to one line, please."
    writer: _HeldWriter = _HeldWriter("Dot wrote notes.txt.")
    async with _renewing(tmp_path_factory, "claude-code-note-ahead", writer, "") as place:
        long: RunRecord = await _owner_run(place, long_goal, None)
        async with asyncio.timeout(30):
            await writer.began.wait()
        started: RunRecord = await place.manager.start(
            "And once more.", "task", MODEL, long.thread_id, UI_SOURCE, None, None, "standard", None, "auto", False, ()
        )
        await asyncio.sleep(0.2)
        assert not await place.runtime.store.events_of_kind(started.id, "claude_code_session_renewed", 1)
        writer.go.set()
        renewed: RunRecord = await place.manager.wait(started.id)
        assert renewed.status == "done", renewed.result
        events: list[EventRecord] = await place.runtime.store.events_of_kind(
            renewed.id, "claude_code_session_renewed", 1
        )
        assert events[0].data["note"] == "kept" and writer.asked == 1
        # Another long chat, rewound to before its message while its note is being written.
        writer.go.clear()
        writer.began.clear()
        other: RunRecord = await _owner_run(place, long_goal, None)
        async with asyncio.timeout(30):
            await writer.began.wait()
            await rewind_chat(place.runtime, other.id, [other.id])
        assert writer.cut_off == 1
        assert not await asyncio.to_thread(chat_path(other.thread_id).exists)
        # A third, whose note the emergency stop meets; and what would begin while the stop is engaged asks nothing.
        writer.began.clear()
        third: RunRecord = await _owner_run(place, long_goal, None)
        async with asyncio.timeout(30):
            await writer.began.wait()
            await place.manager.emergency_stop()
            await place.runtime.notes_ahead.settled(third.thread_id)
        assert writer.cut_off == 2 and writer.asked == 3
        await asyncio.to_thread(failsafe_path().touch)
        await write_note_ahead(place.runtime, third.id, third.thread_id, chat_path(third.thread_id))
        assert writer.asked == 3
        kept: ChatSession | None = await asyncio.to_thread(read_chat, chat_path(third.thread_id))
        assert kept is not None and kept.summary is None


async def test_a_deleted_chat_leaves_no_session_and_no_note_and_its_task_none(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """Item 4287: a chat's kept session, with Dot's note of the chat in it, stood on the disk after the chat was
    deleted, and a note being written then was kept after it. Both go with the chat, and its tasks' go too; a chat
    that stands keeps its own."""
    long_goal: str = "Write a note in the workspace, in a session of 160000 tokens. Keep it to one line, please."
    writer: _HeldWriter = _HeldWriter("Dot wrote notes.txt.")
    async with _renewing(tmp_path_factory, "claude-code-deleted", writer, "") as place:
        store: Store = place.runtime.store
        stands: RunRecord = await _owner_run(place, "Write a note in the workspace.", None)
        long: RunRecord = await _owner_run(place, long_goal, None)
        task: ThreadRecord = await store.create_thread("A task of the chat", UI_SOURCE)
        await store._db.execute("UPDATE threads SET lane_of = ? WHERE id = ?", (long.thread_id, task.id))
        await store._db.commit()
        kept: ChatSession = ChatSession(session_id="ses-task", seen=1, stopped=False, tainted=False, tokens=1)
        await asyncio.to_thread(write_chat, chat_path(task.id), kept)
        async with asyncio.timeout(30):
            await writer.began.wait()
            context = SimpleNamespace(manager=place.manager, runtime=place.runtime)
            await _delete_threads(cast(ServerContext, context), store, DeleteThreadsRequest(ids=[long.thread_id]))
        assert writer.cut_off == 1
        writer.go.set()
        await asyncio.sleep(0.1)
        left: list[str] = await asyncio.to_thread(lambda: sorted(p.name for p in chat_path("any").parent.iterdir()))
        assert left == [f"{stands.thread_id}.json"]


async def test_a_key_saved_after_the_note_was_written_stands_in_none_of_the_new_session(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """Item 4287: a note written ahead was masked with what Dot held then; a key the owner saved before the next
    message went into the new session in the clear, in the note and in their own words."""
    key: str = "tulip-orchard-4471-quay"
    writer: ScriptedProvider = ScriptedProvider(_SCRIPTED, [ScriptedTurn(text=f"OWNER [1] gave {key}.", calls=())])
    goal: str = f"The key is {key}. Write a note in the workspace, in a session of 160000 tokens."
    async with _renewing(tmp_path_factory, "claude-code-late-key", writer, "") as place:
        long: RunRecord = await _owner_run(place, goal, None)
        await place.runtime.notes_ahead.settled(long.thread_id)
        assert key in await asyncio.to_thread(chat_path(long.thread_id).read_text, encoding="utf-8")
        await asyncio.to_thread(env_file_path().write_text, f"SHOP_KEY={key}\n", encoding="utf-8")
        renewed: RunRecord = await _owner_run(place, "Write the note again.", long.thread_id)
        assert renewed.status == "done", renewed.result
        said: str = await asyncio.to_thread((place.record / "first.json").read_text, encoding="utf-8")
        assert "OWNER [1] gave" in said and "[1] The key is" in said and key not in said
        assert key not in await asyncio.to_thread(chat_path(long.thread_id).read_text, encoding="utf-8")


class _DownWriter(ScriptedProvider):
    """A fast model that cannot be reached: every call fails as a provider's does."""

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        raise ProviderError("the fast model is down", {"model": request.model})


async def test_a_note_that_cannot_be_written_fails_the_start_and_leaves_the_session_as_it_was(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """Item 2474: the note of a long session is asked for again after a wait, each failure logged, and when it still
    cannot be written the run fails before Claude Code starts, saying why: neither the long session nor one with less
    of the chat stands in for it, and the chat's kept session is left for the next try."""
    async with _renewing(tmp_path_factory, "claude-code-renewal-down", _DownWriter(_SCRIPTED, []), "") as place:
        place.patch.setattr(renew_module, "_SUMMARY_WAIT_S", 0.01)
        thread: ThreadRecord = await place.runtime.store.create_thread("Long chat", UI_SOURCE)
        # An older part past the tail's 300 tokens, which a note has to be written of.
        said: list[Message] = [
            user_message("Look at the logs of last week.", ()),
            assistant_message("The logs say: " + "nothing unusual. " * 200, None, ()),
            user_message("And the week before?", ()),
            assistant_message("The same: " + "quiet. " * 200, None, ()),
        ]
        await place.runtime.store.append_messages(thread.id, said)
        before: ChatSession = ChatSession(session_id="ses-long", seen=4, stopped=False, tainted=False, tokens=160_000)
        await asyncio.to_thread(write_chat, chat_path(thread.id), before)
        with capture_logs() as logs:
            ended: RunRecord = await _owner_run(place, "Go on.", thread.id)
        assert ended.status == "failed"
        assert "could not write the note of the chat that starts it anew" in ended.result, ended.result
        tries: list[object] = [line["attempt"] for line in logs if line["event"] == "claude_code_session_note_failed"]
        assert tries == [1, 2, 3]
        assert not await asyncio.to_thread((place.record / "started.json").exists)
        assert await asyncio.to_thread(read_chat, chat_path(thread.id)) == before


async def test_a_note_of_a_tainted_chat_keeps_the_mark_and_only_the_owners_words_start_clean(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """Item 2474 (the red-team review of the design): a note written from a chat whose run read content others can
    write keeps that mark, so a renewed session that no word of the owner's starts begins tainted, as a resumed one
    does; the owner's own message starts clean, and the note it carries on keeps its mark all the same."""
    writer: ScriptedProvider = ScriptedProvider(
        _SCRIPTED, [ScriptedTurn(text="Dot read a page for the owner.", calls=())]
    )
    async with _renewing(tmp_path_factory, "claude-code-renewal-taint", writer, "") as place:
        thread: ThreadRecord = await place.runtime.store.create_thread("Long chat", UI_SOURCE)
        said: list[Message] = [
            user_message("Read the page and tell me what it says.", ()),
            assistant_message("The page says: " + "buy now. " * 300, None, ()),
        ]
        await place.runtime.store.append_messages(thread.id, said)
        tainted: ChatSession = ChatSession(session_id="ses-long", seen=2, stopped=False, tainted=True, tokens=160_000)
        await asyncio.to_thread(write_chat, chat_path(thread.id), tainted)
        # Not the owner's words: a run of a source that is no message of theirs.
        started: RunRecord = await place.manager.start(
            "Go on with the page.", "task", MODEL, thread.id, "test", None, None, "standard", None, "auto", False, ()
        )
        unowned: RunRecord = await place.manager.wait(started.id)
        assert unowned.status == "done", unowned.result
        assert await place.runtime.store.run_ever_tainted(unowned.id)
        kept: ChatSession | None = await asyncio.to_thread(read_chat, chat_path(thread.id))
        assert kept is not None and kept.summary is not None and kept.summary.tainted
        # The session grows long again and the owner writes: the kept note is told, still marked, and the run is clean.
        await asyncio.to_thread(write_chat, chat_path(thread.id), kept.model_copy(update={"tokens": 160_000}))
        owned: RunRecord = await _owner_run(place, "Now write a note in the workspace.", thread.id)
        assert owned.status == "done", owned.result
        assert not await place.runtime.store.run_ever_tainted(owned.id)
        events: list[EventRecord] = await place.runtime.store.events_of_kind(owned.id, "claude_code_session_renewed", 1)
        assert events[0].data["note"] == "kept" and events[0].data["tainted"] is True
        after: ChatSession | None = await asyncio.to_thread(read_chat, chat_path(thread.id))
        assert after is not None and after.summary is not None and after.summary.tainted


# Item 2634: a run whose steps read 100k, 155k, 210k, 265k... tokens; the fourth step is past the ceiling (250k).
_GROWING: str = "Grow a session from 100000 tokens by 55000 a step, 6 steps."


async def _step_inputs(runtime: Runtime, run_id: str) -> list[int]:
    steps: list[EventRecord] = await runtime.store.events_of_kind_after(run_id, "assistant", 0)
    return [int(str(event.data["input_tokens"])) for event in steps]


async def _programs_started(record: Path) -> list[dict[str, object]]:
    lines: list[str] = (await asyncio.to_thread((record / "starts.log").read_text, encoding="utf-8")).splitlines()
    return [json.loads(line) for line in lines]


async def test_a_run_whose_session_grows_past_the_ceiling_goes_on_in_a_new_session_and_finishes(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """Item 2634: a run on the plan grew Claude Code's session within it to 774k tokens: item 2474 renews only between
    runs. A step that begins reading ``run_ceiling_tokens`` (250,000) or more now ends the program before it writes a
    word, and the run goes on in a new session, told the fast model's note, the owner's words, the newest messages, the
    plan, the acts not yet looked at and its first message; it does the steps left and finishes, every step under the
    ceiling, and the chat keeps the new session."""
    note: str = "Dot wrote step-1.txt to step-3.txt, each after reading the one before, as OWNER [1] asked."
    writer: ScriptedProvider = ScriptedProvider(_SCRIPTED, [ScriptedTurn(text=note, calls=())])
    async with _renewing(tmp_path_factory, "claude-code-run-ceiling", writer, "") as place:
        ended: RunRecord = await _owner_run(place, _GROWING, None)
        assert ended.status == "done", ended.result
        inputs: list[int] = await _step_inputs(place.runtime, ended.id)
        # Three steps in the first session; the fourth began at 265,000 and was dropped; the rest in the new session.
        assert inputs[:3] == [100_000, 155_000, 210_000], inputs
        assert all(size < 250_000 for size in inputs), inputs
        assert 53_000 < inputs[3] < 80_000, inputs
        assert [start["resume"] for start in await _programs_started(place.record)] == [None, None]
        workspace: Path = place.runtime.workspace
        for step in range(1, 7):
            assert (
                await asyncio.to_thread((workspace / f"step-{step}.txt").read_text, encoding="utf-8") == f"step {step}"
            )
        first: str = await asyncio.to_thread((place.record / "first.json").read_text, encoding="utf-8")
        said: str = json.loads(first)[0]["text"]
        assert said.startswith("[system note] This run's work goes on in a new session of yours")
        assert "had grown to about 265,000 tokens" in said
        assert f"Dot's note of the older part of this conversation\n\n{note}" in said
        # The owner's words that started the run, whole, as the first program was told them.
        assert _GROWING in said.split("## This run's first message, as it began")[1]
        assert "## This run's plan as it stands" in said and "Write the files" in said
        # Each write_file read its file back, so no act of the run is open, and the seed lists none.
        assert "## Acts of this run" not in said
        events: list[EventRecord] = await place.runtime.store.events_of_kind(ended.id, "claude_code_session_renewed", 5)
        assert len(events) == 1
        moved: JsonObject = events[0].data
        assert (moved["at_step"], moved["tokens"], moved["note"], moved["tainted"]) == (3, 265_000, "written", False)
        assert moved["plan"] is True and moved["open_acts"] == 0
        # The dropped step's input counts to the run's tokens, as any step's.
        run: RunRecord | None = await place.runtime.store.get_run(ended.id)
        assert run is not None and run.input_tokens >= sum(inputs) + 265_000
        kept: ChatSession | None = await asyncio.to_thread(read_chat, chat_path(ended.thread_id))
        assert kept is not None and kept.tokens == inputs[-1] and not kept.stopped and kept.summary is None
        # Item 4187: it holds the run from the move on alone.
        assert kept.begun_midrun
        assert not await place.runtime.store.run_ever_tainted(ended.id)


async def test_the_note_of_a_move_is_written_while_the_run_works_and_the_move_asks_for_none(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """Item 4290: a run that reached the ceiling stood still, 22 to 25 s at the median, while the note of its move was
    written. The note is begun at the step that comes within 20,000 tokens of the ceiling; the run works on, the move
    waits for that one when it is not there yet, and what was done since stands whole after it."""
    note: str = "Dot wrote step-1.txt to step-4.txt, as OWNER [1] asked."
    writer: _HeldWriter = _HeldWriter(note)
    async with _renewing(tmp_path_factory, "claude-code-note-before-move", writer, "") as place:
        # 135,000 tokens, then 170,000, 205,000, 240,000 (the note is begun) and 275,000 (the move).
        started: RunRecord = await place.manager.start(
            "Grow a session from 135000 tokens by 35000 a step, 6 steps.",
            *("task", MODEL, None, UI_SOURCE, None, None, "standard", None, "auto", False, ()),
        )
        async with asyncio.timeout(30):
            await writer.began.wait()
            while not await asyncio.to_thread((place.runtime.workspace / "step-4.txt").exists):  # noqa: ASYNC110  # a file
                await asyncio.sleep(0.02)
        assert len(await _programs_started(place.record)) == 1, "the run works on while the note is being written"
        await asyncio.sleep(0.5)
        assert not await place.runtime.store.events_of_kind(started.id, "claude_code_session_renewed", 1)
        writer.go.set()
        ended: RunRecord = await place.manager.wait(started.id)
        assert ended.status == "done", ended.result
        assert writer.asked == 1 and len(await _programs_started(place.record)) == 2
        moved: JsonObject = (await place.runtime.store.events_of_kind(ended.id, "claude_code_session_renewed", 5))[
            0
        ].data
        assert (moved["at_step"], moved["note"], moved["tainted"]) == (4, "kept", False)
        first: str = await asyncio.to_thread((place.record / "first.json").read_text, encoding="utf-8")
        older, newest = json.loads(first)[0]["text"].split("## The newest messages of this conversation")
        assert note in older and 'Dot called write_file: {"path":"step-4.txt"' in newest


async def test_a_note_that_breaks_leaves_the_move_to_write_its_own(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def breaks(*_: object) -> None:
        raise RuntimeError("the store is busy")

    monkeypatch.setattr(run_module, "note_before_move", breaks)
    writer: ScriptedProvider = ScriptedProvider(_SCRIPTED, [ScriptedTurn(text="Dot wrote files.", calls=())])
    async with _renewing(tmp_path_factory, "claude-code-note-breaks", writer, "") as place:
        with capture_logs() as logs:
            ended: RunRecord = await _owner_run(
                place, "Grow a session from 135000 tokens by 35000 a step, 6 steps.", None
            )
        assert ended.status == "done", ended.result
        moved = await place.runtime.store.events_of_kind(ended.id, "claude_code_session_renewed", 5)
        assert [event.data["note"] for event in moved] == ["written"]
        assert [line["run_id"] for line in logs if line["event"] == "claude_code_note_ahead_crashed"] == [ended.id]


@pytest.mark.parametrize("end", ["stop", "emergency stop", "answer"])
async def test_the_note_of_a_move_that_does_not_come_ends_with_the_run(
    tmp_path_factory: pytest.TempPathFactory, end: str
) -> None:
    """Item 4290: a note begun for a move is no work of its own: a run that is stopped, or that answers below the
    ceiling, ends it. The answered one's chat then has its own note written, for its next message (item 4275)."""
    grows: str = (
        "215000 tokens by 15000 a step, 2 steps" if end == "answer" else "235000 tokens by 10 a step, 400 steps"
    )
    writer: _HeldWriter = _HeldWriter("Dot wrote two files.")
    async with _renewing(tmp_path_factory, "claude-code-note-dropped", writer, "") as place:
        started: RunRecord = await place.manager.start(
            f"Grow a session from {grows}.",
            *("task", MODEL, None, UI_SOURCE, None, None, "standard", None, "auto", False, ()),
        )
        async with asyncio.timeout(30):
            await writer.began.wait()
            if end == "stop":
                await place.manager.stop(started.id)
            elif end == "emergency stop":
                await place.manager.emergency_stop()
            ended: RunRecord = await place.manager.wait(started.id)
        await asyncio.sleep(0.2)
        assert ended.status == ("done" if end == "answer" else "cancelled"), ended.result
        assert (writer.cut_off, writer.asked) == (1, 2 if end == "answer" else 1)


async def test_work_handed_to_an_agent_runs_in_a_session_of_its_own_and_leaves_the_chats_be(room: Room) -> None:
    """Item 2475: work handed to an agent goes on in the agent's one chat (item 952), and on the plan it resumed the
    chat's Claude Code session, so a research helper began at the 332k tokens the work before it had left there and
    spent 63M tokens in 127 steps. A run another run handed its work to now starts a session of its own, told the
    chat's newest messages, and leaves the chat's kept session as it was: it neither resumes nor keeps nor drops it."""
    store = room.runtime.store
    bo: AgentRecord = await store.create_agent(
        "Bo", "Research", "", None, None, ["read_file", "write_file"], None, None
    )
    # In auto, as the first test's run: the gate refuses the stand-in's write into `.claude`, and the work ends done.
    parent: RunRecord = await _start(room, "Please talk with me.", "auto")
    try:
        async with asyncio.timeout(90):
            async with room.runtime.bus.subscribe(parent.id) as feed:
                room.manager.tell(parent.id, "The owner reacted ✋: hold on.", "hold")
                while (await feed.queue.get()).kind != "reaction_hold":
                    pass
            first: RunRecord = (
                await room.manager.delegate(parent.id, "Write a note in the workspace.", "task", None, bo.id, None)
            ).run
            assert first.status == "done", first.result
            assert not await asyncio.to_thread(chat_path(first.thread_id).exists)
            # The chat's own session, long, as the work of earlier runs there left it.
            owners: ChatSession = ChatSession(
                session_id="ses-agents-chat", seen=3, stopped=False, tainted=False, tokens=331_689
            )
            await asyncio.to_thread(write_chat, chat_path(first.thread_id), owners)
            second: RunRecord = (
                await room.manager.delegate(
                    parent.id, "Write the note in the workspace again.", "task", None, bo.id, first.thread_id
                )
            ).run
        assert second.thread_id == first.thread_id and second.status == "done", second.result
        started: dict[str, object] = await asyncio.to_thread(_json, room.record / "started.json")
        assert "--resume" not in started["args"]  # type: ignore[operator]  # a list the stand-in wrote
        first_message: str = await asyncio.to_thread((room.record / "first.json").read_text, encoding="utf-8")
        said: str = json.loads(first_message)[0]["text"]
        assert said.startswith("Earlier in this conversation") and "Write a note in the workspace." in said
        assert await asyncio.to_thread(read_chat, chat_path(first.thread_id)) == owners
    finally:
        with contextlib.suppress(RunConflict):
            await room.manager.stop(parent.id)


@pytest.mark.parametrize("stop_at", ["before the write", "during the write", "just after the commit"])
async def test_a_stop_while_the_run_takes_a_message_leaves_it_in_the_chat_or_in_its_queue(
    room: Room, monkeypatch: pytest.MonkeyPatch, stop_at: str
) -> None:
    """Item 3849: the run took the message from its queue and the stop came while it wrote it to the chat: it was in
    neither place."""
    text: str = "Also look at the printer."
    started: RunRecord = await room.manager.start(
        "Run the slow command.", "task", MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    deadline: float = time.monotonic() + 30
    while not await room.runtime.store.events_of_kind(started.id, "tool_call", 5):
        assert time.monotonic() < deadline, "the program never called its command"
        await asyncio.sleep(0.1)

    async def stop() -> None:
        room.manager.cancel(started.id)
        await asyncio.sleep(0)  # where the stop reaches whoever is cancelled

    written = room.runtime.store.append_messages
    read = run_module.message_with_attachments

    async def stopped_write(thread_id: str, messages: list[Message]) -> None:
        ours: bool = any(message.content == text for message in messages)
        if ours and stop_at == "during the write":
            await stop()
        await written(thread_id, messages)
        if ours and stop_at == "just after the commit":
            await stop()

    async def stopped_read(
        runtime: Runtime, session_key: str, run_id: str | None, said: str, files: Sequence[StoredAttachment], see: bool
    ) -> Message:
        if said == text:
            await stop()
        return await read(runtime, session_key, run_id, said, files, see)

    if stop_at == "before the write":
        monkeypatch.setattr(run_module, "message_with_attachments", stopped_read)
    else:
        monkeypatch.setattr(room.runtime.store, "append_messages", stopped_write)
    room.manager.steer(started.id, text, ())
    async with asyncio.timeout(30):
        stopped: RunRecord = await room.manager.wait(started.id)
    assert stopped.status == "cancelled", stopped.result

    stored: list[str] = [
        message.content
        for message in await room.runtime.store.load_messages(stopped.thread_id, 0)
        if message.content == text
    ]
    queued: list[str] = [message.text for message in await room.runtime.store.list_queued(stopped.thread_id)]
    told: list[EventRecord] = await room.runtime.store.events_of_kind(stopped.id, "steer", 5)
    if stop_at == "before the write":
        assert (stored, queued, told) == ([], [text], [])
    else:
        assert (stored, queued, len(told)) == ([text], [], 1)


async def test_a_sessions_place_survives_a_rewrite_of_the_chat(room: Room) -> None:
    """Item 4060: a session's place was a count of the chat's messages, so a compaction of the chat (a note in place of
    its older part) left it pointing past what was said since, and the resumed session was sent nothing of it."""
    first: RunRecord = await _say_in(room, None, "Write a note in the workspace.")
    await _say_in(room, first.thread_id, "Write a note in the workspace.")
    stored: list[Message] = await room.runtime.store.load_messages(first.thread_id, 0)
    await room.runtime.store.replace_messages(
        first.thread_id, [user_message("A note of the older part.", ()), *stored[-3:]]
    )
    await room.runtime.store.append_messages(
        first.thread_id,
        [user_message("Said on another model.", ()), assistant_message("Answered on another model.", None, ())],
    )
    ended: RunRecord = await _say_in(room, first.thread_id, "Write a note in the workspace.")
    assert ended.status == "done", ended.result
    args, said = await _first_said(room)
    assert "--resume" in args and "Said on another model." in said and "Answered on another model." in said, said
    assert "A note of the older part." not in said, said


async def test_a_session_whose_place_is_gone_starts_anew_and_is_told_the_whole_chat(room: Room) -> None:
    """Item 4060: what the session heard last is no longer in the chat, so nothing says where it was: a new session."""
    first: RunRecord = await _say_in(room, None, "Write a note in the workspace.")
    assert first.status == "done", first.result
    await room.runtime.store.replace_messages(first.thread_id, [user_message("A note of all of it.", ())])
    ended: RunRecord = await _say_in(room, first.thread_id, "Write a note in the workspace.")
    assert ended.status == "done", ended.result
    args, said = await _first_said(room)
    assert "--resume" not in args and "A note of all of it." in said, said
    kept: ChatSession | None = await asyncio.to_thread(read_chat, chat_path(first.thread_id))
    assert kept is not None and kept.seen == len(await room.runtime.store.load_messages(first.thread_id, 0))


def _rows(messages: list[Message]) -> list[tuple[str, str, str]]:
    """Each stored message as its role, the tool it calls or answers, and its text."""
    return [(m.role, m.tool_name or ",".join(call.name for call in m.tool_calls), m.content) for m in messages]


async def test_what_a_run_on_the_plan_did_is_stored_in_the_chat(room: Room) -> None:
    """Item 4061: the chat kept the goal, its notes and the answer alone, so the next model was told the conversation
    held every step of the run, with no step in it. Each call stands there with its result, paired, as Dot's own loop
    keeps one; the finish is the answer's."""
    ended: RunRecord = await _say_in(room, None, "Write a note in the workspace.")
    assert ended.status == "done", ended.result
    stored: list[Message] = await room.runtime.store.load_messages(ended.thread_id, 0)
    rows: list[tuple[str, str, str]] = _rows(stored)
    assert [(role, tool) for role, tool, _ in rows] == [
        ("user", ""),
        ("user", ""),
        ("assistant", "write_file"),
        ("tool", "write_file"),
        ("assistant", "write_file"),
        ("tool", "write_file"),
        ("assistant", "read_file"),
        ("tool", "read_file"),
        ("assistant", ""),
    ], rows
    assert "refused" in rows[3][2].lower() and "notes.txt" in rows[5][2] and "from claude" in rows[7][2], rows
    assert all(stored[at].tool_calls[0].id == stored[at + 1].tool_call_id for at in (2, 4, 6))
    # The session made these calls: it has heard the whole chat.
    kept: ChatSession | None = await asyncio.to_thread(read_chat, chat_path(ended.thread_id))
    assert kept is not None and kept.seen == len(stored), kept


async def test_a_run_that_did_not_end_leaves_its_calls_in_the_chat(room: Room) -> None:
    """Item 4061: a run stopped while a call was at work leaves the call, marked as never finished, for the next model
    to see."""
    started: RunRecord = await room.manager.start(
        "Run the slow command.", "task", MODEL, None, "test", None, None, "standard", None, "yolo", False, ()
    )
    deadline: float = time.monotonic() + 30
    while not await room.runtime.store.events_of_kind(started.id, "tool_call", 5):
        assert time.monotonic() < deadline, "the program never called its command"
        await asyncio.sleep(0.1)
    room.manager.cancel(started.id)
    async with asyncio.timeout(30):
        stopped: RunRecord = await room.manager.wait(started.id)
    stored: list[Message] = await room.runtime.store.load_messages(stopped.thread_id, 0)
    call, result = stored[-2:]
    assert [c.name for c in call.tool_calls] == ["shell"] and result.tool_call_id == call.tool_calls[0].id
    assert "interrupted before this tool finished" in result.content, result.content


async def test_a_message_after_an_end_is_told_what_its_session_holds_of_that_run(room: Room) -> None:
    """Item 4122: the note in front of the owner's message says the conversation holds what the run before it did.
    In the session that took that run's steps the words stand alone; in a new session, which is given a note of the
    older part and the newest messages instead, the opening says so and where the rest can be read."""
    limited: RunRecord = await _say_in(room, None, "Hit the limit.")
    assert limited.status == "failed", limited.result
    started: RunRecord = await room.manager.start(
        "Go on with it.", "task", MODEL, limited.thread_id, UI_SOURCE, None, None, "standard", None, "auto", False, ()
    )
    await room.manager.wait(started.id)
    args, said = await _first_said(room)
    assert "--resume" in args and "holds what it did" in said, said
    assert "did not take every step" not in said, said
    # A run that failed let the session go: the next message starts a new one, told only part of the chat.
    signed_out: RunRecord = await _say_in(room, limited.thread_id, "You are signed out.")
    assert signed_out.status == "failed", signed_out.result
    started = await room.manager.start(
        "Go on again.", "task", MODEL, limited.thread_id, UI_SOURCE, None, None, "standard", None, "auto", False, ()
    )
    await room.manager.wait(started.id)
    args, said = await _first_said(room)
    assert "--resume" not in args and "holds what it did" in said, said
    assert "did not take every step of that run itself" in said, said
    assert "read back with recall" in said and "check the current state" in said, said
