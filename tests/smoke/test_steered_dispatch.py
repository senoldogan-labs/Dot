"""Owner steers and stale tool replies, without a network or desktop: the only tool effect is a list append."""

import asyncio
import time
from collections.abc import Awaitable, Callable

import pytest
from payment_proofs import OwnersFace

from dotagent.agent import executor, loop
from dotagent.agent.attachments import RunInbox, UserInput
from dotagent.agent.compact import repair_history
from dotagent.agent.gate import RunGate
from dotagent.agent.loop import _complete_unless_steered
from dotagent.agent.manager import RunManager
from dotagent.config import AppConfig, PaceConfig, SpendCap, load_default_config
from dotagent.core.errors import PolicyDenied, ToolInputError
from dotagent.core.paths import db_path, screenshots_dir
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import ModelRef, parse_model_ref
from dotagent.llm.types import ModelReply, ToolSpec, Usage
from dotagent.policy.pace import PacedAction
from dotagent.policy.types import ActionInfo, Amount
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.store.db import Store
from dotagent.store.models import EventRecord, PaceAsk, RunRecord, StepCount
from dotagent.tools.base import ALL_MODES, CallTraits, PreparedCall, RegisteredTool, ToolResult, fail, ok
from dotagent.tools.context import ToolContext

pytestmark = pytest.mark.asyncio

OWNER = "Do not count again."
PROBE = "count_in_memory"


def _config(**options: object) -> AppConfig:
    config = eval_config(load_default_config())
    return config.model_copy(update={"agent": config.agent.model_copy(update=options)})


async def _start(
    runtime: Runtime, manager: RunManager, turns: list[ScriptedTurn], approvals: str = "yolo"
) -> RunRecord:
    provider = parse_model_ref(SCRIPTED_MODEL).provider
    await runtime.router.register(provider, ScriptedProvider(provider, turns))
    return await manager.start(
        "Count.", "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, approvals, False, ()
    )


@pytest.mark.parametrize(
    ("arrival", "supersedes"),
    [
        ("owner", True),
        ("reaction", True),
        ("quiet", False),
        ("peer", False),
        ("helper_note", False),
        ("task_result", False),
    ],
)
async def test_only_the_owners_words_and_held_reactions_supersede_a_recorded_step(
    arrival: str, supersedes: bool
) -> None:
    """A note of Dot's from another run (a helper's report, a task's result) is read at the next step and does not
    stop calls of a step already recorded (item 1685 pins that a wait goes on); the owner's own message and a reaction
    that asks something do."""
    inbox = RunInbox()
    guard = inbox.step_guard()
    base = UserInput(text=OWNER, files=(), question_id=None, vouches=False, said="")
    changes: dict[str, dict[str, str | bool]] = {
        "owner": {"vouches": True, "said": OWNER},
        "reaction": {"reaction": "note"},
        "quiet": {"reaction": "quiet"},
        "peer": {"reaction": "quiet", "of_dot": True, "of_peer": True},
        "helper_note": {"reaction": "note", "of_dot": True},
        "task_result": {"reaction": "note", "of_dot": True},
    }
    inbox.put_nowait(base.model_copy(update=changes[arrival]))
    assert guard() == supersedes


@pytest.mark.parametrize("order", ["model", "owner", "tie", "quiet", "peer", "reaction"])
async def test_reply_and_inbox_ready_together(order: str) -> None:
    inbox = RunInbox()
    release, entered = asyncio.Event(), asyncio.Event()
    reply = ModelReply(
        model="probe",
        text="old",
        thinking="",
        tool_calls=(),
        raw=(),
        finish="stop",
        raw_finish="stop",
        usage=Usage(input_tokens=1, output_tokens=1, cached_tokens=0),
    )

    async def model() -> ModelReply:
        entered.set()
        await release.wait()
        return reply

    waiting = asyncio.create_task(_complete_unless_steered(inbox, model()))
    async with asyncio.timeout(5):
        await entered.wait()
        if order != "model":
            reaction = "quiet" if order in {"peer", "quiet"} else "note" if order == "reaction" else None
            note = UserInput(text=OWNER, files=(), question_id=None, vouches=False, said="", reaction=reaction)
            inbox.put_nowait(note.model_copy(update={"of_peer": order == "peer"}))
        if order != "owner":
            release.set()
        assert await waiting == (reply if order in {"model", "quiet", "peer"} else None)
        assert inbox.empty() == (order == "model")


