"""Item 1013's pure parts: the command a run on the owner's Claude plan starts ``claude`` with (every flag that keeps
the model to Dot's tools, the secret never among the arguments), its environment (no API key, none of Dot's or git's
variables, the updater and telemetry off), the 0600 file of the door's MCP config, and the reading of Claude Code's
stream-json output (an init line that lists anything but the door's tools is refused; the plan's window and a limit
error say when it resets; a turn's result)."""

import asyncio
import json
import stat
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest

from dotagent.agent.attachments import UserInput
from dotagent.agent.handover import STOPPED_NOTE, ChatSession, SessionSummary, after_stop, resumes_tainted
from dotagent.agent.limits import LimitReached, RunLimits
from dotagent.agent.loop import owners_words
from dotagent.agent.picks import owner_server_groups
from dotagent.agent.prompt import AgentBrief, team_sections
from dotagent.claude_code import stream
from dotagent.claude_code.ask import Answer, Question, reply_of
from dotagent.claude_code.models import (
    PlanModel,
    PlanModels,
    find_model,
    keep_models,
    model_labels,
    models_of_line,
)
from dotagent.claude_code.renew import Renewal, seeded, told
from dotagent.claude_code.run import (
    LOADED_TOOLS,
    LOOKED_UP_CORE,
    REVIEW_LOADED,
    _untouched_at_limit,
    answered_all,
    claude_argv,
    claude_env,
    door_specs,
    door_tool,
    dot_finish,
    dot_tool,
    ended_clean,
    fast_off_words,
    first_text,
    goal_asks_notification,
    kept_session,
    loaded_tools,
    mcp_config,
    missing_tools,
    opened_bounds,
    return_unread,
    run_effort,
    run_speed,
    seen_with_answer,
    starts_tainted,
    system_prompt,
    tools_needed,
    tools_not_given,
    tools_not_listed,
    write_mcp_config,
)
from dotagent.claude_code.session import window_refused
from dotagent.claude_code.stream import (
    MEASURED_BUILT_INS,
    SEARCH_TOOL,
    BlockBegan,
    CallAnswered,
    Delta,
    Init,
    LimitSeen,
    McpServer,
    Result,
    StepBegan,
    StepClosed,
    StepFinished,
    Taken,
    init_problem,
    limit_message,
    limit_resets,
    limit_said,
    listed_tools,
    read_line,
    user_line,
)
from dotagent.claude_code.versions import thinking_display
from dotagent.core.errors import (
    ClaudeCodeBroke,
    ClaudeCodeError,
    ClaudePlanLimitError,
    ProviderAuthError,
    ProviderRefusedError,
    ProviderTransportError,
    failure_kind,
)
from dotagent.llm.claude_code import model_info_of
from dotagent.llm.router import ModelRef, offers_fast_mode
from dotagent.llm.types import Effort, ImageData, Message, ToolSpec, user_message
from dotagent.opencode.bridge import Door, new_door
from dotagent.store.models import RunPicks, RunRecord
from dotagent.tools.base import ToolResult, ok
from dotagent.tools.groups import CORE_GROUP, group_of
from dotagent.tools.shell import build_shell_tool

DOOR: str = "dot_1a2b3c4d"
CONFIG: Path = Path("/private/dot/claude_code/runs/run-x/mcp.json")
PROMPT_FILE: Path = Path("/private/dot/claude_code/runs/run-x/prompt.md")


async def _run(call: object) -> ToolResult:
    return ok("")


def _door() -> Door:
    spec: ToolSpec = ToolSpec(name="notify", description="Tell the owner.", parameters={"type": "object"})
    return new_door("thread-1", (spec,), frozenset(), _run)


def _value(argv: tuple[str, ...], flag: str) -> str:
    assert argv.count(flag) == 1, flag
    return argv[argv.index(flag) + 1]


def test_the_command_keeps_the_model_to_the_doors_tools_and_holds_no_secret() -> None:
    door: Door = _door()
    argv: tuple[str, ...] = claude_argv(
        "/usr/local/bin/claude", "opus", "medium", "standard", (), PROMPT_FILE, CONFIG, door.name, None
    )
    assert argv[:2] == ("/usr/local/bin/claude", "-p")
    assert _value(argv, "--input-format") == "stream-json"
    assert _value(argv, "--output-format") == "stream-json"
    assert _value(argv, "--model") == "opus"
    # The prompt is in a 0600 file, never in the arguments, which ps shows (item 1691's pre-push review).
    assert _value(argv, "--append-system-prompt-file") == str(PROMPT_FILE)
    assert "--append-system-prompt" not in argv
    # No built-in tool at all, no settings file read, the door as the only MCP server and the only allowed tools.
    # Claude Code's search of the door's tools is its one tool of its own (item 1053).
    assert _value(argv, "--tools") == "ToolSearch"
    assert _value(argv, "--setting-sources") == ""
    assert _value(argv, "--mcp-config") == str(CONFIG)
    assert _value(argv, "--permission-mode") == "dontAsk"
    assert _value(argv, "--permission-prompts") == "none"
    assert _value(argv, "--allowedTools") == f"mcp__{door.name},ToolSearch"
    for flag in (
        "--include-partial-messages",
        "--replay-user-messages",
        "--verbose",
        "--strict-mcp-config",
        "--disable-slash-commands",
    ):
        assert argv.count(flag) == 1, flag
    for never in ("--dangerously-skip-permissions", "--plugin-dir", "--plugin-url", "--safe-mode", "--resume"):
        assert never not in argv
    assert not any(door.secret in arg for arg in argv)


def test_a_chat_with_a_session_resumes_it() -> None:
    argv: tuple[str, ...] = claude_argv(
        "claude", "sonnet", "medium", "standard", (), PROMPT_FILE, CONFIG, DOOR, "ses-1"
    )
    assert _value(argv, "--resume") == "ses-1"
    # The allowed tools stay the last words, so that nothing after them is read as one.
    assert argv[-2:] == ("--allowedTools", f"mcp__{DOOR},ToolSearch")


