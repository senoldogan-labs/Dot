"""A question card's whole life (item 2683), through the daemon's API. A run that asks while it works, and goes on,
leaves its choice card open. A typed answer left in the queue closes nothing until it reaches a run, and a code review's
own run does not close the open card with its diff.

No network and no model service is used: the scripted model plays the runs of a daemon served by a real server."""

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.agent.question_cards import AGENT_DECIDER, CHAT_DECIDER, MID_RUN_KEY
from dotagent.channels.pictures import Picture
from dotagent.channels.router import ChannelRouter
from dotagent.channels.types import Receive
from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import StoreError
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import REVIEW_SOURCE
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.models import ApprovalRecord, ChatChoices, RunRecord, ThreadRecord
from dotagent.tools.meta import ASK_USER_TOOL, CLOSE_QUESTION_TOOL, FINISH_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "question-card-lifecycle-test-token"
WAIT_S: float = 30.0
# How long a loop that waits pauses between two looks.
_POLL_S: float = 0.01
# How long a run the owner watches holds for the answers to its open questions before it ends (item 2888), in the
# tests that need no answer during that hold.
_HOLD_S: float = 0.05
COLOUR: str = "Which colour should the buttons be?"
COLOURS: list[JsonObject] = [
    {"label": "Blue", "description": "The colour of the rest of the site.", "recommended": True},
    {"label": "Green", "description": "Stands out more, and matches the logo."},
]
SIZE: str = "Which size should they be?"
SIZES: list[JsonObject] = [{"label": "Small"}, {"label": "Large"}]
REASON: str = "The design file says large"
TYPED: str = "Make them green, and a little rounder"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider


def _call(tool: str, arguments: JsonObject) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=tool, arguments=arguments),))


def _asking(question: str, options: list[JsonObject]) -> ScriptedTurn:
    return _call(ASK_USER_TOOL, {"question": question, "options": options, "wait": False})


# The run that asks: the colour, the colour again in other spacing, the size, which it then closes itself; then a step
# held until the owner has written their answer (:class:`_HeldProvider`), and its end, twice over: the run reads the
# written answer before it ends, or the chat's next run starts with it.
_ONE_CHAT: list[ScriptedTurn] = [
    _asking(COLOUR, COLOURS),
    _asking("which colour should  the buttons be", COLOURS),
    _asking(SIZE, SIZES),
    _call(CLOSE_QUESTION_TOOL, {"question": SIZE, "reason": REASON}),
    _call(FINISH_TOOL, {"answer": "Green it is.", "success": True}),
    _call(FINISH_TOOL, {"answer": "Green it is.", "success": True}),
]
_HELD_TURN: int = 4


class _HeldProvider(ScriptedProvider):
    """The script, whose turn :data:`_HELD_TURN` waits for ``release``: the run is at work while the owner writes."""

    def __init__(self, name: str, turns: list[ScriptedTurn], release: asyncio.Event) -> None:
        super().__init__(name, turns)
        self._release: asyncio.Event = release
        self._calls: int = 0

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self._calls += 1
        if self._calls == _HELD_TURN + 1:
            await self._release.wait()
        return await super().complete(request, sink)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _daemon(
    login_env: dict[str, str], release: asyncio.Event, hold_s: float | None
) -> AsyncIterator[tuple[Runtime, RunManager, str]]:
    """The daemon in the home of the environment, whose model plays :data:`_ONE_CHAT`, its held turn waiting for
    ``release``, served at the address it yields. A run the owner watches waits for the answers to its questions
    ``hold_s`` seconds at most (the configuration's time when None; item 2888)."""
    config: AppConfig = eval_config(load_default_config())
    if hold_s is not None:
        config = config.model_copy(update={"policy": config.policy.model_copy(update={"approval_timeout_s": hold_s})})
    async with _serving(login_env, _HeldProvider(_PROVIDER, _ONE_CHAT, release), config) as served:
        yield served


def _short_hold() -> AppConfig:
    """The test configuration, where a run the owner watches waits ``_HOLD_S`` at most for the answers to the questions
    it asked while it worked (item 2888): these tests answer after the run ended or while its model call is held, and a
    wait as long as the owner's would only hold them up."""
    config: AppConfig = eval_config(load_default_config())
    return config.model_copy(update={"policy": config.policy.model_copy(update={"approval_timeout_s": _HOLD_S})})


@asynccontextmanager
async def _serving(
    login_env: dict[str, str], provider: ScriptedProvider, config: AppConfig
) -> AsyncIterator[tuple[Runtime, RunManager, str]]:
    """The daemon in the home of the environment, set up as ``config`` says, whose model is ``provider``, served at
    the address it yields."""
    runtime: Runtime = await open_runtime(config, login_env)
    try:
        await runtime.router.register(_PROVIDER, provider)
        manager: RunManager = RunManager(runtime)
        stopping: asyncio.Event = asyncio.Event()
        listener = bind_listener("127.0.0.1", 0)
        port: int = listener.getsockname()[1]
        context: ServerContext = ServerContext(
            runtime=runtime,
            manager=manager,
            scheduler=None,
            token=TOKEN,
            host="127.0.0.1",
            port=port,
            started_at=time.time(),
            stopping=stopping,
        )
        server: DotServer = DotServer(serving_config(create_app(context)), stopping)
        serving: asyncio.Task[None] = asyncio.create_task(server.serve(sockets=[listener]))
        while not server.started:
            assert not serving.done(), "the server stopped while starting"
            await asyncio.sleep(_POLL_S)
        try:
            yield runtime, manager, f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            stopping.set()
            await serving
            await manager.shutdown()
    finally:
        await close_runtime(runtime)


async def _cards(runtime: Runtime, run: RunRecord) -> list[ApprovalRecord]:
    """The question cards ``run`` left, oldest first, whatever became of them."""
    cards: list[ApprovalRecord] = [
        record
        for status in ("left", "approved", "expired")
        for record in await runtime.store.list_approvals(status, 50)
        if record.run_id == run.id
    ]
    return sorted(cards, key=lambda card: card.created_at)


