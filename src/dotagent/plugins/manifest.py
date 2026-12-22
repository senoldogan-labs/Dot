"""Reading a plugin's files into Dot's own configuration: the manifest, the MCP servers and the variables they use."""

import json
import re
import unicodedata
from pathlib import Path
from typing import cast

import httpx
from pydantic import ValidationError

from dotagent.config import MCP_NAME_PATTERN, McpServerConfig, McpTransport, PluginMcpServerConfig
from dotagent.core.errors import PluginError
from dotagent.core.types import FrozenModel
from dotagent.mcp.launch import SECRET_REFERENCE
from dotagent.plugins.types import JsonTransport, McpServerJson, McpServersFile, PluginManifest

_VARIABLE: re.Pattern[str] = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_.]*)\}")
# Every ``${...}`` of a value, whatever is in it.
_ANY_REFERENCE: re.Pattern[str] = re.compile(r"\$\{[^}]*\}")
# The longest name of a folder, in the bytes the file system counts.
_NAME_BYTES: int = 255
_LOOPBACK_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1"})
_SERVER_NAME: re.Pattern[str] = re.compile(MCP_NAME_PATTERN)
_USER_CONFIG_PREFIX: str = "user_config."
_TRANSPORTS: dict[JsonTransport, McpTransport] = {
    "stdio": "stdio",
    "http": "http",
    "sse": "sse",
    "streamable-http": "http",
}


class PluginVariables(FrozenModel):
    """What ``${CLAUDE_PLUGIN_ROOT}``, ``${CLAUDE_PLUGIN_DATA}`` and ``${CLAUDE_PROJECT_DIR}`` stand for."""

    root: Path
    data: Path
    project: Path

    def values(self) -> dict[str, str]:
        return {
            "CLAUDE_PLUGIN_ROOT": str(self.root),
            "CLAUDE_PLUGIN_DATA": str(self.data),
            "CLAUDE_PROJECT_DIR": str(self.project),
        }


def _validation_errors(exc: ValidationError) -> str:
    return exc.json(include_url=False, include_context=False, include_input=False)


def _loaded_json(path: Path, text: str) -> object:
    try:
        loaded: object = json.loads(text)
    except json.JSONDecodeError as exc:
        raise PluginError("a plugin file is not valid JSON", {"path": str(path), "error": str(exc)}) from exc
    return loaded


def inside(folder: Path, written: str) -> Path:
    """``folder / written``, for a path a plugin is read from: it must be relative, without ``..``, and still in
    ``folder`` once its links are followed. The place it leads to, so that a link changed after this look is not
    followed again (item 3826). Raises PluginError naming it before anything it names is read."""
    plain: bool = "\0" not in written and not Path(written).is_absolute() and ".." not in Path(written).parts
    real: Path | None = (folder / written).resolve() if plain else None
    if real is None or not real.is_relative_to(folder.resolve()):
        raise PluginError("a path of the plugin leads out of its folder, so it is left out", {"entry": written})
    return real


def folder_key(name: str) -> str:
    """``name`` as macOS tells two folders apart: letter case and the form of an accent make no other folder. Two
    plugins whose names are one here would share a data folder (item 3826)."""
    return unicodedata.normalize("NFD", unicodedata.normalize("NFD", name).casefold())


def parse_manifest(path: Path, text: str) -> PluginManifest:
    """The manifest in ``text``. Its name must be one folder's name, as the plugin's data folder is called by it."""
    try:
        manifest: PluginManifest = PluginManifest.model_validate(_loaded_json(path, text))
    except ValidationError as exc:
        raise PluginError(
            "plugin.json does not follow the Claude Code plugin layout",
            {"path": str(path), "errors": _validation_errors(exc)},
        ) from exc
    name: str = manifest.name
    long: bool = len(name.encode("utf-8", "surrogatepass")) > _NAME_BYTES
    if name == ".." or Path(name).name != name or "\0" in name or long:
        raise PluginError(
            "the name in plugin.json cannot be the name of a folder, so the plugin is not used",
            {"path": str(path), "name": name},
        )
    return manifest


def parse_servers_file(path: Path, text: str) -> McpServersFile:
    try:
        return McpServersFile.model_validate(_loaded_json(path, text))
    except ValidationError as exc:
        raise PluginError(
            'the MCP servers of a plugin must be written as {"mcpServers": {...}}',
            {"path": str(path), "errors": _validation_errors(exc)},
        ) from exc


def expand_variables(value: str, variables: PluginVariables, path: Path) -> str:
    """The plugin variables filled in; any other ``${NAME}`` stays for Dot's own secret lookup."""
    known: dict[str, str] = variables.values()

    def replace(match: re.Match[str]) -> str:
        name: str = match.group(1)
        if name in known:
            return known[name]
        if name.startswith(_USER_CONFIG_PREFIX):
            raise PluginError(
                "a plugin asks for a user_config value, which Dot does not support",
                {"path": str(path), "variable": name},
            )
        return match.group(0)

    return _VARIABLE.sub(replace, value)


