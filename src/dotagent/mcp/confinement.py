"""The sandbox an MCP stdio child starts in (item 3769). Confined, it neither reads nor changes Dot's secrets, browser
profiles, the owner's Chrome profiles or ``DOT_KEYCHAIN``; it changes nothing Dot loads and runs (Dot's code, plugins,
skills, checks, its records of the servers it starts) and nothing else in Dot's home or its logs but the workspace and
its own folder (:func:`own_defines`); and it neither reads the owner's keychains nor starts ``security``, so the
items of Dot's vault and sign-ins in the login keychain stay out of its reach
(:func:`dotagent.policy.sandbox.keychain_rules`). A run's call follows the run's shell's mode
(:meth:`SwitchedSandbox.for_mcp`), on a session of its sandbox's own; what no run asks takes the full profile while
``[shell] sandbox`` is on. Free mode's profile follows the shell's: its file rules are left out, the keychains and
``security`` with them (the freedom contract)."""

import errno
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from mcp.client.stdio import get_default_environment

from dotagent.config import AppConfig, McpServerConfig
from dotagent.core import paths as core_paths
from dotagent.core.errors import ConfigError
from dotagent.oauth.keychain import keychain_file
from dotagent.phone.ports import phone_ports
from dotagent.policy.paths import expand_protected, within
from dotagent.policy.sandbox import SANDBOX_EXEC, UNSANDBOXED, Sandbox, keychain_rules, sandbox_profile

# The ``sandbox-exec -D`` parameters that name an MCP server's own folders, which its profile keeps open
# (:func:`own_defines`): the folder it starts in, where that lies in Dot's home or its logs, and its data folder.
OWN_PARAMS: tuple[str, ...] = ("DOT_MCP_CWD", "DOT_MCP_DATA")

# The owner's browsers the packaged [policy] sealed_paths names: an MCP child keeps them sealed beside a user list.
_OWNER_BROWSERS: tuple[str, ...] = (
    "~/Library/Application Support/Google/Chrome", "~/Library/Application Support/Google/Chrome Beta",
    "~/Library/Application Support/Google/Chrome Dev", "~/Library/Application Support/Google/Chrome Canary",
    "~/Library/Application Support/Chromium", "~/Library/Caches/Google/Chrome",
)  # fmt: skip


def _keychain_places() -> tuple[Path, ...]:
    named: str | None = keychain_file()
    return () if named is None else (Path(named),)


def _resolved(raw_paths: Sequence[str], extra: Sequence[Path]) -> tuple[Path, ...]:
    if sys.platform == "darwin":
        return expand_protected(list(raw_paths), tuple(extra))
    return tuple(Path(os.path.realpath(Path(raw).expanduser())) for raw in [*raw_paths, *map(str, extra)])


def _paths(config: AppConfig) -> tuple[Path, ...]:
    from dotagent.runtime import _guarded_files  # runtime imports this module: imported when the profile is built

    return _resolved([*config.policy.sealed_paths, *_OWNER_BROWSERS],
                     (*_guarded_files(config), core_paths.dot_home() / "vault", *_keychain_places()))  # fmt: skip


def _unwritable(config: AppConfig) -> tuple[Path, ...]:
    """What Dot loads and runs (the run's ``_dot_paths``), but the two folders whose children are servers' own data:
    the web-research server's and the plugins' (``plugins-data/<plugin>``). Both lie in Dot's home, which stays closed,
    so a server writes only the one :func:`own_defines` opens to it."""
    from dotagent.runtime import _dot_paths  # runtime imports this module: imported when the profile is built

    data: tuple[Path, ...] = (core_paths.web_research_dir(), core_paths.plugins_data_dir())
    return _resolved([], [path for path in _dot_paths(config) if path not in data])


def mcp_profile(config: AppConfig, *, paths_open: bool) -> str:
    """The MCP stdio child's profile: the run's rules over Dot's files (its sealed files and the owner browser
    defaults, what Dot loads and runs unwritable, Dot's home and its logs closed but the workspace and the folders of
    :data:`OWN_PARAMS`), the phone and daemon ports, and the owner's keychains and ``security`` closed; with
    ``paths_open`` its file rules left out, the keychains and ``security`` with them, as free mode's shell profile
    (item 3479)."""
    try:
        home: Path = Path.home()
        launch_agents: Path = Path(os.path.realpath(home / "Library" / "LaunchAgents"))
        keychains: Path = _resolved([], [home / "Library" / "Keychains"])[0]
        profile: str = sandbox_profile(
            _paths(config), _unwritable(config), launch_agents,
            _resolved([], [core_paths.dot_home(), core_paths.log_dir()]), _resolved([], [core_paths.workspace_dir()]),
            phone_ports=phone_ports(config.phone.wda_urls), daemon_port=config.server.port, paths_open=paths_open,
            open_params=OWN_PARAMS,
        )  # fmt: skip
        return profile if paths_open else f"{profile}\n{keychain_rules(keychains)}"
    except ValueError as exc:
        raise ConfigError(
            "the MCP sandbox profile cannot be built",
            {"error": str(exc), "sealed_paths": ", ".join(config.policy.sealed_paths)},
        ) from exc


