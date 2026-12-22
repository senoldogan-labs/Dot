"""Who takes a provider's place when all are taken (item 3892): a run's step before the words that dress it, and never
a call that only waits for its next try."""

import asyncio

import pytest

from dotagent.core.errors import ProviderRateLimitError
from dotagent.core.retry import RetryPolicy
from dotagent.llm.calls import rank_of
from dotagent.llm.connector import retry_with_reset
from dotagent.llm.places import CallPlaces
from dotagent.llm.types import CallRank, ModelReply, StreamDelta, Usage

_REPLY: ModelReply = ModelReply(
    model="m",
    text="done",
    thinking="",
    tool_calls=(),
    usage=Usage(input_tokens=0, output_tokens=0, cached_tokens=0),
    finish="stop",
    raw_finish="stop",
    raw=(),
)


async def _discard(_delta: StreamDelta) -> None:
    pass


async def _until_quiet() -> None:
    for _ in range(20):
        await asyncio.sleep(0)


async def test_while_a_step_waits_no_side_call_takes_a_place() -> None:
    places: CallPlaces = CallPlaces(3)
    began: list[str] = []
    ends: dict[str, asyncio.Event] = {}

    async def call(name: str, rank: CallRank) -> None:
        ends[name] = asyncio.Event()
        async with places.taken(rank):
            began.append(name)
            await ends[name].wait()

    async with asyncio.TaskGroup() as group:
        for name in ("step 1", "step 2", "step 3"):
            group.create_task(call(name, "work"))
        await _until_quiet()
        for name in ("title", "first words"):
            group.create_task(call(name, "aside"))
        await _until_quiet()
        for name in ("step 4", "step 5"):
            group.create_task(call(name, "work"))
        await _until_quiet()
        assert began == ["step 1", "step 2", "step 3"]
        for ended in ("step 1", "step 2", "step 3", "step 4", "step 5", "title", "first words"):
            ends[ended].set()
            await _until_quiet()
    assert began[3:] == ["step 4", "step 5", "title", "first words"]


async def test_a_call_told_to_wait_leaves_its_place_to_another() -> None:
    places: CallPlaces = CallPlaces(1)
    tries: list[str] = []

    async def limited() -> ModelReply:
        tries.append("limited")
        if len(tries) == 1:
            raise ProviderRateLimitError("slow down", 429, 20.0, {})
        return _REPLY

    policy: RetryPolicy = RetryPolicy(attempts=2, base_delay_s=1.0, max_delay_s=30.0)
    waiting: asyncio.Task[ModelReply] = asyncio.create_task(
        retry_with_reset(places.each_try("work", limited), _discard, policy, "test")
    )
    await _until_quiet()
    assert tries == ["limited"] and not waiting.done()
    async with asyncio.timeout(0.1), places.taken("aside"):
        pass
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting


@pytest.mark.parametrize("handed_over", [False, True], ids=["still in line", "as the place comes"])
async def test_a_call_cancelled_in_line_loses_no_place(handed_over: bool) -> None:
    places: CallPlaces = CallPlaces(1)
    held: asyncio.Event = asyncio.Event()

    async def hold() -> None:
        async with places.taken("work"):
            await held.wait()

    async def wait_for_one() -> None:
        async with places.taken("work"):
            raise AssertionError("a cancelled call must not go")

    first: asyncio.Task[None] = asyncio.create_task(hold())
    await _until_quiet()
    second: asyncio.Task[None] = asyncio.create_task(wait_for_one())
    await _until_quiet()
    if handed_over:
        # The place is given to the second in the turn in which it is cancelled.
        places._give_up()
        second.cancel()
    else:
        second.cancel()
        await _until_quiet()
        held.set()
    with pytest.raises(asyncio.CancelledError):
        await second
    async with asyncio.timeout(0.1), places.taken("aside"):
        pass
    held.set()
    await first


def test_only_what_dresses_a_run_stands_aside() -> None:
    assert [rank_of(p) for p in ("first_words", "chat_title", "work_words", "recap")] == ["aside"] * 4
    assert [rank_of(p) for p in ("step", "compaction", "goal_check", "review", "route")] == ["work"] * 5
