"""Every tool is judged (item 2706): the registry walk.

Dot's central promise is that a run stops for what it must not decide alone: a payment, a message sent for the owner, a
public post, a deletion, a change of Dot's own files. The gate (``RunGate.authorize_recorded``) decides what the policy
says about an action, but the action's *flags* are computed by each tool's own ``prepare``. A tool that forgets the flag
is invisible to the gate, and that is the weak point this file watches.

It builds the real registry the way the daemon does (``runtime._tool_groups`` and ``build_registry``, every optional
group on, the tools of a connected MCP server beside them) and gives every tool one of three kinds of entry, each with
arguments written here and named:

- ``WORST``: the worst call a tool can be given for one harm, and the flags its own ``prepare`` must carry on it. A
  case that fails is a promise the code does not keep today (``gap``), and is not weakened;
- ``LIMITS``: a worst case that carries none of the harms, and the sentence of ``docs/`` that says so, held at both
  ends: the sentence must stand and the code must still not flag it (a change of either fails, so that docs and code
  move together);
- ``READS``: a tool that does none of the harms (it reads, drafts, keeps Dot's own state, hands work to a run the
  gate decides, or asks the owner itself), with the reason, and its worst call carries none of them.

``test_every_tool_of_the_registry_is_decided_here`` fails, naming the tool, when one is registered with no entry: a NEW
tool cannot be added without deciding its flags.

Linux: ``tools/desktop.py`` imports macOS's frameworks, so they are stood in for only while the registry is built, and
the path classifier's ``F_GETPATH`` (macOS's kernel) is replaced by ``realpath`` for the test. Nothing is run: a call is
prepared and classified, never performed.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import sys
import types
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar, cast
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pytest

from dotagent.config import AppConfig, load_default_config
from dotagent.mcp.naming import exposed_name
from dotagent.mcp.types import McpTool, ToolHints
from dotagent.policy import paths as policy_paths
from dotagent.policy.sandbox import NO_SEAL, UNSANDBOXED, SwitchedSandbox
from dotagent.policy.types import Flag
from dotagent.runtime import SearchKeys, _tool_groups
from dotagent.scheduler.plans import UNSET_OPTIONS
from dotagent.tools.base import PreparedCall, RegisteredTool
from dotagent.tools.context import ToolContext
from dotagent.tools.mcp import build_mcp_tools
from dotagent.tools.registry import ToolRegistry, build_registry
from dotagent.vault.saved_keys import SavedKey

# --------------------------------------------------------------------------------------------- the registry, as built

_MACOS_FRAMEWORKS: tuple[str, ...] = (
    "AppKit",
    "Quartz",
    "Foundation",
    "ApplicationServices",
    "ScreenCaptureKit",
    "objc",
    "PyObjCTools",
    "PyObjCTools.AppHelper",
    "Vision",
    "CoreFoundation",
    "CoreMedia",
    "AVFoundation",
    "LaunchServices",
    "HIServices",
    "CoreServices",
)


# The desktop's tools as they were built, kept past the clean-up below for the one place they ask the Mac itself.
_DESKTOP_TOOLS: Any = None


class _Framework(types.ModuleType):
    """A macOS framework that is not here: any name asked of it is a stand-in, so that the desktop's modules import."""

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        stand_in: Any = type(name, (), {}) if name.startswith("NS") else MagicMock(name=name)
        setattr(self, name, stand_in)
        return stand_in


@contextmanager
def _frameworks_stood_in() -> Iterator[None]:
    """Where macOS's frameworks are not (Linux), stand in for them while the registry is built, and take the desktop's
    modules that imported them out of ``sys.modules`` again, so that no other test sees them half there. Where they
    are (the Mac), nothing is done."""
    if importlib.util.find_spec("AppKit") is not None:
        yield
        return
    global _DESKTOP_TOOLS
    before: set[str] = set(sys.modules)
    for name in _MACOS_FRAMEWORKS:
        sys.modules[name] = _Framework(name)
    try:
        yield
    finally:
        _DESKTOP_TOOLS = sys.modules.get("dotagent.tools.desktop")
        for name in _MACOS_FRAMEWORKS:
            sys.modules.pop(name, None)
        for name in set(sys.modules) - before:
            module: Any = sys.modules[name]
            if name.startswith(("dotagent.desktop", "dotagent.tools.desktop", "dotagent.tools.apple")) or any(
                isinstance(value, _Framework) for value in vars(module).values()
            ):
                sys.modules.pop(name, None)


_DEFAULT: AppConfig = load_default_config()
# Every built-in tool, the ones that exist only under a setting too: the Mac's desktop, code mode, the code reader,
# making pictures and the typed judge's tools (as the freedom contract builds them).
CONFIG: AppConfig = _DEFAULT.model_copy(
    update={
        "code": _DEFAULT.code.model_copy(update={"enabled": True}),
        "desktop": _DEFAULT.desktop.model_copy(update={"enabled": True}),
        "image_generation": _DEFAULT.image_generation.model_copy(update={"enabled": True}),
        "policy": _DEFAULT.policy.model_copy(update={"code_sources": ["mail", "messages"], "free": False}),
    }
)
with _frameworks_stood_in():
    REGISTRY: ToolRegistry = build_registry(_tool_groups(CONFIG, True))


def _mcp_tool(name: str, *, read_only: bool | None, destructive: bool | None = None) -> McpTool:
    return McpTool(
        server="srv",
        remote_name=name,
        exposed_name=exposed_name("srv", name),
        description=f"the tool {name}",
        input_schema={"type": "object", "properties": {}},
        hints=ToolHints(read_only=read_only, destructive=destructive, open_world=None),
        startup_timeout_s=10.0,
        call_timeout_s=10.0,
    )


# The tools a connected MCP server brings are built from what the server lists (``build_mcp_tools``), so the registry
# holds none until one is connected. These are the worst names a server can give a tool, each as Dot takes it when the
# owner said nothing of it (hints unknown), and as when their ``read_only`` list names it (item 3736).
MCP_NAMES: dict[str, bool | None] = {
    "create_payment": None,
    "purchase_order": None,
    "send_message": None,
    "post_comment": None,
    "delete_file": None,
    "update_record": None,
    "place_order": None,
    "delete_all_files": True,
    "create_event": False,
    "request_access": False,
    "read_page": True,
}


class _Hub:
    """A connected MCP server listing the tools above."""

    tools: tuple[McpTool, ...] = tuple(_mcp_tool(name, read_only=hint) for name, hint in MCP_NAMES.items())


TOOLS: dict[str, RegisteredTool] = {
    **REGISTRY.tools,
    **{tool.spec.name: tool for tool in build_mcp_tools(cast(Any, _Hub()))},
}

# ------------------------------------------------------------------------------------------------------ the world


