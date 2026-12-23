"""What a provider says of its models (their limits, their levels, whether they see), kept between calls: asked once for
all the calls that want it at the same time, and again after a while, as a provider changes a model under its name (item
3759)."""

import asyncio
from collections.abc import Awaitable, Callable, Mapping

# How long what a provider said of a model is taken as it is.
FACTS_TTL_S: float = 6 * 3600.0


class KeptFacts[T]:
    """The facts of each model by its name, each for ``ttl_s`` after they were read. A read that fails keeps nothing and
    fails every call that waited for it."""

    def __init__(self, ttl_s: float, clock: Callable[[], float]) -> None:
        self._ttl_s: float = ttl_s
        self._clock: Callable[[], float] = clock
        self._held: dict[str, tuple[float, T]] = {}
        self._reading: dict[str, asyncio.Task[T]] = {}

    async def get(self, model: str, read: Callable[[], Awaitable[T]]) -> T:
        """The facts of ``model``: those kept, or what ``read`` gives, which the calls that ask meanwhile share."""
        held: tuple[float, T] | None = self._held.get(model)
        if held is not None and self._clock() < held[0]:
            return held[1]
        reading: asyncio.Task[T] | None = self._reading.get(model)
        if reading is None:
            reading = asyncio.create_task(self._read(model, read), name=f"model-facts-{model}")
            self._reading[model] = reading
            reading.add_done_callback(_heard)
        # One call that is stopped must not end the read the others wait for.
        return await asyncio.shield(reading)

    async def _read(self, model: str, read: Callable[[], Awaitable[T]]) -> T:
        mine: asyncio.Task[T] | None = asyncio.current_task()
        try:
            facts: T = await read()
            # A read that began before a :meth:`forget` tells of what was there before it.
            if self._reading.get(model) is mine:
                self._held[model] = (self._clock() + self._ttl_s, facts)
            return facts
        finally:
            if self._reading.get(model) is mine:
                del self._reading[model]

    def replace(self, facts: Mapping[str, T]) -> None:
        """Take ``facts``, a whole list the provider gave, for all that was kept: a model it lacks is forgotten, and a
        read that began before the list keeps nothing."""
        until: float = self._clock() + self._ttl_s
        self._reading = {}
        self._held = {model: (until, one) for model, one in facts.items()}

    def forget(self) -> None:
        """Forget all of it, what is being read too."""
        self._held = {}
        self._reading = {}


def _heard[T](reading: asyncio.Task[T]) -> None:
    """Read the error of a read whose callers were all stopped, which asyncio reports as nobody's otherwise."""
    if not reading.cancelled():
        reading.exception()
