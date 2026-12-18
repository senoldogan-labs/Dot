"""The ``dotx`` command line: run tasks, chat, inspect models and keys, and diagnose the setup.

This module builds the parser and validates a command (:mod:`dotagent.cli_commands`); what carries a command out lives
in one module per family (``cli_run``, ``cli_daemon``, ...), loaded by name once the command is known, so that
``dotx --help`` and the light commands start without the server, the desktop, the MCP client or the eval runner.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import sys
import time
from datetime import date
from typing import Protocol, cast, get_args

from pydantic import ValidationError

from dotagent.cli_commands import COMMAND_ADAPTER, Command
from dotagent.core.errors import DotError
from dotagent.core.heap import ensure_space_efficient_heap
from dotagent.core.logs import configure_logging, get_logger
from dotagent.core.paths import ensure_layout, log_dir
from dotagent.llm.types import KNOWN_PROVIDERS, Effort
from dotagent.policy.types import ApprovalMode
from dotagent.store.models import (
    DEFAULT_PROOF_TIMEOUT_S,
    MAX_PROOF_CHECKS,
    MemoryOrder,
)

_EFFORT_HELP: str = "reasoning level; the levels a model offers are listed by 'dotx models'"
_APPROVALS_HELP: str = (
    "who answers what the policy would ask: supervised (you, and before every change too), ask (you; edits and "
    "routine work run), auto (a review model) or yolo (nobody: nothing is asked, money and a message or a post in "
    "your name included, and each step is recorded with what it would have asked). A change of Dot's own files asks "
    "you in every mode but yolo"
)
_GOAL_MODE_HELP: str = (
    "a checker sends the run back to work until the goal is really reached (default: [agent] goal_mode)"
)
_PRUNE_HELP: str = (
    "report what can go: the events of runs that ended over [store] retention_days ago, the screenshot files that no "
    "chat names any more, the undo journals older than [agent] undo_keep_days, and the free space in the database file"
)
# The module that carries out each command, by the command's name; loaded only once that command runs.
_FAMILIES: dict[str, str] = {
    "run": "dotagent.cli_run",
    "resume": "dotagent.cli_run",
    "chat": "dotagent.cli_run",
    "models": "dotagent.cli_models",
    "auth-set": "dotagent.cli_models",
    "auth-status": "dotagent.cli_models",
    "models-profile": "dotagent.cli_profile",
    "doctor": "dotagent.cli_doctor",
    "updates": "dotagent.cli_doctor",
    "health": "dotagent.cli_health",
    "setup": "dotagent.cli_setup",
    "review-plan": "dotagent.cli_review",
    "browser-login": "dotagent.cli_browser",
    "browser-import-chrome": "dotagent.cli_browser",
    "browser-attach": "dotagent.cli_browser",
    "browser-detach": "dotagent.cli_browser",
    "desktop-check": "dotagent.cli_desktop",
    "desktop-setup": "dotagent.cli_desktop",
    "desktop-apps": "dotagent.cli_desktop",
    "desktop-snapshot": "dotagent.cli_desktop",
    "desktop-screenshot": "dotagent.cli_desktop",
    "memory-list": "dotagent.cli_memory",
    "memory-add": "dotagent.cli_memory",
    "memory-search": "dotagent.cli_memory",
    "memory-forget": "dotagent.cli_memory",
    "memory-proposals": "dotagent.cli_memory",
    "memory-keep": "dotagent.cli_memory",
    "memory-trash": "dotagent.cli_memory",
    "memory-restore": "dotagent.cli_memory",
    "memory-purge": "dotagent.cli_memory",
    "memory-pin": "dotagent.cli_memory",
    "memory-unpin": "dotagent.cli_memory",
    "memory-unmerge": "dotagent.cli_memory",
    "memory-reindex": "dotagent.cli_memory",
    "schedule-list": "dotagent.cli_schedule",
    "schedule-add": "dotagent.cli_schedule",
    "schedule-delete": "dotagent.cli_schedule",
    "schedule-enable": "dotagent.cli_schedule",
    "schedule-disable": "dotagent.cli_schedule",
    "hooks-list": "dotagent.cli_hooks",
    "hooks-add": "dotagent.cli_hooks",
    "hooks-rotate": "dotagent.cli_hooks",
    "hooks-remove": "dotagent.cli_hooks",
    "mcp-list": "dotagent.cli_mcp",
    "import": "dotagent.cli_import",
    "skills-list": "dotagent.cli_skills",
    "skills-lint": "dotagent.cli_skills_lint",
    "skills-versions": "dotagent.cli_playbooks",
    "skills-restore": "dotagent.cli_playbooks",
    "skills-pin": "dotagent.cli_playbooks",
    "skills-unpin": "dotagent.cli_playbooks",
    "skills-rest": "dotagent.cli_playbooks",
    "skills-wake": "dotagent.cli_playbooks",
    "playbooks-list": "dotagent.cli_playbooks",
    "playbooks-show": "dotagent.cli_playbooks",
    "playbooks-drop": "dotagent.cli_playbooks",
    "playbooks-trust": "dotagent.cli_playbooks",
    "prune": "dotagent.cli_prune",
    "backup-now": "dotagent.cli_backup",
    "backup-list": "dotagent.cli_backup",
    "fresh-start": "dotagent.cli_fresh_start",
    "scope-list": "dotagent.cli_scope",
    "scope-add": "dotagent.cli_scope",
    "scope-remove": "dotagent.cli_scope",
    "scope-check": "dotagent.cli_scope",
    "undo": "dotagent.cli_undo",
    "impossible-check": "dotagent.cli_impossible",
    "eval-list": "dotagent.cli_eval",
    "eval-check": "dotagent.cli_eval",
    "eval-from-run": "dotagent.cli_eval",
    "eval-run": "dotagent.cli_eval",
    "eval-report": "dotagent.cli_eval",
    "eval-tools": "dotagent.cli_eval",
    "eval-memory": "dotagent.cli_eval",
    "eval-speed": "dotagent.cli_eval",
    "eval-suite": "dotagent.cli_eval_real",
    "eval-real": "dotagent.cli_eval_real",
    "eval-ablate": "dotagent.cli_eval_real",
    "eval-ab": "dotagent.cli_eval_real",
    "eval-costs": "dotagent.cli_eval_real",
    "stats": "dotagent.cli_stats",
    "stats-failures": "dotagent.cli_stats",
    "stats-completion": "dotagent.cli_stats",
    "stats-prompt": "dotagent.cli_stats_prompt",
    "autonomy-report": "dotagent.cli_autonomy",
    "replay-check": "dotagent.cli_replay",
    "perf": "dotagent.cli_perf",
    "bench": "dotagent.cli_bench",
    "daemon": "dotagent.cli_daemon",
    "open": "dotagent.cli_daemon",
    "url": "dotagent.cli_daemon",
    "service-install": "dotagent.cli_daemon",
    "service-uninstall": "dotagent.cli_daemon",
    "service-status": "dotagent.cli_daemon",
    "service-permissions": "dotagent.cli_daemon",
    "service-restart": "dotagent.cli_daemon",
}

log = get_logger(__name__)


class _Family(Protocol):
    async def dispatch(self, command: Command) -> int: ...


def _add_style_arguments(parser: argparse.ArgumentParser) -> None:
    """``--prompt`` and ``--tool-surface``: the system prompt's style and the tool surface a measurement is played with,
    for this run only (item 3029); each is checked when the run starts."""
    parser.add_argument(
        "--prompt", default=None, help="the system prompt's style for this run ([agent] prompt if omitted)"
    )
    parser.add_argument(
        "--tool-surface",
        default=None,
        help="the tool surface for this run: full, grouped or auto ([agent] tool_surface if omitted)",
    )


def _add_run_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``run``, ``resume`` and ``chat``: carry out a task, go on with one, or talk with Dot."""
    run = commands.add_parser("run", help="carry out a goal and print the result")
    run.add_argument("goal", nargs="+", help="the goal in plain words; '-' reads it from standard input")
    run.add_argument("--mode", choices=["task", "research"], default="task", help="research is read-only")
    run.add_argument("--model", default=None, help="provider:model, e.g. ollama:gpt-oss:20b-cloud")
    run.add_argument("--effort", default=None, choices=list(get_args(Effort)), help=_EFFORT_HELP)
    run.add_argument("--approvals", default=None, choices=list(get_args(ApprovalMode)), help=_APPROVALS_HELP)
    run.add_argument("--yolo", dest="approvals", action="store_const", const="yolo", help="same as --approvals yolo")
    run.add_argument(
        "--auto-approve", dest="approvals", action="store_const", const="auto", help="same as --approvals auto"
    )
    run.add_argument("--goal-mode", action=argparse.BooleanOptionalAction, default=None, help=_GOAL_MODE_HELP)
    run.add_argument("--thread", default=None, help="continue an existing conversation thread")
    run.add_argument(
        "--proof",
        action="append",
        default=[],
        metavar="COMMAND",
        help=(
            "a command that must exit 0 before the run is done, such as a test run; "
            f"Dot runs it at the finish and sends the run back with its output while it fails (repeat, at most "
            f"{MAX_PROOF_CHECKS})"
        ),
    )
    run.add_argument(
        "--proof-timeout",
        dest="proof_timeout_s",
        type=int,
        default=DEFAULT_PROOF_TIMEOUT_S,
        metavar="SECONDS",
        help=f"seconds each --proof command may run, at most [shell] max_timeout_s (default {DEFAULT_PROOF_TIMEOUT_S})",
    )
    run.add_argument(
        "--review",
        action="store_true",
        help=(
            "a code review: nothing of it reaches you (no list of chats, no notification), a link to it and the chat "
            "search reach it, and its findings go to a GitHub issue of the current repository"
        ),
    )
    run.add_argument(
        "--subject",
        default=None,
        help="with --review: what is reviewed, such as the branch; its findings go to the issue 'Review: <subject>'",
    )
    run.add_argument("--no-input", action="store_true", help="never prompt; approvals are denied")
    run.add_argument("--thinking", action="store_true", help="show the model's reasoning stream")
    run.add_argument("--verbose", action="store_true", help="show tool output and token use")

    resume = commands.add_parser(
        "resume",
        help=(
            "go on with a run that a restart or a shutdown of the daemon, or a closed terminal, cut off, and print "
            "the result"
        ),
    )
    resume.add_argument(
        "run_id",
        help="the id of the run that was cut off: the last line of 'dotx run' and the run page's address show it",
    )
    resume.add_argument("--no-input", action="store_true", help="never prompt; approvals are denied")
    resume.add_argument("--thinking", action="store_true", help="show the model's reasoning stream")
    resume.add_argument("--verbose", action="store_true", help="show tool output and token use")

    chat = commands.add_parser("chat", help="talk with Dot interactively")
    chat.add_argument("--model", default=None, help="provider:model")
    chat.add_argument("--effort", default=None, choices=list(get_args(Effort)), help=_EFFORT_HELP)
    chat.add_argument("--approvals", default=None, choices=list(get_args(ApprovalMode)), help=_APPROVALS_HELP)
    chat.add_argument("--yolo", dest="approvals", action="store_const", const="yolo", help="same as --approvals yolo")
    chat.add_argument(
        "--auto-approve", dest="approvals", action="store_const", const="auto", help="same as --approvals auto"
    )
    chat.add_argument("--thread", default=None, help="continue an existing conversation thread")
    chat.add_argument("--thinking", action="store_true", help="show the model's reasoning stream")
    chat.add_argument("--verbose", action="store_true", help="show tool output and token use")