async def _asked(runtime: Runtime, run: RunRecord) -> list[ApprovalRecord]:
    """The run's three cards once the colour was asked again and the size closed: replaced, open, closed."""
    deadline: float = time.monotonic() + WAIT_S
    while len(cards := await _cards(runtime, run)) < 3 or cards[2].status == "left":
        assert time.monotonic() < deadline, f"the run left {cards}"
        await asyncio.sleep(_POLL_S)
    return cards


@asynccontextmanager
async def _api(address: str) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}, timeout=WAIT_S
    ) as client:
        yield client


async def test_a_typed_answer_in_the_queue_closes_its_card_only_when_it_reaches_a_run(
    login_env: dict[str, str],
) -> None:
    """Item 2697: a message typed while the run works waits in the queue and closes nothing; deleted there, it leaves
    the card open, and the next message closes it as answered in the chat when it starts the chat's next run."""
    release: asyncio.Event = asyncio.Event()
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, release, None) as (runtime, manager, address), _api(address) as client:
            try:
                run: RunRecord = await manager.start(
                    "Colour the buttons",
                    "task",
                    SCRIPTED_MODEL,
                    None,
                    "test",
                    None,
                    None,
                    "standard",
                    None,
                    "ask",
                    False,
                    (),
                )
                cards: list[ApprovalRecord] = await _asked(runtime, run)
                open_card: ApprovalRecord = cards[1]
                # Written while the run works: it waits in the queue, and the card stays open.
                first: httpx.Response = await client.post(
                    f"/api/threads/{run.thread_id}/queue", json={"text": TYPED, "model": SCRIPTED_MODEL}
                )
                assert first.status_code == 201, first.text
                waiting = first.json()["messages"]
                assert [message["text"] for message in waiting] == [TYPED]
                assert (await runtime.store.get_approval(open_card.id)).status == "left"
                # Deleted before any run read it: still open, so pressing it is not refused with 409.
                removed: httpx.Response = await client.delete(f"/api/queue/{waiting[0]['id']}")
                assert removed.status_code == 200, removed.text
                assert (await runtime.store.get_approval(open_card.id)).status == "left"
                # The next message waits too, and closes the card when the run ends and it starts the next one.
                second: httpx.Response = await client.post(
                    f"/api/threads/{run.thread_id}/queue", json={"text": TYPED, "model": SCRIPTED_MODEL}
                )
                assert second.status_code == 201, second.text
                assert (await runtime.store.get_approval(open_card.id)).status == "left"
                release.set()
                deadline: float = time.monotonic() + WAIT_S
                while (await runtime.store.get_approval(open_card.id)).status == "left":
                    assert time.monotonic() < deadline, "the card did not close when the message was delivered"
                    await asyncio.sleep(_POLL_S)
                answered: ApprovalRecord = await runtime.store.get_approval(open_card.id)
                assert (answered.status, answered.decided_by, answered.note) == ("approved", CHAT_DECIDER, TYPED)
                assert (await manager.wait(run.id)).status == "done"
            finally:
                release.set()


@pytest.mark.parametrize("queued_with_steer", [False, True], ids=["steer", "queue"])
async def test_a_steer_sent_again_closes_the_cards_its_first_sending_left_open(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, queued_with_steer: bool
) -> None:
    """Item 3996: a keyed steer placed (by the run's own route, or by the chat's queue with Steer, as the phone sends
    it), whose later write then failed, left the card its words answered open, and sending it again found the receipt
    and closed nothing. Sent again, it closes the cards asked by its first sending, steers nothing twice, and a card
    asked since stays open."""
    release: asyncio.Event = asyncio.Event()
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, release, _HOLD_S) as (runtime, manager, address), _api(address) as client:
            try:
                run: RunRecord = await manager.start(
                    "Colour the buttons",
                    "task",
                    SCRIPTED_MODEL,
                    None,
                    "test",
                    None,
                    None,
                    "standard",
                    None,
                    "ask",
                    False,
                    (),
                )
                cards: list[ApprovalRecord] = await _asked(runtime, run)
                open_card: ApprovalRecord = cards[1]
                body: JsonObject = {"text": TYPED, "key": "steer-cards-000001"}
                path: str = f"/api/runs/{run.id}/steer"
                if queued_with_steer:
                    body["steer"] = True
                    path = f"/api/threads/{run.thread_id}/queue"

                async def fails_at_the_end(_claim: object, _target: str) -> None:
                    raise StoreError("the disk is full", {})

                with monkeypatch.context() as failing:
                    failing.setattr(runtime.store, "settle_sent", fails_at_the_end)
                    first: httpx.Response = await client.post(path, json=body)
                assert first.status_code >= 500, first.text
                assert (await runtime.store.get_approval(open_card.id)).status == "left"

                async def steered_once() -> None:
                    # The run reads its inbox between two waits, so the words may be neither queued nor told yet.
                    until: float = time.monotonic() + WAIT_S
                    while True:
                        queued: list[str] = [message.text for message in await runtime.store.list_queued(run.thread_id)]
                        events: list[str] = [
                            str(event.data["text"])
                            for event in await runtime.store.list_events(run.id, 0, 500)
                            if event.kind == "steer"
                        ]
                        if queued.count(TYPED) + events.count(TYPED) or time.monotonic() >= until:
                            break
                        await asyncio.sleep(_POLL_S)
                    assert queued.count(TYPED) + events.count(TYPED) == 1, (queued, events)

                await steered_once()
                # Asked after the steer first came in: the retry answers no card that new.
                later: ApprovalRecord = await runtime.store.create_left_approval(
                    run.id,
                    ASK_USER_TOOL,
                    SIZE,
                    "question",
                    {"question": SIZE, "options": SIZES, "multiple": False, MID_RUN_KEY: True},
                )
                again: httpx.Response = await client.post(path, json=body)
                assert again.status_code == (201 if queued_with_steer else 202), again.text
                answered: ApprovalRecord = await runtime.store.get_approval(open_card.id)
                assert (answered.status, answered.decided_by, answered.note) == ("approved", CHAT_DECIDER, TYPED)
                assert (await runtime.store.get_approval(later.id)).status == "left"
                await steered_once()
                release.set()
                deadline: float = time.monotonic() + WAIT_S
                while (await runtime.store.get_run(run.id)).status not in ("done", "failed", "cancelled"):
                    assert time.monotonic() < deadline, "the run did not end"
                    await asyncio.sleep(_POLL_S)
                assert (await runtime.store.get_run(run.id)).status == "done"
                await steered_once()
            finally:
                release.set()