def test_the_environment_has_no_api_key_and_none_of_dots_or_gits_variables(tmp_path: Path) -> None:
    env: dict[str, str] = claude_env(
        {
            "HOME": "/Users/owner",
            "PATH": "/usr/bin:/bin",
            "ANTHROPIC_API_KEY": "sk-ant-1",
            "ANTHROPIC_BASE_URL": "https://proxy.example",
            "CLAUDE_CODE_USE_BEDROCK": "1",
            "GITHUB_TOKEN": "ghp_1",
            "DOT_HOME": "/Users/owner/.dot",
            "DOT_API_TOKEN": "t",
            "GIT_DIR": "/x",
            "CLAUDE_CONFIG_DIR": "/Users/owner/.claude-work",
        },
        tmp_path,
    )
    assert env["HOME"] == "/Users/owner" and env["PATH"] == "/usr/bin:/bin"
    assert env["CLAUDE_CONFIG_DIR"] == "/Users/owner/.claude-work"
    assert env["DISABLE_AUTOUPDATER"] == "1" and env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1"
    # A call of Dot's tool may wait a day for the owner (item 1076): Claude Code's own limit does not cut it short.
    assert env["MCP_TOOL_TIMEOUT"] == str(24 * 3600 * 1000)
    for gone in ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK", "GITHUB_TOKEN"):
        assert gone not in env
    assert not [name for name in env if name.startswith(("DOT_", "GIT_"))]


def test_the_doors_config_is_a_file_only_the_owner_reads(tmp_path: Path) -> None:
    door: Door = _door()
    path: Path = write_mcp_config(tmp_path, mcp_config(door, "http://127.0.0.1:5000/mcp"))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "mcpServers": {
            door.name: {
                "type": "http",
                "url": "http://127.0.0.1:5000/mcp",
                "headers": {"Authorization": f"Bearer {door.secret}"},
            }
        }
    }


def test_the_prompt_is_dots_own_followed_by_what_the_harness_changes() -> None:
    """Item 1691: a run on the plan was told 3.9 KB of its own instead of the prompt Dot's own loop builds (how to work,
    trust and safety, the plan, skills, what Dot learned). It is now that prompt whole, then the door and what this
    harness changes; the tools' names are Claude Code's to list (item 4392)."""
    prompt: str = system_prompt("DOT PROMPT", DOOR, ["notify", "shell"], Path("/w"))
    assert prompt.startswith("DOT PROMPT\n\n# This run's harness\n")
    assert f"MCP server {DOOR} (mcp__{DOOR}__<tool>). The definitions" in prompt
    assert "Dot's workspace, /w" in prompt and "Claude Code's own tools" in prompt


def test_the_prompt_tells_the_model_to_look_a_tool_up_before_it_calls_it() -> None:
    """Item 1201: only the door's tools' names are in the prompt (item 1053), and runs on the plan called
    ``browser_find`` and ``search_files`` with a ``query`` they had guessed, which neither takes, at 15 times the rate
    of Dot's own loop. The prompt says that a tool's parameters come from its look-up, and how to look it up."""
    prompt: str = system_prompt("", DOOR, ["browser_find"], Path("/w"))
    assert f"{SEARCH_TOOL} (select:mcp__{DOOR}__<tool>, several at once" in prompt
    assert "before your first call of it" in prompt and "never guess" in prompt


def test_the_tools_in_the_prompt_from_the_start_are_door_tools_the_shell_sends_the_model_to() -> None:
    """Item 1341: the shell's description sends the model to ``terminal_open`` and ``wait_until``, and it called them by
    their names alone, with no arguments or guessed ones; their definitions are in the prompt from the start."""
    shell: str = build_shell_tool().spec.description
    assert {"terminal_open", "wait_until"} <= LOADED_TOOLS
    assert all(name in shell for name in ("terminal_open", "wait_until"))
    assert all(door_tool(name, False) and door_tool(name, True) for name in LOADED_TOOLS)


def test_schedule_delete_is_in_the_prompt_from_the_start() -> None:
    """Item 2693: the prompt's schedules section sends the model to ``schedule_delete``, and on claude_code:sonnet it
    called it not looked up with ``id`` for its ``schedule_id`` (7 of 30 calls on the owner's Mac), each refused and
    sent again; its definition is in the prompt from the start."""
    assert "schedule_delete" in LOADED_TOOLS
    assert loaded_tools(["schedule_delete", "schedule_create", "schedule_change"], "ui") == {"schedule_delete"}


def test_the_core_tools_are_in_the_prompt_whole_and_the_others_are_looked_up() -> None:
    """Item 1692: the model called core tools it had not looked up with guessed arguments (19 % of runs against 6 % in
    Dot's own loop); their definitions are in the prompt from the start, as Dot's own loop gives the core group, and a
    tool of another group is still looked up."""
    names: list[str] = ["delegate", "notify", "memory", "finish", "browser_open", "terminal_open", "mcp__notes__x"]
    assert loaded_tools(names, "ui") == {"delegate", "notify", "memory", "finish", "terminal_open"}


def test_rare_core_tools_are_looked_up_and_a_review_starts_with_the_tools_that_read() -> None:
    """Item 3957: a core tool almost no run calls is not sent with every step, and a code review starts with the five
    tools that make nearly all of its calls; every other tool stays on its door, to be looked up."""
    names: list[str] = [*LOOKED_UP_CORE, *REVIEW_LOADED, "shell", "delegate", "wait_until"]
    assert all(group_of(name) == CORE_GROUP and door_tool(name, False) for name in LOOKED_UP_CORE | REVIEW_LOADED)
    assert loaded_tools(names, "ui") == {*REVIEW_LOADED, "shell", "delegate", "wait_until"}
    assert loaded_tools(names, "review") == REVIEW_LOADED
    # Item 4376: the prompt sends a run to it, and looked up it was called by none.
    assert loaded_tools(["ask_secret"], "ui") == {"ask_secret"}
    assert loaded_tools(["shell", "finish"], "review") == {"finish"}


def test_the_prompt_names_finish_only_to_a_run_that_has_it() -> None:
    """Item 1076's pre-push review: a chat-mode run has no finish, and a prompt that told it to call one lost its
    answer; it ends with its last reply."""
    task: str = system_prompt("", DOOR, ["finish", "shell"], Path("/w"))
    chat: str = system_prompt("", DOOR, ["shell"], Path("/w"))
    assert "call finish" in task and "your last reply" not in task
    assert "finish" not in chat and "write your answer as your last reply" in chat


def test_the_model_gets_every_tool_of_dots_own_loop_but_the_loops_own() -> None:
    """Item 1063, the owner's screenshot of 2026-11-09: a run on the plan said it had no tool to talk to the team. It
    gets what a run of Dot's own loop gets: the team's, the mail's, the drafts'; not the loop's own (finish, the plan,
    use_tools, react); and a run handed a part asks the owner nothing and hands nothing on."""
    for name in (
        "message_agent",
        "assign_work",
        "review_work",
        "work_orders",
        "delegate",
        "create_agent",
        "mail_search",
    ):
        assert door_tool(name, False), name
    for name in ("use_tools", "react"):
        assert not door_tool(name, False), name
    # Item 1693: the plan is the model's, as in Dot's own loop.
    for name in ("update_plan", "mark_plan_step"):
        assert door_tool(name, False) and door_tool(name, True), name
    for name in ("delegate", "message_agent", "ask_user", "ask_secret"):
        assert not door_tool(name, True), name
    assert door_tool("read_file", True)


