"""The sandbox an MCP stdio child starts in (item 3769): confined, it cannot read Dot's secrets, browser profiles, owner
Chrome profiles or ``DOT_KEYCHAIN``. A run's call follows the run's shell's mode (:meth:`SwitchedSandbox.for_mcp`), on
a session of its sandbox's own; what no run asks takes the full profile while ``[shell] sandbox`` is on. It keeps the
owner's login Keychains open (Chrome shows a "Keychain Not Found" dialog without a mock keychain)."""

import errno
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from mcp.client.stdio import get_default_environment

from dotagent.config import AppConfig
from dotagent.core import paths as core_paths
from dotagent.core.errors import ConfigError
from dotagent.oauth.keychain import keychain_file
from dotagent.phone.ports import phone_ports
from dotagent.policy.paths import expand_protected
from dotagent.policy.sandbox import SANDBOX_EXEC, UNSANDBOXED, Sandbox, sandbox_profile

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


def mcp_profile(config: AppConfig, *, paths_open: bool) -> str:
    """The MCP stdio child's profile: the sealed paths, owner browser defaults, phone ports and daemon port; with
    ``paths_open`` its file rules left out, as free mode's shell profile (item 3479)."""
    try:
        launch_agents: Path = Path(os.path.realpath(Path.home() / "Library" / "LaunchAgents"))
        return sandbox_profile(_paths(config), (), launch_agents, phone_ports=phone_ports(config.phone.wda_urls),
                               daemon_port=config.server.port, paths_open=paths_open)  # fmt: skip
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


def confine_stdio(
    sandbox: Sandbox, command: str, args: Sequence[str], *, env: Mapping[str, str], cwd: Path
) -> tuple[str, list[str]]:
    """``command`` and ``args`` with the sandbox's words in front, the command as the absolute path it is found at, so
    ``sandbox-exec`` runs the file found here and never reads a command as one of its own options. Unchanged without a
    sandbox. A command not found raises :class:`FileNotFoundError` rather than starting it outside the sandbox."""
    words: tuple[str, ...] = sandbox.commands
    if not words:
        return command, list(args)
    found: Path | None = _found(command, env, cwd)
    if found is None:
        raise FileNotFoundError(errno.ENOENT, "the MCP server's command is not an executable file", command)
    return words[0], [*words[1:], str(found), *args]