async def test_a_run_sent_again_closes_the_cards_its_first_sending_left_open(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4009: a keyed ``POST /api/runs`` into an existing chat, admitted and then failing on the write
    after it (keeping Auto as the chat's mode), left the card its words answered open, and sending it again
    returned the run and closed nothing. Sent again, it closes the cards asked by its first sending, starts
    no second run, and a card asked since stays open."""
    release: asyncio.Event = asyncio.Event()
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, release, _HOLD_S) as (runtime, manager, address), _api(address) as client:
            try:
                run: RunRecord = await manager.start(
                    "Colour the buttons",
                    "task",
                    SCRIPTED_MODEL,
                    None,
                    "test",
                    None,
                    None,
                    "standard",
                    None,
                    "ask",
                    False,
                    (),
                )
                cards: list[ApprovalRecord] = await _asked(runtime, run)
                open_card: ApprovalRecord = cards[1]
                release.set()
                assert (await manager.wait(run.id)).status == "done"
                # The chat keeps a mode of its own, so the Auto message below writes it after admission.
                await runtime.store.set_chat_choices(
                    run.thread_id,
                    ChatChoices(mode="task", model=None, effort=None, approvals=None, goal_mode=None),
                )
                body: JsonObject = {
                    "goal": TYPED,
                    "thread_id": run.thread_id,
                    "model": SCRIPTED_MODEL,
                    "approvals": "ask",
                    "mode": "auto",
                    "key": "run-cards-000001",
                }

                async def fails_at_the_end(_thread_id: str, _choices: ChatChoices) -> None:
                    raise StoreError("the disk is full", {})

                with monkeypatch.context() as failing:
                    failing.setattr(runtime.store, "set_chat_choices", fails_at_the_end)
                    first: httpx.Response = await client.post("/api/runs", json=body)
                assert first.status_code >= 500, first.text
                assert (await runtime.store.get_approval(open_card.id)).status == "left"
                admitted: list[RunRecord] = await runtime.store.list_runs(10, run.thread_id)
                assert len(admitted) == 2
                # Asked after the message first came in: the retry answers no card that new.
                later: ApprovalRecord = await runtime.store.create_left_approval(
                    run.id,
                    ASK_USER_TOOL,
                    SIZE,
                    "question",
                    {"question": SIZE, "options": SIZES, "multiple": False, MID_RUN_KEY: True},
                )
                again: httpx.Response = await client.post("/api/runs", json=body)
                assert again.status_code == 201, again.text
                assert again.json()["id"] == admitted[0].id
                assert len(await runtime.store.list_runs(10, run.thread_id)) == 2
                answered: ApprovalRecord = await runtime.store.get_approval(open_card.id)
                assert (answered.status, answered.decided_by, answered.note) == ("approved", CHAT_DECIDER, TYPED)
                assert (await runtime.store.get_approval(later.id)).status == "left"
                assert (await manager.wait(admitted[0].id)).status == "done"
            finally:
                release.set()


async def test_a_run_sent_again_under_another_chat_closes_no_card_of_that_chat(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4023: the same key sent again naming another chat and other words closes no card of that chat;
    it closes the first chat's card, with the first sending's words (item 4009)."""
    release: asyncio.Event = asyncio.Event()
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, release, _HOLD_S) as (runtime, manager, address), _api(address) as client:
            try:
                run: RunRecord = await manager.start(
                    "Colour the buttons",
                    "task",
                    SCRIPTED_MODEL,
                    None,
                    "test",
                    None,
                    None,
                    "standard",
                    None,
                    "ask",
                    False,
                    (),
                )
                cards: list[ApprovalRecord] = await _asked(runtime, run)
                open_card: ApprovalRecord = cards[1]
                release.set()
                assert (await manager.wait(run.id)).status == "done"
                # Another chat with a card of its own open, asked before the message below first came in.
                other: ThreadRecord = await runtime.store.create_thread("Size the buttons", "ui")
                other_run: RunRecord = await runtime.store.create_run(
                    other.id,
                    "Size the buttons",
                    "task",
                    SCRIPTED_MODEL,
                    None,
                    "test",
                    None,
                    "standard",
                    None,
                    "ask",
                    False,
                    None,
                    None,
                )
                other_card: ApprovalRecord = await runtime.store.create_left_approval(
                    other_run.id,
                    ASK_USER_TOOL,
                    SIZE,
                    "question",
                    {"question": SIZE, "options": SIZES, "multiple": False, MID_RUN_KEY: True},
                )
                # The chat keeps a mode of its own, so the Auto message below writes it after admission.
                await runtime.store.set_chat_choices(
                    run.thread_id,
                    ChatChoices(mode="task", model=None, effort=None, approvals=None, goal_mode=None),
                )
                body: JsonObject = {
                    "goal": TYPED,
                    "thread_id": run.thread_id,
                    "model": SCRIPTED_MODEL,
                    "approvals": "ask",
                    "mode": "auto",
                    "key": "run-cards-000002",
                }

                async def fails_at_the_end(_thread_id: str, _choices: ChatChoices) -> None:
                    raise StoreError("the disk is full", {})

                with monkeypatch.context() as failing:
                    failing.setattr(runtime.store, "set_chat_choices", fails_at_the_end)
                    first: httpx.Response = await client.post("/api/runs", json=body)
                assert first.status_code >= 500, first.text
                assert (await runtime.store.get_approval(open_card.id)).status == "left"
                admitted: list[RunRecord] = await runtime.store.list_runs(10, run.thread_id)
                assert len(admitted) == 2
                again: httpx.Response = await client.post(
                    "/api/runs", json={**body, "goal": "Make them blue instead", "thread_id": other.id}
                )
                assert again.status_code == 201, again.text
                assert again.json()["id"] == admitted[0].id
                assert len(await runtime.store.list_runs(10, other.id)) == 1
                assert (await runtime.store.get_approval(other_card.id)).status == "left"
                answered: ApprovalRecord = await runtime.store.get_approval(open_card.id)
                assert (answered.status, answered.decided_by, answered.note) == ("approved", CHAT_DECIDER, TYPED)
                assert (await manager.wait(admitted[0].id)).status == "done"
            finally:
                release.set()


async def test_a_code_reviews_run_does_not_close_an_open_question_with_its_diff(
    login_env: dict[str, str],
) -> None:
    """Item 2697: ``dotx run --review --thread`` starts a run of the source ``review`` in a chat whose mid-run question
    still waits; the diff is no answer a person typed, and the card stays open."""
    release: asyncio.Event = asyncio.Event()
    with scratch_home() as home, eval_environment(home, {}):
        # The run holds for the answer to its open question before it ends (item 2888); nobody answers it here.
        async with _daemon(login_env, release, _HOLD_S) as (runtime, manager, address), _api(address) as client:
            try:
                run: RunRecord = await manager.start(
                    "Colour the buttons",
                    "task",
                    SCRIPTED_MODEL,
                    None,
                    "test",
                    None,
                    None,
                    "standard",
                    None,
                    "ask",
                    False,
                    (),
                )
                cards: list[ApprovalRecord] = await _asked(runtime, run)
                open_card: ApprovalRecord = cards[1]
                release.set()
                assert (await manager.wait(run.id)).status == "done"
                review: httpx.Response = await client.post(
                    "/api/runs",
                    json={
                        "goal": "Review the change: the diff",
                        "thread_id": run.thread_id,
                        "model": SCRIPTED_MODEL,
                        "approvals": "ask",
                        "source": REVIEW_SOURCE,
                    },
                )
                assert review.status_code == 201, review.text
                reviewed: RunRecord = await manager.wait(review.json()["id"])
                assert reviewed.source == REVIEW_SOURCE
                assert (await runtime.store.get_approval(open_card.id)).status == "left"
            finally:
                release.set()


# ----- the answer to a question a run left is never lost (item 2720) ------------------------------------------------


class _Playbook(ScriptedProvider):
    """The script, which records what each model call was sent and holds the calls named in ``holds`` (1 is the first
    call) until their event is set: a run is at work, or ended, exactly when the test says."""

    def __init__(self, name: str, turns: list[ScriptedTurn], holds: dict[int, asyncio.Event]) -> None:
        super().__init__(name, turns)
        self._holds: dict[int, asyncio.Event] = holds
        self._calls: int = 0
        self.sent: list[str] = []

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self._calls += 1
        # What the model reads: the messages and the arguments of the calls it made, where its questions are.
        self.sent.append(
            "\n".join(
                [
                    *(message.content for message in request.messages),
                    *(str(call.arguments) for message in request.messages for call in message.tool_calls),
                ]
            )
        )
        held: asyncio.Event | None = self._holds.get(self._calls)
        if held is not None:
            await held.wait()
        return await super().complete(request, sink)


def _finish(answer: str) -> ScriptedTurn:
    return _call(FINISH_TOOL, {"answer": answer, "success": True})


def _asks_and_finishes(*questions: str) -> list[ScriptedTurn]:
    """A run that leaves each question on the chat without waiting, keeps working, and finishes with success."""
    return [*(_asking(question, COLOURS) for question in questions), _finish("Done as far as I can.")]


async def _start(client: httpx.AsyncClient, goal: str, thread_id: str | None = None) -> RunRecord:
    """The owner's message from the pages: a run, in a new chat or in ``thread_id``."""
    body: JsonObject = {"goal": goal, "model": SCRIPTED_MODEL, "approvals": "ask"}
    if thread_id is not None:
        body["thread_id"] = thread_id
    started: httpx.Response = await client.post("/api/runs", json=body)
    assert started.status_code == 201, started.text
    return RunRecord.model_validate(started.json())


async def _ended(manager: RunManager, run_id: str) -> RunRecord:
    async with asyncio.timeout(WAIT_S):
        return await manager.wait(run_id)


async def _end_of(runtime: Runtime, run_id: str) -> JsonObject:
    """The ``run_finished`` event's data of a run: its status, why it ended and whether it says it waits."""
    event = await runtime.store.last_event(run_id, "run_finished")
    assert event is not None, f"run {run_id} has no end"
    return event.data


async def _next_run(runtime: Runtime, thread_id: str, after: RunRecord) -> RunRecord:
    """The run the chat started after ``after``."""
    deadline: float = time.monotonic() + WAIT_S
    while (newest := (await runtime.store.list_runs(1, thread_id))[0]).id == after.id:
        assert time.monotonic() < deadline, "no run started on the chat"
        await asyncio.sleep(_POLL_S)
    return newest


async def _answer(client: httpx.AsyncClient, card: ApprovalRecord, words: str) -> httpx.Response:
    """The owner's answer to ``card``, from a tap on it in the pages or the phone (both post here)."""
    return await client.post(f"/api/approvals/{card.id}/decision", json={"approve": True, "note": words})


async def test_a_run_that_finishes_with_its_question_open_waits_for_the_owner(login_env: dict[str, str]) -> None:
    """Item 2720, path (a): the run asks without waiting, keeps working and finishes while the card is open. It must not
    end as if the question were settled: its end reads "waits for you"."""
    playbook: _Playbook = _Playbook(_PROVIDER, _asks_and_finishes(COLOUR), {})
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _serving(login_env, playbook, _short_hold()) as (runtime, manager, address),
            _api(address) as client,
        ):
            run: RunRecord = await _start(client, "Colour the buttons")
            ended: RunRecord = await _ended(manager, run.id)
            card: ApprovalRecord = (await _cards(runtime, run))[0]
            assert card.status == "left"
            end: JsonObject = await _end_of(runtime, run.id)
            assert (ended.status, end["end_reason"], end.get("waiting")) == ("done", "owner_wait", True), end
            assert end["pending_questions"] == 1