def test_the_prompt_tells_the_team_as_dots_own_does() -> None:
    """Item 1063: the agents the run may message, by name and role, and how to give them work orders."""
    ada: AgentBrief = AgentBrief(name="Ada", role="Writes copy", instructions="", made_by_dot=False, team="")
    said: str = team_sections(None, None, [ada], ["message_agent", "assign_work", "delegate"])
    assert "# Team" in said and "  - Ada: Writes copy" in said and "assign_work" in said
    assert team_sections(None, None, [ada], ["read_file"]) == ""


def _init(tools: list[str], servers: list[dict[str, str]], extra: dict[str, list[str] | list[dict[str, str]]]) -> Init:
    line: dict[str, object] = {
        "type": "system",
        "subtype": "init",
        "session_id": "ses-1",
        "tools": tools,
        "mcp_servers": servers,
        "slash_commands": [],
        "skills": [],
        **extra,
    }
    event: object = read_line(json.dumps(line))
    assert isinstance(event, Init)
    return event


def test_an_init_with_the_doors_tools_alone_passes_and_anything_more_is_refused() -> None:
    own: list[str] = [f"mcp__{DOOR}__notify", f"mcp__{DOOR}__shell"]
    connected: list[dict[str, str]] = [{"name": DOOR, "status": "connected"}]
    good: Init = _init(own, connected, {})
    assert good.session_id == "ses-1" and good.mcp_servers == (McpServer(name=DOOR, status="connected"),)
    assert init_problem(good, DOOR) is None
    # Claude Code's search of the door's tools is the one tool of its own a run's model may have (item 1053).
    assert init_problem(_init([*own, "ToolSearch"], connected, {}), DOOR) is None
    built_in: str | None = init_problem(_init([*own, "ToolSearch", "Bash", "Read"], connected, {}), DOOR)
    assert built_in is not None and "tools that are not Dot's: Bash, Read" in built_in
    other_door: str | None = init_problem(_init([*own, "mcp__dot_99999999__shell"], connected, {}), DOOR)
    assert other_door is not None and "mcp__dot_99999999__shell" in other_door
    server: str | None = init_problem(_init(own, [*connected, {"name": "gmail", "status": "connected"}], {}), DOOR)
    assert server is not None and "MCP servers that are not Dot's: gmail" in server
    failed: str | None = init_problem(_init([], [{"name": DOOR, "status": "failed"}], {}), DOOR)
    assert failed is not None and "their server is failed" in failed
    for kind in ("slash_commands", "skills", "plugins"):
        extra: str | None = init_problem(_init(own, connected, {kind: ["review"]}), DOOR)
        assert extra is not None and "review" in extra, kind
    # The plugins the program comes with pass (item 1013's first real run); one installed beside them does not.
    shipped: dict[str, str] = {"name": "cc-plugin-privacy", "path": "builtin", "source": "cc-plugin-privacy@builtin"}
    assert init_problem(_init(own, connected, {"plugins": [shipped]}), DOOR) is None
    added: dict[str, str] = {"name": "review", "path": "/Users/x/.claude/plugins/review", "source": "review@market"}
    installed: str | None = init_problem(_init(own, connected, {"plugins": [shipped, added]}), DOOR)
    assert installed is not None and "plugins: review" in installed


def test_the_stream_events_of_a_reply_are_read_in_order() -> None:
    def event(body: dict[str, object]) -> object:
        return read_line(json.dumps({"type": "stream_event", "event": body, "parent_tool_use_id": None}))

    usage: dict[str, int] = {"input_tokens": 10, "cache_creation_input_tokens": 5, "cache_read_input_tokens": 85}
    assert event({"type": "message_start", "message": {"usage": usage}}) == StepBegan(
        input_tokens=100, cached_tokens=85
    )
    assert event({"type": "content_block_start", "index": 0, "content_block": {"type": "thinking"}}) == BlockBegan(
        index=0, kind="thinking", tool=""
    )
    assert event(
        {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "hm"}}
    ) == Delta(index=0, kind="thinking", text="hm")
    assert event(
        {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "name": "mcp__d__shell"}}
    ) == BlockBegan(index=1, kind="tool", tool="mcp__d__shell")
    assert event({"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta"}}) is None
    assert event(
        {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 9}}
    ) == StepFinished(stop_reason="tool_use", output_tokens=9)
    assert event({"type": "message_stop"}) == StepClosed()
    # A subagent's events, a whole assistant message and a line that is no JSON are not the run's to read.
    subagent: dict[str, object] = {"type": "stream_event", "event": {"type": "message_stop"}, "parent_tool_use_id": "t"}
    assert read_line(json.dumps(subagent)) is None
    assert read_line(json.dumps({"type": "assistant", "message": {"content": []}})) is None
    assert read_line("warning: something") is None