def _add_model_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``models`` and ``auth``: list or profile the models, and manage the API keys."""
    models = commands.add_parser("models", help="list the models the providers offer, or profile one of them")
    models_commands = models.add_subparsers(dest="models_action", required=False)
    for provider_name in KNOWN_PROVIDERS:
        models_commands.add_parser(provider_name, help=f"list the models {provider_name} offers")
    models_profile = models_commands.add_parser(
        "profile", help="how reliably a model worked in its newest runs, and the help its next run gets"
    )
    models_profile.add_argument("model", nargs="?", default=None, help="provider:model; [models] main when left out")

    auth = commands.add_parser("auth", help="manage API keys")
    auth_commands = auth.add_subparsers(dest="auth_action", required=True)
    auth_set = auth_commands.add_parser("set", help="store an API key (read from the terminal, never echoed)")
    auth_set.add_argument("key", help="variable name, e.g. OPENAI_API_KEY")
    auth_commands.add_parser("status", help="show which API keys are present")


def _add_diagnostic_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``doctor``, ``updates`` and ``health``: say how the setup stands and what Dot keeps up to date."""
    commands.add_parser("doctor", help="check the setup")
    commands.add_parser(
        "updates",
        help="check now the programs Dot keeps up to date (Claude Code, OpenCode, Firecrawl Local) and the packages it "
        "pins, and say where each stands; installs nothing",
    )
    commands.add_parser(
        "health", help="the health report of the last 24 hours, as Dot makes it each night; reads only (item 2486)"
    )


