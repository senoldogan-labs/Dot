"""Routes of Settings › Channels (item 572): where each of the owner's messaging apps stands, its switch, and the
pairing of a number or an address with a code the owner types back. Nothing a channel receives or sends passes through
these routes: the router reads and sends it; these are the owner's own settings, behind the API's token like the
rest."""

import asyncio

from fastapi import APIRouter

from dotagent.channels.service import Channels
from dotagent.channels.views import ChannelsView, CodeRequest, HandleRequest, SwitchRequest
from dotagent.config import ProgressMode
from dotagent.config_edit import set_setting
from dotagent.core.errors import ConfigError
from dotagent.core.logs import get_logger
from dotagent.core.paths import config_path
from dotagent.server.context import ServerContext

log = get_logger(__name__)


def _channels(ctx: ServerContext) -> Channels:
    """Return the daemon's channels service, or refuse when Dot runs without channels."""
    if ctx.channels is None:
        raise ConfigError("Dot is running without channels", {})
    return ctx.channels


def _progress_mode(on: bool) -> ProgressMode:
    """The ``[channels] progress`` value written for ``on``."""
    return "steps" if on else "off"


async def _switch_imessage(ctx: ServerContext, on: bool) -> ChannelsView:
    service: Channels = _channels(ctx)
    async with service.changing:
        before: bool = service.is_on("imessage")
        await service.switch("imessage", on)
        try:
            await asyncio.to_thread(set_setting, config_path(), "channels", "imessage", on)
        except (ConfigError, OSError):
            await service.switch("imessage", before)
            raise
    return await service.view()


async def _switch_progress(ctx: ServerContext, on: bool) -> ChannelsView:
    service: Channels = _channels(ctx)
    async with service.changing:
        before: bool = service.progress
        service.set_progress(on)
        try:
            await asyncio.to_thread(set_setting, config_path(), "channels", "progress", _progress_mode(on))
        except (ConfigError, OSError):
            service.set_progress(before)
            raise
    return await service.view()


async def _send_imessage_code(ctx: ServerContext, handle: str) -> ChannelsView:
    service: Channels = _channels(ctx)
    async with service.changing:
        await service.imessage.send_code(handle)
    return await service.view()


async def _confirm_imessage_code(ctx: ServerContext, code: str) -> ChannelsView:
    service: Channels = _channels(ctx)
    async with service.changing:
        await service.imessage.confirm(code)
    return await service.view()


async def _remove_imessage_handle(ctx: ServerContext, handle: str) -> ChannelsView:
    service: Channels = _channels(ctx)
    async with service.changing:
        await service.imessage.remove(handle)
    return await service.view()


async def _poll_imessage(ctx: ServerContext) -> ChannelsView:
    service: Channels = _channels(ctx)
    async with service.changing:
        await service.poll_now()
    return await service.view()


async def _check_imessage(ctx: ServerContext) -> ChannelsView:
    service: Channels = _channels(ctx)
    await service.ask_macos_about_messages()
    return await service.view()


def _register_channel_switches(router: APIRouter, ctx: ServerContext) -> None:
    @router.get("/channels")
    async def list_channels() -> ChannelsView:
        """Where each channel stands: its switch, who is paired, what macOS granted and what keeps it from working."""
        return await _channels(ctx).view()

    @router.post("/channels/imessage/switch")
    async def switch_imessage(request: SwitchRequest) -> ChannelsView:
        """Switch the iMessage channel on or off at once, and keep it in the config file (``[channels] imessage``); a
        config file that cannot be changed leaves it as it was. Switched on, it reads only what comes in after."""
        return await _switch_imessage(ctx, request.on)

    @router.post("/channels/progress")
    async def switch_progress(request: SwitchRequest) -> ChannelsView:
        """Switch the messages of progress (item 618) on or off at once, and keep it in the config file (``[channels]
        progress``, ``steps`` or ``off``); a config file that cannot be changed leaves it as it was. A run at work tells
        what it does from the next step on, or no more."""
        return await _switch_progress(ctx, request.on)


def _register_imessage_actions(router: APIRouter, ctx: ServerContext) -> None:
    @router.post("/channels/imessage/code")
    async def send_imessage_code(request: HandleRequest) -> ChannelsView:
        """Send a pairing code to a number or an address through Messages, for the owner to type back from the iPhone
        it reaches (422 for a handle that is not one, one paired already, a code sent a moment ago, or Messages
        refusing)."""
        return await _send_imessage_code(ctx, request.handle)

    @router.post("/channels/imessage/confirm")
    async def confirm_imessage_code(request: CodeRequest) -> ChannelsView:
        """Pair the number or address the code was sent to, when the owner typed the code (422 for a wrong one, with the
        tries left, and for one out of date or used up)."""
        return await _confirm_imessage_code(ctx, request.code)

    @router.post("/channels/imessage/remove")
    async def remove_imessage_handle(request: HandleRequest) -> ChannelsView:
        """Forget a paired number or address: its chat is no longer read (422 for one that is not paired)."""
        return await _remove_imessage_handle(ctx, request.handle)

    @router.post("/channels/imessage/poll")
    async def poll_imessage() -> ChannelsView:
        """Look at Messages' database now, which is **Check now**. With the channel on and a number paired it is a poll
        as the loop makes one (it reads what is new and starts what it must, once: never twice with the loop's own);
        with it off, or nothing paired, a look that reads no message. It waits for a switch or a pairing step under way,
        so that no message is run after the switch said off. The answer shows what the channel saw."""
        return await _poll_imessage(ctx)

    @router.post("/channels/imessage/check")
    async def check_imessage() -> ChannelsView:
        """Show macOS's question whether Dot may control Messages, Messages started hidden first when it does not run,
        and wait for the owner's answer; an answer given before comes back at once."""
        return await _check_imessage(ctx)


def channels_router(ctx: ServerContext) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")
    _register_channel_switches(router, ctx)
    _register_imessage_actions(router, ctx)
    return router