def test_the_plans_window_and_a_limit_error_say_when_it_resets() -> None:
    refused: object = read_line(
        json.dumps(
            {
                "type": "rate_limit_event",
                "rate_limit_info": {"status": "rejected", "rateLimitType": "five_hour", "resetsAt": 1_900_000_000},
            }
        )
    )
    assert isinstance(refused, LimitSeen) and window_refused(refused.window)
    assert limit_resets(refused.window, "") == 1_900_000_000.0
    said: str = limit_message(refused.window, 1_900_000_000.0)
    assert "usage limit is reached (five hour window)" in said and "resets at 2030-03-1" in said
    assert "does not move the task to another model" in said
    allowed: object = read_line(json.dumps({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed"}}))
    assert isinstance(allowed, LimitSeen) and not window_refused(allowed.window)
    # An older error carries the reset after a bar.
    assert limit_said("Claude AI usage limit reached|1900000000")
    assert limit_resets(None, "Claude AI usage limit reached|1900000000") == 1_900_000_000.0
    assert limit_said("You've hit your limit · resets 3pm") and not limit_said("the file was not found")
    assert "when it resets is not known" in limit_message(None, None)


def test_a_result_is_read_with_its_answer_or_its_error() -> None:
    done: object = read_line(
        json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "Done.", "session_id": "s"})
    )
    assert done == Result("s", is_error=False, subtype="success", text="Done.", fast_off="", cut=False)
    failed: object = read_line(
        json.dumps({"type": "result", "subtype": "error_during_execution", "errors": ["boom"], "session_id": "s"})
    )
    assert failed == Result("s", is_error=True, subtype="error_during_execution", text="boom", fast_off="", cut=False)
    # As 2.1.358 ends a turn it was asked to end (item 4313).
    ended: object = read_line(
        json.dumps({"type": "result", "subtype": "error_during_execution", "terminal_reason": "aborted_streaming"})
    )
    assert isinstance(ended, Result) and ended.cut


def test_a_message_goes_to_the_program_as_a_line_with_its_pictures() -> None:
    line: str = user_line("Look", (ImageData(media_type="image/png", data_b64="AAAA"),))
    assert line.endswith("\n") and "\n" not in line[:-1]
    assert json.loads(line) == {
        "type": "user",
        "session_id": "",
        "parent_tool_use_id": None,
        "message": {
            "role": "user",
            "content": [
                {"type": "text", "text": "Look"},
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"}},
            ],
        },
    }


def test_a_run_ends_clean_only_neither_past_its_limits_nor_cut_at_the_models_output_limit() -> None:
    """The pre-push review of item 1013: a reply cut at the model's output limit ends the run failed, as one past the
    run's limits does; only the first lets the chat's session go (item 2434)."""
    over: LimitReached = LimitReached(seconds=99.0, tokens=1, limits=RunLimits(max_minutes=1.0, max_tokens=10))
    assert ended_clean(None, "end_turn")
    assert not ended_clean(None, "max_tokens")
    assert not ended_clean(over, "end_turn")


def test_the_answer_counts_as_seen_only_after_every_message_before_it_was_taken_in() -> None:
    """Item 2434: ``seen`` is a count of the chat from its start, so the answer, the session's own words, counts only
    when the session took in every message before it; a message it missed is sent with the next run, the answer too."""
    assert seen_with_answer(5, 5) == 6
    assert seen_with_answer(4, 5) == 4


def test_a_stopped_session_is_told_so_and_a_file_from_before_reads_as_not_stopped() -> None:
    """Item 2434: the next run in a session whose run was stopped is told its goal is no longer in force; a chat's file
    kept before the field existed reads as a run that ended."""
    old: ChatSession = ChatSession.model_validate_json('{"session_id": "ses-1", "seen": 3}')
    assert not old.stopped and after_stop("Go on.", old) == "Go on." and after_stop("Go on.", None) == "Go on."
    stopped: ChatSession = ChatSession(session_id="ses-1", seen=3, stopped=True)
    assert after_stop("Go on.", stopped) == f"{STOPPED_NOTE}\n\nGo on."


def test_a_run_going_on_in_a_tainted_session_without_the_owners_words_starts_tainted() -> None:
    """Item 2434's pre-push review: a session holds what its last run read; when that run was tainted, a run that goes
    on in it without the owner's own words (a schedule, a watcher) starts tainted, while the owner's message clears the
    mark as it does while a run works. A file from before the field reads as untainted."""
    tainted: ChatSession = ChatSession(session_id="ses-1", seen=3, stopped=True, tainted=True)
    assert resumes_tainted(tainted, owners_words=False)
    assert not resumes_tainted(tainted, owners_words=True)
    assert not resumes_tainted(ChatSession(session_id="ses-1", seen=3, stopped=True), owners_words=False)
    assert not resumes_tainted(None, owners_words=False)
    assert not ChatSession.model_validate_json('{"session_id": "ses-1", "seen": 3, "stopped": true}').tainted


def test_the_owners_words_come_from_the_app_the_command_line_and_their_phone() -> None:
    """Item 2434's pre-push review: a message the owner sent from their phone's channel is their own words, so a run
    it starts in a tainted session starts untainted, as one from the app does; a part another run handed on is not."""
    run: RunRecord = RunRecord.model_validate(
        {
            "id": "run_1", "thread_id": "thr_1", "goal": "Go on.", "mode": "task", "model": "a:b", "status": "running",
            "created_at": 0.0, "finished_at": None, "result": "", "steps": 0, "input_tokens": 0, "output_tokens": 0,
            "parent_run_id": None, "source": "imessage", "effort": None, "speed": "standard", "once": None,
            "approvals": "ask", "goal_mode": False, "agent_id": None, "rewindable": True,
        }
    )  # fmt: skip
    tainted: ChatSession = ChatSession(session_id="ses-1", seen=3, stopped=True, tainted=True)
    assert owners_words(run) and not resumes_tainted(tainted, owners_words(run))
    assert owners_words(run.model_copy(update={"source": "ui"}))
    assert not owners_words(run.model_copy(update={"source": "schedule"}))
    assert not owners_words(run.model_copy(update={"source": "ui", "parent_run_id": "run_0"}))


def test_a_message_the_program_took_in_is_not_a_tool_result_it_read() -> None:
    """Item 1013's first real run: a message sent while a tool worked was folded into that turn and one result answered
    both, so the run counts the messages the program says it took in (--replay-user-messages), not the results."""
    replay: dict[str, object] = {"type": "user", "isReplay": True, "message": {"role": "user", "content": []}}
    assert read_line(json.dumps(replay)) == Taken()
    tool_result: dict[str, object] = {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result"}]}}
    assert read_line(json.dumps(tool_result)) == CallAnswered()
    assert read_line(json.dumps({**tool_result, "parent_tool_use_id": "t1"})) is None


def test_a_result_answers_the_messages_taken_before_its_last_step_and_not_one_taken_after() -> None:
    """The pre-push review of item 1013: a message taken while a tool worked is answered by the next step of the turn,
    one result for both (measured); one taken while the last step streamed waits for a turn of its own."""
    assert answered_all(taken=1, sent=1, taken_since_step=False)
    assert answered_all(taken=2, sent=2, taken_since_step=False)
    assert not answered_all(taken=2, sent=2, taken_since_step=True)
    assert not answered_all(taken=1, sent=2, taken_since_step=False)


def test_only_the_measured_built_in_plugins_pass() -> None:
    later: dict[str, str] = {"name": "cc-plugin-new", "path": "builtin", "source": "cc-plugin-new@builtin"}
    own: list[str] = [f"mcp__{DOOR}__notify"]
    connected: list[dict[str, str]] = [{"name": DOOR, "status": "connected"}]
    refused: str | None = init_problem(_init(own, connected, {"plugins": [later]}), DOOR)
    assert refused is not None and "cc-plugin-new" in refused


def test_every_measured_built_in_plugin_passes() -> None:
    """Each built-in in MEASURED_BUILT_INS passes the init check: dropping one (2.1.337's cc-plugin-verbs ended every
    run on the Claude plan on 2026-12-06) fails here, not on the owner's Mac."""
    own: list[str] = [f"mcp__{DOOR}__notify"]
    connected: list[dict[str, str]] = [{"name": DOOR, "status": "connected"}]
    shipped: list[dict[str, str]] = [
        {"name": name, "path": "builtin", "source": f"{name}@builtin"} for name in sorted(MEASURED_BUILT_INS)
    ]
    assert "cc-plugin-verbs" in MEASURED_BUILT_INS and "cc-plugin-telemetry" in MEASURED_BUILT_INS
    assert init_problem(_init(own, connected, {"plugins": shipped}), DOOR) is None


def test_claude_code_2_1_352s_init_line_passes() -> None:
    """Item 3481: Claude Code 2.1.352 (auto-updated on the owner's Mac on 2026-12-19 at 04:30) lists two more built-in
    plugins, cc-plugin-flag-gate and cc-plugin-flag, and the init check ended every run on the Claude plan, the
    pre-push review's among them. The plugin list is the one the program wrote with a run's own flags."""
    own: list[str] = [f"mcp__{DOOR}__notify"]
    connected: list[dict[str, str]] = [{"name": DOOR, "status": "connected"}]
    names: list[str] = [
        "cc-plugin-sec-default",
        "cc-plugin-agents-md",
        "cc-plugin-telemetry",
        "cc-plugin-privacy",
        "cc-plugin-plugin-authoring",
        "cc-plugin-flag-gate",
        "cc-plugin-flag",
        "cc-plugin-verbs",
    ]
    shipped: list[dict[str, str]] = [{"name": name, "path": "builtin", "source": f"{name}@builtin"} for name in names]
    assert init_problem(_init(own, connected, {"plugins": shipped}), DOOR) is None
    # A plugin of that name from anywhere but the program itself still ends the run.
    planted: list[dict[str, str]] = [{"name": "cc-plugin-flag", "path": "/tmp/p", "source": "cc-plugin-flag@market"}]
    assert init_problem(_init(own, connected, {"plugins": planted}), DOOR) == "plugins: cc-plugin-flag"


def test_a_runs_effort_and_fast_mode_reach_the_program() -> None:
    """Item 1014: the run's reasoning level goes as --effort when it is one of Claude Code's, and fast mode as the
    --settings the run reads; neither goes when the run has none."""
    argv: tuple[str, ...] = claude_argv("claude", "opus", "xhigh", "fast", (), PROMPT_FILE, CONFIG, DOOR, None)
    assert argv[argv.index("--effort") + 1] == "xhigh"
    assert json.loads(argv[argv.index("--settings") + 1]) == {"fastMode": True}
    plain: tuple[str, ...] = claude_argv("claude", "sonnet", "low", "standard", (), PROMPT_FILE, CONFIG, DOOR, None)
    assert "--settings" not in plain
    # The configured default goes when the run chose none, rounded to the levels Claude Code lists for the model, as
    # the composer shows it (item 1367): Opus 4.6 has no xhigh, Haiku 4.5 no level, and then no --effort goes.
    five: tuple[Effort, ...] = ("low", "medium", "high", "xhigh", "max")
    assert run_effort(five, None, "medium") == "medium"
    assert run_effort(five, "minimal", "medium") == "low" and run_effort(five, "off", "high") == "low"
    assert run_effort(five, "max", "medium") == "max"
    opus_4_6 = find_model(_listed(), "claude-opus-4-6")
    haiku_4_5 = find_model(_listed(), "claude-haiku-4-5-20251001")
    assert opus_4_6 is not None and haiku_4_5 is not None
    assert run_effort(opus_4_6.efforts, None, "xhigh") in ("high", "max")
    assert run_effort(haiku_4_5.efforts, None, "xhigh") is None
    assert "--effort" not in claude_argv("claude", "haiku", None, "standard", (), PROMPT_FILE, CONFIG, DOOR, None)
    # Fast mode goes to a model that has it alone, as Claude Code last listed them (item 1367).
    keep_models(PlanModels(fetched_at=0.0, models=_listed()))
    assert run_speed(ModelRef(provider="claude_code", model="sonnet"), "fast") == "standard"
    assert run_speed(ModelRef(provider="claude_code", model="opus"), "fast") == "fast"
    assert offers_fast_mode(ModelRef(provider="claude_code", model="opus"))
    assert not offers_fast_mode(ModelRef(provider="claude_code", model="sonnet"))
    fable = find_model(_listed(), "fable")
    assert fable is not None and model_info_of(fable).efforts == ("low", "medium", "high", "xhigh", "max")
    # Haiku is one of the plan's models too (item 1018), without fast mode.
    assert find_model(_listed(), "haiku") is not None
    assert not offers_fast_mode(ModelRef(provider="claude_code", model="haiku"))


def test_fast_mode_the_plan_ran_off_is_read_and_said() -> None:
    """Item 1014, measured on 2.1.318: a plan without extra usage runs fast mode off and the result says why."""
    line: dict[str, object] = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": "ok",
        "session_id": "s",
        "fast_mode_state": "off",
        "fast_mode_disabled_reason": "extra_usage_disabled",
    }
    read: object = read_line(json.dumps(line))
    assert isinstance(read, Result) and read.fast_off == "extra_usage_disabled"
    assert "no extra usage" in fast_off_words("extra_usage_disabled")


def test_a_step_that_stops_for_a_tool_ends_as_dots_steps_do() -> None:
    """Item 1016, the owner's screenshot of 2026-11-07: each step that stopped to call a tool was marked "ended early:
    tool_use", as Claude names a stop for a tool; the timeline reads Dot's names, and a cut reply still shows."""
    assert dot_finish("tool_use") == "tool_calls" and dot_finish("end_turn") == "stop"
    assert dot_finish("max_tokens") == "max_tokens"
    said: str = system_prompt("", DOOR, ("read_file",), Path("/w"))
    assert "in the language the owner writes in" in said


def test_an_agents_bounds_take_in_the_tools_of_the_apps_the_owner_picked() -> None:
    """Item 1022: a run on the plan of an agent whose tools are bounded gets the tools of a connected app picked for
    its message (or an earlier one of its chat), as Dot's own loop gives them (item 415), and no other app's."""
    names: list[str] = ["read_file", "mcp__notes__save", "mcp__notes__list", "mcp__mail__send"]
    opened: frozenset[str] = owner_server_groups(RunPicks(plugins=("notes",), skills=(), plan_first=False), frozenset())
    assert opened_bounds(frozenset({"read_file"}), opened, names) == {
        "read_file",
        "mcp__notes__save",
        "mcp__notes__list",
    }


def test_the_door_offers_its_tools_in_the_order_of_their_names() -> None:
    """Item 1052: the tools head the prompt, so the same tools must come in the same order, whatever order their
    servers connected in, for Anthropic's cache of that head to be read by the next chat."""
    names: tuple[str, ...] = ("web_fetch", "mcp__github__issues", "browser_open", "list_dir")
    specs: list[ToolSpec] = [ToolSpec(name=name, description=name, parameters={"type": "object"}) for name in names]
    assert [spec.name for spec in door_specs(specs)] == sorted(names)


def test_a_look_up_of_a_tool_is_not_a_call_of_dots() -> None:
    """Item 1053: a step's calls of Dot's tools are the blocks that name a tool of the door; Claude Code's search of
    them is its own and is left out, and a tool of another door is no call of this run's."""
    assert dot_tool(f"mcp__{DOOR}__list_dir", DOOR) == "list_dir"
    assert dot_tool("ToolSearch", DOOR) is None
    assert dot_tool("mcp__other__list_dir", DOOR) is None


def _listed() -> tuple[PlanModel, ...]:
    """The models Claude Code 2.1.330 listed on 2026-11-23, its answer recorded in the fixtures."""
    line: str = (Path(__file__).parent.parent / "fixtures" / "claude_models_response.json").read_text(encoding="utf-8")
    listed: tuple[PlanModel, ...] | None = models_of_line(line)
    assert listed is not None
    return listed


def test_the_plans_models_are_those_claude_code_lists() -> None:
    """Item 1367: the plan's models are read from Claude Code's own list, so a new one (Fable 5.2) shows up with its
    name, its levels and its fast mode; its "default" entry is left out, an older model without levels has none, a
    family's alias the list names by id answers by the newest of that family, and another program's line is not it."""
    listed: tuple[PlanModel, ...] = _listed()
    ids: list[str] = [model.id for model in listed]
    assert "default" not in ids and "claude-fable-5-2" in ids and "opus" in ids
    assert {model.id for model in listed if model.fast} == {
        "opus",
        "claude-fable-5-2",
        "claude-opus-5",
        "claude-opus-4-8",
    }
    haiku_4_5 = find_model(listed, "claude-haiku-4-5-20251001")
    assert haiku_4_5 is not None and haiku_4_5.efforts == () and haiku_4_5.label == "Haiku 4.5"
    fable = find_model(listed, "fable")
    assert fable is not None and fable.id == "fable" and fable.label == "Fable 5.2" and fable.fast
    assert find_model(listed, "claude-opus-4-0") is None
    assert models_of_line('{"type": "result"}') is None and models_of_line("not json") is None
    keep_models(PlanModels(fetched_at=0.0, models=listed))
    assert model_labels()["claude-fable-5-2"] == "Fable 5.2" and model_labels()["fable"] == "Fable 5.2"


def test_the_tools_a_run_lists_are_the_names_dot_gave_them_whatever_else_the_line_holds() -> None:
    """Item 1400: what the program was given from the bridge, read from its first line by the door's prefix."""
    init: Init = _init(
        ["ToolSearch", f"mcp__{DOOR}__finish", f"mcp__{DOOR}__notify", "mcp__dot_99999999__shell"],
        [{"name": DOOR, "status": "connected"}],
        {},
    )
    assert listed_tools(init, DOOR) == {"finish", "notify"}
    assert listed_tools(_init([], [{"name": DOOR, "status": "failed"}], {}), DOOR) == frozenset()


def test_a_goal_that_asks_for_a_notification_is_told_in_the_owners_three_languages() -> None:
    for goal in (
        "Send me a notification that the course starts at 16:00.",
        "Send a push notification at 15:30: the course starts at 16:00.",
        "Send the owner a notification when the build is done.",
        "Send me notifications when the build is done.",
        "Send a notification to me at 15:30.",
        "Send me a notification to remind me that the course starts at 16:00.",
        "Send me a notification to my phone at 15:30.",
        "Send me a notification for the dentist appointment at 15:00.",
        "Send the owner a notification for the build.",
        "Show me a notification when it is time.",
        "Show a macOS notification with the title Course.",
        "Display a notification to the user at 15:30.",
        "Notify me when the build is done.",
        "Use notify to tell me the course starts.",
        "Gönder: kurs 16:00'da, bana bildirim gönder.",
        "Saat 15:30'da bildirim at.",
        "Saat 15:30'da bana bildir.",
        "Lähetä ilmoitus puhelimeeni kello 15.30.",
        "Lähetä minulle ilmoitus kun kurssi alkaa.",
        "Näytä minulle ilmoitus kello 15.30.",
        "Ilmoita minulle kello 15.30.",
    ):
        assert goal_asks_notification(goal), goal


def test_a_goal_that_only_mentions_a_notification_or_refuses_one_asks_for_none() -> None:
    """Item 1400's review: a goal that merely names a notification (a screen to review, a job ad, a sale listing), names
    a thing that is none (an email, a badge), or says not to send one, must not make a run fail for want of ``notify``,
    in any of the owner's three languages."""
    for goal in (
        "Review the push notification settings screen.",
        "Explain how notifications work on macOS.",
        "Write the notification text for the release.",
        "Show the notification settings to the team.",
        "Display a notification badge on the app icon.",
        "Send a notification email to the leads.",
        "I was notified twice already; do not notify again.",
        "Do not send a notification before 08:00.",
        "Don't send me a notification, just write the report.",
        "Never show me a notification for this task.",
        "Bildirim ekranını incele.",
        "Bildirim verilerini ve yapılandırmasını kontrol et.",
        "Bildirim gönderme, sadece raporu yaz.",
        "Bana bildirme, sadece raporu yaz.",
        "Lue tämä ilmoitus ja tee hakemus.",
        "Tarkista myynti-ilmoitus ja vastaa siihen.",
        "Lähetä hakemus tähän ilmoitukseen.",
        "Anna palaute ilmoituksesta.",
        "Näytä ilmoitus ja kerro mitä se vaatii.",
        "Älä lähetä ilmoitusta, kirjoita vain raportti.",
        "Remind me about the course at 16:00.",
        "Register for the course (ilmoittautua).",
        "",
    ):
        assert not goal_asks_notification(goal), goal


def test_a_run_needs_finish_where_its_mode_has_it_and_notify_when_a_schedules_goal_asks_for_one() -> None:
    """Item 1400: two tools and no other rule. A run that calls no tool is not a failed run: a goal that is only an
    answer needs neither, a chat, which ends with its last reply, has no finish to need, and a run the owner watches is
    not held to ``notify``: they read its answer."""
    task_tools: tuple[str, ...] = ("finish", "notify", "read_file")
    chat_tools: tuple[str, ...] = ("notify", "read_file")
    ask: str = "Send me a notification at 15:30."
    assert tools_needed(task_tools, "Write the weekly report.", "schedule") == ("finish",)
    assert tools_needed(task_tools, ask, "schedule") == ("finish", "notify")
    assert tools_needed(task_tools, ask, "ui") == ("finish",)
    assert tools_needed(task_tools, ask, "cli") == ("finish",)
    assert tools_needed(chat_tools, "How are you?", "schedule") == ()
    assert tools_needed(chat_tools, "Notify me at 15:30.", "schedule") == ("notify",)
    assert tools_needed((), "Notify me at 15:30.", "schedule") == ("notify",)


def test_the_tools_a_run_lacks_are_those_needed_that_are_not_there() -> None:
    assert missing_tools(("finish", "notify"), ["finish", "notify", "shell"]) == ()
    assert missing_tools(("finish", "notify"), iter(["finish", "shell"])) == ("notify",)
    assert missing_tools(("finish", "notify"), []) == ("finish", "notify")
    assert missing_tools((), []) == ()


def test_a_run_short_of_a_tool_says_which_and_why_and_a_bridge_that_came_up_short_is_tried_again() -> None:
    """Item 1400: the words end up as the run's result, on the schedule's History and in the notice of its end. Dot's
    own list leaving a tool out is no passing fault (the agent or Settings must change: no try again); the program's
    line not listing a tool Dot offered is (a schedule tries its task once more)."""
    agent: ClaudeCodeError = tools_not_given(("notify",), "task", "Ada", {"run_id": "run_1"})
    assert not isinstance(agent, ClaudeCodeBroke) and failure_kind(agent) == "lasting"
    assert agent.message.startswith(
        "Dot ended this task before it began: it needs Dot's notify tool, and this run was not"
    )
    assert (
        "The tools of the agent Ada are a list of their own that leaves it out: add it to the agent's tools"
        in agent.message
    )
    assert agent.context["needed_missing"] == ["notify"] and agent.context["why"] == "not_given"
    mode: ClaudeCodeError = tools_not_given(("finish", "notify"), "chat", None, {"run_id": "run_1"})
    assert "needs Dot's finish and notify tools" in mode.message and "leaves them out" not in mode.message
    assert "do not include them" in mode.message
    bridge: ClaudeCodeBroke = tools_not_listed(("notify",), ["shell", "finish"], {"run_id": "run_1"})
    assert failure_kind(bridge) == "passing"
    assert (
        "Claude Code did not list it among the tools Dot's bridge gave it (it listed: finish, shell)" in bridge.message
    )
    assert tools_not_listed(("finish",), [], {}).message.count("it listed: none") == 1


def test_a_question_the_models_safeguards_flagged_is_a_refusal_not_a_failure_to_try_again() -> None:
    """Item 1761: Claude Code's answer that the model's safeguards flagged the message was a broken session, which the
    router tries again with the same question on the same model; it is the model's refusal, which a try does not
    change."""
    said: str = "API Error: Opus 5's safeguards flagged this message (https://www.anthropic.com/legal/aup)."
    flagged: Answer = Answer((), (), (), (), (), None, {"type": "result", "is_error": True, "result": said})
    with pytest.raises(ProviderRefusedError, match="safeguards flagged"):
        reply_of(flagged, Question("Be brief.", "Review this.", None), "claude_code:opus", 0.0)
    broke: Answer = Answer((), (), (), (), (), None, {"type": "result", "is_error": True, "result": "Stream closed"})
    with pytest.raises(ProviderTransportError, match="session failed"):
        reply_of(broke, Question("Be brief.", "Review this.", None), "claude_code:opus", 0.0)


def test_a_question_that_failed_with_its_reasons_in_errors_says_them() -> None:
    """Item 3763: only ``result`` was read, so the failure had no words and an ended sign-in was asked again."""
    broke: Answer = Answer((), (), (), (), (), None, {"type": "result", "is_error": True, "errors": ["Stream closed"]})
    with pytest.raises(ProviderTransportError, match="session failed: Stream closed"):
        reply_of(broke, Question("Be brief.", "Review this.", None), "claude_code:opus", 0.0)
    said: str = "Not logged in · Please run /login"
    ended: Answer = Answer((), (), (), (), (), None, {"type": "result", "is_error": True, "errors": [said]})
    with pytest.raises(ProviderAuthError, match="run 'claude' once in Terminal"):
        reply_of(ended, Question("Be brief.", "Review this.", None), "claude_code:opus", 0.0)


@pytest.mark.parametrize(
    "said",
    [
        "Failed to authenticate: OAuth session expired and could not be refreshed",
        "Failed to authenticate: your claude.ai login expired. Claude Code tried",
        "Not logged in · Please run /login",
    ],
)
def test_a_question_after_the_sign_in_ended_says_to_sign_in_and_is_not_tried_again(said: str) -> None:
    """Item 3753: it was a broken session, which the router asks again."""
    ended: Answer = Answer((), (), (), (), (), None, {"type": "result", "is_error": True, "result": said})
    with pytest.raises(ProviderAuthError, match="run 'claude' once in Terminal"):
        reply_of(ended, Question("Be brief.", "Review this.", None), "claude_code:opus", 0.0)


def test_the_thinking_summary_is_asked_for_on_a_version_that_knows_the_flag() -> None:
    """Item 1768: in a session with no terminal Claude Code asks the API for no summary of the model's thinking unless
    --thinking-display says so (measured on 2.1.331: 0 characters of thinking without it, 204 with it), so the
    timeline had no thinking of a run on the plan. An older or unknown version is not given the flag it may refuse."""
    assert thinking_display((2, 1, 331)) == ("--thinking-display", "summarized")
    assert thinking_display((2, 2, 0)) == ("--thinking-display", "summarized")
    assert thinking_display((2, 1, 330)) == ()
    assert thinking_display(None) == ()
    argv: tuple[str, ...] = claude_argv(
        "claude", "opus", "high", "standard", thinking_display((2, 1, 331)), PROMPT_FILE, CONFIG, DOOR, None
    )
    assert _value(argv, "--thinking-display") == "summarized"
    assert "--thinking-display" not in claude_argv(
        "claude", "opus", "high", "standard", (), PROMPT_FILE, CONFIG, DOOR, None
    )


def test_stream_event_helpers_cover_text_redacted_server_and_missing_fields() -> None:
    assert stream._step_began(None) == StepBegan(input_tokens=0, cached_tokens=0)
    assert stream._step_began({"usage": "bad"}) == StepBegan(input_tokens=0, cached_tokens=0)
    assert stream._block_began(2, {"type": "text"}) == BlockBegan(index=2, kind="text", tool="")
    assert stream._block_began(3, {"type": "redacted_thinking"}) == BlockBegan(index=3, kind="thinking", tool="")
    server: dict[str, object] = {"type": "server_tool_use", "name": "web"}
    assert stream._block_began(4, server) == BlockBegan(index=4, kind="tool", tool="web")
    assert stream._block_began(0, "bad") is None and stream._block_began(0, {"type": "other"}) is None
    assert stream._block_delta(2, {"type": "text_delta", "text": "hi"}) == Delta(index=2, kind="text", text="hi")
    assert stream._block_delta(2, "bad") is None
    assert stream._step_finished(None, None) == StepFinished(stop_reason="", output_tokens=0)


def test_session_helpers_keep_taint_first_message_session_record_and_unread_order() -> None:
    """Item 3306: pure helpers extracted from ``run_in_claude_code`` keep renewal and resumed taint rules, build the
    first message from seed or unseen history, build kept and stopped sessions, and return unread inputs in order."""
    summary: SessionSummary = SessionSummary(text="note", covers=2, tainted=True, model="m")
    resumed: ChatSession = ChatSession(session_id="s1", seen=1, tainted=True, tokens=500, summary=summary)
    renewal: Renewal = Renewal(seed="SEED", summary=summary, written=True, tainted=True, event={})
    clean: Renewal = Renewal(seed="SEED", summary=None, written=False, tainted=False, event={})
    assert starts_tainted(None, renewal, own_words=False) and not starts_tainted(None, renewal, own_words=True)
    assert not starts_tainted(resumed, clean, own_words=False)
    assert starts_tainted(resumed, None, own_words=False) and not starts_tainted(resumed, None, own_words=True)
    history: list[Message] = [user_message("first-turn", ()), user_message("second-turn", ())]
    tell = partial(told, said=[], owner_tokens=6000, tail_tokens=25_000)
    assert first_text("Go on.", history, resumed, renewal, tell) == seeded("SEED", "Go on.")
    assert first_text("Go on.", history, None, None, tell) == tell("Go on.", history)
    unseen: str = first_text("Go on.", history, resumed, None, tell)
    assert unseen == tell("Go on.", history[1:]) and "first-turn" not in unseen
    follow = SimpleNamespace(
        session_id="s2", heard=4, heard_now=4, length=4, finish="end_turn", last_input=900, steps=2, begun_midrun=False
    )
    saved = kept_session(
        follow,
        shares_session=True,
        resumed=resumed,
        summary=summary,
        tainted=True,
        stopped=False,
        answered=True,
        run_id="run_2",
    )
    assert saved == ChatSession(
        session_id="s2",
        seen=5,
        stopped=False,
        tainted=True,
        tokens=900,
        summary=summary,
        run_id="run_2",
    )
    cut = SimpleNamespace(
        session_id="s2", heard=4, heard_now=4, length=5, finish="max_tokens", last_input=0, steps=0, begun_midrun=False
    )
    unkept = kept_session(
        cut,
        shares_session=True,
        resumed=resumed,
        summary=None,
        tainted=False,
        stopped=False,
        answered=True,
        run_id="run_2",
    )
    assert unkept is None
    halted = kept_session(
        cut,
        shares_session=True,
        resumed=resumed,
        summary=summary,
        tainted=False,
        stopped=True,
        answered=False,
        run_id="run_2",
    )
    assert halted == ChatSession(
        session_id="s2",
        seen=4,
        stopped=True,
        tainted=False,
        tokens=500,
        summary=summary,
        run_id="run_2",
    )
    # The plan's limit (item 4059): not stopped, and no answer of the run's to count.
    limited = kept_session(
        follow,
        shares_session=True,
        resumed=resumed,
        summary=summary,
        tainted=False,
        stopped=False,
        answered=False,
        run_id="run_2",
    )
    assert limited == ChatSession(
        session_id="s2",
        seen=4,
        stopped=False,
        tainted=False,
        tokens=900,
        summary=summary,
        run_id="run_2",
    )
    helper = kept_session(
        follow,
        shares_session=False,
        resumed=None,
        summary=None,
        tainted=False,
        stopped=False,
        answered=True,
        run_id="run_2",
    )
    assert helper is None
    early = kept_session(
        None,
        shares_session=True,
        resumed=None,
        summary=None,
        tainted=False,
        stopped=True,
        answered=False,
        run_id="run_2",
    )
    assert early is None
    # A stop that met a resumed session before it took anything of the run in: still the session of the run before.
    follow.heard = follow.heard_now = 1
    early_stop = kept_session(
        follow, shares_session=True, resumed=resumed, summary=None, tainted=False, stopped=True, answered=False,
        run_id="run_3",
    )  # fmt: skip
    assert early_stop is not None and early_stop.run_id == resumed.run_id
    limit: ClaudePlanLimitError = ClaudePlanLimitError("limit", None, {})
    # Nothing taken in, by the resumed session (1) or by one started within the run (0): the kept file stays.
    for heard, untouched in ((1, True), (0, True), (4, False)):
        assert _untouched_at_limit(limit, SimpleNamespace(heard=heard), resumed) is untouched, heard
    assert not _untouched_at_limit(RuntimeError(), SimpleNamespace(heard=1), resumed)
    assert not _untouched_at_limit(limit, None, resumed)
    one: UserInput = UserInput(text="one", files=(), question_id=None, vouches=True, said="one")
    two: UserInput = UserInput(text="two", files=(), question_id=None, vouches=True, said="two")
    queue: asyncio.Queue = asyncio.Queue()
    inbox: asyncio.Queue[UserInput] = asyncio.Queue()
    queue.put_nowait("stream-line")
    queue.put_nowait(one)
    inbox.put_nowait(two)
    return_unread(None, queue, inbox)
    assert queue.empty() and [inbox.get_nowait(), inbox.get_nowait()] == [one, two]