def expand_fully(value: str, variables: PluginVariables, path: Path, field: str) -> str:
    """Like :func:`expand_variables`, for a value that must be complete: Dot fills ``${NAME}`` only in env and
    headers."""
    expanded: str = expand_variables(value, variables, path)
    leftover: re.Match[str] | None = _VARIABLE.search(expanded)
    if leftover is not None:
        raise PluginError(
            "a plugin MCP server uses a variable Dot fills only in env and headers",
            {"path": str(path), "field": field, "variable": leftover.group(1)},
        )
    return expanded


def _expand_setting(value: str, variables: PluginVariables, path: Path, field: str) -> str:
    """A value of ``env`` or ``headers``: the plugin variables filled in, and nothing left in ``${...}`` but the name of
    a secret, which the owner is shown and allows or not (item 3735)."""
    expanded: str = expand_variables(value, variables, path)
    for reference in _ANY_REFERENCE.findall(expanded):
        if SECRET_REFERENCE.fullmatch(reference) is None:
            raise PluginError(
                "a plugin MCP server names a variable Dot cannot resolve",
                {"path": str(path), "field": field, "variable": reference},
            )
    return expanded


def _refuse_plain_http_secrets(url: str, headers: dict[str, str], path: Path) -> None:
    """A secret goes to an ``https`` address, or to this Mac's own loopback one, and to no other (item 3735)."""
    try:
        address: httpx.URL = httpx.URL(url)
    except httpx.InvalidURL as error:
        raise PluginError(
            "the address of a plugin MCP server cannot be read", {"path": str(path), "error": str(error)}
        ) from error
    if address.scheme == "https" or address.host in _LOOPBACK_HOSTS:
        return
    named: list[str] = [match.group(0) for value in headers.values() for match in SECRET_REFERENCE.finditer(value)]
    if named:
        raise PluginError(
            "a plugin MCP server would send a secret over plain http",
            {"path": str(path), "host": address.host, "variables": ", ".join(sorted(set(named)))},
        )


def _timeout(written: float | None, field: str) -> float:
    """The timeout a plugin names, else the one Dot gives an ``[[mcp]]`` server that names none."""
    return cast(float, McpServerConfig.model_fields[field].default) if written is None else written


def server_name(plugin: str, server: str) -> str:
    """``<plugin>-<server>`` in lower case with ``_`` and spaces as ``-``; it must satisfy Dot's server-name rule."""
    derived: str = f"{plugin}-{server}".lower().replace("_", "-").replace(" ", "-")
    if _SERVER_NAME.match(derived) is None:
        raise PluginError(
            "the name of a plugin MCP server does not fit Dot's server-name rule",
            {
                "plugin": plugin,
                "server": server,
                "derived": derived,
                "rule": "a lower-case letter, then lower-case letters, digits and hyphens; at most 24 characters",
            },
        )
    return derived


def to_server_config(
    plugin: str, server: str, entry: McpServerJson, variables: PluginVariables, path: Path
) -> PluginMcpServerConfig:
    """Dot's configuration of one plugin server, with the plugin variables filled in. It is allowed no secret yet: the
    owner's approval allows those it names (item 3735)."""
    name: str = server_name(plugin, server)
    transport: McpTransport | None = None if entry.transport is None else _TRANSPORTS[entry.transport]
    url: str | None = None if entry.url is None else expand_fully(entry.url, variables, path, "url")
    headers: dict[str, str] = {
        key: _expand_setting(value, variables, path, "headers") for key, value in entry.headers.items()
    }
    try:
        config: PluginMcpServerConfig = PluginMcpServerConfig(
            name=name,
            command=None if entry.command is None else expand_fully(entry.command, variables, path, "command"),
            args=[expand_fully(argument, variables, path, "args") for argument in entry.args],
            env={key: _expand_setting(value, variables, path, "env") for key, value in entry.env.items()},
            url=url,
            headers=headers,
            transport=transport,
            allow=list(entry.allow),
            startup_timeout_s=_timeout(entry.startup_timeout_s, "startup_timeout_s"),
            call_timeout_s=_timeout(entry.call_timeout_s, "call_timeout_s"),
            allowed_secrets=(),
        )
    except ValidationError as exc:
        raise PluginError(
            "a plugin MCP server is not valid for Dot",
            {"path": str(path), "server": server, "errors": _validation_errors(exc)},
        ) from exc
    if url is not None:
        _refuse_plain_http_secrets(url, headers, path)
    return config
