"""Filesystem layout. Everything Dot owns lives under one home directory (``DOT_HOME`` overrides)."""

import os
import stat
from pathlib import Path

_PRIVATE_DIR_MODE: int = 0o700


def dot_home() -> Path:
    override: str | None = os.environ.get("DOT_HOME")
    if override is not None and override != "":
        return Path(override).expanduser()
    return Path.home() / "Library" / "Application Support" / "Dot"


def log_dir() -> Path:
    override: str | None = os.environ.get("DOT_LOG_DIR")
    if override is not None and override != "":
        return Path(override).expanduser()
    return Path.home() / "Library" / "Logs" / "Dot"


def config_path() -> Path:
    return dot_home() / "config.toml"


def env_file_path() -> Path:
    return dot_home() / ".env"


def db_path() -> Path:
    return dot_home() / "dot.sqlite3"


def token_path() -> Path:
    return dot_home() / "api-token"


def problem_reports_dir() -> Path:
    """The problem reports the owner sent from the phone (item 3138): one folder each, with its pictures."""
    return dot_home() / "problem-reports"


def payment_keys_path() -> Path:
    """The public keys that prove a payment's yes (item 2339): each paired phone's Face ID key and the passkeys a phone
    confirmed. A row written there would answer payments, so the agent neither reads nor writes it."""
    return dot_home() / "payment_keys.json"


def phones_path() -> Path:
    """The phones paired with Dot (item 670): each one's id, name and dates, and the SHA-256 of its key, not the key."""
    return dot_home() / "phones.json"


def phone_access_path() -> Path:
    """What each paired phone last said iOS lets Dot Next reach (item 2622): states and times, nothing of the
    owner's."""
    return dot_home() / "phone_access.json"


def vapid_path() -> Path:
    """The private key an older Dot signed web pushes with (item 3853 removed them): kept out of a run's reach while the
    file is there."""
    return dot_home() / "vapid-key.pem"


def workspace_dir() -> Path:
    """The agent's working directory: shell commands and file tools default to it."""
    return dot_home() / "workspace"


def agent_folder(workspace: Path, agent_id: str) -> Path:
    """An agent's own folder in ``workspace`` (item 877), where its runs keep what the next one needs: by its id, so
    that renaming the agent keeps it, and two agents made from one template never share a file."""
    return workspace / "agents" / agent_id


def screenshots_dir() -> Path:
    return dot_home() / "screenshots"


def meetings_profile_dir() -> Path:
    """The Chrome profile an older Dot made for its meetings (items 1138 and 2712): only Dot's own Google account was
    signed in there, never the owner's. Dot no longer opens it; the folder is left as it is and is still sealed from
    runs (``runtime._guarded_files``), because the cookies of that account may still be in it."""
    return dot_home() / "meetings-profile"


def downloads_dir() -> Path:
    return dot_home() / "downloads"


def uploads_dir() -> Path:
    """The copies of the files a run uploads in the browser, which Chrome reads when the page sends them (item 681): in
    Dot's home, where a command of a run writes nothing."""
    return dot_home() / "uploads"


def browser_profile_dir() -> Path:
    return dot_home() / "browser-profile"


def browser_app_dir() -> Path:
    """The copies of Chrome that Dot's own browser runs from (item 4091), a folder for each version. macOS reads a copy
    at a new place through before it may draw, with a window of its own over the owner's work, so a home that
    ``DOT_HOME`` names (a test's, an eval's, a review's) makes none of its own: they all run from one in the user's
    caches (item 4447). ``DOT_BROWSER_APP_DIR`` overrides either."""
    override: str | None = os.environ.get("DOT_BROWSER_APP_DIR")
    if override is not None and override != "":
        return Path(override).expanduser()
    if os.environ.get("DOT_HOME", "") != "":
        return Path.home() / "Library" / "Caches" / "Dot" / "browser-app"
    return dot_home() / "browser-app"


def browser_before_dir() -> Path:
    """The profiles of Dot's own Chrome as they were before an older Chrome took them over (item 4091), kept for a while
    and as private as the profiles."""
    return dot_home() / "browser-before"


def browser_incognito_dir() -> Path:
    """The profile of Dot's own Chrome that keeps nothing (item 355): emptied before Chrome starts on it and after it
    closes."""
    return dot_home() / "browser-incognito"