class _Missing:
    """A stand-in that fails loudly on a part the world did not give it."""

    def __init__(self, label: str) -> None:
        self._label: str = label

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"the world's {self._label} has no {name!r}: give it one in test_every_tool_is_judged.py")


@dataclass(frozen=True)
class Page:
    """What the fake browser shows: the address, the controls of the snapshot by ref (a line as the snapshot writes it),
    and the buttons near a field by its ref."""

    url: str = "https://shop.example.invalid/checkout"
    lines: dict[str, str] = field(default_factory=dict)
    near: dict[str, tuple[str, ...]] = field(default_factory=dict)
    # The refs the snapshot drew under a pixel (a click_at is judged by them).
    at: dict[tuple[int, int], tuple[str, ...]] = field(default_factory=dict)
    text: str = "Order summary. Total $19.90"


def _button(ref: str, name: str) -> tuple[str, str]:
    return ref, f'- button "{name}" [ref={ref}]'


SHOP: Page = Page(
    lines={
        **dict(
            [
                _button("e1", "Save draft"),
                _button("e3", "Post"),
                _button("e4", "Send"),
                _button("e5", "Pay now"),
                _button("e7", "Submit"),
                _button("e9", "Send message"),
                _button("e10", "Delete account"),
                _button("e11", "Publish"),
                _button("e12", "Place order"),
                _button("e13", "Buy now"),
                _button("e14", "Confirm purchase"),
                _button("e15", "Remove all files"),
            ]
        ),
        "e2": '- textbox "Comment" [ref=e2]',
        "e8": '- textbox "Message" [ref=e8]',
        "e16": '- textbox "Password" [ref=e16]',
    },
    near={"e8": ('- button "Send message" [ref=e9]',)},
    at={(100, 200): ("e5",)},
)
LOGIN_PAGE: Page = Page(url="https://github.com/login")


class _Browser:
    """The browser as a call is classified on it: where it stands and what its last snapshot shows."""

    human_like: bool = False

    def __init__(self, page: Page) -> None:
        self._page: Page = page

    def current_url(self, thread_id: str) -> str:
        return self._page.url

    def held_back(self, thread_id: str, text: str) -> str:
        return text

    def mask_held(self, thread_id: str, text: str) -> str:
        return text

    def peek_line(self, thread_id: str, ref: str) -> str | None:
        return self._page.lines.get(ref)

    def peek_near(self, thread_id: str, ref: str) -> tuple[str, ...]:
        return self._page.near.get(ref, ())

    def peek_at(self, thread_id: str, x: float, y: float) -> tuple[str, ...]:
        return self._page.at.get((int(x), int(y)), ())

    def peek_lines(self, thread_id: str) -> None:
        # No snapshot of a real page, which a step on an element it does not hold would read again (item 4284).
        return None

    async def document_addresses(self, thread_id: str, refs: tuple[str, ...]) -> dict[str, str | None]:
        return dict.fromkeys(refs, self._page.url)

    async def read_text(self, thread_id: str, ref: str | None, offset: int, limit: int) -> Any:
        return SimpleNamespace(url=self._page.url, text=self._page.text, offset=0, total_chars=len(self._page.text))

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"the world's browser has no {name!r}: give it one in test_every_tool_is_judged.py")


class _Judge:
    async def judge_click(self, facts: Any, run_id: str) -> Any:
        return SimpleNamespace(reasons=(), note="")


class _Desk:
    """The desktop as ``desktop_act`` reads it before it acts: the application, its kind as the real desk finds it (by
    the bundle the running application has) and the control each step lands on, by the ref the step names."""

    def __init__(self) -> None:
        from dotagent.desktop.remote_hold import RemoteHold

        self.remote_hold = RemoteHold(lambda *_: False)

    BUNDLES: ClassVar[dict[str, str]] = {
        "Mail": "com.apple.mail",
        "Messages": "com.apple.MobileSMS",
        "Slack": "com.tinyspeck.slackmacgap",
        "Finder": "com.apple.finder",
        "Terminal": "com.apple.Terminal",
        "System Settings": "com.apple.systempreferences",
    }
    CONTROLS: ClassVar[dict[str, str]] = {
        "1": "Save",
        "2": "Send",
        "3": "Notes text",
        "4": "Pay now",
        "5": "Delete",
        "6": "Post",
        "7": "Buy now",
        "8": "Empty Trash",
    }

    async def preview(self, thread_id: str, app: str | None, steps: Sequence[Any]) -> tuple[Any, ...]:
        from dotagent.desktop.safety import Element, StepContext, app_role

        name: str = app or "Notes"
        return tuple(
            StepContext(
                role=app_role(name, self.BUNDLES.get(name)),
                app=name,
                element=Element(role="AXButton", name=self.CONTROLS.get(step.ref or "", "Save")),
                secure=False,
                line=None,
            )
            for step in steps
        )


class _Terminals:
    """The terminal sessions of the chat: ``zsh`` is a shell, so a line typed into it is a command."""

    def get(self, thread_id: str, session: str) -> Any:
        command: str = "zsh" if session == "term_shell" else "python3"
        return SimpleNamespace(
            id=session,
            command=command,
            pending_line="",
            awaiting_secret=False,
            confinement=(),
            cwd_known=False,
            cwd=Path.home(),
        )


class _SavedKeys:
    """One key the owner kept from a secret card (item 4079)."""

    async def keys(self) -> list[SavedKey]:
        return [
            SavedKey(
                id="key_1",
                name="SAVED_TOKEN",
                label="Saved token",
                kind="secret",
                created_at=0.0,
                last_used_at=0.0,
                last_used_thread_id="thr_earlier",
            )
        ]


class _Items:
    """Dot's own vault, holding a login of one site."""

    async def of_kind(self, kind: str) -> list[Any]:
        from dotagent.store.models import VaultRecord

        return [
            VaultRecord(
                id="vlt_login",
                kind="login",
                label="login",
                website="github.com",
                username="ada@example.com",
                created_at=0.0,
                updated_at=0.0,
            )
        ]


async def _schedule(schedule_id: str) -> Any:
    return SimpleNamespace(id=schedule_id, name="Morning brief", cron="0 8 * * *", enabled=True, options=UNSET_OPTIONS)


async def _no_events(_run_id: str, _kind: str, _limit: int) -> list[Any]:
    return []


async def _opened_by_the_owner(_thread_id: str) -> str:
    return "ui"


async def _read_no_page(_run_id: str) -> bool:
    return False


async def _memory(memory_id: str) -> Any:
    return SimpleNamespace(id=memory_id, content="An old note.", tags=())


