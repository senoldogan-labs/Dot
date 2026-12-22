"""The catalog of plugins: every plugins directory read, the usable plugins by name, and what was left out and why."""

import asyncio
import os
from collections.abc import Callable, Sequence
from pathlib import Path

from dotagent.config import McpServerConfig, PluginMcpServerConfig, PluginsConfig
from dotagent.core.errors import PluginError
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.paths import plugin_approvals_path, plugins_data_dir, plugins_dir, workspace_dir
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.plugins.approval import NO_APPROVALS, PluginApprovals, definition_of, read_approvals
from dotagent.plugins.manifest import (
    PluginVariables,
    folder_key,
    inside,
    parse_manifest,
    parse_servers_file,
    to_server_config,
)
from dotagent.plugins.types import (
    MANIFEST_DIR,
    MANIFEST_FILE,
    MCP_FILE,
    SKILLS_DIR,
    McpServerJson,
    Plugin,
    PluginCatalog,
    PluginManifest,
    PluginProblem,
    ServerDefinition,
)

_DATA_VARIABLE: str = "${CLAUDE_PLUGIN_DATA}"
# What of a server's configuration decides what runs or is called, and what it is given.
_RUNS: frozenset[str] = frozenset({"transport", "command", "args", "env", "url", "headers", "cwd", "allowed_secrets"})


class PluginReading(FrozenModel):
    """One plugin read from disk, with the parts of it that had to be left out."""

    plugin: Plugin
    problems: tuple[PluginProblem, ...]


def plugin_roots(config: PluginsConfig) -> tuple[Path, ...]:
    """``<home>/plugins``, then the ``[plugins] dirs`` entries."""
    return (plugins_dir(), *(Path(entry).expanduser() for entry in config.dirs))


def _reason(error: PluginError) -> str:
    details: JsonObject = {key: value for key, value in error.context.items() if key != "path"}
    return error.message if not details else f"{error.message} ({dumps_compact(details)})"


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise PluginError("a plugin file cannot be read as UTF-8 text", {"path": str(path), "error": str(exc)}) from exc


def _is_plugin(folder: Path) -> bool:
    return (folder / MANIFEST_DIR / MANIFEST_FILE).is_file()


def _plugin_folders(root: Path) -> list[Path]:
    """``root`` itself when it is a plugin, else its visible child folders, each of which must be one."""
    if _is_plugin(root):
        return [root]
    try:
        return sorted(child for child in root.iterdir() if child.is_dir() and not child.name.startswith("."))
    except OSError as exc:
        raise PluginError("a plugins directory cannot be read", {"path": str(root), "error": str(exc)}) from exc


def _listed(value: str | list[str]) -> list[str]:
    return [value] if isinstance(value, str) else value


def _skill_dirs(folder: Path, manifest: PluginManifest) -> tuple[tuple[Path, ...], tuple[PluginProblem, ...]]:
    """``skills/`` when it exists, plus the directories the manifest names, which must exist; each within ``folder``."""
    found: list[Path] = []
    problems: list[PluginProblem] = []
    default: list[str] = [SKILLS_DIR] if (folder / SKILLS_DIR).is_dir() else []
    for entry in (*default, *_listed(manifest.skills)):
        try:
            named: Path = inside(folder, entry)
        except PluginError as exc:
            problems.append(PluginProblem(path=folder, reason=_reason(exc)))
            continue
        # os.path.isdir: a path the file system cannot look up (too long) is one that does not exist.
        if os.path.isdir(named):
            found.append(named)
        else:
            problems.append(PluginProblem(path=named, reason="a skills directory named in plugin.json does not exist"))
    return tuple(found), tuple(problems)


def _server_entries(
    folder: Path, manifest: PluginManifest
) -> tuple[dict[str, tuple[McpServerJson, Path]], tuple[PluginProblem, ...]]:
    """The servers of ``.mcp.json`` and those of the manifest, each with the file it came from; a file that is not
    within ``folder`` is not read."""
    entries: dict[str, tuple[McpServerJson, Path]] = {}
    problems: list[PluginProblem] = []
    inline: str | dict[str, McpServerJson] = manifest.mcp_servers
    files: list[str] = [MCP_FILE] if (folder / MCP_FILE).is_file() else []
    if isinstance(inline, str):
        files.append(inline)
    for written in files:
        try:
            named: Path = inside(folder, written)
        except PluginError as exc:
            problems.append(PluginProblem(path=folder, reason=_reason(exc)))
            continue
        for name, entry in parse_servers_file(named, _read_text(named)).mcp_servers.items():
            entries.setdefault(name, (entry, named))
    if not isinstance(inline, str):
        manifest_path: Path = folder / MANIFEST_DIR / MANIFEST_FILE
        for name, entry in inline.items():
            entries.setdefault(name, (entry, manifest_path))
    return entries, tuple(problems)