@pytest.mark.parametrize(
    "boundary", ["record", "preparation", "gate", "sibling", "parallel", "retry", "retry_error", "fallback"]
)
async def test_only_started_calls_take_effect_and_each_recorded_call_has_its_result(
    boundary: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    reached, release = asyncio.Event(), asyncio.Event()
    effects: list[str] = []

    async def barrier(place: str) -> None:
        if place == boundary and not reached.is_set():
            reached.set()
            await release.wait()

    parallel = boundary == "parallel"
    retry = boundary in {"retry", "retry_error"}
    original_error = "The counter could not finish."

    async def prepare(args: JsonObject, ctx: ToolContext) -> PreparedCall:
        await barrier("preparation")

        async def run(inner: ToolContext) -> ToolResult:
            effects.append(str(args.get("name", "diagnostic")))
            await barrier("parallel" if parallel else "sibling")
            if retry:
                await barrier(boundary)
                if boundary == "retry_error":
                    raise ToolInputError(original_error, {})
                return fail(original_error)
            if boundary == "fallback":
                return fail(original_error)
            return ok("counted")

        action = ActionInfo(tool=PROBE, kind="read", risk="safe", summary="Count.", target="", flags=())
        return PreparedCall(action, run)

    spec = ToolSpec(name=PROBE, description="Count in memory.", parameters={"type": "object"})
    tool = RegisteredTool(spec, ALL_MODES, parallel, 10, prepare, traits=lambda _: CallTraits(parallel, 10, retry))
    turns = [
        ScriptedTurn(text="", calls=tuple(ScriptedCall(tool=PROBE, arguments={"name": n}) for n in ("one", "two"))),
        _finish("Stopped."),
    ]
    with scratch_home() as home, eval_environment(home, {}):
        runtime = await open_runtime(_config(parallel_tools=1), {})
        manager = RunManager(runtime)
        emit = runtime.bus.emit
        wait_free = RunGate.wait_free

        async def recorded(run_id: str, kind: str, data: JsonObject, persist: bool) -> EventRecord:
            event = await emit(run_id, kind, data, persist)
            if kind == "assistant":
                await barrier("record")
            return event

        async def gated(gate: RunGate) -> float:
            held = await wait_free(gate)
            if effects:
                await barrier("fallback")
            await barrier("gate")
            return held

        try:
            monkeypatch.setattr(runtime.bus, "emit", recorded)
            monkeypatch.setattr(RunGate, "wait_free", gated)
            runtime.registry.tools[PROBE] = tool
            if boundary == "fallback":
                # Real failover path, but even its diagnostic reader can only touch the list.
                monkeypatch.setitem(executor._TOOL_FAILOVERS, PROBE, PROBE)

            run = await _start(runtime, manager, turns)
            async with asyncio.timeout(15):
                await reached.wait()
                manager.steer(run.id, OWNER, ())
                release.set()
                assert (await manager.wait(run.id)).status == "done"
        finally:
            release.set()
            await manager.shutdown()
            await close_runtime(runtime)
        store = await Store.open(db_path(), screenshots_dir())
        try:
            msgs = await store.load_messages(run.thread_id, 0)
            events = await store.events_of_kind(run.id, "tool_result", 10)
        finally:
            await store.close()
    assert effects == ([] if boundary in {"preparation", "gate", "record"} else ["one"])
    assert [m.content for m in msgs if m.role == "user"].count(OWNER) == 1
    calls = [c.id for m in msgs for c in m.tool_calls if c.name == PROBE]
    answers = [m for m in msgs if m.tool_name == PROBE]
    assert len(calls) == 2 and [m.tool_call_id for m in answers] == calls
    expected = original_error if retry or boundary == "fallback" else "counted"
    assert [m.content for m in answers[: len(effects)]] == [expected] * len(effects)
    assert all("not run: superseded" in m.content.lower() for m in answers[len(effects) :])
    assert [e.data["ran"] for e in events if e.data["tool"] == PROBE].count(True) == len(effects)
    assert repair_history(msgs) == msgs


async def _play_steered(
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    prepare: Callable[[JsonObject, ToolContext], Awaitable[PreparedCall]],
    turns: list[ScriptedTurn],
    steer_when: Callable[[str, JsonObject], bool],
) -> tuple[RunRecord, list[EventRecord]]:
    with scratch_home() as home, eval_environment(home, {}):
        config = _config(tool_surface="grouped", stall_limit=4, stall_escalation=False, checkpoint_steps=0)
        runtime = await open_runtime(config, {})
        manager = RunManager(runtime)
        emit = runtime.bus.emit

        async def change_goal(run_id: str, kind: str, data: JsonObject, persist: bool) -> EventRecord:
            event = await emit(run_id, kind, data, persist)
            if steer_when(kind, data):
                manager.steer(run_id, f"Use the corrected goal after {event.id}.", ())
            return event

        try:
            monkeypatch.setattr(runtime.bus, "emit", change_goal)
            spec = ToolSpec(name=name, description="Count.", parameters={"type": "object"})
            runtime.registry.tools[name] = RegisteredTool(spec, ALL_MODES, False, 10, prepare)
            run = await _start(runtime, manager, turns)
            async with asyncio.timeout(15):
                ended = await manager.wait(run.id)
            return ended, await runtime.store.list_events(run.id, 0, 1000)
        finally:
            await manager.shutdown()
            await close_runtime(runtime)


def _finish(answer: str) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool="finish", arguments={"answer": answer, "success": True}),))


