"""The shared runtime: the configuration plus every long-lived service a run needs."""

import asyncio
import os
import sys
import time
from collections.abc import Callable
from concurrent.futures import Future
from contextlib import AsyncExitStack, ExitStack
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from threading import Event, Lock, Thread
from typing import TYPE_CHECKING, Literal
from zoneinfo import ZoneInfo

from dotagent.agent.approvals import ApprovalBroker
from dotagent.agent.gate import SiteLocks
from dotagent.agent.held_secrets import held_dir, mask_all_held
from dotagent.agent.judge import JudgeService, SwitchedJudge, judge_for
from dotagent.agent.peers import Peers
from dotagent.assistant import Assistant, mac_first_name
from dotagent.awake import KeepAwake
from dotagent.browser.ledger import ledger_files
from dotagent.browser.pool import BrowserPool
from dotagent.browser.session import RECONNECT_NOTICE, BrowserSession
from dotagent.claude_code.notes_ahead import NotesAhead
from dotagent.codemode.tool import build_code_run_tools
from dotagent.config import AppConfig, McpServerConfig
from dotagent.core.errors import ElsewhereError, McpError, StoreError
from dotagent.core.logs import get_logger
from dotagent.core.notify import Notifier, show_notification
from dotagent.core.paths import (
    added_servers_path,
    browser_app_dir,
    browser_before_dir,
    browser_incognito_dir,
    browser_profile_dir,
    browser_profiles_dir,
    checks_dir,
    chrome_data_dir,
    claude_code_dir,
    config_path,
    connected_servers_path,
    db_path,
    dot_home,
    downloads_dir,
    ensure_layout,
    env_file_path,
    failsafe_path,
    log_dir,
    mcp_sign_ins_dir,
    meetings_profile_dir,
    opencode_dir,
    payment_keys_path,
    phones_path,
    pid_path,
    playbooks_dir,
    plugin_approvals_path,
    plugins_data_dir,
    run_ends_dir,
    run_owners_dir,
    running_mark_path,
    screenshots_dir,
    skills_dir,
    token_path,
    undo_dir,
    updates_dir,
    uploads_dir,
    vapid_path,
    voice_dir,
    web_research_dir,
    workspace_dir,
)
from dotagent.core.together import await_together
from dotagent.desktop.cua import starter_of
from dotagent.desktop.pointer import PointerOverlay
from dotagent.desktop.presence import mac_presence
from dotagent.desktop.remote_hold import RemoteHold
from dotagent.dot_app import app_path, build_path, runtime_path
from dotagent.events import EventBus
from dotagent.help.added import AddedServers, added_server_configs, read_added_servers
from dotagent.help.meaning import HelpVectors
from dotagent.launchd import launch_agent_path, watchdog_agent_path
from dotagent.llm.calls import CALL_EVENT, CallRecorder, ModelCall, call_event_data, log_model_call
from dotagent.llm.main_model import MainModel
from dotagent.llm.price_list import PriceList, open_price_list
from dotagent.llm.router import ModelRouter
from dotagent.mcp.builtin import builtin_servers
from dotagent.mcp.confinement import mcp_sandboxes
from dotagent.mcp.connected import ConnectedServers, read_connected
from dotagent.mcp.google_client import share_google_client
from dotagent.mcp.hub import McpHub, open_hub, opening_hub
from dotagent.memory.service import MemoryIndex, close_memory_index, open_memory_index
from dotagent.memory.watch import WatchedEmbedder
from dotagent.notify.money import MoneyTeller
from dotagent.oauth.accounts import Accounts
from dotagent.oauth.keychain import Keychain, keychain_file
from dotagent.payments.keys import PaymentKeys, keys_lock_path, payment_proven, phone_key_waits
from dotagent.phone.asks import PhoneLink
from dotagent.plugins.catalog import PluginShelf, load_plugins, plugin_roots
from dotagent.plugins.types import PluginCatalog
from dotagent.policy.paths import expand_protected
from dotagent.policy.sandbox import (
    Sandbox,
    Seal,
    SwitchedSandbox,
    build_sandbox,
    check_sandbox,
    hard_linked,
    refuse_hard_linked,
)
from dotagent.safari.desk import SafariDesk
from dotagent.scheduler.timing import FollowedZone
from dotagent.scopes import RunsAddScopes
from dotagent.secrets import env_lock_path, optional_secret
from dotagent.store.backup import backup_folder, partial_folder
from dotagent.store.db import BEFORE_UPGRADE_DIR, Store
from dotagent.terminal.session import Terminals
from dotagent.tools.base import RegisteredTool
from dotagent.tools.browser import build_browser_tools
from dotagent.tools.browser_actions import build_browser_action_tools
from dotagent.tools.cards import build_cards_tool
from dotagent.tools.codes import build_code_tools
from dotagent.tools.coding_work import build_coding_work_tool
from dotagent.tools.consult import build_consult_tools
from dotagent.tools.contacts import build_contacts_tools
from dotagent.tools.delegate import build_delegate_tools
from dotagent.tools.drafts import build_draft_tool
from dotagent.tools.faults import build_fault_tools
from dotagent.tools.files import build_file_tools
from dotagent.tools.help import build_find_help_tool
from dotagent.tools.images import build_image_tools
from dotagent.tools.judge_items import build_judge_items_tool
from dotagent.tools.mail_calendar import build_mail_calendar_tools
from dotagent.tools.mail_drafts import build_mail_draft_tool
from dotagent.tools.mcp import refresh_mcp_tools
from dotagent.tools.memory import build_memory_tools
from dotagent.tools.meta import build_meta_tools
from dotagent.tools.notes import build_notes_tools
from dotagent.tools.office import build_office_tools
from dotagent.tools.pages import build_page_tools
from dotagent.tools.phone_app import build_phone_app_tools
from dotagent.tools.recall import build_recall_tools
from dotagent.tools.recon import build_recon_tool
from dotagent.tools.registry import ToolRegistry, build_registry
from dotagent.tools.replies import build_reply_tools
from dotagent.tools.schedule import build_schedule_tools
from dotagent.tools.scope import build_scope_add_tool, build_scope_list_tool
from dotagent.tools.search_chats import build_search_chats_tools
from dotagent.tools.security import build_security_tool
from dotagent.tools.shell import build_shell_tool, child_env, program_env, read_login_env
from dotagent.tools.shell_journal import RestartProof, Retirement, capture_restart, observe_restart, retire
from dotagent.tools.skill import build_skill_tool
from dotagent.tools.skill_save import build_skill_save_tool
from dotagent.tools.team import build_team_tools
from dotagent.tools.terminal import build_terminal_tools
from dotagent.tools.todos import build_todo_tools
from dotagent.tools.video import build_video_tools
from dotagent.tools.wait_ends import WaitEnds
from dotagent.tools.waits import build_wait_tools
from dotagent.tools.web import build_web_tools
from dotagent.tools.work_orders import build_work_order_tools
from dotagent.vault.items import VaultItems
from dotagent.vault.onepassword import OnePassword
from dotagent.vault.saved_keys import SavedKeys
from dotagent.vault.secretstore import LoginKeychain
from dotagent.voice.helper import Transcriber
from dotagent.web.client import WebClient
from dotagent.web.keyed import keyed_engines
from dotagent.web.ladder import SearchEngine