async def test_an_answer_after_the_run_ended_starts_a_run_that_reads_it(login_env: dict[str, str]) -> None:
    """Item 2720, path (b): the owner answers the card once the run has ended and nothing else works on the chat: a run
    starts on the chat, is told the question and the answer, and the card is answered."""
    playbook: _Playbook = _Playbook(_PROVIDER, [*_asks_and_finishes(COLOUR), _finish("Green it is.")], {})
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _serving(login_env, playbook, _short_hold()) as (runtime, manager, address),
            _api(address) as client,
        ):
            run: RunRecord = await _start(client, "Colour the buttons")
            await _ended(manager, run.id)
            card: ApprovalRecord = (await _cards(runtime, run))[0]
            answered: httpx.Response = await _answer(client, card, "Green")
            assert answered.status_code == 200, answered.text
            follow: RunRecord = await _next_run(runtime, run.thread_id, run)
            assert (await _ended(manager, follow.id)).status == "done"
            assert COLOUR in playbook.sent[-1] and "Green" in playbook.sent[-1]
            assert (await runtime.store.get_approval(card.id)).status == "approved"


async def _open_card(runtime: Runtime, run: RunRecord, count: int = 1) -> list[ApprovalRecord]:
    """The cards ``run`` has left once it has left ``count`` of them."""
    deadline: float = time.monotonic() + WAIT_S
    while len(cards := await _cards(runtime, run)) < count:
        assert time.monotonic() < deadline, f"the run left {cards}"
        await asyncio.sleep(_POLL_S)
    return cards


