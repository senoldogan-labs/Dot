"""The pulls the owner started from Dot's pages into the Ollama on this Mac (item 2203): each runs in the daemon, so a
page closed or a phone asleep does not stop it, and every page reads the same progress (``GET
/api/models/ollama/pulls``)."""

import asyncio
import time
from collections.abc import Awaitable, Callable

from pydantic import JsonValue

from dotagent.core.errors import DotError, ProviderTransportError
from dotagent.core.logs import get_logger
from dotagent.core.retry import RetryPolicy, retry_async
from dotagent.core.types import JsonObject
from dotagent.llm.ollama import OllamaProvider
from dotagent.llm.ollama_local import PullState, apply_pull_line, failed_pull, started_pull, unfinished_pull

log = get_logger(__name__)

# A pull whose connection broke is asked again: Ollama goes on from the parts it already has.
_PULL_RETRY: RetryPolicy = RetryPolicy(attempts=3, base_delay_s=2.0, max_delay_s=10.0)
# The pulls kept to be read: the running ones and the last ones that ended.
_KEPT: int = 8
# The most of a server's answer a failed pull shows.
_BODY_CHARS: int = 300


def _transport(error: Exception) -> bool:
    return isinstance(error, ProviderTransportError)


def _no_hint(_error: Exception) -> float | None:
    return None


def _said(error: DotError) -> str:
    """What a failed pull tells the owner: the error, and what the server answered when it answered (Ollama's own
    words, such as its registry's refusal)."""
    body: JsonValue = error.context.get("response_body")
    if isinstance(body, str) and body.strip() != "":
        return f"{error.message}: {body.strip()[:_BODY_CHARS]}"
    return error.message


class OllamaPulls:
    """The pulls of this daemon, by model: one runs per model at a time, and a model asked again while it runs is
    answered with the pull under way."""

    def __init__(self, provider: Callable[[], Awaitable[OllamaProvider]]) -> None:
        self._provider: Callable[[], Awaitable[OllamaProvider]] = provider
        self._states: dict[str, PullState] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def all(self) -> tuple[PullState, ...]:
        """The pulls kept, the latest started first."""
        return tuple(sorted(self._states.values(), key=lambda state: state.started_at, reverse=True))

    def start(self, model: str) -> PullState:
        """Start a pull of ``model``, or give the one that runs for it."""
        running: asyncio.Task[None] | None = self._tasks.get(model)
        if running is not None and not running.done():
            return self._states[model]
        state: PullState = started_pull(model, time.time())
        self._states[model] = state
        self._trim()
        self._tasks[model] = asyncio.create_task(self._run(model), name=f"ollama-pull-{model}")
        return state

    def _trim(self) -> None:
        ended: list[PullState] = sorted(
            (state for state in self._states.values() if state.done), key=lambda state: state.started_at
        )
        while len(self._states) > _KEPT and ended:
            gone: str = ended.pop(0).model
            self._states.pop(gone, None)
            self._tasks.pop(gone, None)

    async def _run(self, model: str) -> None:
        async def note(line: JsonObject) -> None:
            self._states[model] = apply_pull_line(self._states[model], line, time.time())

        async def once() -> None:
            await (await self._provider()).pull(model, note)

        log.info("ollama_pull_started", model=model)
        try:
            await retry_async(once, _transport, _no_hint, _PULL_RETRY, "ollama.pull")
        except DotError as error:
            log.warning("ollama_pull_broke", model=model, error=error.message, context=error.context)
            self._states[model] = failed_pull(self._states[model], _said(error), time.time())
        self._states[model] = unfinished_pull(self._states[model], time.time())
        ended: PullState = self._states[model]
        if ended.error is None:
            (await self._provider()).pulled(model)
            log.info("ollama_pull_done", model=model)
        else:
            log.warning("ollama_pull_failed", model=model, error=ended.error)