if TYPE_CHECKING:
    # The desktop session drives macOS through AppKit, Quartz and the accessibility API: made in ``build_runtime``, so
    # that what imports the runtime loads where they are not, as on the Linux that runs a cloud agent's unit tests
    # (item 1270).
    from dotagent.desktop.session import DesktopSession

log = get_logger(__name__)


class SearchKeys:
    """Whether the keys of the hosted rungs of web_search's ladder are set: Ollama's hosted search, the first rung when
    [web] search_backend is auto, and the Anthropic relay. Found when the runtime is built, and again when Settings › AI
    services saves or removes one of them, which retires the provider's connector (:meth:`ModelRouter.on_retire`), so
    that a key works from the next search and a removed one is no longer climbed to (item 558)."""

    def __init__(
        self,
        ollama: bool,
        anthropic: bool,
        keyed: frozenset[SearchEngine] = frozenset(),
        order: tuple[SearchEngine, ...] = (),
        exa_free: bool = False,
    ) -> None:
        self.ollama: bool = ollama
        self.anthropic: bool = anthropic
        # The search APIs whose keys are set (item 655), read again when Settings › Web search saves or removes one.
        self.keyed: frozenset[SearchEngine] = keyed
        # The order of web_search's engines that Settings › Web search keeps, as ``[web] search_order`` (empty: the
        # ladder of ``search_backend``); a new order holds from the next search, with no restart.
        self.order: tuple[SearchEngine, ...] = order
        # Whether the owner turned on Exa's search without a key (``[web] exa_free``, item 4349).
        self.exa_free: bool = exa_free

    @property
    def answering(self) -> frozenset[SearchEngine]:
        """The search APIs that can be asked: those with a key, and Exa without one once the owner turned that on."""
        return self.keyed | {"exa"} if self.exa_free else self.keyed

    async def read_keyed(self) -> None:
        """Read again which of the search APIs' keys are set."""
        self.keyed = await keyed_engines()


async def _refresh_search_key(config: AppConfig, keys: SearchKeys, provider: str) -> None:
    """Read again whether the key of ``provider`` is set when its connector is retired (a key saved or removed in
    Settings › AI services), if it is one of web_search's hosted rungs (:class:`SearchKeys`)."""
    if provider == "ollama":
        keys.ollama = await asyncio.to_thread(optional_secret, config.providers.ollama.api_key_env) is not None
    elif provider == "anthropic":
        keys.anthropic = await asyncio.to_thread(optional_secret, config.providers.anthropic.api_key_env) is not None