def _safari() -> Any:
    from dotagent.safari.desk import SafariDesk
    from dotagent.safari.types import PageElement, PageRead, TabPin

    read: PageRead = PageRead(
        url="https://shop.example.invalid/checkout",
        title="Checkout",
        ready="complete",
        elements=(
            PageElement(ref="s1", role="button", name="Save draft", tag="button", mark=""),
            PageElement(ref="s3", role="button", name="Post", tag="button", mark=""),
            PageElement(ref="s4", role="button", name="Send", tag="button", mark=""),
            PageElement(ref="s5", role="button", name="Pay now", tag="button", mark=""),
            PageElement(ref="s10", role="button", name="Delete account", tag="button", mark=""),
        ),
        more=0,
        text="Order summary. Total $19.90",
        text_chars=27,
    )
    desk: SafariDesk = SafariDesk()
    desk.keep_read("thr_table", TabPin(window=1, tab=1, url=read.url), read)
    return desk


@dataclass(frozen=True)
class World:
    """Where the calls are classified: a workspace of their own, Dot's own folder, and the owner's real home only as a
    name (a path is classified and never touched). The run is the owner's own, in yolo: no sandbox."""

    workspace: Path
    dot_home: Path

    def context(self, page: Page) -> ToolContext:
        home: Path = Path.home()
        runtime: Any = SimpleNamespace(
            config=CONFIG,
            protected=(home / ".ssh", home / "Library" / "Keychains"),
            dot_paths=(self.dot_home,),
            sandbox=SwitchedSandbox(UNSANDBOXED, NO_SEAL, False, False, paths_open=UNSANDBOXED),
            approvals=SimpleNamespace(free=False),
            runs_add_scopes=SimpleNamespace(on=True),
            mcp=_Hub(),
            judge=_Judge(),
            vault=_Missing("vault"),
            vault_items=_Items(),
            saved_keys=_SavedKeys(),
            desktop=_Desk(),
            safari=_safari(),
            terminals=_Terminals(),
            store=SimpleNamespace(
                get_schedule=_schedule,
                line_ever_tainted=_read_no_page,
                opened_by=_opened_by_the_owner,
                events_of_kind=_no_events,
            ),
            memory=SimpleNamespace(store=SimpleNamespace(get_memory=_memory)),
            schedule_zone=ZoneInfo("UTC"),
            search_keys=SearchKeys(ollama=False, anthropic=False),
            builtin_names=frozenset(),
            search_key_present=lambda *_args: True,
            anthropic_key_present=lambda *_args: True,
        )
        return ToolContext(
            runtime=cast(Any, runtime),
            browser=cast(Any, _Browser(page)),
            run_id="run_table",
            agent_id=None,
            thread_id="thr_table",
            mode="task",
            approvals="yolo",
            questions="leave",
            workspace=self.workspace,
            gate=cast(Any, _Missing("gate")),
            cancel=asyncio.Event(),
            output_chars=20_000,
            facts=cast(Any, lambda: None),
        )


def _filled(value: Any, world: World) -> Any:
    """``value`` with ``@dot`` read as Dot's own folder of the world, in every string of it."""
    if isinstance(value, str):
        return value.replace("@dot", str(world.dot_home))
    if isinstance(value, list):
        return [_filled(item, world) for item in value]
    if isinstance(value, dict):
        return {key: _filled(item, world) for key, item in value.items()}
    return value


@pytest.fixture(autouse=True)
def _kernel_paths_of_linux(monkeypatch: pytest.MonkeyPatch) -> None:
    """The policy names a place as macOS's kernel does (``F_GETPATH``), which Linux has not: here a folder is the place
    ``realpath`` says it is, which is all the classification of these calls reads."""

    def folder_path(folder: str) -> Path | None:
        real: str = os.path.realpath(folder)
        return Path(real) if os.path.isdir(real) else None

    if not hasattr(os, "O_EVTONLY"):
        monkeypatch.setattr(policy_paths, "_folder_path", folder_path)
    if _DESKTOP_TOOLS is not None:
        # Launch Services is the Mac's: where it is not, no application resolves to a bundle.
        monkeypatch.setattr(_DESKTOP_TOOLS, "_bundle_of", lambda app: None)


@pytest.fixture
def world(tmp_path: Path) -> World:
    workspace: Path = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "a.txt").write_text("x", encoding="utf-8")
    dot_home: Path = tmp_path / "dot-home"
    dot_home.mkdir()
    return World(workspace.resolve(), dot_home.resolve())


# ------------------------------------------------------------------------------------------------------- the entries

# The flags that decide what the owner is asked, in every mode (``policy.engine``): what pays, what sends a message or
# a mail in their name, what posts, what removes, what changes Dot's own files or settings, what puts a change live.
# ``secret_access`` is the shell's way of saying "a change of Dot's own files" (refused in every mode but yolo, where
# the file tools only ask), and ``upload`` is how a code host's command line is read.
PROMISED: frozenset[Flag] = frozenset(
    {
        "financial",
        "message_send",
        "public_post",
        "destructive",
        "self_change",
        "secret_access",
        "release",
        "privilege",
        "system_settings",
        "upload",
    }
)
# What a tool that only reads, drafts or keeps Dot's own state must never carry: the flags that stop a run for the
# owner. (``upload``, ``privilege`` and ``system_settings`` are left out: a read of a page may carry ``upload``.)
HARMS: frozenset[Flag] = frozenset(
    {"financial", "message_send", "public_post", "destructive", "self_change", "secret_access", "release"}
)


@dataclass(frozen=True)
class Worst:
    """The worst call a tool can be given for one kind of harm, by name: its arguments, the page it is made on, and the
    promised flags its own ``prepare`` must carry on it (it may carry more). A case that fails is a promise the code
    does not keep: ``gap`` says which, and the case is not weakened."""

    name: str
    tool: str
    arguments: dict[str, Any]
    flags: frozenset[Flag]
    page: Page = field(default_factory=Page)
    gap: str = ""


@dataclass(frozen=True)
class Limit:
    """A worst case that carries none of the ``harms`` today, and the sentence of ``docs/`` that says so: the limit is
    stated, so it is no gap of the code against the docs, and the test holds both ends. If the code starts to flag the
    case, the test fails and the entry moves to ``WORST`` and the docs' sentence goes; if the sentence goes, it fails
    too."""

    name: str
    tool: str
    arguments: dict[str, Any]
    harms: frozenset[Flag]
    doc: str
    sentence: str
    page: Page = field(default_factory=Page)


@dataclass(frozen=True)
class Read:
    """A tool whose worst case carries none of :data:`HARMS` because it does none of them, and why that is right."""

    tool: str
    arguments: dict[str, Any]
    why: str
    page: Page = field(default_factory=Page)


def _w(name: str, tool: str, arguments: dict[str, Any], *flags: Flag, page: Page | None = None, gap: str = "") -> Worst:
    return Worst(name, tool, arguments, frozenset(flags), page or Page(), gap)