async def _model_calls(playbook: _Playbook, count: int) -> None:
    deadline: float = time.monotonic() + WAIT_S
    while len(playbook.sent) < count:
        assert time.monotonic() < deadline, f"the model was called {len(playbook.sent)} times, not {count}"
        await asyncio.sleep(_POLL_S)


async def test_an_answer_while_the_run_works_reaches_it_at_its_next_step(login_env: dict[str, str]) -> None:
    """Item 2720, path (c): the owner answers while the run, which went on after asking, still works: the run reads the
    answer before it ends, the card is answered, and the run does not end waiting for the owner."""
    hold: asyncio.Event = asyncio.Event()
    playbook: _Playbook = _Playbook(_PROVIDER, [_asking(COLOUR, COLOURS), _finish("Green it is.")], {2: hold})
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _serving(login_env, playbook, _short_hold()) as (runtime, manager, address),
            _api(address) as client,
        ):
            try:
                run: RunRecord = await _start(client, "Colour the buttons")
                card: ApprovalRecord = (await _open_card(runtime, run))[0]
                await _model_calls(playbook, 2)
                answered: httpx.Response = await _answer(client, card, "Green")
                assert answered.status_code == 200, answered.text
                hold.set()
                assert (await _ended(manager, run.id)).status == "done"
                assert "Green" in playbook.sent[2]
                assert (await runtime.store.get_approval(card.id)).status == "approved"
                end: JsonObject = await _end_of(runtime, run.id)
                assert (end["result"], end["end_reason"]) == ("Green it is.", "finished")
            finally:
                hold.set()


async def test_two_open_cards_are_answered_one_after_the_other(login_env: dict[str, str]) -> None:
    """Item 2720, path (d): a run left two questions. The first answer starts the run that goes on, told the second is
    still open; the second, given while that run works, reaches it at its next step."""
    hold: asyncio.Event = asyncio.Event()
    playbook: _Playbook = _Playbook(
        _PROVIDER,
        [*_asks_and_finishes(COLOUR, SIZE), _finish("First end."), _finish("Green and large.")],
        {4: hold},
    )
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _serving(login_env, playbook, _short_hold()) as (runtime, manager, address),
            _api(address) as client,
        ):
            try:
                run: RunRecord = await _start(client, "Colour the buttons")
                await _ended(manager, run.id)
                colour, size = await _open_card(runtime, run, 2)
                assert (await _answer(client, colour, "Green")).status_code == 200
                follow: RunRecord = await _next_run(runtime, run.thread_id, run)
                await _model_calls(playbook, 4)
                assert "Green" in playbook.sent[3] and SIZE in playbook.sent[3]
                assert (await _answer(client, size, "Large")).status_code == 200
                hold.set()
                assert (await _ended(manager, follow.id)).status == "done"
                assert "Large" in playbook.sent[4]
                assert [card.status for card in await _cards(runtime, run)] == ["approved", "approved"]
                assert (await _end_of(runtime, follow.id))["end_reason"] == "finished"
            finally:
                hold.set()