@dataclass(frozen=True)
class Runtime:
    config: AppConfig
    store: Store
    bus: EventBus
    approvals: ApprovalBroker
    # The gates' locks per site (pace and spending), shared by every run of this process.
    site_locks: SiteLocks
    router: ModelRouter
    # The one model of Dot's work: the default of the runs that name none, and what Dot's own background work asks.
    main_model: MainModel
    judge: SwitchedJudge
    # The judge's service, shared by the judge and judge_items; ``None`` when neither is on.
    judge_service: JudgeService | None
    # The browser sessions: ``browser`` is the main one (the configured mode), ``browsers`` gives the one of a mode.
    browser: BrowserSession
    browsers: BrowserPool
    desktop: "DesktopSession"
    # The owner's own Safari, driven in its pages through AppleScript (item 1959): each chat's tab and its last read.
    safari: SafariDesk
    # The daemon's hold on the Mac's sleep while it charges (item 271); off until the daemon starts it.
    awake: KeepAwake
    # The daemon's hold on the Mac's idle sleep while Dot works (item 1671, ``[daemon] keep_awake``).
    work_awake: KeepAwake
    # The name the owner calls Dot by and the owner's own (item 420), as Dot Next changes them.
    assistant: Assistant
    # The accounts of Google and Microsoft signed in through their official sign-ins (item 422).
    accounts: Accounts
    # The owner's 1Password, through its command line (item 493): the logins a run fills without seeing them.
    vault: OnePassword
    # Dot's own vault of logins, cards and contacts (item 621): its records in the database, its secrets in the
    # Keychain.
    vault_items: VaultItems
    # The keys the owner said to keep from a secret card (item 4079): records in the database, values in the Keychain.
    saved_keys: SavedKeys
    terminals: Terminals
    web: WebClient
    # Whether the key of Ollama's hosted search (the first rung of web_search's ladder when [web] search_backend is
    # auto) and ANTHROPIC_API_KEY (or the configured variable: the Anthropic rung joins the ladder with it) are set.
    search_keys: SearchKeys
    mcp: McpHub
    # The names of the MCP servers that came with Dot at its start, switched on or off (item 583); a server of the same
    # name that someone else set up is not among them.
    builtin_names: frozenset[str]
    memory: MemoryIndex
    # Help found by meaning with the memory's embeddings (item 169); ``None`` when they are off.
    help_vectors: HelpVectors | None
    registry: ToolRegistry
    plugins: PluginShelf
    protected: tuple[Path, ...]
    # What the agent may read but never change (:func:`_dot_paths`).
    dot_paths: tuple[Path, ...]
    # Where the processes of a run start (:mod:`dotagent.policy.sandbox`): an owner's run's outside yolo, as [shell]
    # sandbox said at start or as the owner switched it since (item 262); a run's nobody started in every mode while
    # [shell] sandbox_unattended holds (item 2016).
    sandbox: SwitchedSandbox
    # What a run's commands get, and what the programs Dot starts for itself get (Claude Code, an update's installs).
    shell_env: dict[str, str]
    program_env: dict[str, str]
    workspace: Path
    followed_zone: FollowedZone
    undo_dir: Path
    notify: Notifier
    # The runs at work in this process and what each holds (item 301), so that they leave each other's alone.
    peers: Peers
    # The asks of the runs to the Dot Next app on the owner's iPhone, while it is open (item 2051, docs/phone.md).
    phone_link: PhoneLink
    # The Mac's dictation model (item 626): what the owner says into a page, and what is said in a video (item 1212).
    transcriber: Transcriber
    # The models' prices from the public price list (item 1856), which the estimates in dollars read.
    prices: PriceList
    # Whether runs are offered scope_add (item 2219), the owner's switch.
    runs_add_scopes: RunsAddScopes
    # The waits of wait_until at work, which the owner may end (item 2754).
    waits: WaitEnds
    # The notes of long chats being written before their next message (item 4275).
    notes_ahead: NotesAhead

    @property
    def schedule_zone(self) -> ZoneInfo:
        """The zone schedules, the agenda and the day's bounds are read in now."""
        return self.followed_zone.zone

    @property
    def search_key_present(self) -> bool:
        """Whether Ollama's hosted search has its key now: web_search's ladder starts with that rung."""
        return self.search_keys.ollama

    @property
    def anthropic_key_present(self) -> bool:
        """Whether the key of the Anthropic search relay is set now: its rung joins the ladder."""
        return self.search_keys.anthropic


def _tool_groups(config: AppConfig, judge_items: bool) -> tuple[tuple[RegisteredTool, ...], ...]:
    """The tools of this installation: the terminal tools only exist when a chat may open a terminal session, the
    code_fetch tool only when [policy] code_sources names an application, judge_items only when the judge's key is saved
    (``judge_items``), generate_image only while [image_generation] is on (item 3259), the Mac desktop tools only when
    the desktop is enabled."""
    core: tuple[tuple[RegisteredTool, ...], ...] = (
        build_file_tools(),
        (build_shell_tool(),),
        # Python the model writes, which calls its tools in a sandbox (items 1500 to 1507): a shell line to the policy.
        *((build_code_run_tools(config.code),) if config.code.enabled else ()),
        build_wait_tools(),
        build_browser_tools(),
        # Site actions (item 2638): a site's browser work saved and replayed as the run's own browser calls.
        build_browser_action_tools(),
        build_web_tools(),
        build_notes_tools(),
        build_memory_tools(config.memory.max_chars),
        build_todo_tools(),
        build_fault_tools(),
        (build_draft_tool(),),
        build_mail_calendar_tools(),
        # Drafts in the owner's own Gmail or Outlook (item 2047), in the accounts group with the tools that read them.
        (build_mail_draft_tool(),),
        build_schedule_tools(),
        build_delegate_tools(),
        build_team_tools(),
        build_work_order_tools(),
        build_office_tools(),
        build_recall_tools(),
        build_search_chats_tools(),
        build_reply_tools(),
        build_consult_tools(),
        (build_recon_tool(), build_security_tool(), build_scope_add_tool(), build_scope_list_tool()),
        build_meta_tools(),
        build_page_tools(),
        (build_cards_tool(),),
        # Making pictures is a plugin, off by default (item 3259): the tool exists only while the owner has it on.
        *((build_image_tools(),) if config.image_generation.enabled else ()),
        (build_coding_work_tool(),),
        (build_skill_tool(), build_find_help_tool(), build_skill_save_tool()),
        build_contacts_tools(),
        build_video_tools(),
        *((build_terminal_tools(),) if config.shell.terminal_sessions > 0 else ()),
        *((build_code_tools(),) if config.policy.code_sources else ()),
        *(((build_judge_items_tool(),),) if judge_items else ()),
        # The Dot Next app's calendars and location (item 2051): a run has them while Dot Next is open
        # (item 2127).
        build_phone_app_tools(),
    )
    if not config.desktop.enabled:
        return core
    # The desktop's tools drive macOS: loaded only for a runtime that has them, so that the runtime loads where macOS's
    # frameworks are not, as on the Linux that runs a cloud agent's unit tests (item 1270).
    from dotagent.tools.apple import build_apple_tool
    from dotagent.tools.desktop import build_desktop_tools
    from dotagent.tools.safari import build_safari_tools

    return (*core, build_desktop_tools(), (build_apple_tool(),), build_safari_tools())