def _written_values(entry: McpServerJson) -> list[str]:
    command: list[str] = [] if entry.command is None else [entry.command]
    url: list[str] = [] if entry.url is None else [entry.url]
    return [*command, *entry.args, *entry.env.values(), *url, *entry.headers.values()]


def _data_dir(plugin: str, entries: dict[str, tuple[McpServerJson, Path]]) -> Path:
    """``${CLAUDE_PLUGIN_DATA}`` of the plugin, created when one of its servers refers to it."""
    data: Path = plugins_data_dir() / plugin
    if any(_DATA_VARIABLE in value for entry, _ in entries.values() for value in _written_values(entry)):
        data.mkdir(parents=True, exist_ok=True)
    return data


def read_plugin(folder: Path) -> PluginReading:
    """The plugin in ``folder``. A server that cannot be configured, a skills directory that is missing, and a skills
    directory or servers file that is not within ``folder`` is reported and left out; the rest of the plugin is used."""
    manifest_path: Path = folder / MANIFEST_DIR / MANIFEST_FILE
    if not manifest_path.is_file():
        raise PluginError("the folder has no .claude-plugin/plugin.json, so it is not a plugin", {"path": str(folder)})
    manifest: PluginManifest = parse_manifest(manifest_path, _read_text(manifest_path))
    entries, outside = _server_entries(folder, manifest)
    variables: PluginVariables = PluginVariables(
        root=folder, data=_data_dir(manifest.name, entries), project=workspace_dir()
    )
    skill_dirs, problems = _skill_dirs(folder, manifest)
    servers: list[PluginMcpServerConfig] = []
    reported: list[PluginProblem] = [*problems, *outside]
    for name, (entry, path) in entries.items():
        try:
            servers.append(to_server_config(manifest.name, name, entry, variables, path))
        except PluginError as exc:
            reported.append(PluginProblem(path=path, reason=_reason(exc)))
    plugin: Plugin = Plugin(
        name=manifest.name,
        root=folder,
        description=manifest.description,
        version=manifest.version,
        skill_dirs=skill_dirs,
        servers=tuple(servers),
    )
    return PluginReading(plugin=plugin, problems=tuple(reported))


def _without_taken_servers(reading: PluginReading, taken: dict[str, str]) -> tuple[Plugin, tuple[PluginProblem, ...]]:
    """The plugin without the servers whose name another server already has; ``taken`` maps names to their owners."""
    kept: list[PluginMcpServerConfig] = []
    problems: list[PluginProblem] = []
    for server in reading.plugin.servers:
        owner: str | None = taken.get(server.name)
        if owner is not None:
            problems.append(
                PluginProblem(
                    path=reading.plugin.root,
                    reason=f"its MCP server {server.name} has the name of a server of {owner}, so it is left out",
                )
            )
            continue
        taken[server.name] = f"plugin {reading.plugin.name}"
        kept.append(server)
    return reading.plugin.model_copy(update={"servers": tuple(kept)}), tuple(problems)


def _waits(definition: ServerDefinition) -> str:
    """What the catalog says of a server that waits, naming the secrets it is given none of."""
    refused: str = ", ".join(f"${{{name}}}" for name in definition.secrets)
    given: str = f" and is given no {refused}" if refused else ""
    return (
        f"its MCP server {definition.server} waits for your approval on your iPhone, in Connect apps: "
        f"until then it does not start{given}"
    )


def _gated(plugin: Plugin, approvals: PluginApprovals) -> tuple[Plugin, tuple[PluginProblem, ...]]:
    """``plugin`` with the servers the owner approved as its only servers, each given the secrets of what they
    approved, and the others as waiting (item 3735)."""
    approved: list[PluginMcpServerConfig] = []
    waiting: list[ServerDefinition] = []
    folder: Path = plugin.root.resolve()
    cwd: Path = workspace_dir()
    for server in plugin.servers:
        definition: ServerDefinition = definition_of(plugin.name, folder, server, cwd)
        if approvals.allows(definition):
            approved.append(server.model_copy(update={"allowed_secrets": definition.secrets}))
        else:
            waiting.append(definition)
    problems: tuple[PluginProblem, ...] = tuple(
        PluginProblem(path=plugin.root, reason=_waits(definition)) for definition in waiting
    )
    return plugin.model_copy(update={"servers": tuple(approved), "waiting": tuple(waiting)}), problems


