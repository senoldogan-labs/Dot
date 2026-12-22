"""The owner's approval of a plugin's MCP server (item 3735): a plugin folder runs no program and reads no secret of
Dot's because it is there. A server waits until the owner approved what they were shown of it
(:class:`~dotagent.plugins.types.ServerDefinition`); the approval is the hash of that, so a change of any part of it
waits again. The record is a file of Dot's home that a run neither reads nor writes (``runtime._guarded_files``).

The hash covers what is shown and nothing more: not the files of the plugin's folder that a command reads, not what a
package runner downloads, and not which program the login shell's ``PATH`` finds under the command's name."""

import hashlib
import json
import threading
import time
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError

from dotagent.config import PluginMcpServerConfig
from dotagent.core.errors import PluginError
from dotagent.core.files import write_whole
from dotagent.core.types import FrozenModel
from dotagent.mcp.launch import referenced_secrets
from dotagent.plugins.types import NamedSetting, ServerDefinition

# One change of the record at a time in this process: each reads it, changes it and replaces it.
_RECORD_LOCK: threading.Lock = threading.Lock()


class ApprovedServer(FrozenModel):
    """The server ``server`` of ``plugin``, approved as the definition of hash ``digest``."""

    server: str
    plugin: str
    digest: str
    approved_at: float


class ToldServer(FrozenModel):
    """A definition the owner was told waits, so that it is said once."""

    server: str
    plugin: str
    digest: str


class PluginApprovals(FrozenModel):
    approved: tuple[ApprovedServer, ...]
    told: tuple[ToldServer, ...]

    def allows(self, definition: ServerDefinition) -> bool:
        digest: str = digest_of(definition)
        return any(one.server == definition.server and one.digest == digest for one in self.approved)

    def was_told(self, definition: ServerDefinition) -> bool:
        digest: str = digest_of(definition)
        return any(one.server == definition.server and one.digest == digest for one in self.told)


NO_APPROVALS: PluginApprovals = PluginApprovals(approved=(), told=())


def _settings(values: dict[str, str]) -> tuple[NamedSetting, ...]:
    return tuple(NamedSetting(name=name, value=value) for name, value in sorted(values.items()))


def definition_of(plugin: str, folder: Path, config: PluginMcpServerConfig, cwd: Path) -> ServerDefinition:
    """What the owner is shown of ``config``, a server of the plugin in ``folder``; ``cwd`` is where a command of it
    starts."""
    return ServerDefinition(
        server=config.name,
        plugin=plugin,
        folder=str(folder),
        transport=config.transport_kind(),
        command=config.command,
        args=tuple(config.args),
        cwd=None if config.command is None else str(cwd),
        url=config.url,
        env=_settings(config.env),
        headers=_settings(config.headers),
        secrets=tuple(referenced_secrets(config)),
    )


def digest_of(definition: ServerDefinition) -> str:
    """SHA-256 over the definition's JSON, its keys sorted."""
    text: str = json.dumps(definition.model_dump(mode="json"), sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_approvals(path: Path) -> PluginApprovals:
    """The record at ``path``; an empty one when there is none. Raises PluginError when it cannot be read."""
    if not path.exists():
        return NO_APPROVALS
    try:
        return PluginApprovals.model_validate_json(path.read_bytes())
    except (OSError, ValidationError) as error:
        raise PluginError(
            f"Dot's record of the approved plugin servers cannot be read ({type(error).__name__})", {"path": str(path)}
        ) from error


def _write(path: Path, record: PluginApprovals) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_whole(path, json.dumps(record.model_dump(mode="json"), indent=2) + "\n")


def keep_approval(path: Path, definition: ServerDefinition) -> None:
    """Keep the owner's approval of ``definition``, in the place of one of the same server."""
    approval: ApprovedServer = ApprovedServer(
        server=definition.server, plugin=definition.plugin, digest=digest_of(definition), approved_at=time.time()
    )
    with _RECORD_LOCK:
        record: PluginApprovals = read_approvals(path)
        others: tuple[ApprovedServer, ...] = tuple(one for one in record.approved if one.server != definition.server)
        _write(path, PluginApprovals(approved=(*others, approval), told=record.told))


def keep_told(path: Path, definitions: Sequence[ServerDefinition]) -> None:
    """Keep that the owner was told these definitions wait."""
    told: tuple[ToldServer, ...] = tuple(
        ToldServer(server=one.server, plugin=one.plugin, digest=digest_of(one)) for one in definitions
    )
    names: frozenset[str] = frozenset(one.server for one in told)
    with _RECORD_LOCK:
        record: PluginApprovals = read_approvals(path)
        others: tuple[ToldServer, ...] = tuple(one for one in record.told if one.server not in names)
        _write(path, PluginApprovals(approved=record.approved, told=(*others, *told)))


def forget_plugin(path: Path, plugin: str) -> None:
    """Forget the approvals of ``plugin``'s servers, as Remove plugin does: one installed again asks again."""
    with _RECORD_LOCK:
        record: PluginApprovals = read_approvals(path)
        approved: tuple[ApprovedServer, ...] = tuple(one for one in record.approved if one.plugin != plugin)
        told: tuple[ToldServer, ...] = tuple(one for one in record.told if one.plugin != plugin)
        if approved != record.approved or told != record.told:
            _write(path, PluginApprovals(approved=approved, told=told))