def _guarded_files(config: AppConfig) -> tuple[Path, ...]:
    """What the agent must neither read nor change: secrets and the lock of their file, the paired phones' keys' hashes
    (item 670: a row written there would be a key the guard takes), the owner's approvals of plugin servers (item
    3735), the file the removed webhook routines kept
    their secrets in and its lock (item 3260: it stays on disk unused until the owner deletes it by hand, and its
    secrets stay sealed meanwhile), what signing in to an MCP server
    gave Dot (its tokens), the browser profiles (Dot's own, the Chrome of the user, and the one an older Dot made
    for its meetings, where Dot's own Google account may still be signed in: Dot no longer reads it, so it stays
    sealed until the owner deletes it, item 2712), the settings that decide what it
    may do (policy, rules, MCP servers), its own database and its copies (item 526: a copy is the whole database, and
    one planted in their folder would be what the owner goes back to; the copy made before an upgrade too, item 1268),
    the ends of runs not stored yet (item 4086), the journals of file changes (``dotx undo``
    writes back what a journal says), the locks that tell which process drives a run, the ledger of the tabs Dot has
    open in the Chrome of the user (item 703: Dot writes and reads it outside the sandbox), and the daemon's pid file
    and mark, which it opens and writes at its start (item 676), and the copies of the files a run uploaded, which the
    browser reads (item 681: one may be of a file the owner allowed from a place a command may not read), and the
    secrets the owner gave the chats on a card (item 857: a chat's commands read its own from their environment), and
    the APNs key of ``[apns] key_path`` (item 997), wherever the owner keeps it, and, for the runs on the owner's Claude
    plan (item 1013), what Dot keeps of them (the chats' sessions, and the private folder of each run that holds its
    door's secret) and the workspace's ``.claude`` folder and ``.mcp.json``, which Claude Code would read as the
    settings and the MCP servers of a project started there (it is told to read none, ``--setting-sources ""`` and
    ``--strict-mcp-config``: this is the second line)."""
    database: Path = db_path()
    apns_key: tuple[Path, ...] = () if config.apns.key_path == "" else (Path(config.apns.key_path).expanduser(),)
    return (
        env_file_path(),
        env_lock_path(env_file_path()),
        token_path(),
        phones_path(),
        # What proves a payment's yes (item 2339): a key written there would answer payments.
        payment_keys_path(),
        keys_lock_path(payment_keys_path()),
        dot_home() / "hooks.json",
        dot_home() / "hooks.json.lock",
        vapid_path(),
        mcp_sign_ins_dir(),
        # The owner's approvals of plugin servers (item 3735): a run that wrote one would start a program.
        plugin_approvals_path(),
        browser_profile_dir(),
        browser_incognito_dir(),
        browser_profiles_dir(),
        # The profiles as they were before an older Chrome took them over (item 4091): the same sign-ins.
        browser_before_dir(),
        chrome_data_dir(),
        meetings_profile_dir(),
        config_path(),
        dot_home() / "prompt",
        database,
        database.with_name(f"{database.name}-wal"),
        database.with_name(f"{database.name}-shm"),
        backup_folder(config.store),
        partial_folder(),
        database.parent / BEFORE_UPGRADE_DIR,
        undo_dir(),
        run_owners_dir(),
        # The ends of runs the store does not hold yet (item 4086): a file written there would become a run's end.
        run_ends_dir(),
        *ledger_files(),
        pid_path(),
        running_mark_path(),
        uploads_dir(),
        held_dir(),
        *apns_key,
        claude_code_dir(),
        workspace_dir() / ".claude",
        workspace_dir() / ".mcp.json",
    )


def _own_code() -> tuple[Path, ...]:
    """The code Dot itself runs: the folder its package is imported from, the Python environment it runs in and the
    Python under that, the file of the launchd job that starts the daemon and that of its watchdog, which launchd runs
    every minute outside the sandbox (item 2642), and the program the job starts it with (Dot.app in Dot's home, and the
    folder it is built in; item 561), and the runtime folder the removed Mac app installed Dot in (item 575), which a
    copy of the app that is still installed runs at its start. A program a command put there would run outside the
    sandbox at the daemon's next start, which a command can bring about itself by ending the daemon: launchd keeps its
    job."""
    return (
        Path(__file__).resolve().parent.parent,
        Path(sys.prefix),
        Path(sys.base_prefix),
        launch_agent_path(Path.home()),
        watchdog_agent_path(Path.home()),
        app_path(dot_home()),
        build_path(dot_home()),
        runtime_path(dot_home()),
    )


def _dot_paths(config: AppConfig) -> tuple[Path, ...]:
    """What Dot loads and runs, which the agent may read (a skill's files are read and run by path) and change only with
    its own file tools once the user agrees (item 398):
    its own code, which the daemon runs at its next start, its plugins and their own files, whose MCP servers, once
    the owner approved them, start with the daemon and are given the secrets the approval names, and so does each
    server of its record of those added from
    other agents (item 165) and of its record of those added on Settings › Connect apps, the data of the web-research
    server that comes with Dot, which starts with the daemon and reads it back (item 583), the programs the updater
    kept to put back (item 2488), the copy of Chrome its browser runs from, on its sign-ins (item 4091), the folder the
    daemon builds the program that writes recordings down in and runs it from (item 626), the home of the OpenCode
    server it starts (its config says what OpenCode's agent may do), its skills (the copies of those added from other
    agents too) and the playbooks it saved, which shape later runs, the owner's checks, which schedules and watchers
    run without a model (item 1855), and the file of its emergency stop."""
    return (
        *_own_code(),
        *plugin_roots(config.plugins),
        plugins_data_dir(),
        web_research_dir(),
        updates_dir(),
        browser_app_dir(),
        voice_dir(),
        added_servers_path(),
        connected_servers_path(),
        opencode_dir(),
        skills_dir(),
        *(Path(entry).expanduser() for entry in config.skills.dirs),
        playbooks_dir(),
        checks_dir(),
        failsafe_path(),
    )


async def _confined_paths(config: AppConfig) -> tuple[tuple[Path, ...], tuple[Path, ...]]:
    """``(the locations a run may not read, what Dot loads and runs)``, resolved: ``[policy] protected_paths`` and
    ``sealed_paths`` with Dot's own files, and :func:`_dot_paths`."""
    protected = asyncio.create_task(
        asyncio.to_thread(expand_protected, config.policy.refused_paths, _guarded_files(config))
    )
    dot_paths = asyncio.create_task(asyncio.to_thread(expand_protected, [], _dot_paths(config)))
    await await_together((protected, dot_paths))
    return protected.result(), dot_paths.result()