def _approvals(path: Path) -> tuple[PluginApprovals, tuple[PluginProblem, ...]]:
    """The owner's approvals. A record that cannot be read approves nothing and is reported."""
    try:
        return read_approvals(path), ()
    except PluginError as exc:
        problem: PluginProblem = PluginProblem(path=path, reason=f"{_reason(exc)}, so every plugin server waits")
        return NO_APPROVALS, (problem,)


def load_plugins(config: PluginsConfig, configured_servers: Sequence[McpServerConfig]) -> PluginCatalog:
    """Read every plugins directory. A folder that is not a plugin, a plugin name used twice (in another letter
    case too, :func:`folder_key`), or a server whose name a ``[[mcp]]`` table or another plugin already uses is reported
    and left out; the other plugins still load. A server the owner has not approved as it stands is no server of its
    plugin: it is listed as waiting, and reported (item 3735)."""
    plugins: dict[str, Plugin] = {}
    problems: list[PluginProblem] = []
    taken: dict[str, str] = {server.name: "config.toml" for server in configured_servers}
    seen: set[Path] = set()
    approvals, unreadable = _approvals(plugin_approvals_path())
    problems.extend(unreadable)
    for root in plugin_roots(config):
        if not root.is_dir():
            problems.append(PluginProblem(path=root, reason="the plugins directory does not exist"))
            continue
        try:
            folders: list[Path] = _plugin_folders(root)
        except PluginError as exc:
            problems.append(PluginProblem(path=root, reason=_reason(exc)))
            continue
        for folder in folders:
            real: Path = folder.resolve()
            if real in seen:
                continue
            seen.add(real)
            try:
                reading: PluginReading = read_plugin(folder)
            except PluginError as exc:
                problems.append(PluginProblem(path=folder, reason=_reason(exc)))
                continue
            except OSError as exc:  # this folder's own trouble (its data folder cannot be made): the others load
                problems.append(PluginProblem(path=folder, reason=f"the plugin's files cannot be used: {exc}"))
                continue
            key: str = folder_key(reading.plugin.name)
            if key in plugins:
                other: Plugin = plugins[key]
                problems.append(
                    PluginProblem(path=folder, reason=f"another plugin is already called {other.name}: {other.root}")
                )
                continue
            problems.extend(reading.problems)
            named, clashes = _without_taken_servers(reading, taken)
            plugin, waits = _gated(named, approvals)
            problems.extend((*clashes, *waits))
            plugins[key] = plugin
    return PluginCatalog(plugins=tuple(plugins.values()), problems=tuple(problems))


def _runs_the_same(one: PluginMcpServerConfig, other: PluginMcpServerConfig) -> bool:
    fields: set[str] = set(_RUNS)
    return one.model_dump(include=fields) == other.model_dump(include=fields)


