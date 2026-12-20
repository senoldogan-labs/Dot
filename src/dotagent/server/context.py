"""What every route of the server works with."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field

from dotagent.agent.manager import RunManager
from dotagent.agent.reactions import Reactions
from dotagent.channels.service import Channels
from dotagent.core.errors import ConfigError
from dotagent.desktop.remote_hold import RemoteHold
from dotagent.loop_watch import LoopWatch
from dotagent.notify.health import NotifyHealth
from dotagent.notify.private_preview import PreviewKeys
from dotagent.runtime import Runtime
from dotagent.scheduler.runner import Scheduler
from dotagent.server.phones import PairedPhones
from dotagent.voice.talk_session import FactoryMaker


def no_restart() -> None:
    """The restart of a daemon nothing starts again once it stops: a test's, or ``dotx daemon`` in a terminal."""
    raise ConfigError(
        "Dot was not started by its service, so it cannot start itself again: stop it and start it again by hand, or "
        "install the service (dotx service install)",
        {},
    )


@dataclass(frozen=True)
class ServerContext:
    """The services of one daemon and the address it listens on. ``scheduler`` is ``None`` when the server runs
    without one. ``stopping`` is set once the server starts to stop; streams that would stay open end then.
    ``restart`` stops the daemon so that what started it starts it again (the service's launchd job, item 409); the
    default refuses, for a daemon nothing would start again. ``channels`` is the owner's messaging apps as ways to reach
    Dot (item 572), ``None`` when the server runs without them. ``reactions`` is the service of the reactions on Dot's
    messages (item 586); a server without one makes its own. ``phones`` are the phones that hold a key of their own
    (item 670); a server without them reads them from ``<home>/phones.json``."""

    runtime: Runtime
    manager: RunManager
    scheduler: Scheduler | None
    token: str
    host: str
    port: int
    started_at: float
    stopping: asyncio.Event
    restart: Callable[[], None] = no_restart
    channels: Channels | None = None
    reactions: Reactions | None = None
    phones: PairedPhones | None = None
    notifications: NotifyHealth = field(default_factory=NotifyHealth)
    # The watch on the daemon's event loop (item 1672), whose stalls Diagnostics lists; started by the daemon.
    loop_watch: LoopWatch = field(default_factory=LoopWatch)
    # What makes a Talk session's conversations (item 2652): ``None`` for Cadence's Gemini Live; a test gives its own.
    talk: FactoryMaker | None = None
    preview_keys: PreviewKeys = field(default_factory=PreviewKeys)

    @property
    def remote_hold(self) -> RemoteHold:
        """One arbiter per daemon for every run, worker and phone route."""
        return self.runtime.desktop.remote_hold