async def test_the_run_an_answer_started_waits_for_the_owner_while_another_question_is_open(
    login_env: dict[str, str],
) -> None:
    """Item 2720, path (d): the run the first answer started finishes while the second question still waits: its end
    reads "waits for you" too, and the second answer starts the next run."""
    playbook: _Playbook = _Playbook(
        _PROVIDER, [*_asks_and_finishes(COLOUR, SIZE), _finish("Green so far."), _finish("Green and large.")], {}
    )
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _serving(login_env, playbook, _short_hold()) as (runtime, manager, address),
            _api(address) as client,
        ):
            run: RunRecord = await _start(client, "Colour the buttons")
            await _ended(manager, run.id)
            colour, size = await _open_card(runtime, run, 2)
            assert (await _answer(client, colour, "Green")).status_code == 200
            follow: RunRecord = await _next_run(runtime, run.thread_id, run)
            await _ended(manager, follow.id)
            end: JsonObject = await _end_of(runtime, follow.id)
            assert (end["end_reason"], end.get("waiting"), end.get("pending_questions")) == ("owner_wait", True, 1), end
            assert (await _answer(client, size, "Large")).status_code == 200
            last: RunRecord = await _next_run(runtime, run.thread_id, follow)
            assert (await _ended(manager, last.id)).status == "done"
            assert "Large" in playbook.sent[-1] and SIZE in playbook.sent[-1]


async def test_an_answer_after_the_owner_stopped_the_run_is_refused_and_starts_nothing(
    login_env: dict[str, str],
) -> None:
    """Item 2720, path (e), as item 3580 changed it: the owner stops the run while its question is open. The run ends
    stopped, not done, and waits for nobody: its card expires (decided by the system), so an answer posted to it is
    refused with 409 and starts no run."""
    hold: asyncio.Event = asyncio.Event()
    playbook: _Playbook = _Playbook(_PROVIDER, [_asking(COLOUR, COLOURS), _finish("Green it is.")], {2: hold})
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _serving(login_env, playbook, _short_hold()) as (runtime, manager, address),
            _api(address) as client,
        ):
            try:
                run: RunRecord = await _start(client, "Colour the buttons")
                card: ApprovalRecord = (await _open_card(runtime, run))[0]
                await _model_calls(playbook, 2)
                stopped: httpx.Response = await client.post(f"/api/runs/{run.id}/cancel")
                assert stopped.status_code in (200, 202), stopped.text
                assert (await _ended(manager, run.id)).status == "cancelled"
                closed: ApprovalRecord = await runtime.store.get_approval(card.id)
                assert (closed.status, closed.decided_by) == ("expired", "system")
                late: httpx.Response = await _answer(client, card, "Green")
                assert late.status_code == 409, late.text
                assert (await runtime.store.get_approval(card.id)).status == "expired"
                assert [one.id for one in await runtime.store.list_runs(5, run.thread_id)] == [run.id]
            finally:
                hold.set()


async def test_an_answer_to_a_card_the_run_closed_is_refused_and_starts_nothing(login_env: dict[str, str]) -> None:
    """Item 2720, path (f): the run closed its question with ``close_question``; an answer posted to the card (a page
    that did not yet fold it) is refused with 409, answers nothing and starts no run."""
    playbook: _Playbook = _Playbook(
        _PROVIDER,
        [
            _asking(COLOUR, COLOURS),
            _call(CLOSE_QUESTION_TOOL, {"question": COLOUR, "reason": REASON}),
            _finish("No colour needed."),
        ],
        {},
    )
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _serving(login_env, playbook, _short_hold()) as (runtime, manager, address),
            _api(address) as client,
        ):
            run: RunRecord = await _start(client, "Colour the buttons")
            await _ended(manager, run.id)
            card: ApprovalRecord = (await _cards(runtime, run))[0]
            assert (card.status, card.decided_by) == ("expired", AGENT_DECIDER)
            late: httpx.Response = await _answer(client, card, "Green")
            assert late.status_code == 409, late.text
            assert (await runtime.store.get_approval(card.id)).status == "expired"
            assert [one.id for one in await runtime.store.list_runs(5, run.thread_id)] == [run.id]
            assert (await _end_of(runtime, run.id))["end_reason"] == "finished"


async def test_an_answer_the_run_reads_is_not_refused_because_the_run_closed_the_card(
    login_env: dict[str, str],
) -> None:
    """Item 2720, the review's suspicion: ``decide`` hands the answer over before it decides the card. The run, which
    reads the answer at its next step and closes the question as it no longer needs it, must not end the card between
    the two, which made the decision fail with 409 although the answer had been delivered. A store slow to write the
    decision (here a pause before it) gives the run the time to read and close."""
    hold: asyncio.Event = asyncio.Event()
    playbook: _Playbook = _Playbook(
        _PROVIDER,
        [
            _asking(COLOUR, COLOURS),
            _call(CLOSE_QUESTION_TOOL, {"question": COLOUR, "reason": REASON}),
            _finish("Green it is."),
        ],
        {2: hold},
    )
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _serving(login_env, playbook, _short_hold()) as (runtime, manager, address),
            _api(address) as client,
        ):
            try:
                run: RunRecord = await _start(client, "Colour the buttons")
                card: ApprovalRecord = (await _open_card(runtime, run))[0]
                await _model_calls(playbook, 2)
                decide = runtime.approvals.resolve

                async def slowly(*args: object) -> ApprovalRecord:
                    await asyncio.sleep(1.0)
                    return await decide(*args)  # type: ignore[arg-type]

                runtime.approvals.resolve = slowly  # type: ignore[method-assign]
                hold.set()
                answered: httpx.Response = await _answer(client, card, "Green")
                assert answered.status_code == 200, answered.text
                assert (await _ended(manager, run.id)).status == "done"
                assert "Green" in playbook.sent[2]
                decided: ApprovalRecord = await runtime.store.get_approval(card.id)
                assert (decided.status, decided.decided_by, decided.note) == ("approved", "ui", "Green")
            finally:
                hold.set()