class PluginShelf:
    """The plugins the runs use now (item 542): those Dot read as it started, read again from disk when a plugin is
    installed from the gallery or removed, so that the runs that start after are offered its skills without a restart.
    A plugin's MCP servers start with the daemon, or as the owner approves one (:meth:`admit`, item 3735): a plugin
    read again keeps of those it runs the ones that are still approved as they run, and one that came since has none
    until Dot starts again. A plugin whose folder went without Dot while servers it started run stays on the shelf, so
    that Remove plugin can still stop them (item 497); Remove plugin then lets go of it (:meth:`forget`)."""

    def __init__(self, catalog: PluginCatalog) -> None:
        self._started: dict[str, tuple[PluginMcpServerConfig, ...]] = {
            plugin.name: plugin.servers for plugin in catalog.plugins
        }
        # The last reading as it was read, and what the runs use of it.
        self._read: PluginCatalog = catalog
        self._catalog: PluginCatalog = catalog
        # One reading at a time: one that began before a plugin went to the Trash must not end after the reading that
        # began once it was there, or the plugin would come back on the shelf.
        self._reading: asyncio.Lock = asyncio.Lock()
        # One word of the owner's on the plugins at a time, held by the routes from its first look to its last: a server
        # approved while its plugin is being removed would run on, or keep its approval, once the plugin is gone.
        self.deciding: asyncio.Lock = asyncio.Lock()

    @property
    def plugins(self) -> tuple[Plugin, ...]:
        return self._catalog.plugins

    @property
    def problems(self) -> tuple[PluginProblem, ...]:
        return self._catalog.problems

    def servers(self) -> tuple[PluginMcpServerConfig, ...]:
        return self._catalog.servers()

    def waiting(self) -> tuple[ServerDefinition, ...]:
        """The servers of the last reading that wait for the owner."""
        return self._read.waiting()

    def _withdraw(self, catalog: PluginCatalog) -> tuple[PluginMcpServerConfig, ...]:
        """Stop counting as running every server that ``catalog`` no longer has approved as it runs, and return them. A
        plugin whose folder is gone keeps its servers, which nothing can have changed."""
        read: dict[str, Plugin] = {plugin.name: plugin for plugin in catalog.plugins}
        roots: dict[str, Path] = {plugin.name: plugin.root for plugin in self._catalog.plugins}
        withdrawn: list[PluginMcpServerConfig] = []
        for name, running in tuple(self._started.items()):
            plugin: Plugin | None = read.get(name)
            if plugin is None and (name not in roots or not roots[name].is_dir()):
                continue
            approved: dict[str, PluginMcpServerConfig] = (
                {} if plugin is None else {server.name: server for server in plugin.servers}
            )
            kept: tuple[PluginMcpServerConfig, ...] = tuple(
                server
                for server in running
                if server.name in approved and _runs_the_same(server, approved[server.name])
            )
            withdrawn.extend(server for server in running if server not in kept)
            self._started[name] = kept
        return tuple(withdrawn)

    def _rebuild(self) -> None:
        read: tuple[Plugin, ...] = tuple(
            plugin.model_copy(update={"servers": self._started.get(plugin.name, ())}) for plugin in self._read.plugins
        )
        names: set[str] = {plugin.name for plugin in read}
        gone: tuple[Plugin, ...] = tuple(
            plugin.model_copy(update={"servers": self._started[plugin.name], "waiting": ()})
            for plugin in self._catalog.plugins
            if plugin.name not in names and self._started.get(plugin.name)
        )
        self._catalog = PluginCatalog(plugins=read + gone, problems=self._read.problems)

    def take(self, catalog: PluginCatalog) -> tuple[PluginMcpServerConfig, ...]:
        """Use ``catalog``, read anew, with the servers each plugin runs, and the plugins it no longer holds whose
        folder went while their servers run. The servers that must stop: each that is no longer approved as it
        runs."""
        withdrawn: tuple[PluginMcpServerConfig, ...] = self._withdraw(catalog)
        self._read = catalog
        self._rebuild()
        return withdrawn

    def admit(self, server: str) -> PluginMcpServerConfig | None:
        """Count the approved server ``server`` of the last reading as running, for the caller to start; None when no
        plugin of it has one approved."""
        for plugin in self._read.plugins:
            for config in plugin.servers:
                if config.name == server:
                    others: tuple[PluginMcpServerConfig, ...] = tuple(
                        one for one in self._started.get(plugin.name, ()) if one.name != server
                    )
                    self._started[plugin.name] = (*others, config)
                    self._rebuild()
                    return config
        return None

    async def refill(self, read: Callable[[], PluginCatalog]) -> tuple[PluginMcpServerConfig, ...]:
        """Take what ``read`` finds on disk (in a thread), after any reading under way: the last reading to begin is
        the one the shelf keeps. The servers that must stop (:meth:`take`)."""
        async with self._reading:
            return self.take(await asyncio.to_thread(read))

    def forget(self, name: str) -> None:
        """Let go of the servers the plugin ``name`` started with, once Remove plugin stopped them: a plugin whose
        folder went leaves the shelf at the next reading, and one of its name read later has no servers until Dot
        starts again."""
        self._started.pop(name, None)


async def read_again(
    shelf: PluginShelf, config: PluginsConfig, configured_servers: Sequence[McpServerConfig]
) -> tuple[PluginMcpServerConfig, ...]:
    """Read every plugins directory again into ``shelf``, after any reading under way (:meth:`PluginShelf.refill`).
    The servers that must stop, which the caller stops."""
    return await shelf.refill(lambda: load_plugins(config, configured_servers))
