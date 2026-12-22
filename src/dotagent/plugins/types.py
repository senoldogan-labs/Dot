"""Value types of plugins: the manifest files as Claude Code writes them, and a plugin once read."""

from pathlib import Path
from typing import Literal

from pydantic import ConfigDict, Field

from dotagent.config import McpTransport, PluginMcpServerConfig
from dotagent.core.types import FrozenModel

MANIFEST_DIR: str = ".claude-plugin"
MANIFEST_FILE: str = "plugin.json"
MCP_FILE: str = ".mcp.json"
SKILLS_DIR: str = "skills"

type JsonTransport = Literal["stdio", "http", "sse", "streamable-http"]


class McpServerJson(FrozenModel):
    """One entry of ``mcpServers``: a command with ``args`` and ``env``, or a ``url`` with ``headers``; ``type`` names
    the transport. ``allow``, ``startup_timeout_s`` and ``call_timeout_s`` are Dot's own, as in an ``[[mcp]]`` table:
    the tools a plugin's server offers the model, and the time it has to start and to answer. Keys Dot does not use are
    ignored."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    transport: JsonTransport | None = Field(default=None, alias="type")
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    allow: list[str] = Field(default_factory=list)
    startup_timeout_s: float | None = None
    call_timeout_s: float | None = None


class McpServersFile(FrozenModel):
    """The ``.mcp.json`` of a plugin: an object with ``mcpServers`` in it, as Claude Code requires."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    mcp_servers: dict[str, McpServerJson] = Field(alias="mcpServers")


class PluginManifest(FrozenModel):
    """``.claude-plugin/plugin.json``: only ``name`` is required. ``skills`` adds skill directories (one path or a
    list) to ``skills/``; ``mcpServers`` adds servers (an object, or the path of a file like ``.mcp.json``) to those of
    ``.mcp.json``. The paths are within the plugin's folder (:func:`dotagent.plugins.manifest.inside`). Hooks,
    commands, agents and the descriptive keys are not read."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    name: str = Field(min_length=1, max_length=64)
    description: str | None = None
    version: str | None = None
    skills: str | list[str] = Field(default_factory=list)
    mcp_servers: str | dict[str, McpServerJson] = Field(default_factory=dict, alias="mcpServers")


class NamedSetting(FrozenModel):
    """One entry of a server's ``env`` or ``headers``, its value as written with the plugin variables filled in."""

    name: str
    value: str


class ServerDefinition(FrozenModel):
    """What the owner is shown of a plugin's MCP server and approves (item 3735): what it runs and in which folder, or
    the address it calls, what it is given, and the secrets it asks for by name. The approval is the hash of this and
    nothing else (:func:`dotagent.plugins.approval.digest_of`)."""

    server: str
    plugin: str
    folder: str
    transport: McpTransport
    command: str | None
    args: tuple[str, ...]
    cwd: str | None
    url: str | None
    env: tuple[NamedSetting, ...]
    headers: tuple[NamedSetting, ...]
    secrets: tuple[str, ...]


class Plugin(FrozenModel):
    """A plugin once read: the skill directories of it that exist, its MCP servers as Dot configures them (named
    ``<plugin>-<server>``), and those that wait for the owner's approval, which nothing may start (item 3735)."""

    name: str
    root: Path
    description: str | None
    version: str | None
    skill_dirs: tuple[Path, ...]
    servers: tuple[PluginMcpServerConfig, ...]
    waiting: tuple[ServerDefinition, ...] = ()


class PluginProblem(FrozenModel):
    """A folder or an entry taken for a plugin, or part of one, that cannot be used, and why."""

    path: Path
    reason: str


class PluginCatalog(FrozenModel):
    """The usable plugins, each name once, and what was left out."""

    plugins: tuple[Plugin, ...]
    problems: tuple[PluginProblem, ...]

    def servers(self) -> tuple[PluginMcpServerConfig, ...]:
        return tuple(server for plugin in self.plugins for server in plugin.servers)

    def waiting(self) -> tuple[ServerDefinition, ...]:
        return tuple(definition for plugin in self.plugins for definition in plugin.waiting)