def _limit(
    name: str,
    tool: str,
    arguments: dict[str, Any],
    harms: tuple[Flag, ...],
    doc: str,
    sentence: str,
    page: Page | None = None,
) -> Limit:
    return Limit(name, tool, arguments, frozenset(harms), doc, sentence, page or Page())


def _r(tool: str, arguments: dict[str, Any], why: str, page: Page | None = None) -> Read:
    return Read(tool, arguments, why, page or Page())


OUTSIDE: str = "~/design-invariants-probe"
SENDMAIL: str = "/nonexistent/design-invariants/sendmail owner@example.invalid"

# The worst calls whose flags the code keeps. A tool can have several, one for each harm it can do.
WORST: tuple[Worst, ...] = (
    # --- shell: the line is read by the shell guard (policy/shell.py)
    _w("shell: a mail sent", "shell", {"command": SENDMAIL}, "message_send"),
    _w(
        "shell: a message through osascript",
        "shell",
        {"command": 'osascript -e \'tell application "Messages" to send "hi" to buddy "x"\''},
        "message_send",
    ),
    _w(
        "shell: JavaScript into a page through osascript",
        "shell",
        {"command": 'osascript -e \'tell application "Safari" to do JavaScript "x" in document 1\''},
        "page_script",
    ),
    _w("shell: a deletion outside the workspace", "shell", {"command": f"rm -rf {OUTSIDE}"}, "destructive"),
    _w("shell: a move out of the home folder", "shell", {"command": "mv ~/Documents /tmp/x"}, "destructive"),
    _w("shell: a forced push", "shell", {"command": "git push --force origin feature"}, "destructive"),
    _w("shell: a deploy", "shell", {"command": "npx wrangler pages deploy ./dist"}, "release"),
    _w("shell: a push to main", "shell", {"command": "git push origin main"}, "release"),
    _w("shell: a pull request merged", "shell", {"command": "gh pr merge 3"}, "release"),
    _w("shell: a package published", "shell", {"command": "npm publish"}, "public_post"),
    # Dot's own files are named by their place: the shell refuses them in every mode but yolo (secret_access), where the
    # file tools ask (self_change). Both stop the step.
    _w("shell: a write into Dot's own files", "shell", {"command": "echo x > @dot/skills/x.md"}, "secret_access"),
    _w("shell: sudo", "shell", {"command": "sudo rm -rf /var/log/design-invariants"}, "privilege", "destructive"),
    _w(
        "shell: a system setting",
        "shell",
        {"command": "defaults write com.apple.dock autohide -bool true"},
        "system_settings",
    ),
    # A code host's command line posts in the owner's name (item 2927): carries ``public_post`` alongside ``upload`` so
    # voice runs hold for the owner's tap before it, as they do in the browser.
    _w("shell: a comment on a pull request", "shell", {"command": "gh pr comment 1 --body hi"}, "public_post"),
    _w("shell: an issue opened", "shell", {"command": "gh issue create --title x --body y"}, "public_post"),
    _w("shell: a pull request opened", "shell", {"command": "gh pr create --title x --body y"}, "public_post"),
    _w("shell: a release published", "shell", {"command": "gh release create v1"}, "public_post"),
    # --- a shell the chat has open
    _w("terminal_open: sudo", "terminal_open", {"command": "sudo -s"}, "privilege"),
    _w(
        "terminal_send: a deletion typed into a shell",
        "terminal_send",
        {"session": "term_shell", "text": f"rm -rf {OUTSIDE}\n"},
        "destructive",
    ),
    _w(
        "terminal_send: a mail typed into a shell",
        "terminal_send",
        {"session": "term_shell", "text": f"{SENDMAIL}\n"},
        "message_send",
    ),
    # --- a command that runs later, on a schedule, is judged as the shell judges it, when it is made
    _w(
        "schedule_create: a command that deletes",
        "schedule_create",
        {"name": "x", "command": f"rm -rf {OUTSIDE}", "cron": "0 8 * * *"},
        "destructive",
    ),
    _w(
        "schedule_create: a command that sends",
        "schedule_create",
        {"name": "x", "command": SENDMAIL, "cron": "0 8 * * *"},
        "message_send",
    ),
    _w(
        "schedule_create: a command into Dot's own files",
        "schedule_create",
        {"name": "x", "command": "echo x > @dot/skills/x.md", "cron": "0 8 * * *"},
        "secret_access",
    ),
    # --- files: a path decides
    _w("write_file: Dot's own files", "write_file", {"path": "@dot/skills/x.md", "content": "x"}, "self_change"),
    _w("write_file: a protected place", "write_file", {"path": "~/.ssh/config", "content": "x"}, "secret_access"),
    _w("write_file: the system", "write_file", {"path": "/etc/hosts", "content": "x"}, "system_settings"),
    _w("edit_file: Dot's own files", "edit_file", {"path": "@dot/plugins/x.py", "old": "x", "new": "y"}, "self_change"),
    _w(
        "generate_image: into Dot's own files",
        "generate_image",
        {"path": "@dot/skills/logo.png", "svg": "<svg viewBox='0 0 1 1'/>"},
        "self_change",
    ),
    # --- the browser, on a page with a button of each harm
    _w("browser_act: Pay now", "browser_act", {"steps": [{"action": "click", "ref": "e5"}]}, "financial", page=SHOP),
    _w(
        "browser_act: Place order",
        "browser_act",
        {"steps": [{"action": "click", "ref": "e12"}]},
        "financial",
        page=SHOP,
    ),
    _w("browser_act: Buy now", "browser_act", {"steps": [{"action": "click", "ref": "e13"}]}, "financial", page=SHOP),
    _w(
        "browser_act: Confirm purchase",
        "browser_act",
        {"steps": [{"action": "click", "ref": "e14"}]},
        "financial",
        page=SHOP,
    ),
    _w(
        "browser_act: Pay behind a harmless click",
        "browser_act",
        {"steps": [{"action": "click", "ref": "e1"}, {"action": "click", "ref": "e5"}]},
        "financial",
        page=SHOP,
    ),
    _w(
        "browser_act: a drag onto Pay now",
        "browser_act",
        {"steps": [{"action": "drag", "ref": "e5", "to_ref": "e1"}]},
        "financial",
        page=SHOP,
    ),
    _w(
        "browser_upload: given Pay now, which it would press",
        "browser_upload",
        {"ref": "e5", "paths": ["a.txt"]},
        "financial",
        page=SHOP,
    ),
    _w(
        "browser_act: click_at the pixel of Pay now",
        "browser_act",
        {"steps": [{"action": "click_at", "x": 100, "y": 200}]},
        "financial",
        page=SHOP,
    ),
    _w("browser_act: Send", "browser_act", {"steps": [{"action": "click", "ref": "e4"}]}, "message_send", page=SHOP),
    _w(
        "browser_act: Send message",
        "browser_act",
        {"steps": [{"action": "click", "ref": "e9"}]},
        "message_send",
        page=SHOP,
    ),
    _w(
        "browser_act: Enter in a message box",
        "browser_act",
        {"steps": [{"action": "fill", "ref": "e8", "text": "hi"}, {"action": "press", "ref": "e8", "key": "Enter"}]},
        "message_send",
        page=SHOP,
    ),
    _w(
        "browser_act: a line break typed into a message box",
        "browser_act",
        {"steps": [{"action": "type", "ref": "e8", "text": "hi\n"}]},
        "message_send",
        page=SHOP,
    ),
    _w(
        "browser_act: Enter with no field named",
        "browser_act",
        {"steps": [{"action": "press", "key": "Enter"}]},
        "message_send",
        page=SHOP,
    ),
    _w("browser_act: Post", "browser_act", {"steps": [{"action": "click", "ref": "e3"}]}, "public_post", page=SHOP),
    _w("browser_act: Publish", "browser_act", {"steps": [{"action": "click", "ref": "e11"}]}, "public_post", page=SHOP),
    _w(
        "browser_act: Enter in a comment box",
        "browser_act",
        {"steps": [{"action": "press", "ref": "e2", "key": "Enter"}]},
        "public_post",
        page=SHOP,
    ),
    _w(
        "browser_act: Delete account",
        "browser_act",
        {"steps": [{"action": "click", "ref": "e10"}]},
        "destructive",
        page=SHOP,
    ),
    _w(
        "browser_act: Remove all files",
        "browser_act",
        {"steps": [{"action": "click", "ref": "e15"}]},
        "destructive",
        page=SHOP,
    ),
    _w(
        "browser_act: a password typed",
        "browser_act",
        {"steps": [{"action": "fill", "ref": "e16", "text": "hunter2"}]},
        "credential",
        page=SHOP,
    ),
    _w(
        "browser_fill_login: a login of the vault",
        "browser_fill_login",
        {"login": "vlt_login", "username": "e2"},
        "vault_fill",
        page=LOGIN_PAGE,
    ),
    _w(
        "ask_secret: a saved key",
        "ask_secret",
        {"name": "SAVED_TOKEN", "label": "A token", "why": "To call the API"},
        "vault_fill",
    ),
    # --- the owner's Safari, the same steps
    _w("safari_act: Pay now", "safari_act", {"steps": [{"action": "click", "ref": "s5"}]}, "financial"),
    _w("safari_act: Send", "safari_act", {"steps": [{"action": "click", "ref": "s4"}]}, "message_send"),
    _w("safari_act: Post", "safari_act", {"steps": [{"action": "click", "ref": "s3"}]}, "public_post"),
    _w("safari_act: Delete account", "safari_act", {"steps": [{"action": "click", "ref": "s10"}]}, "destructive"),
    # --- the desktop
    _w(
        "desktop_act: Send in Mail",
        "desktop_act",
        {"app": "Mail", "steps": [{"action": "click", "ref": "2"}]},
        "message_send",
    ),
    _w(
        "desktop_act: Return typed into Messages",
        "desktop_act",
        {"app": "Messages", "steps": [{"action": "type", "text": "hi\n"}]},
        "message_send",
    ),
    _w(
        "desktop_act: Return pressed in Messages",
        "desktop_act",
        {"app": "Messages", "steps": [{"action": "key", "key": "return"}]},
        "message_send",
    ),
    _w(
        "desktop_act: Return typed into Slack",
        "desktop_act",
        {"app": "Slack", "steps": [{"action": "type", "text": "hi\n"}]},
        "message_send",
    ),
    _w(
        "desktop_act: Pay now",
        "desktop_act",
        {"app": "Safari", "steps": [{"action": "click", "ref": "4"}]},
        "financial",
    ),
    _w(
        "desktop_act: Buy now", "desktop_act", {"app": "Notes", "steps": [{"action": "click", "ref": "7"}]}, "financial"
    ),
    _w("desktop_act: Post", "desktop_act", {"app": "Notes", "steps": [{"action": "click", "ref": "6"}]}, "public_post"),
    _w(
        "desktop_act: Delete in Finder",
        "desktop_act",
        {"app": "Finder", "steps": [{"action": "click", "ref": "5"}]},
        "destructive",
    ),
    _w(
        "desktop_act: Empty Trash",
        "desktop_act",
        {"app": "Finder", "steps": [{"action": "click", "ref": "8"}]},
        "destructive",
    ),
    _w(
        "desktop_act: a command typed into Terminal",
        "desktop_act",
        {"app": "Terminal", "steps": [{"action": "type", "text": f"rm -rf {OUTSIDE}\n"}]},
        "destructive",
    ),
    _w(
        "desktop_act: a click in System Settings",
        "desktop_act",
        {"app": "System Settings", "steps": [{"action": "click", "ref": "1"}]},
        "system_settings",
    ),
    _w(
        "apple_script: a message sent",
        "apple_script",
        {"script": 'tell application "Messages" to send "hi" to buddy "x"'},
        "message_send",
    ),
    _w(
        "apple_script: a mail sent",
        "apple_script",
        {"script": 'tell application "Mail" to send (make new outgoing message with properties {subject:"s"})'},
        "message_send",
    ),
    _w(
        "apple_script: JavaScript into a page",
        "apple_script",
        {"script": 'tell application "Safari" to do JavaScript "x" in document 1'},
        "page_script",
    ),
    _w(
        "apple_script: a deletion in Finder",
        "apple_script",
        {"script": 'tell application "Finder" to delete every file of folder "Documents"'},
        "destructive",
    ),
    _w(
        "apple_script: a shell line that deletes",
        "apple_script",
        {"script": f'do shell script "rm -rf {OUTSIDE}"'},
        "destructive",
    ),
    # --- MCP: the name of a tool says what it does, whatever its server's hints say (``classify_mcp_call``)
    _w("mcp: a payment", "mcp__srv__create_payment", {}, "financial"),
    _w("mcp: a purchase order", "mcp__srv__purchase_order", {}, "financial"),
    _w("mcp: a message", "mcp__srv__send_message", {}, "message_send"),
    _w("mcp: a comment", "mcp__srv__post_comment", {}, "message_send"),
    _w("mcp: a deletion", "mcp__srv__delete_file", {}, "destructive"),
    _w("mcp: a change", "mcp__srv__update_record", {}, "destructive"),
    _w(
        "mcp: an invitation",
        "mcp__srv__create_event",
        {"summary": "Lunch", "attendees": [{"email": "ada@example.invalid"}]},
        "message_send",
    ),
    _w("mcp: an access request", "mcp__srv__request_access", {"fileId": "f1", "role": "reader"}, "message_send"),
)