def browser_profiles_dir() -> Path:
    """The profiles of Dot's own Chrome the owner added (item 355), a folder each."""
    return dot_home() / "browser-profiles"


def default_chrome_data_dir() -> Path:
    """Where Google Chrome keeps its profiles on this Mac."""
    return Path.home() / "Library" / "Application Support" / "Google" / "Chrome"


def chrome_data_dir() -> Path:
    """Where the Chrome of the user keeps its profiles on this Mac (``DOT_CHROME_DIR`` overrides, so that tests point at
    a scratch Chrome and never at the user's). Dot reads it only when the user asks for it."""
    override: str | None = os.environ.get("DOT_CHROME_DIR")
    if override is not None and override != "":
        return Path(override).expanduser()
    return default_chrome_data_dir()


def staging_dir() -> Path:
    """Where Dot copies a picture it sends over iMessage (item 617): a folder of its own under the owner's Pictures, the
    one place Messages is known to read a file from. It is the owner's folder and not Dot's home, so a test never uses
    it: ``DOT_STAGING_DIR`` overrides it, as ``DOT_CHROME_DIR`` does for the owner's Chrome."""
    override: str | None = os.environ.get("DOT_STAGING_DIR")
    if override is not None and override != "":
        return Path(override).expanduser()
    return Path.home() / "Pictures" / "Dot"


def evals_dir() -> Path:
    """Where the reports of eval runs are kept: one JSON file per run."""
    return dot_home() / "evals"


def undo_dir() -> Path:
    """Where the journals of the file changes of runs are kept, one folder per run, for ``dotx undo``."""
    return dot_home() / "undo"


def pid_path() -> Path:
    return dot_home() / "daemon.pid"


def running_mark_path() -> Path:
    """The mark a daemon leaves while it runs and removes when it ends without an error (``server/daemon.py``)."""
    return dot_home() / "daemon.running"


def process_groups_dir() -> Path:
    """The process groups Dot started for runs and has not ended yet, one file each, so that a start after a crash ends
    those its dead self left behind (:mod:`dotagent.process_groups`, item 1670)."""
    return dot_home() / "process-groups"


def run_owners_dir() -> Path:
    """The lock files of the processes that drive runs (the daemon, ``dotx run``), one per process, each held while its
    process lives (:mod:`dotagent.agent.owners`)."""
    return dot_home() / "run-owners"


def run_ends_dir() -> Path:
    """The decided ends of runs until the store holds them (:mod:`dotagent.agent.kept_ends`, item 4086)."""
    return dot_home() / "run-ends"


def failsafe_path() -> Path:
    """Touching this file aborts every running desktop action (the emergency stop)."""
    return dot_home() / "STOP"


def skills_dir() -> Path:
    """Where the user's skills live: one ``<name>/SKILL.md`` folder per skill."""
    return dot_home() / "skills"


def playbooks_dir() -> Path:
    """Where Dot keeps its learned skills, one ``learned-<kind>/SKILL.md`` folder per kind of work, and the ones the
    owner taught it by showing the task once (item 423), ``taught-<kind>``; the retired learned ones under
    ``.retired``."""
    return dot_home() / "playbooks"


def themes_dir() -> Path:
    """Where the themes of one's own are kept: one ``<id>.json`` theme file per theme, made with the first theme saved
    (item 128)."""
    return dot_home() / "themes"


def prices_path() -> Path:
    """The prices of the models Dot keeps from the public price list (item 1856), refreshed once a day."""
    return dot_home() / "prices.json"


def checks_dir() -> Path:
    """Where the owner's checks live (item 1855): executable files a schedule or a watcher runs without a model to say
    whether to wake. Dot runs them, so a run changes them only as it changes Dot's other code."""
    return dot_home() / "checks"


def models_dir() -> Path:
    """Where Dot keeps the model that finds the notes by meaning (item 4420): 574 MB, fetched once, and the packed copy
    of it that it answers from (item 4441), made on this Mac."""
    return dot_home() / "models"


def plugins_dir() -> Path:
    """Where the user's plugins live: one folder per plugin in the Claude Code layout."""
    return dot_home() / "plugins"