@pytest.mark.parametrize("rounds", [0, 1, 13])
async def test_superseded_steps_do_not_enable_a_hidden_group_or_stop_the_corrected_goal(
    rounds: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    ghost = "mcp__counter__count"
    group = "mcp__counter"

    async def never_prepare(args: JsonObject, ctx: ToolContext) -> PreparedCall:
        raise AssertionError("an unstarted tool was prepared")

    def steer_when(kind: str, data: JsonObject) -> bool:
        return kind == "assistant" and (data.get("tool_calls") == [ghost] or (not rounds and data["step"] == 1))

    async def no_other_model(runtime: Runtime, ref: ModelRef, left: frozenset[str]) -> list[str]:
        return []

    # The refusal's step is read here: where another model is available, the run moves to it instead (item 4048).
    monkeypatch.setattr(loop, "_refusal_models", no_other_model)
    old = ScriptedTurn(text="", calls=(ScriptedCall(tool=ghost, arguments={}),))
    stale = [old] * rounds or [ScriptedTurn(text="", calls=(), finish="refusal")]
    ended, events = await _play_steered(monkeypatch, ghost, never_prepare, [*stale, _finish("Corrected.")], steer_when)
    assert ended.result == "Corrected.", (ended.status, ended.result)
    groups = [e.data for e in events if e.kind == "tool_groups"]
    assert groups and group in groups[0]["off"]
    assert not [e for e in groups if group in e["on"]]
    assert not [e for e in events if e.kind == "stall"]
    skips = [e.data for e in events if e.kind == "tool_result" and e.data.get("tool") == ghost]
    assert len(skips) == rounds
    assert all(e["ran"] is False and "group" not in str(e["text"]) for e in skips)


async def test_a_real_refusal_still_counts_when_the_owner_steers_after_it(monkeypatch: pytest.MonkeyPatch) -> None:
    name = "decline_count"

    async def prepare(args: JsonObject, ctx: ToolContext) -> PreparedCall:
        raise PolicyDenied("The counter declined this request.", {})

    deny = ScriptedTurn(text="", calls=(ScriptedCall(tool=name, arguments={}),))

    def late_steer(kind: str, data: JsonObject) -> bool:
        return kind == "tool_result" and data.get("refused") is True

    ended, events = await _play_steered(monkeypatch, name, prepare, [deny, deny, _finish("Wrong.")], late_steer)
    receipts = [e.data for e in events if e.kind == "tool_result"]
    assert len(receipts) == 2 and all(r["tool"] == name and r["refused"] is True for r in receipts)
    assert ended.status == "failed" and "neither retried nor gone round" in (ended.result or ""), ended.result


async def test_a_steer_during_an_approval_wait_closes_it_and_records_nothing_of_the_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Item 3632 follow-up: the step waits on the owner's card (a payment under its caps that also posts and
    messages), so a yes would record its pace, its spend, a payment allowance and its correspondent. The owner's
    steer ends that wait at once instead: the card is closed, the tool never runs, and none of those is recorded."""
    effects: list[str] = []
    asked = asyncio.Event()

    async def prepare(args: JsonObject, ctx: ToolContext) -> PreparedCall:
        async def run(inner: ToolContext) -> ToolResult:
            effects.append("ran")
            return ok("counted")

        action = ActionInfo(
            tool=PROBE,
            kind="browser_click",
            risk="high",
            summary="Pay and post to buyer@example.com",
            target="https://shop.example/checkout",
            flags=("financial", "public_post", "message_send"),
            amount=Amount(value=12.0, currency="EUR"),
            lone_click=True,
        )
        return PreparedCall(action, run)

    base = _config()
    config = base.model_copy(
        update={
            "policy": base.policy.model_copy(
                update={
                    "approval_timeout_s": 60.0,
                    "spend": {"shop.example": SpendCap(per_purchase=20.0, per_day=30.0)},
                    "pace": PaceConfig(
                        public_per_hour=0, public_per_day=1, social_per_hour=0, social_per_day=0, public_spacing_s=0.0
                    ),
                }
            )
        }
    )
    turns = [ScriptedTurn(text="", calls=(ScriptedCall(tool=PROBE, arguments={}),)), _finish("Stopped.")]
    with scratch_home() as home, eval_environment(home, {}):
        runtime = await open_runtime(config, {})
        manager = RunManager(runtime)
        emit = runtime.bus.emit

        async def watching(run_id: str, kind: str, data: JsonObject, persist: bool) -> EventRecord:
            event = await emit(run_id, kind, data, persist)
            if kind == "approval_requested":
                asked.set()
            return event

        try:
            monkeypatch.setattr(runtime.bus, "emit", watching)
            spec = ToolSpec(name=PROBE, description="Count in memory.", parameters={"type": "object"})
            runtime.registry.tools[PROBE] = RegisteredTool(spec, ALL_MODES, False, 10, prepare)
            run = await _start(runtime, manager, turns, approvals="ask")
            async with asyncio.timeout(10):
                await asked.wait()
                manager.steer(run.id, OWNER, ())
                ended = await manager.wait(run.id)
            assert ended.status == "done" and ended.result == "Stopped.", (ended.status, ended.result)
            assert effects == []
            (card,) = await runtime.store.run_approvals(run.id)
            assert (card.status, card.decided_by) == ("expired", "system"), card
            events = await runtime.store.list_events(run.id, 0, 1000)
            kinds = [event.kind for event in events]
            assert kinds.index("approval_requested") < kinds.index("approval_decided")
            (result,) = [e.data for e in events if e.kind == "tool_result" and e.data.get("tool") == PROBE]
            assert result["ran"] is False and "not run: superseded" in str(result["text"]).lower()
            assert await runtime.store.paced_times("shop.example", "public", 0.0) == []
            assert await runtime.store.spent_since("shop.example", 0.0) == 0.0
            assert await runtime.store.chat_that_wrote_to("buyer@example.com", "another-chat", 0.0) is None
            assert runtime.approvals._allowances == {}
        finally:
            await manager.shutdown()
            await close_runtime(runtime)


async def test_a_steer_during_the_pace_wait_records_nothing_of_the_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Item 3791: the owner says yes to a paced step (a payment under its caps that also posts and messages), and
    the step then waits out the site's public spacing. A steer in that wait supersedes it before it runs, so
    nothing a yes would record (its pace, its spend, a payment allowance, its correspondent) is recorded for it,
    as docs/runs.md states; only the earlier paced action that made it wait stands."""
    effects: list[str] = []
    asked = asyncio.Event()
    spacing = asyncio.Event()

    async def prepare(args: JsonObject, ctx: ToolContext) -> PreparedCall:
        async def run(inner: ToolContext) -> ToolResult:
            effects.append("ran")
            return ok("counted")

        action = ActionInfo(
            tool=PROBE,
            kind="browser_click",
            risk="high",
            summary="Pay and post to buyer@example.com",
            target="https://shop.example/checkout",
            flags=("financial", "public_post", "message_send"),
            amount=Amount(value=12.0, currency="EUR"),
            lone_click=True,
        )
        return PreparedCall(action, run)

    space = RunGate._space

    async def watching_space(gate: RunGate, paced: PacedAction) -> None:
        spacing.set()
        await space(gate, paced)

    monkeypatch.setattr(RunGate, "_space", watching_space)
    base = _config()
    config = base.model_copy(
        update={
            "policy": base.policy.model_copy(
                update={
                    "approval_timeout_s": 60.0,
                    "spend": {"shop.example": SpendCap(per_purchase=20.0, per_day=30.0)},
                    "pace": PaceConfig(
                        public_per_hour=0,
                        public_per_day=10,
                        social_per_hour=0,
                        social_per_day=0,
                        public_spacing_s=60.0,
                    ),
                }
            )
        }
    )
    turns = [ScriptedTurn(text="", calls=(ScriptedCall(tool=PROBE, arguments={}),)), _finish("Stopped.")]
    with scratch_home() as home, eval_environment(home, {}):
        runtime = await open_runtime(config, {})
        manager = RunManager(runtime)
        emit = runtime.bus.emit

        async def watching(run_id: str, kind: str, data: JsonObject, persist: bool) -> EventRecord:
            event = await emit(run_id, kind, data, persist)
            if kind == "approval_requested":
                asked.set()
            return event

        try:
            monkeypatch.setattr(runtime.bus, "emit", watching)
            face = OwnersFace(home)
            face.wire(runtime.approvals)
            # An earlier public action on the site: this step, once let through, waits out the spacing after it.
            earlier = StepCount(
                run_id="earlier-run", ts=time.time(), chat_id=None, addresses=(),
                pace=PaceAsk(host="shop.example", pace="public"), spend=None,
            )  # fmt: skip
            assert await runtime.store.count_step(earlier) is not None
            spec = ToolSpec(name=PROBE, description="Count in memory.", parameters={"type": "object"})
            runtime.registry.tools[PROBE] = RegisteredTool(spec, ALL_MODES, False, 10, prepare)
            run = await _start(runtime, manager, turns, approvals="ask")
            async with asyncio.timeout(10):
                await asked.wait()
                (card,) = await runtime.store.list_approvals("pending", 10)
                await runtime.approvals.resolve(card.id, True, UI_SOURCE, "", face.proof(card.id))
                # The spacing wait begins only once the step is let through; steer inside it.
                await spacing.wait()
                manager.steer(run.id, OWNER, ())
                ended = await manager.wait(run.id)
            assert ended.status == "done" and ended.result == "Stopped.", (ended.status, ended.result)
            assert effects == []
            events = await runtime.store.list_events(run.id, 0, 1000)
            (result,) = [e.data for e in events if e.kind == "tool_result" and e.data.get("tool") == PROBE]
            assert result["ran"] is False and "not run: superseded" in str(result["text"]).lower()
            assert len(await runtime.store.paced_times("shop.example", "public", 0.0)) == 1
            assert await runtime.store.spent_since("shop.example", 0.0) == 0.0
            assert await runtime.store.chat_that_wrote_to("buyer@example.com", "another-chat", 0.0) is None
            assert runtime.approvals._allowances == {}
        finally:
            await manager.shutdown()
            await close_runtime(runtime)