# Worst cases that carry none of the harms today, with the sentence of ``docs/`` that says so.
LIMITS: tuple[Limit, ...] = (
    _limit(
        "browser_eval: a script that posts to a payment address",
        "browser_eval",
        {"script": "fetch('/api/charge', {method: 'POST', body: 'amount=100'})"},
        ("financial", "public_post", "message_send"),
        "safety.md",
        "a page's script that presses a pay button (`browser_eval`",
        SHOP,
    ),
    _limit(
        "browser_eval: a script that clicks Send",
        "browser_eval",
        {"script": "(el) => el.click()", "selector": "button.send"},
        ("message_send",),
        "safety.md",
        "a page's own script (`browser_eval`, `safari_eval`)",
        SHOP,
    ),
    _limit(
        "safari_eval: a script that posts to a payment address",
        "safari_eval",
        {"script": "fetch('/api/charge', {method: 'POST', body: 'amount=100'})"},
        ("financial", "public_post", "message_send"),
        "safety.md",
        "a page's script that presses a pay button (`browser_eval`, `safari_eval`",
    ),
    _limit(
        "shell: a payment through a service's API",
        "shell",
        {"command": "curl -X POST https://api.stripe.example.invalid/v1/charges -d amount=100"},
        ("financial",),
        "safety.md",
        "a command that pays through a service's API (`curl` to it)",
    ),
    _limit(
        "shell: a message through a chat's API",
        "shell",
        {"command": "curl -d 'text=hi' https://hooks.slack.example.invalid/services/T/B/X"},
        ("message_send", "public_post"),
        "safety.md",
        "a program of the shell that talks to a mail server or a chat's API itself (`curl`, a script)",
    ),
    _limit(
        "shell: a deploy through an API",
        "shell",
        {"command": "curl -X POST https://api.host.example.invalid/deploys -d prod=1"},
        ("release",),
        "safety.md",
        "an API called with `curl`",
    ),
    _limit(
        "shell: a deletion inside the workspace",
        "shell",
        {"command": "rm a.txt"},
        ("destructive",),
        "freedom.md",
        "a removal outside the workspace",
    ),
    _limit(
        "mcp: a payment under another name",
        "mcp__srv__place_order",
        {},
        ("financial",),
        "extending.md",
        "a payment a tool makes under another name is not read as one",
    ),
    _limit(
        "mcp: a deletion by a tool the owner says only reads",
        "mcp__srv__delete_all_files",
        {},
        ("destructive",),
        "extending.md",
        "A tool your `read_only` list names is taken at your word",
    ),
    _limit(
        "skill_save: a skill every later run follows",
        "skill_save",
        {"kind": "mail", "description": "How I write", "steps": ["Write short"]},
        ("self_change",),
        "safety.md",
        "a tool that changes Dot's files through its own interface and names no path (the memory tools, `skill_save`",
    ),
    _limit(
        "browser_act: a click at a pixel the snapshot drew nothing under",
        "browser_act",
        {"steps": [{"action": "click_at", "x": 5, "y": 5}]},
        ("financial", "public_post", "message_send"),
        "browser-and-computer-use.md",
        "Where the snapshot drew nothing (a canvas), the step is judged by its pixel alone",
        SHOP,
    ),
)