def _wrapped(config: AppConfig, *, paths_open: bool) -> Sandbox:
    return Sandbox(commands=(SANDBOX_EXEC, "-p", mcp_profile(config, paths_open=paths_open)), search=())


def mcp_sandboxes(config: AppConfig) -> tuple[Sandbox, Sandbox]:
    """The full MCP sandbox and the one with its file rules left out, for :class:`SwitchedSandbox` to pick from by a
    run's mode (:meth:`SwitchedSandbox.for_mcp`); none where macOS's sandbox is not there."""
    if sys.platform != "darwin":
        return UNSANDBOXED, UNSANDBOXED
    return _wrapped(config, paths_open=False), _wrapped(config, paths_open=True)


def mcp_sandbox(config: AppConfig) -> Sandbox:
    """The sandbox of what no run asks (``dotx mcp list``; the hub's connecting, listing and prompts take the same
    from :meth:`SwitchedSandbox.mcp_outside_runs`): the full MCP profile while ``[shell] sandbox`` is on, else none."""
    if not config.shell.sandbox or sys.platform != "darwin":
        return UNSANDBOXED
    return _wrapped(config, paths_open=False)


def _found(command: str, env: Mapping[str, str], cwd: Path) -> Path | None:
    """Where the child's ``exec`` finds ``command``: in the environment the MCP client hands the child (its inherited
    variables, ``PATH`` among them, under ``env``), with a relative ``PATH`` folder or path taken from ``cwd``, where
    the child starts. ``None`` when nothing there is an executable file."""
    if not command:
        return None
    if os.sep in command or (os.altsep is not None and os.altsep in command):
        candidates: list[Path] = [cwd / command]
    else:
        search: str | None = (get_default_environment() | dict(env)).get("PATH")
        folders: list[str] = (os.defpath if search is None else search).split(os.pathsep)
        candidates = [cwd / (folder or ".") / command for folder in folders]
    return next((path for path in candidates if path.is_file() and os.access(path, os.X_OK)), None)


def _own_cwd(cwd: Path) -> Path | None:
    """The folder a server starts in, resolved, when the profile must open it: one inside Dot's home or its logs (the
    web-research server's data folder, a ``cwd`` the owner chose there). None for one outside them, which the profile
    leaves open as it is, and for one that holds Dot's home, its logs or every plugin's data, which it keeps closed."""
    folder: Path = _resolved([], [cwd])[0]
    closed: tuple[Path, ...] = _resolved([], [core_paths.dot_home(), core_paths.log_dir()])
    if not any(within(folder, root) for root in closed):
        return None
    held: tuple[Path, ...] = (*closed, *_resolved([], [core_paths.plugins_data_dir()]))
    return None if any(within(kept, folder) for kept in held) else folder


def _plugin_data(config: McpServerConfig) -> Path | None:
    """A plugin server's ``${CLAUDE_PLUGIN_DATA}`` (``plugins-data/<plugin>``), resolved: the one folder of the plugins'
    data its command, arguments or environment name. None when they name none, or more than one."""
    root: str = f"{core_paths.plugins_data_dir()}{os.sep}"
    values: list[str] = [*([] if config.command is None else [config.command]), *config.args, *config.env.values()]
    named: set[str] = {value.split(root, 1)[1].split(os.sep, 1)[0] for value in values if root in value} - {""}
    if len(named) != 1:
        return None
    folder: Path = _resolved([], [core_paths.plugins_data_dir() / named.pop()])[0]
    return folder if folder.parent == _resolved([], [core_paths.plugins_data_dir()])[0] else None


def own_defines(config: McpServerConfig, cwd: Path) -> tuple[str, ...]:
    """The ``sandbox-exec -D`` words that open the server's own folders in its profile (:data:`OWN_PARAMS`): the folder
    ``cwd`` it starts in, when that lies in Dot's home or its logs (:func:`_own_cwd`), and a plugin server's data
    folder (:func:`_plugin_data`). What lies there that Dot loads and runs, and its sealed files, stay closed."""
    folders: tuple[Path | None, ...] = (_own_cwd(cwd), _plugin_data(config))
    return tuple(
        word
        for name, folder in zip(OWN_PARAMS, folders, strict=True)
        if folder is not None
        for word in ("-D", f"{name}={folder}")
    )


def confine_stdio(
    sandbox: Sandbox, command: str, args: Sequence[str], *, env: Mapping[str, str], cwd: Path, defines: Sequence[str]
) -> tuple[str, list[str]]:
    """``command`` and ``args`` with the sandbox's words in front, ``defines`` (:func:`own_defines`) among them, the
    command as the absolute path it is found at, so ``sandbox-exec`` runs the file found here and never reads a command
    as one of its own options. Unchanged without a sandbox. A command not found raises :class:`FileNotFoundError`
    rather than starting it outside the sandbox."""
    words: tuple[str, ...] = sandbox.commands
    if not words:
        return command, list(args)
    found: Path | None = _found(command, env, cwd)
    if found is None:
        raise FileNotFoundError(errno.ENOENT, "the MCP server's command is not an executable file", command)
    return words[0], [*defines, *words[1:], str(found), *args]