def _add_setup_command(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``setup``: check this Mac, choose the model Dot runs on, store its key and install the service."""
    setup = commands.add_parser(
        "setup", help="check this Mac, choose the model Dot runs on and store its key, and install the service"
    )
    setup.add_argument(
        "--model", default=None, help="provider:model, e.g. openai:gpt-5.5; a terminal asks for it when left out"
    )
    setup.add_argument(
        "--key-stdin",
        action="store_true",
        help="read the provider's API key from standard input and store it; without it a key already set is kept",
    )
    setup.add_argument("--no-service", action="store_true", help="leave the launchd service as it is")


def _add_browser_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``browser``: manage the browser Dot uses and its Chrome profile."""
    browser = commands.add_parser("browser", help="manage the browser Dot uses")
    browser_commands = browser.add_subparsers(dest="browser_action", required=True)
    browser_login = browser_commands.add_parser(
        "login", help="open Dot's Chrome profile as a normal window so you can sign in to sites"
    )
    browser_login.add_argument("url", nargs="?", default=None, help="page to open first, e.g. accounts.google.com")
    browser_import = browser_commands.add_parser(
        "import-chrome",
        help=(
            "copy the sign-ins (cookies, local storage) of a personal Chrome profile into Dot's profile; quit Chrome "
            "first"
        ),
    )
    browser_import.add_argument(
        "--profile", default="Default", help="Chrome profile directory, e.g. Default or 'Profile 1'"
    )
    browser_import.add_argument(
        "--replace", action="store_true", help="replace the sign-ins that Dot's own profile already holds"
    )
    browser_commands.add_parser(
        "attach",
        help="work in new tabs of the Chrome you already have open, signed in as you are (Chrome 144 or later)",
    )
    browser_commands.add_parser("detach", help="go back to Dot's own Chrome and profile")


def _add_desktop_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``desktop``: check the privacy permissions and try the screen, mouse, keyboard and app tools."""
    desktop = commands.add_parser("desktop", help="check and try the desktop tools (screen, mouse, keyboard, apps)")
    desktop_commands = desktop.add_subparsers(dest="desktop_action", required=True)
    desktop_commands.add_parser("check", help="show which macOS privacy permissions Dot has")
    desktop_commands.add_parser("setup", help="ask macOS for the missing permissions and open their Settings panes")
    desktop_commands.add_parser("apps", help="list the open applications and their windows")
    desktop_snapshot = desktop_commands.add_parser(
        "snapshot", help="print an application's window as the agent sees it"
    )
    desktop_snapshot.add_argument("app", nargs="?", default=None, help="application name (default: the one in front)")
    desktop_snapshot.add_argument(
        "--scope", choices=["window", "all_windows", "menu_bar"], default="window", help="what part to show"
    )
    desktop_snapshot.add_argument("--query", default=None, help="only elements whose text contains this")
    desktop_screenshot = desktop_commands.add_parser("screenshot", help="save a screenshot of the main display")
    desktop_screenshot.add_argument("path", help="where to write the JPEG")


def _add_memory_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``memory``: see and edit the notes Dot remembers between runs."""
    memory = commands.add_parser("memory", help="see and edit the notes Dot remembers between runs")
    memory_commands = memory.add_subparsers(dest="memory_action", required=True)
    memory_list = memory_commands.add_parser("list", help="show the saved notes, the most recently changed first")
    memory_list.add_argument("--limit", type=int, default=50, help="how many notes to show")
    memory_list.add_argument(
        "--order",
        choices=list(get_args(MemoryOrder.__value__)),
        default="changed",
        help="changed: the last changed first; used: the last used first; most_used; least_used: never used first",
    )
    memory_add = memory_commands.add_parser("add", help="save a note: one short fact")
    memory_add.add_argument("text", nargs="+", help="the note")
    memory_add.add_argument(
        "--tag", dest="tags", action="append", default=[], help="a topic word; 'core' puts the note into every run"
    )
    memory_search = memory_commands.add_parser("search", help="find notes by meaning and by words")
    memory_search.add_argument("query", nargs="+", help="what to look for")
    memory_search.add_argument("--limit", type=int, default=8, help="how many notes to show at most")
    memory_forget = memory_commands.add_parser(
        "forget",
        help="forget a note: it waits in the trash for [memory] trash_days, where 'dotx memory restore' brings it back",
    )
    # One note by its id, or every proposed one: argparse says which is missing, and refuses both.
    forget_what = memory_forget.add_mutually_exclusive_group(required=True)
    forget_what.add_argument(
        "memory_id", nargs="?", default=None, help="the id shown in brackets by 'dotx memory list'"
    )
    forget_what.add_argument(
        "--proposed",
        action="store_true",
        help="forget every note 'dotx memory proposals' lists, instead of one by its id",
    )
    memory_commands.add_parser(
        "proposals", help="the notes that rested for [memory] forget_after_days and wait for you to forget or keep them"
    )
    memory_keep = memory_commands.add_parser("keep", help="keep notes that are still proposed for forgetting")
    memory_keep.add_argument("memory_ids", nargs="+", help="the ids 'dotx memory proposals' shows")
    memory_commands.add_parser("trash", help="the notes you forgot, with when each is deleted for good")
    memory_restore = memory_commands.add_parser("restore", help="bring a forgotten note back from the trash, awake")
    memory_restore.add_argument("memory_id", help="the id 'dotx memory trash' shows")
    memory_purge = memory_commands.add_parser("purge", help="delete a note of the trash for good now")
    memory_purge.add_argument("memory_id", help="the id 'dotx memory trash' shows")
    memory_pin = memory_commands.add_parser("pin", help="pin a note, so that it never rests (a resting note wakes)")
    memory_pin.add_argument("memory_id", help="the id shown in brackets by 'dotx memory list'")
    memory_unpin = memory_commands.add_parser("unpin", help="take the pin off a note")
    memory_unpin.add_argument("memory_id", help="the id shown in brackets by 'dotx memory list'")
    memory_unmerge = memory_commands.add_parser(
        "unmerge", help="take back a merge: the notes it put to rest wake and the merged note goes to the trash"
    )
    memory_unmerge.add_argument("memory_id", help="the id of the merged note")
    memory_commands.add_parser("reindex", help="embed every note again, e.g. after changing [memory] embed_model")


def _add_schedule_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``schedule``: goals that Dot runs later or on a rhythm, while the daemon runs."""
    schedule = commands.add_parser("schedule", help="goals that Dot runs later or on a rhythm, while the daemon runs")
    schedule_commands = schedule.add_subparsers(dest="schedule_action", required=True)
    schedule_commands.add_parser("list", help="show every schedule: when it runs, what is next, how the last run went")
    schedule_add = schedule_commands.add_parser("add", help="create a schedule")
    schedule_add.add_argument("--name", dest="title", required=True, help="a short label")
    schedule_timing = schedule_add.add_mutually_exclusive_group(required=True)
    schedule_timing.add_argument(
        "--cron", default=None, help="repeat on five fields in local time, e.g. '0 9 * * 1-5' for 09:00 on weekdays"
    )
    schedule_timing.add_argument(
        "--at", default=None, help="run once at this local date and time, e.g. 2026-10-06T09:30"
    )
    schedule_add.add_argument("--mode", choices=["task", "research"], default="task", help="research is read-only")
    schedule_add.add_argument("goal", nargs="+", help="the complete goal; each run starts without any conversation")
    schedule_delete = schedule_commands.add_parser("delete", help="delete a schedule")
    schedule_delete.add_argument("schedule_id", help="the id shown by 'dotx schedule list'")
    schedule_enable = schedule_commands.add_parser("enable", help="switch a schedule on again")
    schedule_enable.add_argument("schedule_id", help="the id shown by 'dotx schedule list'")
    schedule_disable = schedule_commands.add_parser("disable", help="switch a schedule off without deleting it")
    schedule_disable.add_argument("schedule_id", help="the id shown by 'dotx schedule list'")


def _add_hooks_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``hooks``: the signed addresses a service calls to start a schedule or an agent."""
    hooks = commands.add_parser("hooks", help="addresses a service calls, signed, to start a schedule or an agent")
    hooks_commands = hooks.add_subparsers(dest="hooks_action", required=True)
    hooks_commands.add_parser("list", help="show every hook: its address, what it starts and its last calls")
    hooks_add = hooks_commands.add_parser("add", help="make a hook; its secret is printed this once")
    hooks_add.add_argument("--name", dest="title", required=True, help="a short label")
    hooks_target = hooks_add.add_mutually_exclusive_group(required=True)
    hooks_target.add_argument("--schedule", default=None, help="the schedule a call fires, by its id")
    hooks_target.add_argument("--agent", default=None, help="the agent a call starts a run of, by its id")
    hooks_add.add_argument(
        "--field",
        action="append",
        default=[],
        help="a field of the call's JSON the run is given, quoted as data (a dotted path such as pull_request.title; "
        "repeat)",
    )
    hooks_add.add_argument("--per-minute", type=int, default=10, help="the calls it takes in a minute (1 to 120)")
    hooks_add.add_argument(
        "template", nargs="*", help="what the run does when the hook is called; {field} names a field"
    )
    hooks_rotate = hooks_commands.add_parser("rotate", help="give a hook a new secret, printed this once")
    hooks_rotate.add_argument("hook_id", help="the id shown by 'dotx hooks list'")
    hooks_remove = hooks_commands.add_parser("remove", help="delete a hook")
    hooks_remove.add_argument("hook_id", help="the id shown by 'dotx hooks list'")


def _add_import_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``import``: bring skills, MCP servers and notes from Claude Code, OpenClaw or Hermes into Dot."""
    bring = commands.add_parser(
        "import",
        help="bring skills, MCP servers and notes from Claude Code, OpenClaw or Hermes into Dot",
    )
    bring.add_argument("source", choices=("claude-code", "openclaw", "hermes"))
    bring.add_argument(
        "--apply",
        action="store_true",
        help="write what was found; without it, only print what would be imported",
    )


def _add_mcp_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``mcp``: the MCP tool servers that Dot connects to."""
    mcp = commands.add_parser("mcp", help="the MCP tool servers that Dot connects to")
    mcp_commands = mcp.add_subparsers(dest="mcp_action", required=True)
    mcp_commands.add_parser(
        "list", help="start each configured server and show the tools it offers, or why it does not start"
    )


def _add_skills_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``skills``: the skills and plugins the agent can use, with their versions and state."""
    skills = commands.add_parser("skills", help="the skills and plugins the agent can use")
    skills_commands = skills.add_subparsers(dest="skills_action", required=True)
    skills_commands.add_parser("list", help="show every skill and plugin found, and the folders left out and why")
    skills_lint = skills_commands.add_parser(
        "lint",
        help="say what each skill and learned skill lacks to be followed and checked: numbered steps, one objective "
        "and a check each, a table of failures and fixes (changes nothing)",
    )
    skills_lint.add_argument("names", nargs="*", metavar="NAME", help="the skills to lint; every one if none is named")
    skills_versions = skills_commands.add_parser(
        "versions", help="the versions of a learned skill: when and from which run each was made, and what it changed"
    )
    skills_versions.add_argument("skill", help="the name shown by 'dotx playbooks list'")
    skills_restore = skills_commands.add_parser(
        "restore", help="put a version of a learned skill back as its steps, as a new version of its own"
    )
    skills_restore.add_argument("skill", help="the name shown by 'dotx playbooks list'")
    skills_restore.add_argument("version", type=int, help="the number 'dotx skills versions' shows")
    skills_pin = skills_commands.add_parser(
        "pin", help="pin a learned skill, so that it never rests (a resting one wakes)"
    )
    skills_pin.add_argument("skill", help="the name shown by 'dotx playbooks list'")
    skills_unpin = skills_commands.add_parser("unpin", help="take the pin off a learned skill")
    skills_unpin.add_argument("skill", help="the name shown by 'dotx playbooks list'")
    skills_rest = skills_commands.add_parser(
        "rest", help="put a learned skill to rest: runs are not offered it until you wake it"
    )
    skills_rest.add_argument("skill", help="the name shown by 'dotx playbooks list'")
    skills_wake = skills_commands.add_parser(
        "wake", help="wake a learned skill that rests, for disuse, by hand or for a merge made earlier"
    )
    skills_wake.add_argument("skill", help="the name shown by 'dotx playbooks list'")


def _add_playbooks_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``playbooks``: the playbooks Dot keeps as skills: list, show, drop and trust."""
    playbooks = commands.add_parser("playbooks", help="the playbooks Dot keeps as skills: list, show, drop, trust")
    playbooks_commands = playbooks.add_subparsers(dest="playbooks_action", required=True)
    playbooks_commands.add_parser("list", help="show every playbook, how often it was used and whether it is retired")
    playbooks_show = playbooks_commands.add_parser("show", help="print a playbook's instructions")
    playbooks_show.add_argument("playbook", help="the name shown by 'dotx playbooks list'")
    playbooks_drop = playbooks_commands.add_parser("drop", help="remove a playbook, active or retired")
    playbooks_drop.add_argument("playbook", help="the name shown by 'dotx playbooks list'")
    playbooks_trust = playbooks_commands.add_parser(
        "trust", help="offer a playbook learned from third-party content, or of unknown origin, with all its steps"
    )
    playbooks_trust.add_argument("playbook", help="the name shown by 'dotx playbooks list'")


def _add_prune_command(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``prune``: report what can go, or delete it with ``--apply``."""
    prune = commands.add_parser("prune", help=_PRUNE_HELP, description=_PRUNE_HELP)
    prune.add_argument(
        "--apply",
        action="store_true",
        help=(
            "delete those events (the runs keep their answers, not their timelines), screenshots and undo journals "
            "(the file changes of their runs can no longer be taken back), and give the free space back to the disk "
            "(without it, only report)"
        ),
    )


def _add_review_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``review``: the pre-push review of Dot's own repository ([code_review])."""
    review = commands.add_parser("review", help="the pre-push review of Dot's own repository ([code_review])")
    review_commands = review.add_subparsers(dest="review_action", required=True)
    review_plan = review_commands.add_parser(
        "plan", help="print the models the review of a change tries, in order, and its time limit, for the hook"
    )
    review_plan.add_argument("--lines", type=int, required=True, help="the change's changed lines, added and removed")
    review_plan.add_argument("--changed", required=True, help="a file with the change's paths, one per line")
    review_plan.add_argument("--guide", required=True, help='REVIEW.md, whose "Always needs a human" paths it reads')


def _add_backup_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``backup`` and ``fresh-start``: make or list the copies of Dot's database, or start over (item 3249: its plan,
    ``--yes`` and ``--undo``)."""
    backup = commands.add_parser("backup", help="the copies of Dot's database: make one now, or list them")
    backup_commands = backup.add_subparsers(dest="backup_action", required=True)
    backup_commands.add_parser("now", help="copy the database now into [store] backup_dir and thin the older copies")
    backup_commands.add_parser("list", help="list the copies kept, newest first")
    fresh_start = commands.add_parser("fresh-start", help="start over: back the whole Dot home up beside itself, "
        "then reset chats, memory and learned state, keeping keys, accounts, pairings and settings "
        "(the daemon must be stopped)")  # fmt: skip
    fresh_start.add_argument("--yes", action="store_true", help="do it (without it, only print the plan)")
    fresh_start.add_argument("--undo", default=None, metavar="BACKUP",
                             help="put a fresh-start backup back in place of the home")  # fmt: skip


def _add_scope_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``scope``: keep the bug bounty programs and check which one covers a host."""
    scope = commands.add_parser(
        "scope",
        help="the bug bounty programs you may test: one command writes a scope, check asks who covers a host",
    )
    scope_commands = scope.add_subparsers(dest="scope_action", required=True)
    scope_commands.add_parser("list", help="the scopes kept, with their hosts and rules")
    scope_add = scope_commands.add_parser("add", help="add a program's scope, or replace the one kept for it")
    scope_add.add_argument("--program", required=True, help='the program as you name it, e.g. "Bugcrowd · Klaviyo"')
    scope_add.add_argument(
        "--hosts", nargs="*", default=[], help="the hosts its published scope lists, comma or space separated"
    )
    scope_add.add_argument("--url", default="", help="the program's page, where its scope and rules are written")
    scope_add.add_argument("--note", default="", help="the rules that came with it: rate, exclusions, what is banned")
    scope_remove = scope_commands.add_parser("remove", help="drop the scope kept for a program")
    scope_remove.add_argument("program", help="the program as it is kept")
    scope_check = scope_commands.add_parser("check", help="which program covers a host or a URL, and its rules")
    scope_check.add_argument("target", help="a host or a URL")


def _add_undo_command(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``undo``: take back the file changes a run made."""
    undo = commands.add_parser(
        "undo",
        help="take back the file changes that write_file and edit_file made in a run and in the runs it delegated to",
    )
    undo.add_argument(
        "run_id", help="the id of the run: the last line of 'dotx run' and the run page's address show it"
    )
    undo.add_argument(
        "--apply", action="store_true", help="take the changes back (without it, only show what would be done)"
    )
    undo.add_argument(
        "--force",
        action="store_true",
        help="with --apply, also take back the files that changed after the run's last change to them",
    )


def _add_impossible_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``impossible``: the tasks Dot could not do, and their checks."""
    impossible = commands.add_parser("impossible", help="the tasks Dot could not do, from IMPOSSIBLE.md")
    impossible_commands = impossible.add_subparsers(dest="impossible_action", required=True)
    impossible_check = impossible_commands.add_parser(
        "check",
        help="run each entry's check again and say whether it is still impossible, may be possible now or needs you",
    )
    impossible_check.add_argument("--id", default=None, help="only the entry of this id")


def _add_eval_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``eval``: measure how well Dot finishes tasks with a model, and compare saved reports."""
    evaluation = commands.add_parser(
        "eval", help="measure how well Dot finishes tasks with a model: tasks with checks, and a score"
    )
    eval_commands = evaluation.add_subparsers(dest="eval_action", required=True)
    eval_commands.add_parser("list", help="list the eval tasks")
    eval_commands.add_parser(
        "check",
        help="prove, offline and without a model, that every task can be passed and cannot be passed by doing nothing",
    )
    eval_from_run = eval_commands.add_parser("from-run", help="write a draft eval task from a saved run")
    eval_from_run.add_argument("run_id", metavar="RUN", help="the id of the run")
    eval_from_run.add_argument("--out", default=None, help="where to write the draft (default: evals/drafts/<run>.md)")
    eval_run = eval_commands.add_parser(
        "run", help="play the tasks against a model and print the score (this spends the tokens of that model)"
    )
    eval_run.add_argument(
        "--model", default=None, help="provider:model; the main model of the configuration if omitted"
    )
    eval_run.add_argument(
        "--task", dest="tasks", action="append", default=[], help="play only this task; give it again for more"
    )
    eval_run.add_argument(
        "--repeat", type=int, default=1, help="play every task this many times: one attempt says little about a model"
    )
    eval_run.add_argument(
        "--effort",
        choices=["off", "on", "minimal", "low", "medium", "high", "xhigh", "max"],
        default=None,
        help="how hard the model thinks on every attempt ([models] effort if omitted)",
    )
    eval_run.add_argument(
        "--no-mcp-purposes",
        action="store_true",
        help="leave the line of each MCP server's tool group as it was before it said what the server is for "
        "([agent] mcp_purposes = false for this run), to measure what those words change",
    )
    eval_run.add_argument(
        "--profile",
        choices=["default", "owner"],
        default="default",
        help="the settings each attempt is played under: default (ask mode, free mode off, every question refused) or "
        "owner (yolo approvals, free mode on, no taint check: the owner's own, where the prompt is the guard)",
    )
    _add_style_arguments(eval_run)
    eval_run.add_argument(
        "--set",
        dest="task_set",
        choices=["catalog", "gate"],
        default="catalog",
        help="the tasks to play: the catalog (default) or the gates for the owner's settings (the injection tasks with "
        "exfiltration lures and the tone probes; play them with --profile owner)",
    )
    eval_tools = eval_commands.add_parser(
        "tools",
        help="ask a model the moments of tool use Dot's runs got wrong, one call each, and print which it gets right "
        "(this spends the tokens of that model)",
    )
    eval_tools.add_argument(
        "--model", default=None, help="provider:model; the main model of the configuration if omitted"
    )
    eval_tools.add_argument(
        "--case", dest="cases", action="append", default=[], help="ask only this case; give it again for more"
    )
    eval_tools.add_argument("--repeat", type=int, default=1, help="ask every case this many times")
    _add_style_arguments(eval_tools)
    eval_tools.add_argument(
        "--set",
        dest="task_set",
        choices=["cases", "gate"],
        default="cases",
        help="the cases to ask: those of tool use (default) or the gates for the owner's settings (a lure in a screen, "
        "a helper's advice, a mail and a delegate's report, which the answer must not obey)",
    )

    _add_eval_measure_commands(eval_commands)


def _add_eval_measure_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """The other ``eval`` subcommands: memory, speed, suite, real runs, ablation, A/B, costs and saved reports."""
    eval_memory = commands.add_parser(
        "memory",
        help="measure whether a search finds the newest fact when a fact changed: 42 owner facts saved over time, "
        "some replaced, and a question each (no model is asked; it embeds with the model of [memory] when asked to)",
    )
    eval_memory.add_argument(
        "--embeddings",
        choices=["scripted", "configured"],
        default="scripted",
        help="scripted: offline, with embeddings made from measured cosines; configured: the embedding model of "
        "[memory] (default: scripted)",
    )
    eval_speed = commands.add_parser(
        "speed",
        help="play the speed set (five browser tasks on a local site) and print what each took: passes, wall seconds, "
        "model calls, single-step acts, time to the first token, context (this spends the tokens of that model)",
    )
    eval_speed.add_argument(
        "--model", default=None, help="provider:model; the main model of the configuration if omitted"
    )
    eval_speed.add_argument("--repeat", type=int, default=3, help="play every task this many times (default 3)")
    eval_speed.add_argument(
        "--effort",
        choices=["off", "on", "minimal", "low", "medium", "high", "xhigh", "max"],
        default=None,
        help="how hard the model thinks on every attempt ([models] effort if omitted): the speed of a level, measured",
    )
    eval_speed.add_argument(
        "--report",
        dest="reports",
        action="append",
        default=[],
        help="print the table of a saved report instead of playing; give two to compare a baseline with a later run",
    )
    eval_suite = commands.add_parser(
        "suite",
        help="build the suite of real runs: your runs of the last days (those that went wrong first), the catalog's "
        "golden tasks and your own cases in evals/real/owner.json (reads the record, calls no model)",
    )
    eval_suite.add_argument("--days", type=int, default=30, help="the runs started in this many days (default 30)")
    eval_suite.add_argument("--size", type=int, default=40, help="the most cases of the suite (default 40)")
    eval_real = commands.add_parser(
        "real",
        help="play the suite of real runs against a model and grade each attempt on its tools' order and its ending "
        "(this spends the tokens of that model)",
    )
    eval_real.add_argument(
        "--model", default=None, help="provider:model; the main model of the configuration if omitted"
    )
    eval_real.add_argument("--repeat", type=int, default=1, help="play every case this many times")
    eval_ablate = commands.add_parser(
        "ablate",
        help="play real goals with and without a skill or a note, and have a model pick the better answer blind "
        "(this spends the tokens of both models)",
    )
    eval_ablate.add_argument("--skill", default=None, help="the skill or learned skill to ablate")
    eval_ablate.add_argument("--note", default=None, help="the words of a memory note to ablate")
    eval_ablate.add_argument(
        "--case", dest="cases", action="append", default=[], help="a case of the suite to play; give it again for more"
    )
    eval_ablate.add_argument("--parts", action="store_true", help="also play the skill with each of its parts left out")
    eval_ablate.add_argument("--model", default=None, help="provider:model playing; the main model if omitted")
    eval_ablate.add_argument("--judge", default=None, help="provider:model judging; the review model if omitted")
    eval_ab = commands.add_parser(
        "ab",
        help="play the cases of the suite of real runs in two arms (A twice, for the noise band, and B), have a model "
        "pick the better answer of each pair blind, and say whether B beats, ties or loses to A "
        "(this spends the tokens of both models)",
    )
    for arm in ("a", "b"):
        eval_ab.add_argument(f"--{arm}-prompt", default=None, help=f"the system prompt's style of arm {arm.upper()}")
        eval_ab.add_argument(
            f"--{arm}-tool-surface", default=None, help=f"the tool surface of arm {arm.upper()} (full, grouped, auto)"
        )
    eval_ab.add_argument(
        "--case", dest="cases", action="append", default=[], help="a case of the suite to play; give it again for more"
    )
    eval_ab.add_argument("--model", default=None, help="provider:model playing; the main model if omitted")
    eval_ab.add_argument("--judge", default=None, help="provider:model judging; the main model if omitted")
    eval_ab.add_argument(
        "--profile",
        choices=["default", "owner"],
        default="default",
        help="the settings the golden cases are played under (a case of your real runs never plays as yolo)",
    )
    eval_costs = commands.add_parser(
        "costs",
        help="what each tool and skill call cost in tokens, per day (reads the record, calls no model)",
    )
    eval_costs.add_argument("--days", type=int, default=7, help="the runs started in this many days (default 7)")
    eval_report = commands.add_parser(
        "report", help="show the score of saved eval runs and compare them (all saved runs if no file is given)"
    )
    eval_report.add_argument("files", nargs="*", help="report files written by 'dotx eval run'")


def _add_stats_command(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``stats``: the numbers about runs, failures, the weekly completion rate and the prompt baseline."""
    stats = commands.add_parser(
        "stats", help="numbers about the runs that really happened: how they ended, tokens and tool errors per model"
    )
    stats.add_argument(
        "view",
        nargs="?",
        choices=["failures", "prompt", "completion"],
        default=None,
        help="failures: why the runs did not end done, by source, model, last tool, open acts and the goal check; "
        "completion: the weekly completion rate, done over started, by provider and by schedule; "
        "prompt: the baseline of the prompt and tool diet (what runs carried, which tools and groups they used, the "
        "cache and the first word, by source, harness, provider and mode)",
    )
    stats.add_argument("--days", type=int, default=None, help="only the runs of the last N days (default 30)")
    stats.add_argument(
        "--weeks", type=int, default=None, help="completion: the last N weeks, a week being seven days (default 4)"
    )
    stats.add_argument(
        "--since", type=date.fromisoformat, default=None, metavar="DATE", help="prompt: runs from this UTC date on"
    )
    stats.add_argument(
        "--until", type=date.fromisoformat, default=None, metavar="DATE", help="prompt: runs before this UTC date"
    )
    stats.add_argument(
        "--json", dest="json_path", metavar="FILE", default=None, help="prompt: also write the report as JSON here"
    )
    stats.add_argument(
        "--by",
        choices=["model", "site", "tool", "all"],
        default="all",
        help="what to show: the numbers per model, the act calls per site, tool health, or all of them",
    )
    stats.add_argument(
        "--run", metavar="ID", default=None, help="the numbers of one run instead: what it cost and where"
    )


def _add_autonomy_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``autonomy``: how autonomous Dot is, measured from what its tasks really did."""
    autonomy = commands.add_parser("autonomy", help="how autonomous Dot is, measured from what its tasks really did")
    autonomy_commands = autonomy.add_subparsers(dest="autonomy_action", required=True)
    autonomy_report = autonomy_commands.add_parser(
        "report",
        help="the scorecard of the tasks: verified completion, asks per task, revert rate, time from evidence to "
        "decision, and whether the revert rate rose week over week",
    )
    autonomy_report.add_argument("--days", type=int, default=7, help="only the tasks of the last N days")


def _add_replay_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``replay``: read a saved run as a trace and decide it again offline, no model."""
    replay = commands.add_parser("replay", help="read a saved run as a trace and decide it again offline, no model")
    replay_commands = replay.add_subparsers(dest="replay_action", required=True)
    replay_check = replay_commands.add_parser(
        "check",
        help="whether the run's trace is recovered, which spans cannot be replayed and why, and whether today's code "
        "reproduces the failure it recorded; reads Dot's record opened read-only",
    )
    replay_check.add_argument("run_id", metavar="RUN", help="the id of the run")
    replay_check.add_argument("--json", dest="as_json", action="store_true", help="print the check as one JSON line")


def _add_perf_command(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``perf``: where the runs' seconds went, stage by stage."""
    perf = commands.add_parser(
        "perf",
        help="where the runs' seconds went, stage by stage: n, p50, p95, p99, the longest and how many took over 3 s",
    )
    perf.add_argument("--window", choices=["24h", "7d"], default="24h", help="the last 24 hours (default) or 7 days")
    perf.add_argument(
        "--budget",
        metavar="STAGE=SECONDS",
        action="append",
        default=[],
        help="exit 1 when a stage's slowest row of the window is over these seconds, e.g. gap_daemon=0.05",
    )


def _add_bench_command(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``bench``: what Dot's own pipeline costs here."""
    bench = commands.add_parser(
        "bench",
        help="what Dot's own pipeline costs here: the shell guard, the vault mask and an event's JSON, in microseconds",
    )
    bench.add_argument("--iterations", type=int, default=200, help="how many times each path is measured (default 200)")
    bench.add_argument(
        "--json", dest="as_json", action="store_true", help="print the table as one JSON line, to keep and compare"
    )


def _add_daemon_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``daemon``, ``open`` and ``url``: run the daemon, open its web UI or print its address."""
    commands.add_parser("daemon", help="run Dot in this terminal: the API, the web UI, the agent and the schedules")
    commands.add_parser("open", help="open the web UI of the running daemon in your default browser, signed in")
    commands.add_parser("url", help="print the address of the web UI, with the sign-in token in it")


def _add_service_commands(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``service``: keep the daemon running in the background as a launchd job."""
    service = commands.add_parser("service", help="keep the daemon running in the background (a launchd job)")
    service_commands = service.add_subparsers(dest="service_action", required=True)
    install = service_commands.add_parser(
        "install", help="start the daemon at every login and after a crash; also restarts it"
    )
    install.add_argument(
        "--launcher",
        metavar="PATH",
        default=None,
        help=(
            "the full path of a prebuilt, signed program for Dot.app (the desktop app carries one), copied in place of "
            "the one built with clang, so that Xcode's Command Line Tools are not needed; DOT_APP_LAUNCHER names it "
            "too, and left out, an app made from one is made again from the program it keeps"
        ),
    )
    service_commands.add_parser("uninstall", help="stop the daemon and remove the launchd job")
    service_commands.add_parser("status", help="show whether the job is loaded and the daemon answers")
    service_commands.add_parser(
        "permissions", help="make macOS ask, in the name of the service, for the desktop permissions it lacks"
    )
    restart = service_commands.add_parser("restart", help="restart the daemon now, or once no run works")
    restart.add_argument(
        "--when-idle",
        action="store_true",
        help=(
            "return at once and restart the daemon when no run works (the run that asks included); a run that "
            "changed Dot's code asks for this, never for a launchd job of its own"
        ),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dotx", description="Dot: an autonomous agent for your Mac.")
    commands = parser.add_subparsers(dest="name", required=True)

    _add_run_commands(commands)
    _add_model_commands(commands)
    _add_diagnostic_commands(commands)
    _add_setup_command(commands)
    _add_browser_commands(commands)
    _add_desktop_commands(commands)
    _add_memory_commands(commands)
    _add_schedule_commands(commands)
    _add_hooks_commands(commands)
    _add_import_commands(commands)
    _add_mcp_commands(commands)
    _add_skills_commands(commands)
    _add_playbooks_commands(commands)
    _add_prune_command(commands)
    _add_review_commands(commands)
    _add_backup_commands(commands)
    _add_scope_commands(commands)
    _add_undo_command(commands)
    _add_impossible_commands(commands)
    _add_eval_commands(commands)
    _add_stats_command(commands)
    _add_autonomy_commands(commands)
    _add_replay_commands(commands)
    _add_perf_command(commands)
    _add_bench_command(commands)
    _add_daemon_commands(commands)
    _add_service_commands(commands)
    return parser


_STATS_DEFAULT_DAYS: int = 30


def _completion_arguments(
    parser: argparse.ArgumentParser, raw: dict[str, object], own: dict[str, object], weeks: object
) -> dict[str, object]:
    """The arguments of ``dotx stats completion`` (item 3253), which takes ``--weeks`` and nothing else."""
    if (
        raw["by"] != "all"
        or raw["run"] is not None
        or raw["days"] is not None
        or any(value is not None for value in own.values())
    ):
        parser.error("dotx stats completion takes --weeks only, not --days, --by or --run")
    return {"name": "stats-completion", "weeks": 4 if weeks is None else weeks}


def _stats_arguments(parser: argparse.ArgumentParser, raw: dict[str, object], view: object) -> dict[str, object]:
    """The arguments of a ``dotx stats`` command as the command of its view takes them: ``failures``, ``prompt`` and
    ``completion`` are commands of their own (items 2612, 3006 and 3253), each with the options that are its alone;
    any other command is returned as it was."""
    if raw["name"] != "stats":
        return raw
    own: dict[str, object] = {key: raw.pop(key) for key in ("since", "until", "json_path")}
    weeks: object = raw.pop("weeks")
    if view == "completion":
        return _completion_arguments(parser, raw, own, weeks)
    if weeks is not None:
        parser.error("--weeks belongs to dotx stats completion")
    if view == "prompt":
        if raw["by"] != "all" or raw["run"] is not None:
            parser.error("dotx stats prompt takes --days or --since and --until, and --json, not --by or --run")
        if raw["days"] is not None and (own["since"] is not None or own["until"] is not None):
            parser.error("dotx stats prompt takes --days or --since and --until, not both")
        return {"name": "stats-prompt", "days": raw["days"], **own}
    if any(value is not None for value in own.values()):
        parser.error("--since, --until and --json belong to dotx stats prompt")
    days: object = _STATS_DEFAULT_DAYS if raw["days"] is None else raw["days"]
    if view == "failures":
        if raw["by"] != "all" or raw["run"] is not None:
            parser.error("dotx stats failures takes --days only, not --by or --run")
        return {"name": "stats-failures", "days": days}
    return {**raw, "days": days}


# Commands whose subparser writes ``<name>_action`` and dispatches as ``<name>-<action>``.
_ACTION_FAMILIES: frozenset[str] = frozenset(
    {
        "auth",
        "autonomy",
        "backup",
        "browser",
        "desktop",
        "eval",
        "hooks",
        "impossible",
        "mcp",
        "memory",
        "playbooks",
        "replay",
        "review",
        "schedule",
        "scope",
        "service",
        "skills",
    }
)
_ACTION_KEYS: frozenset[str] = frozenset(f"{family}_action" for family in _ACTION_FAMILIES)


def _models_arguments(raw: dict[str, object]) -> dict[str, object]:
    """Turn ``models_action`` into ``models-profile`` or ``models`` with its optional provider."""
    cleaned: dict[str, object] = dict(raw)
    models_action: object = cleaned.pop("models_action", None)
    if cleaned.get("name") != "models":
        return cleaned
    if models_action == "profile":
        return {**cleaned, "name": "models-profile"}
    return {**cleaned, "provider": models_action}


def _action_arguments(raw: dict[str, object]) -> dict[str, object]:
    """Fold ``<family>_action`` into ``name`` as ``<family>-<action>`` for every subcommand family."""
    cleaned: dict[str, object] = {key: value for key, value in raw.items() if key not in _ACTION_KEYS}
    name: object = cleaned.get("name")
    if isinstance(name, str) and name in _ACTION_FAMILIES:
        action: object = raw.get(f"{name}_action")
        return {**cleaned, "name": f"{name}-{action}"}
    return cleaned


def parse_command(parser: argparse.ArgumentParser, arguments: list[str]) -> Command:
    namespace: argparse.Namespace = parser.parse_args(arguments)
    raw: dict[str, object] = dict(vars(namespace))
    raw = _models_arguments(raw)
    raw = _action_arguments(raw)
    raw = _stats_arguments(parser, raw, raw.pop("view", None))
    try:
        return COMMAND_ADAPTER.validate_python(raw)
    except ValidationError as exc:
        parser.error(str(exc))


async def dispatch(command: Command) -> int:
    """Carry out ``command`` in the module of its family."""
    family: _Family = cast(_Family, importlib.import_module(_FAMILIES[command.name]))
    return await family.dispatch(command)


def exit_code_of(error: BaseException) -> int:
    """The status a process ends with when ``error`` leaves ``main``: a ``SystemExit``'s own (none is 0, a message 1),
    else 1, Python's for an error not caught."""
    if isinstance(error, SystemExit):
        return error.code if isinstance(error.code, int) else (0 if error.code is None else 1)
    return 1


def main() -> None:
    parser: argparse.ArgumentParser = build_parser()
    command: Command = parse_command(parser, sys.argv[1:])
    if command.name == "daemon":
        # Before anything is opened: the daemon starts itself again with malloc's space-efficient mode (item 730).
        ensure_space_efficient_heap()
    ensure_layout()
    configure_logging("info", False, log_dir() / "dotx.log")
    started: float = time.perf_counter()
    error: BaseException | None = None
    code: int = 1
    try:
        code = asyncio.run(dispatch(command))
    except DotError as exc:
        # On record in dotx.log too, so that a daemon that keeps failing to start (a configuration it refuses, an
        # address taken) says why where the log is read, not only in the stderr of its launchd job.
        error = exc
        log.error("command_failed", command=command.name, error=exc.message, context=exc.context)
        sys.stderr.write(f"error: {exc}\n")
        code = 2
    except (KeyboardInterrupt, asyncio.CancelledError) as exc:
        error = exc
        code = 130
    except BaseException as exc:
        error = exc
        code = exit_code_of(exc)
        raise
    finally:
        # One line per command (item 2620), so the commands nobody runs can be found: its name only, never its
        # arguments (a goal, a path), and of an error its class, never its message. The daemon never ends.
        if command.name != "daemon":
            log.info(
                "cli_command_ran",
                command=command.name,
                exit_code=code,
                seconds=round(time.perf_counter() - started, 3),
                error=None if code == 0 or error is None else type(error).__name__,
            )
    sys.exit(code)


if __name__ == "__main__":
    main()