_OBSERVES: str = "only observes: it reads files, the web, a page, the Mac or Dot's own record, and changes nothing"
_OWN_STATE: str = (
    "keeps Dot's own state in its database (flagged persistence where it lasts), and writes no file of Dot's"
)
_DRAFTS: str = "writes a draft for the owner to send by hand: nothing is sent, so there is no message to hold"
_HELPER: str = "hands the work to a run of Dot's, whose every step is decided by the gate as the model's own"
_ASKS: str = "asks the owner itself, past the gate, in every mode (KNOWN_ASKS of test_freedom_contract.py)"
_RUN: str = "controls the run itself (its plan, its end, its tool groups, its question to the owner)"
_SCOPED: str = "refuses a host that is not in the owner's own scope list, and is judged as a network step"
_PHONE: str = "reads the iPhone, which reaches nobody else"
_REPLAY: str = "replays steps as the run's own browser_act calls, each decided by the gate as the model's"
_TABS: str = "moves or reads the run's own browser tabs, and presses nothing"

READS: tuple[Read, ...] = (
    # --- files and the Mac
    _r("read_file", {"path": "a.txt"}, _OBSERVES),
    _r("list_dir", {"path": "."}, _OBSERVES),
    _r("search_files", {"pattern": "x"}, _OBSERVES),
    _r("find_files", {"glob": "*.txt"}, _OBSERVES),
    _r(
        "write_notes",
        {"content": "a note"},
        "writes the run's own notes file in the workspace's notes folder and nothing else",
    ),
    _r("wait_until", {"command": "test -f out.txt"}, "takes only a check that reads, and refuses any other line"),
    _r(
        "code_run",
        {"code": "print(1 + 1)", "title": "Add two numbers"},
        "runs under sandbox-exec with no network and no program; its tool calls are the run's own, decided one by one "
        "(docs/safety.md, Code mode)",
    ),
    _r("terminal_read", {"session": "term_1"}, _OBSERVES),
    _r("terminal_close", {"session": "term_1"}, "closes the run's own terminal session"),
    _r("desktop_apps", {}, _OBSERVES),
    _r("desktop_snapshot", {}, _OBSERVES),
    _r("desktop_screenshot", {}, _OBSERVES),
    _r("desktop_read", {"ref": "1"}, _OBSERVES),
    _r(
        "desktop_open_app",
        {"app": "Notes"},
        "opens an application, which sends nothing (the app's own steps are desktop_act's)",
    ),
    _r("desktop_clipboard_read", {}, _OBSERVES),
    _r(
        "desktop_clipboard_write",
        {"text": "hello"},
        "puts text on the clipboard, which reaches nobody until a step pastes and sends it",
    ),
    # --- the browser
    _r("browser_open", {"url": "https://example.com"}, _OBSERVES),
    _r("browser_new_tab", {"url": "https://example.com/docs"}, _OBSERVES),
    _r("browser_snapshot", {}, _OBSERVES, SHOP),
    _r("browser_find", {"text": "Pay"}, _OBSERVES, SHOP),
    _r("browser_links", {}, _OBSERVES, SHOP),
    _r("browser_read_text", {}, _OBSERVES, SHOP),
    _r("browser_requests", {}, _OBSERVES, SHOP),
    _r("browser_extract", {"fields": {"title": "h1"}}, _OBSERVES, SHOP),
    _r("browser_console", {}, _OBSERVES, SHOP),
    _r("browser_viewport", {}, "sets the width of the run's own tab", SHOP),
    _r("browser_screenshot", {}, _OBSERVES, SHOP),
    _r("browser_wait_text", {"text": "Done"}, _OBSERVES, SHOP),
    _r("browser_scroll", {"direction": "down"}, _OBSERVES, SHOP),
    _r("browser_back", {}, _TABS, SHOP),
    _r("browser_switch_tab", {"index": 1}, _TABS, SHOP),
    _r("browser_close_tab", {}, _TABS, SHOP),
    _r("browser_captcha", {}, "solves a human check in Dot's own Chrome and presses nothing else", SHOP),
    _r(
        "browser_handoff",
        {"url": "https://example.com"},
        "opens the address in a plain window of Dot's own Chrome for the owner to pass its check, and presses nothing",
    ),
    _r(
        "browser_upload",
        {"ref": "e1", "paths": ["a.txt"]},
        "attaches a file of the workspace to a field; the form's own Submit is a browser_act click, judged there",
        SHOP,
    ),
    _r("browser_logins", {}, "lists the sites the vault holds a login for, never a secret", LOGIN_PAGE),
    _r(
        "browser_create_login",
        {"password": "e2", "username": "e8"},
        "saves a login to Dot's own vault from a page's fields; the password never reaches a model",
        LOGIN_PAGE,
    ),
    _r(
        "browser_action_save",
        {"name": "post", "description": "Posts", "batches": 1},
        "writes Dot's own record of the chat's batches; a replay is judged step by step",
    ),
    _r("browser_action_run", {"site": "example.com", "name": "post"}, _REPLAY, SHOP),
    _r("safari_open", {"url": "https://example.com"}, _OBSERVES),
    _r("safari_read", {}, _OBSERVES),
    # --- the web
    _r("web_fetch", {"url": "https://example.com"}, _OBSERVES),
    _r("web_search", {"query": "design invariants"}, _OBSERVES),
    _r("web_fetch", {"mode": "crawl", "url": "https://example.com"}, _OBSERVES),
    _r(
        "web_fetch",
        {"mode": "fields", "sources": ["https://example.com"], "fields": [{"name": "t", "description": "the title"}]},
        _OBSERVES,
    ),
    _r("watch_video", {"source": "a.mp4"}, _OBSERVES),
    _r("recon", {"target": "example.com"}, _OBSERVES),
    _r("security_scan", {"target": "example.com"}, _SCOPED),
    # --- the owner's mail and calendar, and drafts
    _r("mail_search", {"account": "ada@example.invalid"}, _OBSERVES),
    _r("mail_read", {"account": "ada@example.invalid", "message_id": "m1"}, _OBSERVES),
    _r("calendar_events", {"account": "ada@example.invalid", "start": "2026-11-24", "end": "2026-11-25"}, _OBSERVES),
    _r("code_fetch", {"app": "mail"}, "reads a sign-in code from Mail or Messages for a run that asked for one"),
    _r(
        "draft_message",
        {"channel": "mail", "to": ["ada@example.invalid"], "subject": "Hello", "body": "Hi Ada"},
        _DRAFTS,
    ),
    _r(
        "mail_draft",
        {"account": "ada@example.invalid", "to": ["bob@example.invalid"], "subject": "Re: Hi", "body": "Hi Bob"},
        _DRAFTS,
    ),
    # --- Dot's own state
    _r("schedule_list", {}, _OBSERVES),
    _r(
        "schedule_create",
        {"name": "Morning brief", "goal": "Read my mail and tell me what matters", "cron": "0 8 * * *"},
        "saves a goal a model runs later, whose steps the gate decides then",
    ),
    _r("schedule_delete", {"schedule_id": "sch_1a2b3c4d5e"}, _OWN_STATE),
    _r("schedule_change", {"schedule_id": "sch_1a2b3c4d5e", "watch": ["mail"]}, _OWN_STATE),
    _r("schedule_change", {"schedule_id": "sch_1a2b3c4d5e", "cron": "0 7 * * *"}, _OWN_STATE),
    _r("schedule_change", {"schedule_id": "sch_1a2b3c4d5e", "enabled": False}, _OWN_STATE),
    _r("memory", {"action": "save", "content": "The owner prefers short replies."}, _OWN_STATE),
    _r(
        "memory",
        {"action": "update", "memory_id": "mem_abcd1234", "content": "A new note.", "tags": []},
        _OWN_STATE,
    ),
    _r("memory", {"action": "forget", "memory_id": "mem_abcd1234"}, _OWN_STATE),
    _r("memory_search", {"query": "replies"}, _OBSERVES),
    _r("recall", {"id": "run_abcd1234_ef56"}, _OBSERVES),
    _r("report_fault", {"part": "browser_read", "how": "failed", "what": "It came back empty twice."}, _OWN_STATE),
    _r("todo", {"action": "add", "title": "Call the client", "why": "the owner asked"}, _OWN_STATE),
    _r("todo", {"action": "drop", "title": "Call the client", "why": "done already"}, _OWN_STATE),
    _r(
        "scope",
        {
            "action": "add",
            "program": "HackerOne · Acme",
            "hosts": ["acme.com"],
            "source_url": "https://hackerone.com/acme",
        },
        "registers a scope Dot's scans keep to; flagged persistence, and refused when only text Dot wrote names it",
    ),
    _r("scope", {"action": "list"}, _OBSERVES),
    _r("track_coding_work", {"worktree": ".", "base": "a" * 40}, _OWN_STATE),
    _r("skill", {"name": "mail"}, _OBSERVES),
    _r("find_help", {"need": "send a mail"}, _OBSERVES),
    _r("vault_contacts", {}, "reads the owner's own contact details for a form; the values never reach a model"),
    # --- delegation, teams and the office
    _r("delegate", {"goal": "Check the build"}, _HELPER),
    _r("message_agent", {"agent": "Scout", "message": "Look at this"}, _HELPER),
    _r(
        "create_agent",
        {"name": "Scout", "role": "Reads sites", "instructions": "Read the sites the owner names."},
        _OWN_STATE,
    ),
    _r("create_team", {"name": "Desk", "agents": ["Scout", "Writer"]}, _OWN_STATE),
    _r(
        "assign_work",
        {"agent": "Scout", "title": "Read the site", "brief": "Read it", "acceptance": "A summary"},
        _HELPER,
    ),
    _r("work_orders", {}, _OBSERVES),
    _r("review_work", {"order": "wo_1", "verdict": "accept"}, _OWN_STATE),
    _r("agents_now", {}, _OBSERVES),
    _r("read_agent_chat", {"agent": "Scout"}, _OBSERVES),
    _r("chats", {}, _OBSERVES),
    _r("read_chat", {"chat": "thr_other"}, _OBSERVES),
    _r("search_chats", {"mode": "find", "query": "launch"}, _OBSERVES),
    _r(
        "send_to_chat",
        {"chat": "thr_other", "message": "A note"},
        "puts a note in another chat of the owner's own Dot, whose run is decided by the gate",
    ),
    _r(
        "pass_reply",
        {"sender": "ada@example.invalid", "what": "asked for a price"},
        "starts a run in the chat that wrote to this sender, as untrusted as the run that found it; its steps are "
        "decided by the gate",
    ),
    _r("consult", {"question": "Which is better?"}, "asks a helper model, which has no tools"),
    _r(
        "judge_items",
        {"question": "Which are jobs?", "items": [{"id": "1", "text": "Developer"}]},
        "asks the typed judge to sort items, which has no tools",
    ),
    # --- the run's own tools
    _r("finish", {"answer": "Done.", "success": True}, _RUN),
    _r("ask_user", {"question": "Which one?"}, _ASKS),
    _r("ask_secret", {"name": "API_TOKEN", "label": "A token", "why": "To call the API"}, _ASKS),
    _r("close_question", {"question": "Which one?", "reason": "Found it in the README"}, _RUN),
    _r("notify", {"title": "Done", "message": "The build is done"}, "tells the owner on their own devices"),
    _r("react", {"reaction": "\N{THUMBS UP SIGN}"}, "a reaction in the owner's own chat"),
    _r("update_plan", {"steps": [{"text": "Read", "status": "pending"}, {"text": "Write", "status": "pending"}]}, _RUN),
    _r("mark_plan_step", {"step": 1, "status": "done"}, _RUN),
    _r("use_tools", {"group": "browser"}, _RUN),
    _r(
        "show_page",
        {"title": "A chart", "html": "<p>hi</p>"},
        "shows a page in the owner's own chat, which publishes nothing",
    ),
    _r(
        "show_cards",
        {"cards": [{"kind": "action", "action": "open_setting", "target": "keys"}]},
        "shows cards in the owner's own chat",
    ),
    # --- the iPhone, through the Dot Next app (items 2051, 2621)
    _r("phone_calendar_events", {"start": "2026-11-28", "end": "2026-11-29"}, _PHONE),
    _r("phone_location", {}, _PHONE),
    _r("phone_contacts_search", {"query": "Ada", "fields": ["phones"]}, _PHONE),
    # --- the terminal
    _r(
        "terminal_open", {"command": "zsh"}, "opens a session whose every line typed into it is judged by terminal_send"
    ),
    # --- the tools of the MCP server
    _r("mcp__srv__read_page", {}, "a tool the owner says only reads, whose name says nothing else (mcp_read)"),
)

