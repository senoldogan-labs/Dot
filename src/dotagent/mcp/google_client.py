"""One Google client for Gmail, Drive and Calendar (item 4041). Before it, Dot kept the client once per app, as
``MCP_<NAME>_CLIENT_ID`` and ``_CLIENT_SECRET``, so that the one given for Drive was never offered to Gmail. At Dot's
start the client found under those names goes under the ones the three share (:data:`GOOGLE_CLIENT_NAMES`), and the
servers of Connect apps that use it refer to those. A server with another client is left as it is. Only Dot's ``.env``
is read: nothing here asks the Keychain, where Dot never put these."""

import os
from collections.abc import Mapping
from pathlib import Path

from dotagent.config import McpOwnerClient, McpServerConfig
from dotagent.core.errors import DotError, McpError
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel
from dotagent.mcp.catalogue import GOOGLE_CLIENT_NAMES, MCP_SERVICES, McpService, client_names
from dotagent.mcp.connected import ConnectedServers, keep_connected, read_connected
from dotagent.mcp.launch import referenced_secrets
from dotagent.secrets import parse_env_file, remove_env_value, write_env_value

log = get_logger(__name__)


class SharedClient(FrozenModel):
    """What puts a Mac's Google client under the shared names: its id and secret (``values``), the recorded servers to
    refer to the shared names from now on, and the names in ``.env`` that hold nothing anyone refers to any more."""

    values: tuple[str, str]
    servers: tuple[McpServerConfig, ...]
    removed: tuple[str, ...]


def _references(names: tuple[str, str]) -> tuple[str, str]:
    return "${" + names[0] + "}", "${" + names[1] + "}"


def _own_names(config: McpServerConfig) -> tuple[str, str] | None:
    """The names of the client of ``config`` when they are the server's own, else ``None``."""
    client: McpOwnerClient | None = config.owner_client
    names: tuple[str, str] = client_names(config.name)
    if client is None or (client.client_id, client.client_secret) != _references(names):
        return None
    return names


def _held(saved: Mapping[str, str], names: tuple[str, str]) -> tuple[str, str] | None:
    """The id and secret under ``names``, when both are there."""
    values: tuple[str, str] = saved.get(names[0], ""), saved.get(names[1], "")
    return values if all(values) else None


def _referred(servers: tuple[McpServerConfig, ...]) -> frozenset[str]:
    return frozenset(name for server in servers for name in referenced_secrets(server))


def shared_client(
    saved: Mapping[str, str],
    recorded: tuple[McpServerConfig, ...],
    others: tuple[McpServerConfig, ...],
    services: tuple[McpService, ...],
) -> SharedClient | None:
    """The one Google client of a Mac whose ``.env`` holds ``saved``, ``None`` when it holds none. It is the shared one
    when that is there; else that of a recorded server at the address of Gmail, Drive or Calendar (in that order, under
    whatever name it was added); else the one still held under Gmail's, Drive's or Calendar's names. ``others``, the
    servers of the config, the plugins and other agents, keep the names they refer to."""
    google: tuple[McpService, ...] = tuple(
        one for one in services if tuple(secret.kept_as for secret in one.secrets) == GOOGLE_CLIENT_NAMES
    )
    urls: list[str | None] = [one.url for one in google]
    ours: list[McpServerConfig] = sorted(
        (one for one in recorded if one.url in urls and _own_names(one) is not None),
        key=lambda one: urls.index(one.url),
    )
    # A server elsewhere may bear an app's name ("gmail" at another company): its client is not Google's.
    foreign: frozenset[str] = _referred(tuple(one for one in (*recorded, *others) if one.url not in urls))
    candidates: tuple[tuple[str, str], ...] = tuple(
        names
        for names in (*(client_names(one.name) for one in ours), *(client_names(one.id) for one in google))
        if foreign.isdisjoint(names)
    )
    held: tuple[tuple[str, str] | None, ...] = tuple(
        _held(saved, names) for names in (GOOGLE_CLIENT_NAMES, *candidates)
    )
    values: tuple[str, str] | None = next((one for one in held if one is not None), None)
    if values is None:
        return None
    shared: tuple[str, str] = _references(GOOGLE_CLIENT_NAMES)
    moved: dict[str, McpServerConfig] = {
        one.name: one.model_copy(
            update={
                "owner_client": one.owner_client.model_copy(update={"client_id": shared[0], "client_secret": shared[1]})
            }
        )
        for one in ours
        if one.owner_client is not None and _held(saved, client_names(one.name)) == values
    }
    used: frozenset[str] = _referred((*(moved.get(one.name, one) for one in recorded), *others))
    removed: tuple[str, ...] = tuple(
        dict.fromkeys(
            name for names in candidates if _held(saved, names) == values for name in names if name not in used
        )
    )
    return SharedClient(values=values, servers=tuple(moved.values()), removed=removed)


def share_google_client(record_path: Path, env_path: Path, others: tuple[McpServerConfig, ...]) -> None:
    """Put the Google client Dot holds under the shared names (:func:`shared_client`), before the servers of Connect
    apps start: the client first, then the record, then the old names, so that a start cut short is finished by the
    next. A client the owner set in the environment is left to them. Blocking."""
    if any(os.environ.get(name) for name in GOOGLE_CLIENT_NAMES) or not env_path.exists():
        return
    try:
        record: ConnectedServers = read_connected(record_path)
    except McpError as error:
        log.warning("google_client_not_shared", path=str(record_path), reason=error.message)
        return
    saved: dict[str, str] = parse_env_file(env_path.read_text(encoding="utf-8"))
    found: SharedClient | None = shared_client(saved, record.servers, others, MCP_SERVICES)
    if found is None:
        return
    written: list[str] = [
        name for name, value in zip(GOOGLE_CLIENT_NAMES, found.values, strict=True) if saved.get(name) != value
    ]
    try:
        for name, value in zip(GOOGLE_CLIENT_NAMES, found.values, strict=True):
            if name in written:
                write_env_value(env_path, name, value)
        for server in found.servers:
            keep_connected(record_path, server)
        for name in found.removed:
            remove_env_value(env_path, name)
    except (DotError, OSError) as error:
        # A file Dot may not write, or a line of the owner's it will not write again: the names from before still work,
        # and Dot starts.
        log.warning("google_client_not_shared", path=str(env_path), reason=str(error))
        return
    if written or found.servers or found.removed:
        log.info(
            "google_client_shared",
            servers=[server.name for server in found.servers],
            written=written,
            removed=list(found.removed),
        )