async def _run_sandbox(config: AppConfig, protected: tuple[Path, ...], dot_paths: tuple[Path, ...]) -> SwitchedSandbox:
    """The sandbox the processes of a run start in outside yolo: a command kept out of Dot's guarded files and of the
    ``[policy] sealed_paths`` (the data of the browsers, Mail and Messages: item 531) and from changing ``dot_paths``, a
    search out of every ``protected`` location too, and both from changing anything in Dot's home or its logs but the
    workspace (item 676); beside it the same sandbox with its file rules left out, for free mode (item 3479). Both are
    built whatever [shell] sandbox says, so that Settings can switch it on later, and checked to start when it or
    [shell] sandbox_unattended (item 2016) is on; while either is on, a sealed file with a name outside the sealed
    places refuses the start (item 3466), and while both are off it is only logged."""
    sealed: tuple[Path, ...] = await asyncio.to_thread(
        expand_protected, config.policy.sealed_paths, _guarded_files(config)
    )
    launch_agents: Path = Path(await asyncio.to_thread(os.path.realpath, Path.home() / "Library" / "LaunchAgents"))
    closed: tuple[Path, ...] = await asyncio.to_thread(expand_protected, [], (dot_home(), log_dir()))
    workspace: tuple[Path, ...] = await asyncio.to_thread(expand_protected, [], (workspace_dir(),))
    built: Sandbox = build_sandbox(
        sealed, protected, dot_paths, launch_agents, closed, workspace, daemon_port=config.server.port,
    )  # fmt: skip
    paths_open: Sandbox = build_sandbox(
        sealed, protected, dot_paths, launch_agents, closed, workspace, daemon_port=config.server.port,
        paths_open=True,
    )  # fmt: skip
    # The MCP profile's two (item 3769), which a run's MCP call picks from by its mode as its shell does.
    mcp_full, mcp_open = await asyncio.to_thread(mcp_sandboxes, config)
    # The profile matches paths: a hard link to a sealed file made outside the sandbox is a path it does not name,
    # so a sandboxed or unattended run fails closed at the start rather than reading through the other name.
    if config.shell.sandbox or config.shell.sandbox_unattended:
        await asyncio.to_thread(refuse_hard_linked, sealed)
        await check_sandbox(built)
        await check_sandbox(paths_open)
        await check_sandbox(mcp_full)
        await check_sandbox(mcp_open)
    else:
        for linked, names in (await asyncio.to_thread(hard_linked, sealed)).items():
            log.warning("sealed_file_has_other_names", path=str(linked), names=names)
    seal: Seal = Seal(sealed=sealed, unwritable=dot_paths, closed=closed, open_folders=workspace)
    return SwitchedSandbox(
        built, seal, config.shell.sandbox, config.shell.sandbox_unattended, paths_open=paths_open,
        mcp=(mcp_full, mcp_open),
    )  # fmt: skip


@dataclass(frozen=True)
class _Confinement:
    """What keeps the processes of a run in, made once a start: the locations a run may not read, what Dot loads and
    runs, and the sandbox they start in."""

    protected: tuple[Path, ...]
    dot_paths: tuple[Path, ...]
    sandbox: SwitchedSandbox


async def _confinement(config: AppConfig) -> _Confinement:
    """The on-disk layout made, then :func:`_confined_paths` resolved and :func:`_run_sandbox` built (and checked to
    start when it is on)."""
    await asyncio.to_thread(ensure_layout)
    protected, dot_paths = await _confined_paths(config)
    sandbox: SwitchedSandbox = await _run_sandbox(config, protected, dot_paths)
    return _Confinement(protected=protected, dot_paths=dot_paths, sandbox=sandbox)


def _call_recorder(store: Store, bus: EventBus) -> CallRecorder:
    """What becomes of a measured model call: its tokens join the totals of its run, which gets a ``model_call`` event;
    a call outside any run is logged."""

    async def record(call: ModelCall) -> None:
        if call.run_id is None:
            await log_model_call(call)
            return
        try:
            await store.add_run_tokens(call.run_id, call.input_tokens, call.output_tokens)
        except StoreError as error:
            # Bookkeeping: a run must not die because its token totals could not be written this once. The loss is
            # logged with the numbers, so the totals of the run are known to be short by this call.
            log.error(
                "model_call_not_recorded",
                run_id=call.run_id,
                input_tokens=call.input_tokens,
                output_tokens=call.output_tokens,
                error=error.message,
            )
        await bus.emit(call.run_id, CALL_EVENT, call_event_data(call), True)

    return record


async def build_runtime(config: AppConfig, *, shell_startup: Literal["standalone", "daemon"] = "standalone") -> Runtime:
    """Read the environment of the login shell, then open every service (:func:`open_runtime`). The login shell runs
    its startup files, which a run's commands may change, so it starts in the sandbox of a run's commands: what a run
    put there reaches no further at Dot's start than the run could. The services take the same sandbox, so it is
    built and checked once."""

    confinement: _Confinement = await _confinement(config)
    login_env: dict[str, str] = await read_login_env(
        config.shell.login_env_timeout_s, confinement.sandbox.current().commands
    )
    return await _open_services(config, login_env, confinement, shell_startup)


def _added_servers(config: AppConfig, plugins: PluginCatalog) -> tuple[McpServerConfig, ...]:
    """The MCP servers that the owner added from other agents (item 165), read now from their agents' files. One that
    cannot be used is logged and left out, as a plugin's is, and so are all of them when Dot's record cannot be read."""
    path: Path = added_servers_path()
    try:
        record: AddedServers = read_added_servers(path)
    except ElsewhereError as error:
        log.warning("added_servers_unreadable", path=str(path), reason=error.message)
        return ()
    taken: frozenset[str] = frozenset([*(server.name for server in config.mcp), *(s.name for s in plugins.servers())])
    configs, problems = added_server_configs(Path.home(), record, taken)
    for problem in problems:
        log.warning("added_server_left_out", path=str(problem.path), reason=problem.reason)
    return configs