def added_servers_path() -> Path:
    """Dot's record of the MCP servers of other agents that the owner added to it (item 165): each by its agent and its
    name, never what it is started with, which Dot reads from the agent's own file when it starts."""
    return dot_home() / "added-servers.json"


def opencode_override() -> str | None:
    """The program ``DOT_OPENCODE`` names, ``None`` when it names none."""
    override: str | None = os.environ.get("DOT_OPENCODE")
    return None if override == "" else override


def opencode_command(configured: str) -> str:
    """The ``opencode`` program Dot starts (item 283): ``[providers.opencode] command``, unless ``DOT_OPENCODE`` names
    another, so that tests point at their own and never start the owner's."""
    override: str | None = opencode_override()
    return configured if override is None else override


def claude_code_command(configured: str) -> str:
    """The ``claude`` program a run on the owner's Claude plan starts (item 1013): ``[providers.claude_code] command``,
    unless ``DOT_CLAUDE`` names another, so that tests point at a stand-in and never start the owner's."""
    override: str | None = os.environ.get("DOT_CLAUDE")
    return override if override is not None and override != "" else configured


def claude_code_dir() -> Path:
    """What Dot keeps of the runs on the owner's Claude plan (item 1013): the Claude Code session of each chat."""
    return dot_home() / "claude_code"


def opencode_dir() -> Path:
    """The home of the OpenCode server Dot starts (item 283): its config, its data (the sessions of the runs on Zen's
    free models), its state and cache, the chats' sessions and the list of free models; none of the owner's own."""
    return dot_home() / "opencode"


def connected_servers_path() -> Path:
    """Dot's record of the MCP servers the owner added on Settings › Connect apps (items 279 and 316): each with its
    address or command."""
    return dot_home() / "connected-servers.json"


def plugin_approvals_path() -> Path:
    """Dot's record of the plugin servers the owner approved, and of those they were told wait (item 3735)."""
    return dot_home() / "plugin-servers.json"


def mcp_sign_ins_dir() -> Path:
    """Where Dot keeps what signing in to an MCP server gave it (item 279): one ``<server>.json`` per server, with its
    tokens and the client the server's authorization server registered, readable by the owner alone."""
    return dot_home() / "mcp-sign-ins"


def plugins_data_dir() -> Path:
    """Where a plugin keeps its own files: ``<name>`` below here is its ``${CLAUDE_PLUGIN_DATA}``."""
    return dot_home() / "plugins-data"


def web_research_dir() -> Path:
    """Where the web-research server that comes with Dot keeps its data (item 583): its crawl jobs, which a restart of
    the server does not lose. Its ``WEB_TOOLS_DATA_DIR``; the server makes the folder when it first needs it."""
    return dot_home() / "web-research"


def updates_dir() -> Path:
    """What Dot keeps of the programs it updates itself (item 2488, :mod:`dotagent.updates`): ``state.json``, what the
    last check found, and ``kept/``, the program a ``cargo install`` replaced, put back when the new one fails its
    check."""
    return dot_home() / "updates"


def voice_dir() -> Path:
    """Where the daemon builds the program that writes down what is said (items 626, 969): a folder of mode 0700 for
    each build, made when the daemon first needs it; the sound itself goes to the program through a pipe and is never
    written here. What is built here the daemon runs, so a run's commands may not change it (``runtime._dot_paths``)."""
    return dot_home() / "voice"


def ensure_layout() -> None:
    """Create the private directory tree (mode 0700) if it does not exist yet; tighten Dot's home and log folder."""
    log_directory: Path = log_dir()
    for directory in (
        dot_home(),
        log_directory,
        workspace_dir(),
        screenshots_dir(),
        downloads_dir(),
        browser_profile_dir(),
        skills_dir(),
        plugins_dir(),
        checks_dir(),
    ):
        directory.mkdir(mode=_PRIVATE_DIR_MODE if directory == log_directory else 0o777, parents=True, exist_ok=True)
    # Set only when it is not so already: a command of a run (``dotx`` in its sandbox) may not change Dot's home.
    for private in (dot_home(), log_directory):
        if stat.S_IMODE(private.stat().st_mode) != _PRIVATE_DIR_MODE:
            os.chmod(private, _PRIVATE_DIR_MODE)