async def test_an_answer_written_in_the_chat_after_the_run_ended_starts_a_run_that_reads_it(
    login_env: dict[str, str],
) -> None:
    """Item 2720, path (b), the answer typed in the composer of the pages or the phone (both send the message to the
    chat's thread): it starts the chat's next run with the owner's words, closes the card as answered in the chat, and
    the run reads the question it left in the chat's history."""
    playbook: _Playbook = _Playbook(_PROVIDER, [*_asks_and_finishes(COLOUR), _finish("Green it is.")], {})
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _serving(login_env, playbook, _short_hold()) as (runtime, manager, address),
            _api(address) as client,
        ):
            run: RunRecord = await _start(client, "Colour the buttons")
            await _ended(manager, run.id)
            card: ApprovalRecord = (await _cards(runtime, run))[0]
            follow: RunRecord = await _start(client, TYPED, run.thread_id)
            assert (await _ended(manager, follow.id)).status == "done"
            assert COLOUR in playbook.sent[-1] and TYPED in playbook.sent[-1]
            closed: ApprovalRecord = await runtime.store.get_approval(card.id)
            assert (closed.status, closed.decided_by, closed.note) == ("approved", CHAT_DECIDER, TYPED)


async def test_an_answer_after_a_restart_of_the_daemon_starts_a_run_that_reads_it(login_env: dict[str, str]) -> None:
    """Item 2720, path (b): the daemon was stopped and started again while the question waited: the card is still open
    and its answer starts a run that reads the question and the answer."""
    first: _Playbook = _Playbook(_PROVIDER, _asks_and_finishes(COLOUR), {})
    second: _Playbook = _Playbook(_PROVIDER, [_finish("Green it is.")], {})
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _serving(login_env, first, _short_hold()) as (runtime, manager, address),
            _api(address) as client,
        ):
            run: RunRecord = await _start(client, "Colour the buttons")
            await _ended(manager, run.id)
            card: ApprovalRecord = (await _cards(runtime, run))[0]
        async with (
            _serving(login_env, second, _short_hold()) as (runtime, manager, address),
            _api(address) as client,
        ):
            assert (await runtime.store.get_approval(card.id)).status == "left"
            assert (await _answer(client, card, "Green")).status_code == 200
            follow: RunRecord = await _next_run(runtime, run.thread_id, run)
            assert (await _ended(manager, follow.id)).status == "done"
            assert COLOUR in second.sent[-1] and "Green" in second.sent[-1]


class _Phone:
    """A channel that records what is sent on it, as the owner's messages account would."""

    id = "imessage"
    limit: int = 4000

    def __init__(self) -> None:
        self.sent: list[str] = []

    def paired(self) -> bool:
        return True

    async def run(self, receive: Receive) -> None:
        raise AssertionError("the router reads no channel: the test posts for it")

    async def send(self, text: str) -> None:
        self.sent.append(text)

    async def send_picture(self, picture: Picture) -> None:
        raise AssertionError("no picture goes in this test")

    async def start_from_now(self) -> None:
        return None


async def test_a_reply_on_a_channel_starts_a_run_that_reads_it_and_answers_no_card(login_env: dict[str, str]) -> None:
    """Item 2720, path (b), a reply on iMessage or Telegram: the channels never answer a card (the account of a channel,
    if taken, must not decide anything), so the reply is a message of the chat that starts its next run, which reads the
    question it left and the reply in the chat's history; the card stays open for the owner to answer in Dot."""
    playbook: _Playbook = _Playbook(_PROVIDER, [*_asks_and_finishes(COLOUR), _finish("Green it is.")], {})
    with scratch_home() as home, eval_environment(home, {}):
        async with _serving(login_env, playbook, _short_hold()) as (runtime, manager, _address):
            router: ChannelRouter = ChannelRouter(runtime, manager, {"imessage": _Phone()}, None, lambda _: True)
            await router.load()
            await router.inbound("imessage", "Colour the buttons")
            thread = (await runtime.store.list_threads(5))[0]
            first: RunRecord = (await runtime.store.list_runs(1, thread.id))[0]
            await _ended(manager, first.id)
            card: ApprovalRecord = (await _cards(runtime, first))[0]
            await router.inbound("imessage", "Green, please")
            follow: RunRecord = await _next_run(runtime, thread.id, first)
            assert (await _ended(manager, follow.id)).status == "done"
            assert COLOUR in playbook.sent[-1] and "Green, please" in playbook.sent[-1]
            assert (await runtime.store.get_approval(card.id)).status == "left"


async def test_a_helper_has_no_question_to_leave(login_env: dict[str, str]) -> None:
    """Item 2720, path (g), a helper's question: a delegated run has no ``ask_user`` (its parent asks), so it leaves no
    card; the run that delegated it is the one that can ask the owner."""
    playbook: _Playbook = _Playbook(
        _PROVIDER,
        [
            _call("delegate", {"goal": "Find out which colour the buttons should be"}),
            _asking(COLOUR, COLOURS),
            _finish("Helper done."),
            _finish("Parent done."),
        ],
        {},
    )
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _serving(login_env, playbook, _short_hold()) as (runtime, manager, address),
            _api(address) as client,
        ):
            run: RunRecord = await _start(client, "Colour the buttons")
            await _ended(manager, run.id)
            helpers: list[RunRecord] = [one for one in await runtime.store.list_runs(10, None) if one.id != run.id]
            assert [one.parent_run_id for one in helpers] == [run.id]
            assert [await runtime.store.run_approvals(one.id) for one in [run, *helpers]] == [[], []]
            assert (await _end_of(runtime, run.id))["end_reason"] == "finished"