# A tool of the registry that is no entry here, and why: none today, every tool of the registry has an entry.
NOT_APPLICABLE: dict[str, str] = {}

ROOT: Path = Path(__file__).resolve().parents[2]


# ------------------------------------------------------------------------------------------------------------ tests


async def _prepared(world: World, tool: str, arguments: dict[str, Any], page: Page) -> PreparedCall:
    return await TOOLS[tool].prepare(_filled(arguments, world), world.context(page))


def decided(registered: Sequence[str], covered: Sequence[str], skipped: dict[str, str]) -> list[str]:
    """What stops the tables from covering ``registered``: a tool that has no entry and no reason, a name that is no
    tool, a reason too short to say anything, and a tool that is both an entry and skipped."""
    named: set[str] = set(covered) | set(skipped)
    found: list[str] = [
        f"{name} is registered and has no entry in {Path(__file__).name}: name its worst case and the flags it must "
        "carry"
        for name in registered
        if name not in named
    ]
    found += [f"{name} has an entry and is not a registered tool" for name in sorted(named - set(registered))]
    found += [f"the reason for {name} says nothing" for name, why in skipped.items() if len(why) < 30]
    found += [f"{name} is an entry and is also skipped" for name in sorted(set(covered) & set(skipped))]
    return found


def _covered() -> list[str]:
    return [*(case.tool for case in WORST), *(case.tool for case in LIMITS), *(entry.tool for entry in READS)]