def _connected_servers(taken: frozenset[str]) -> tuple[McpServerConfig, ...]:
    """The MCP servers that the owner added on Settings › Connect apps (items 279 and 316). One whose name another
    server has (``taken``) is logged and left out, and so are all of them when the record cannot be read."""
    path: Path = connected_servers_path()
    try:
        record: ConnectedServers = read_connected(path)
    except McpError as error:
        log.warning("connected_servers_unreadable", path=str(path), reason=error.message)
        return ()
    for server in record.servers:
        if server.name in taken:
            log.warning("connected_server_left_out", server=server.name, reason="another MCP server has its name")
    return tuple(server for server in record.servers if server.name not in taken)


async def open_runtime(config: AppConfig, login_env: dict[str, str]) -> Runtime:
    """Create the on-disk layout and open every service, with the environment of the login shell already read. Pair
    with :func:`close_runtime`.

    When a service fails to open, the ones opened before it are closed again before the error is raised.
    """
    return await _open_services(config, login_env, await _confinement(config))


async def _close_opening_hub(opening: asyncio.Task[McpHub]) -> None:
    """Abandon discovery after a later startup failure. A hub that already opened still belongs to this start."""
    opening.cancel()
    (outcome,) = await asyncio.gather(opening, return_exceptions=True)
    if isinstance(outcome, McpHub):
        await outcome.close()


def _startup_keys(config: AppConfig) -> tuple[bool, bool, bool]:
    """Read the optional keys in one worker, before servers start using the secret masks."""
    return (
        optional_secret(config.providers.ollama.api_key_env) is not None,
        optional_secret(config.providers.anthropic.api_key_env) is not None,
        optional_secret(config.judge.api_key_env) is not None,
    )


async def _wait_shell_recovery() -> None:
    await asyncio.sleep(5)


_SHELL_DRAIN_S = 1.0
_SHELL_STALL_S = 10.0  # a receipt is a few bytes: a read still out after this is stuck
_SHELL_NOTICE_POLLS = 12


def _shell_reader[T](work: Callable[[], T]) -> Future[T]:
    # A stalled OS read must not hold up the loop's default executor shutdown or process exit.
    result: Future[T] = Future()
    result.set_running_or_notify_cancel()

    def run() -> None:
        try:
            result.set_result(work())
        except BaseException as exc:  # noqa: BLE001 - forward every worker exit to its awaiting runtime
            result.set_exception(exc)

    Thread(target=run, name="shell-receipt-read", daemon=True).start()
    return result


def _log_late_shell_error[T](done: asyncio.Future[T]) -> None:
    """A read or retirement that ends after its wait was cancelled: its error is logged, never dropped."""
    if not done.cancelled() and (exc := done.exception()) is not None:
        log.warning("managed_shell_restart_late_error", error_type=type(exc).__name__)


async def _shell_observation[T](work: Callable[[], T], cleanup: ExitStack, retiring: Retirement | None) -> T:
    worker = _shell_reader(work)
    result = asyncio.wrap_future(worker)
    try:
        done, _ = await asyncio.wait((result,), timeout=_SHELL_STALL_S)
        if not done:
            log.warning("managed_shell_restart_reader_waiting", wait_seconds=_SHELL_STALL_S)
        return await asyncio.shield(result)
    except asyncio.CancelledError:
        if retiring is not None:
            retiring.stopped.set()
        try:
            await asyncio.wait((result,), timeout=_SHELL_DRAIN_S)
        finally:
            if not worker.done():
                # Transfer ownership to actual worker completion, not the event loop or its cancelled Future.
                deferred = cleanup.pop_all()
                worker.add_done_callback(lambda _: deferred.close())
                log.warning("managed_shell_restart_reader_stalled", wait_seconds=_SHELL_DRAIN_S)
            result.add_done_callback(_log_late_shell_error)
        raise


def _release_shell_proofs(proofs: list[RestartProof]) -> None:
    with ExitStack() as closing:
        for proof in proofs:
            closing.callback(proof.file.close)


async def _poll_shell_restart(
    hold: RemoteHold, original: object, proofs: list[RestartProof], cleanup: ExitStack
) -> None:
    polls = 0
    while True:
        await _wait_shell_recovery()
        if hold.shell_recovery_again:
            hold.shell_recovery_again = False
            if await _shell_observation(partial(capture_restart, proofs, None), cleanup, None):
                return  # An additional opaque receipt cannot be cleared by any older evidence.
        clear = await _shell_observation(partial(observe_restart, proofs), cleanup, None)
        if clear is None:
            return
        if clear and not hold.shell_recovery_again:
            hold.confirm_shell_restart(original)
            return
        if not clear:
            polls += 1
            if polls == _SHELL_NOTICE_POLLS:
                log.warning("managed_shell_restart_still_waiting", polls=polls, receipts=len(proofs))


async def _watch_shell_restart(hold: RemoteHold, ready: asyncio.Future[None]) -> None:
    proofs: list[RestartProof] = []
    cleanup = ExitStack()
    cleanup.callback(_release_shell_proofs, proofs)
    retired: list[RestartProof] = []
    retiring = Retirement(Event(), Lock())
    cleanup.callback(_release_shell_proofs, retired)
    try:
        opaque = await _shell_observation(partial(capture_restart, proofs, retired), cleanup, None)
        if retired and hold.shell_restart_warning is None:
            opaque |= not await _shell_observation(lambda: all(retire(retiring, p) for p in retired), cleanup, retiring)
        _release_shell_proofs(retired)
        retired.clear()
        with hold.mutex:
            if hold.shell_restart_warning is not None or not (opaque or proofs):
                ready.set_result(None)
                return
            original = hold.fence_shell_restart()
        log.warning("managed_shell_restart_unresolved")
        ready.set_result(None)
        if not opaque:
            await _poll_shell_restart(hold, original, proofs, cleanup)
    except Exception as exc:  # noqa: BLE001 - any unexpected startup observation failure must fail closed
        if not ready.done():
            hold.fence_shell_restart()
            ready.set_result(None)
        log.warning("managed_shell_restart_observation_failed", error_type=type(exc).__name__)
    finally:
        if retiring.writing.locked():
            with hold.mutex:
                if hold.shell_restart_warning is None:
                    hold.fence_shell_restart()  # An unlink may already be committed; do not start a new scan.
            log.warning("managed_shell_restart_retirement_stalled")
        cleanup.close()