async def test_a_bots_question_is_answered_in_the_bots_chat_by_the_bot(login_env: dict[str, str]) -> None:
    """Item 2720, path (g), a bot's question: the owner's chat with a bot asks as Dot's does, and its answer goes on in
    that chat as the bot's own run, not as Dot's."""
    playbook: _Playbook = _Playbook(_PROVIDER, [*_asks_and_finishes(COLOUR), _finish("Green it is.")], {})
    bot: JsonObject = {
        "name": "Painter",
        "role": "Picks colours",
        "instructions": "Ask before you choose.",
        "effort": None,
        "approvals": "ask",
        "tools": None,
    }
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _serving(login_env, playbook, _short_hold()) as (runtime, manager, address),
            _api(address) as client,
        ):
            made: httpx.Response = await client.post("/api/agents", json=bot)
            assert made.status_code == 201, made.text
            started: httpx.Response = await client.post(
                "/api/runs",
                json={
                    "goal": "Colour the buttons",
                    "model": SCRIPTED_MODEL,
                    "approvals": "ask",
                    "agent_id": made.json()["id"],
                },
            )
            assert started.status_code == 201, started.text
            run: RunRecord = RunRecord.model_validate(started.json())
            await _ended(manager, run.id)
            card: ApprovalRecord = (await _cards(runtime, run))[0]
            assert (await _end_of(runtime, run.id))["end_reason"] == "owner_wait"
            assert (await _answer(client, card, "Green")).status_code == 200
            follow: RunRecord = await _next_run(runtime, run.thread_id, run)
            assert (follow.agent_id, follow.thread_id) == (run.agent_id, run.thread_id)
            assert (await _ended(manager, follow.id)).status == "done"
            assert COLOUR in playbook.sent[-1] and "Green" in playbook.sent[-1]


async def test_an_answer_while_a_run_a_channel_message_started_works_reaches_that_run(
    login_env: dict[str, str],
) -> None:
    """Item 2720, path (b), another run at work on the chat: a channel message started it and answered no card; the
    answer given on the pages meanwhile goes into that run, which reads it at its next step."""
    hold: asyncio.Event = asyncio.Event()
    playbook: _Playbook = _Playbook(
        _PROVIDER, [*_asks_and_finishes(COLOUR), _finish("Icon added, and green.")], {3: hold}
    )
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _serving(login_env, playbook, _short_hold()) as (runtime, manager, address),
            _api(address) as client,
        ):
            try:
                router: ChannelRouter = ChannelRouter(runtime, manager, {"imessage": _Phone()}, None, lambda _: True)
                await router.load()
                await router.inbound("imessage", "Colour the buttons")
                thread = (await runtime.store.list_threads(5))[0]
                first: RunRecord = (await runtime.store.list_runs(1, thread.id))[0]
                await _ended(manager, first.id)
                card: ApprovalRecord = (await _cards(runtime, first))[0]
                await router.inbound("imessage", "Also add an icon")
                second: RunRecord = await _next_run(runtime, thread.id, first)
                await _model_calls(playbook, 3)
                assert (await _answer(client, card, "Green")).status_code == 200
                hold.set()
                assert (await _ended(manager, second.id)).status == "done"
                assert "Green" in playbook.sent[-1]
                assert (await runtime.store.get_approval(card.id)).status == "approved"
            finally:
                hold.set()


async def test_a_run_whose_goal_check_passed_still_waits_for_the_owner_while_its_question_is_open(
    login_env: dict[str, str],
) -> None:
    """Item 2720, path (a) with goal mode on, which is the owner's default: the goal check finds the goal reached while
    the question the run left is open; the end still reads "waits for you"."""
    playbook: _Playbook = _Playbook(
        _PROVIDER,
        [
            *_asks_and_finishes(COLOUR),
            _call(
                "goal_verdict",
                {
                    "decision": "achieved",
                    "reason": "The work is done.",
                    "unproven_steps": [],
                    # The question the run left is the record's one entry (item 2812).
                    "evidence": ["E1"],
                    "answer_only": False,
                },
            ),
        ],
        {},
    )
    config: AppConfig = _short_hold()
    config = config.model_copy(update={"models": config.models.model_copy(update={"review": SCRIPTED_MODEL})})
    with scratch_home() as home, eval_environment(home, {}):
        async with _serving(login_env, playbook, config) as (runtime, manager, address), _api(address) as client:
            started: httpx.Response = await client.post(
                "/api/runs",
                json={"goal": "Colour the buttons", "model": SCRIPTED_MODEL, "approvals": "ask", "goal_mode": True},
            )
            assert started.status_code == 201, started.text
            run: RunRecord = RunRecord.model_validate(started.json())
            await _ended(manager, run.id)
            end: JsonObject = await _end_of(runtime, run.id)
            assert (end["end_reason"], end.get("waiting"), end.get("pending_questions")) == ("owner_wait", True, 1), end
            assert len(playbook.sent) == 3, "the goal check was asked once"


async def test_the_run_an_answer_started_may_ask_again_and_then_waits_for_the_new_answer(
    login_env: dict[str, str],
) -> None:
    """Item 2720: the run an answer started asks another question while the answer's own hand-over is just done (the
    lock the run's tools take is free again), goes on and ends waiting for that one; its answer starts the next run."""
    playbook: _Playbook = _Playbook(
        _PROVIDER, [*_asks_and_finishes(COLOUR), *_asks_and_finishes(SIZE), _finish("Green and large.")], {}
    )
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _serving(login_env, playbook, _short_hold()) as (
                runtime,
                manager,
                address,
            ),
            _api(address) as client,
        ):
            run: RunRecord = await _start(client, "Colour the buttons")
            await _ended(manager, run.id)
            (colour,) = await _open_card(runtime, run)
            assert (await _answer(client, colour, "Green")).status_code == 200
            follow: RunRecord = await _next_run(runtime, run.thread_id, run)
            await _ended(manager, follow.id)
            (size,) = await _cards(runtime, follow)
            end: JsonObject = await _end_of(runtime, follow.id)
            assert (end["end_reason"], end.get("pending_questions"), size.status) == ("owner_wait", 1, "left"), end
            assert (await _answer(client, size, "Large")).status_code == 200
            last: RunRecord = await _next_run(runtime, run.thread_id, follow)
            assert (await _ended(manager, last.id)).status == "done"
            assert "Large" in playbook.sent[-1] and SIZE in playbook.sent[-1]
