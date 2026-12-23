"""A plugin's MCP server and the owner's yes to it (item 3735): reading the plugins again and stopping what is no longer
approved, telling the owner once that a server waits, what they are shown of one, and keeping their approval."""

import asyncio
import shlex
import time
from collections.abc import Sequence
from pathlib import Path

from fastapi import Request

from dotagent.config import McpServerConfig, PluginMcpServerConfig
from dotagent.core.errors import NotFoundError, PhoneRefused, PluginError, RunConflict
from dotagent.core.logs import get_logger
from dotagent.core.paths import payment_keys_path, plugin_approvals_path
from dotagent.notify.owner import tell_owner
from dotagent.payments.keys import (
    KeysFile,
    PaymentKeys,
    key_waits,
    phone_signed,
    plugin_server_message,
    untrusted_face_id,
)
from dotagent.plugins.approval import PluginApprovals, digest_of, keep_approval, keep_told, read_approvals
from dotagent.plugins.catalog import read_again
from dotagent.plugins.types import NamedSetting, ServerDefinition
from dotagent.runtime import Runtime
from dotagent.server.guard import from_a_phone
from dotagent.server.routes_phone import asking_phone
from dotagent.server.views import McpPluginApproval, McpSettingView, McpWaitingView
from dotagent.tools.mcp import refresh_mcp_tools

log = get_logger(__name__)

# How far the second a phone's signature names may be from the daemon's, as for the phone's own settings.
_SKEW_S: int = 300
# What the phones signed in the last minutes and was taken: the phone, the second it signed and the digest.
type SpentApprovals = set[tuple[str, int, str]]
_TELL_TITLE: str = "A plugin's server waits for you"
_TELL_ROUTE: str = "#/settings/connectors"
_NEEDS_FACE_ID: str = "approving a plugin's server needs a fresh Face ID yes on this phone"


def shown(text: str) -> str:
    """``text`` with every character that does not print written as its escape, so that a line break or a mark that
    turns the direction of writing cannot hide what a server runs."""
    return "".join(one if one.isprintable() else one.encode("unicode_escape").decode("ascii") for one in text)


def _settings_view(settings: Sequence[NamedSetting]) -> tuple[McpSettingView, ...]:
    return tuple(McpSettingView(name=shown(one.name), value=shown(one.value)) for one in settings)


def waiting_view(definition: ServerDefinition) -> McpWaitingView:
    command: str | None = None if definition.command is None else shlex.join([definition.command, *definition.args])
    return McpWaitingView(
        server=definition.server,
        plugin=shown(definition.plugin),
        folder=shown(definition.folder),
        command=None if command is None else shown(command),
        cwd=None if definition.cwd is None else shown(definition.cwd),
        url=None if definition.url is None else shown(definition.url),
        env=_settings_view(definition.env),
        headers=_settings_view(definition.headers),
        secrets=definition.secrets,
        digest=digest_of(definition),
    )


async def tell_waiting(runtime: Runtime) -> None:
    """Tell the owner of each waiting server they were not told of as it stands: once, however often Dot starts."""
    path: Path = plugin_approvals_path()
    try:
        record: PluginApprovals = await asyncio.to_thread(read_approvals, path)
    except PluginError as error:
        log.warning("plugin_approvals_unreadable", error=error.message, context=error.context)
        return
    new: list[ServerDefinition] = [one for one in runtime.plugins.waiting() if not record.was_told(one)]
    if not new:
        return
    for definition in new:
        text: str = (
            f"The server {definition.server} of the plugin {shown(definition.plugin)} stays off until you approve it "
            "on your iPhone, in Connect apps."
        )
        await tell_owner(runtime.bus, _TELL_TITLE, text, _TELL_ROUTE, "system", "")
    await asyncio.to_thread(keep_told, path, new)


async def reread_plugins(runtime: Runtime) -> None:
    """Read the plugins again, stop every server that is no longer approved as it runs, and tell the owner of the
    servers that began to wait."""
    withdrawn: tuple[PluginMcpServerConfig, ...] = await read_again(
        runtime.plugins, runtime.config.plugins, runtime.config.mcp
    )
    running: dict[str, McpServerConfig] = runtime.mcp.configs()
    # A server of the same name the owner set up since is theirs, and stays; one still starting is not listed yet.
    stopped: list[PluginMcpServerConfig] = [
        config for config in withdrawn if running.get(config.name) in (None, config)
    ]
    for config in stopped:
        await runtime.mcp.disconnect(config.name)
        log.info("plugin_server_stopped", server=config.name)
    if stopped:
        refresh_mcp_tools(runtime.registry, runtime.mcp)
    await tell_waiting(runtime)


async def _check_phone_approval(request: Request, body: McpPluginApproval, spent: SpentApprovals) -> None:
    """A phone's approval holds only with its own Face ID signature over what it was shown, signed just now, and once:
    the same request sent again would otherwise approve a plugin removed and put back meanwhile. ``spent`` goes by what
    was signed, as a signature can be written in another form that holds too."""
    if not from_a_phone(request.scope):
        return
    phone: str = asking_phone(request)
    keys: KeysFile = await asyncio.to_thread(PaymentKeys(payment_keys_path()).read)
    message: bytes = plugin_server_message(body.at, body.digest)
    if abs(time.time() - body.at) > _SKEW_S or not phone_signed(keys, phone, message, body.signature):
        log.warning("plugin_server_approval_refused", phone=phone)
        if key_waits(keys, phone):
            raise untrusted_face_id()
        raise PhoneRefused(_NEEDS_FACE_ID, {})
    signed: tuple[str, int, str] = (phone, body.at, body.digest)
    spent.difference_update([one for one in spent if abs(time.time() - one[1]) > _SKEW_S])
    if signed in spent:
        log.warning("plugin_server_approval_repeated", phone=phone)
        raise PhoneRefused(_NEEDS_FACE_ID, {})
    spent.add(signed)


async def approve_server(
    runtime: Runtime, name: str, request: Request, body: McpPluginApproval, spent: SpentApprovals
) -> None:
    """Keep the owner's approval of the waiting server ``name``, as long as it is still what they were shown."""
    await _check_phone_approval(request, body, spent)
    await reread_plugins(runtime)
    definition: ServerDefinition | None = next((one for one in runtime.plugins.waiting() if one.server == name), None)
    if definition is None:
        raise NotFoundError("no plugin server of this name waits for approval", {"server": name})
    if digest_of(definition) != body.digest:
        raise RunConflict("this plugin server changed since it was shown: read it again", {"server": name})
    await asyncio.to_thread(keep_approval, plugin_approvals_path(), definition)
    # Read with the approval, so that the server is one of its plugin's again, for the caller to start.
    await reread_plugins(runtime)
    log.info("plugin_server_approved", server=name, plugin=definition.plugin)