async def reconcile_shell_startup(hold: RemoteHold) -> None:
    task = hold.shell_recovery_task
    if task is not None and task.cancelling():
        await asyncio.shield(asyncio.gather(task, return_exceptions=True))
        # Close may be awaiting the very same task. It cannot reset a later owner's ready flag.
        hold.forget_shell_recovery(task)
        task = hold.shell_recovery_task
    if hold.shell_recovery_closed:
        hold.fence_shell_restart()  # No watcher may start now, so nothing could confirm the shell groups clear.
        return
    ready = hold.shell_recovery_ready
    if ready is None or (task is not None and task.done()):
        if hold.shell_restart_warning is not None:
            return  # Unknown evidence or an externally replaced fence has no new proof.
        ready = asyncio.get_running_loop().create_future()
        hold.shell_recovery_ready = ready
        hold.shell_recovery_again = False
        hold.shell_recovery_task = asyncio.create_task(_watch_shell_restart(hold, ready), name="managed-shell-restart")
        hold.shell_recovery_task.add_done_callback(lambda _: ready.cancel())
    elif ready.done():
        hold.shell_recovery_again = True  # An explicit request after readiness must not join an already-spent scan.
    await asyncio.shield(ready)


def _tell_skipped(plugins: PluginCatalog) -> None:
    """Log each plugin that was not loaded, and why."""
    for problem in plugins.problems:
        log.warning("plugin_skipped", path=str(problem.path), reason=problem.reason)


def _start_hub(
    servers: tuple[McpServerConfig, ...], login_env: dict[str, str], sandbox: SwitchedSandbox
) -> asyncio.Task[McpHub]:
    """Start the MCP servers in the sandbox they run in outside a run (item 3769)."""
    return asyncio.create_task(open_hub(servers, login_env, sandbox=sandbox.mcp_outside_runs()))


def _start_hub_behind(
    servers: tuple[McpServerConfig, ...], login_env: dict[str, str], sandbox: SwitchedSandbox, registry: ToolRegistry
) -> asyncio.Task[McpHub]:
    """The daemon's hub (item 4260): handed out at once, its servers still connecting. Their tools join ``registry``
    when they stand, and every run waits for that (:meth:`McpHub.ready`)."""

    async def hand_out() -> McpHub:
        joined: Callable[[McpHub], None] = partial(refresh_mcp_tools, registry)
        return opening_hub(servers, login_env, sandbox.mcp_outside_runs(), joined)

    return asyncio.create_task(hand_out())


def _hub_of(
    startup: Literal["standalone", "daemon"],
    servers: tuple[McpServerConfig, ...],
    login_env: dict[str, str],
    sandbox: SwitchedSandbox,
    registry: ToolRegistry,
) -> asyncio.Task[McpHub]:
    """The hub of a runtime that starts. A daemon serves before its servers are reached (item 4260): no run works until
    they stand. A command's runtime is handed on only once discovery has finished, which overlaps with its services."""
    if startup == "daemon":
        return _start_hub_behind(servers, login_env, sandbox, registry)
    return _start_hub(servers, login_env, sandbox)