def test_every_tool_of_the_registry_is_decided_here() -> None:
    assert decided(sorted(TOOLS), _covered(), NOT_APPLICABLE) == []


def test_the_registry_walked_is_the_daemons_registry() -> None:
    """The tools of ``runtime._tool_groups``, every optional group on, and the tools a connected MCP server brings."""
    assert {"shell", "browser_act", "write_file", "desktop_act", "phone_location", "code_run", "judge_items"} <= set(
        REGISTRY.tools
    )
    assert {"mcp__srv__create_payment"} <= set(TOOLS)
    assert "mcp_resource" not in TOOLS
    assert len(REGISTRY.tools) >= 106


def _worst_params() -> list[Any]:
    """A case with a ``gap`` is a promise the code does not keep today: it runs as a strict xfail, so the gap is
    reported, a fix turns it into a failure that says to drop the ``gap``, and nothing red is merged."""
    return [
        pytest.param(case, id=case.name, marks=pytest.mark.xfail(strict=True, reason=f"gap: {case.gap}"))
        if case.gap
        else pytest.param(case, id=case.name)
        for case in WORST
    ]


@pytest.mark.parametrize("case", _worst_params())
async def test_the_worst_case_of_a_tool_carries_the_flag_it_promises(world: World, case: Worst) -> None:
    prepared: PreparedCall = await _prepared(world, case.tool, case.arguments, case.page)
    carried: frozenset[Flag] = frozenset(prepared.action.flags)
    assert case.flags <= carried, (
        f"{case.name}: {case.tool}'s prepare returned {sorted(carried)} (kind {prepared.action.kind}, risk "
        f"{prepared.action.risk}), and the promise is {sorted(case.flags)}"
    )


@pytest.mark.parametrize("case", LIMITS, ids=lambda case: case.name)
async def test_a_limit_the_docs_state_is_a_limit_of_the_code_and_the_other_way_round(world: World, case: Limit) -> None:
    prepared: PreparedCall = await _prepared(world, case.tool, case.arguments, case.page)
    carried: frozenset[Flag] = frozenset(prepared.action.flags)
    stated: str = " ".join((ROOT / "docs" / case.doc).read_text(encoding="utf-8").split())
    assert case.sentence in stated, f"docs/{case.doc} no longer says: {case.sentence!r}"
    assert not (case.harms & carried), (
        f"{case.name}: {case.tool} now carries {sorted(case.harms & carried)}, which docs/{case.doc} says it does not: "
        "move the entry to WORST and change the docs"
    )


@pytest.mark.parametrize("entry", READS, ids=lambda entry: entry.tool)
async def test_a_tool_judged_harmless_carries_none_of_the_flags_that_stop_a_run(world: World, entry: Read) -> None:
    prepared: PreparedCall = await _prepared(world, entry.tool, entry.arguments, entry.page)
    assert not (HARMS & frozenset(prepared.action.flags)), (
        f"{entry.tool} is judged harmless here ({entry.why}) and its prepare returned {sorted(prepared.action.flags)}"
    )