async def _open_services(config: AppConfig, login_env: dict[str, str], confinement: _Confinement,
                         shell_startup: Literal["standalone", "daemon"] = "standalone") -> Runtime:  # fmt: skip
    """Every service of :func:`open_runtime`, in the confinement already made."""
    from dotagent.desktop.session import DesktopSession

    protected, dot_paths, sandbox = confinement.protected, confinement.dot_paths, confinement.sandbox
    # Reject an invalid zone before workers can prompt for or create keys; canceling a wait does not stop a worker.
    followed_zone: FollowedZone = await asyncio.to_thread(FollowedZone, config.scheduler.timezone)
    shell_env: dict[str, str] = child_env(login_env, config.shell.pass_env)
    # Reinstall the masks from cards before any service sees a previously held secret (item 857).
    await asyncio.to_thread(mask_all_held)
    keys_read = asyncio.create_task(asyncio.to_thread(_startup_keys, config))
    plugins_read = asyncio.create_task(asyncio.to_thread(load_plugins, config.plugins, config.mcp))
    await await_together((keys_read, plugins_read))
    ollama_key, anthropic_key, judge_key = keys_read.result()
    plugins: PluginCatalog = plugins_read.result()
    _tell_skipped(plugins)
    async with AsyncExitStack() as cleanup:
        store: Store = await Store.open(db_path(), screenshots_dir())
        cleanup.push_async_callback(store.close)
        added: tuple[McpServerConfig, ...] = await asyncio.to_thread(_added_servers, config, plugins)
        others: tuple[McpServerConfig, ...] = (*config.mcp, *plugins.servers(), *added)
        # Before the servers of Connect apps are read, as it may change what they refer to (item 4041).
        await asyncio.to_thread(share_google_client, connected_servers_path(), env_file_path(), others)
        connected: tuple[McpServerConfig, ...] = await asyncio.to_thread(
            _connected_servers, frozenset(server.name for server in others)
        )
        # The servers that come with Dot start last, and a server of any other place with the name of one replaces it
        # (item 583).
        bundled: tuple[McpServerConfig, ...] = builtin_servers(
            config, frozenset(server.name for server in (*others, *connected))
        )
        registry: ToolRegistry = build_registry(_tool_groups(config, judge_key))
        opening: asyncio.Task[McpHub] = _hub_of(
            shell_startup, (*others, *connected, *bundled), login_env, sandbox, registry
        )
        cleanup.push_async_callback(_close_opening_hub, opening)
        memory: MemoryIndex = await open_memory_index(store, config)
        cleanup.push_async_callback(close_memory_index, memory)
        prices: PriceList = open_price_list()
        await prices.load()
        owner_name: str | None = await asyncio.to_thread(mac_first_name)
        mcp: McpHub = await opening
        refresh_mcp_tools(registry, mcp)  # the daemon's hub has none yet: it puts them there as they stand
        bus: EventBus = EventBus(store)
        # The embedding service's failures are told to the owner once (item 1308).
        if memory.embedder is not None:
            memory = replace(memory, embedder=WatchedEmbedder(memory.embedder, bus))
        judge_service: JudgeService | None = (
            JudgeService(config.judge, config.models.helper_cooldown_s, bus)
            if judge_key or config.judge.provider == "gemini"
            else None
        )
        peers: Peers = Peers()
        owner_hold = RemoteHold(lambda *_: False)
        cleanup.push_async_callback(owner_hold.close_shell_recovery)
        if shell_startup == "standalone":
            await reconcile_shell_startup(owner_hold)
        browsers: BrowserPool = BrowserPool(
            config.browser,
            config.server,
            downloads_dir(),
            peers.threads,
            owner_hold=owner_hold,
        )
        router: ModelRouter = ModelRouter(config, _call_recorder(store, bus), login_env)
        search_keys: SearchKeys = SearchKeys(
            ollama=ollama_key,
            anthropic=anthropic_key,
            keyed=await keyed_engines(),
            order=tuple(config.web.search_order),
            exa_free=config.web.exa_free,
        )
        router.on_retire(partial(_refresh_search_key, config, search_keys))
        router.on_money_pause(MoneyTeller(bus))
        approvals: ApprovalBroker = ApprovalBroker(store, bus, config.policy.approval_timeout_s)
        approvals.switch_free(config.policy.free)
        # A payment's yes needs the owner's own proof (item 2339), judged by the keys they registered.
        keys: PaymentKeys = PaymentKeys(payment_keys_path())
        approvals.prove_payments_with(partial(payment_proven, keys))
        approvals.name_waiting_keys_with(partial(phone_key_waits, keys))
        assistant: Assistant = Assistant(config.assistant, owner_name)
        main_model: MainModel = MainModel(config.models)
        runtime: Runtime = Runtime(
            config=config,
            store=store,
            bus=bus,
            approvals=approvals,
            site_locks=SiteLocks(),
            awake=KeepAwake("-s"),
            work_awake=KeepAwake("-i"),
            assistant=assistant,
            accounts=Accounts(store, Keychain(keychain_file()), None),
            vault=OnePassword(None),
            vault_items=VaultItems(store, LoginKeychain(keychain_file())),
            saved_keys=SavedKeys(store, LoginKeychain(keychain_file())),
            router=router,
            main_model=main_model,
            judge=judge_for(config, judge_service),
            judge_service=judge_service,
            browser=browsers.main,
            browsers=browsers,
            desktop=DesktopSession(
                config.desktop,
                failsafe_path(),
                browsers.chrome_pids,
                PointerOverlay(config.desktop.show_pointer),
                mac_presence(config.desktop.away_after_s),
                starter_of(config.desktop),
                owner_hold=owner_hold,
            ),
            safari=SafariDesk(owner_hold=owner_hold),
            terminals=Terminals(config.shell.terminal_sessions, config.shell.terminal_idle_s, shell_env),
            web=WebClient(config.web, config.browser.allowed_hosts, config.browser.blocked_hosts),
            search_keys=search_keys,
            mcp=mcp,
            builtin_names=frozenset(server.name for server in bundled),
            memory=memory,
            help_vectors=(
                None if memory.embedder is None else HelpVectors(memory.embedder, config.skills.min_similarity, store)
            ),
            registry=registry,
            plugins=PluginShelf(plugins),
            protected=protected,
            dot_paths=dot_paths,
            sandbox=sandbox,
            shell_env=shell_env,
            program_env=program_env(login_env),
            workspace=workspace_dir(),
            followed_zone=followed_zone,
            undo_dir=undo_dir(),
            notify=show_notification,
            peers=peers,
            phone_link=PhoneLink(time.monotonic),
            transcriber=Transcriber(voice_dir()),
            prices=prices,
            runs_add_scopes=RunsAddScopes(config.recon.runs_add_scopes),
            waits=WaitEnds(),
            notes_ahead=NotesAhead(),
        )
        # Chrome asks for its Allow again when Dot connects again to the Chrome of the user it lost, maybe behind
        # another window while a step waits on it: the owner is told on the Mac (item 341).
        browsers.main.tell_reconnects(partial(show_notification, "Chrome asks to allow Dot", RECONNECT_NOTICE))
        # The saved keys' values are read to be masked (item 4079), without holding the start for the Keychain.
        runtime.saved_keys.mask_in_background()
        cleanup.pop_all()
    return runtime


async def close_runtime(runtime: Runtime) -> None:
    """Close every part of the runtime: the terminals first, the store last. A part that fails to close does not keep
    the ones after it open; the error is raised once all were tried."""
    async with AsyncExitStack() as closing:
        # Callbacks run last pushed first.
        closing.push_async_callback(runtime.store.close)
        closing.push_async_callback(runtime.saved_keys.aclose)
        closing.push_async_callback(close_memory_index, runtime.memory)
        if runtime.help_vectors is not None:
            closing.push_async_callback(runtime.help_vectors.aclose)
        if runtime.judge_service is not None:
            closing.push_async_callback(runtime.judge_service.aclose)
        closing.push_async_callback(runtime.judge.aclose)
        closing.push_async_callback(runtime.router.aclose)
        closing.push_async_callback(runtime.notes_ahead.aclose)
        closing.push_async_callback(runtime.web.aclose)
        closing.push_async_callback(runtime.mcp.close)
        closing.push_async_callback(runtime.browsers.aclose)
        closing.push_async_callback(runtime.desktop.close)
        closing.push_async_callback(runtime.awake.stop)
        closing.push_async_callback(runtime.work_awake.stop)
        closing.push_async_callback(runtime.terminals.aclose)
        closing.push_async_callback(runtime.desktop.remote_hold.close_shell_recovery)
