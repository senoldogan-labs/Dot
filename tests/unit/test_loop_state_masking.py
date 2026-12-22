"""The loop state a run stores (item 2320): each string is masked once while the secrets Dot holds stay the same, and a
state stored already is not stored again, yet what is stored is byte for byte what masking the whole snapshot gives, as
before: a secret learned mid-run is masked in the actions taken before it was known too."""

from pathlib import Path

import pytest
from pydantic import JsonValue

from dotagent.agent.continuity import RunLedger, new_ledger, with_actions
from dotagent.agent.loop_state import (
    LOOP_STATE_EVENT,
    KeptLoopState,
    LoopState,
    load_loop_state,
    masked_loop_state,
    remember_loop_state,
)
from dotagent.agent.progress import new_watch
from dotagent.agent.verify import new_facts
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.paths import env_file_path
from dotagent.core.text import redact_json
from dotagent.events import EventBus
from dotagent.llm.types import ToolCall
from dotagent.store.db import Store

# A value Dot comes to hold at step 20 (a key saved to its .env mid-run), named by the run's calls from step 1 on.
_LEARNED: str = "plover-amber-7731-quartz"
_LEARNED_AT: int = 20
_STEPS: int = 80


def _call(step: int) -> ToolCall:
    """A call of each kind the masking reads: a token by its known form, a password in a command, a field that names a
    secret, the value learned later, and plain words."""
    shapes: list[ToolCall] = [
        ToolCall(id=f"c{step}", name="shell", arguments={"command": f"curl -u admin:hunter{step}x https://x.test"}),
        ToolCall(id=f"c{step}", name="web_fetch", arguments={"url": f"https://x.test/?k={_LEARNED}&n={step}"}),
        ToolCall(id=f"c{step}", name="write_file", arguments={"path": f"/tmp/w/{step}.txt", "content": "plain words"}),
        ToolCall(id=f"c{step}", name="http", arguments={"token": f"sk-ant-api03-{step:04d}abcdefghijklmnopqrstuvwx"}),
        ToolCall(id=f"c{step}", name="read_file", arguments={"path": f"/tmp/w/{step - 2}.txt"}),
    ]
    return shapes[step % len(shapes)]


def _states() -> list[LoopState]:
    """The loop state after each of :data:`_STEPS` steps, the ledger's actions rolling over its limit."""
    ledger: RunLedger = new_ledger(f"Check the account with the key {_LEARNED} and report")
    states: list[LoopState] = []
    for step in range(1, _STEPS + 1):
        result: str = f"Authorization: Bearer ghp_{step:04d}abcdefghijklmnopqrstuvwxyz0123 and {_LEARNED} at {step}"
        ledger = with_actions(ledger, [(_call(step), step % 7 != 0, result)])
        states.append(LoopState(ledger=ledger, watch=new_watch(), nudges=step // 10))
    return states


def _known(step: int) -> tuple[str, ...]:
    return (_LEARNED,) if step >= _LEARNED_AT else ()


def test_each_snapshot_is_byte_for_byte_the_whole_snapshot_masked() -> None:
    before: KeptLoopState | None = None
    for step, state in enumerate(_states(), start=1):
        known: tuple[str, ...] = _known(step)
        masked, strings = masked_loop_state(state, known, before)
        whole: JsonValue = redact_json(state.model_dump(mode="json"), known)
        assert dumps_compact(masked) == dumps_compact(whole), step
        written: str = dumps_compact(masked)
        # From the step it is known on, the learned value stands nowhere, the actions before it included.
        assert (_LEARNED in written) == (step < _LEARNED_AT), step
        before = KeptLoopState(state=state, known=known, masked=strings)


def test_strings_masked_under_other_secrets_are_masked_again() -> None:
    """The strings kept from a snapshot masked before the value was known are not reused once it is: reused, the
    actions of steps 1 to 19 would keep it in clear."""
    states: list[LoopState] = _states()
    early: LoopState = states[_LEARNED_AT - 2]
    _, strings = masked_loop_state(early, (), None)
    kept: KeptLoopState = KeptLoopState(state=early, known=(), masked=strings)
    masked, _ = masked_loop_state(states[_LEARNED_AT - 1], (_LEARNED,), kept)
    assert _LEARNED not in dumps_compact(masked)
    assert masked == redact_json(states[_LEARNED_AT - 1].model_dump(mode="json"), (_LEARNED,))


async def test_a_state_stored_already_is_not_stored_again_until_it_or_the_secrets_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A home of the test's own, holding no secret yet: the value is saved to its .env mid-run below.
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "images")
    try:
        bus: EventBus = EventBus(store)
        states: list[LoopState] = _states()
        kept: KeptLoopState | None = await remember_loop_state(bus, store, "run", states[0], None)
        first = await store.last_event("run", LOOP_STATE_EVENT)
        # The same state again (the loop keeps it after the context is fitted and after the calls ran): nothing new.
        assert await remember_loop_state(bus, store, "run", states[0], kept) is kept
        assert await store.last_event("run", LOOP_STATE_EVENT) == first
        kept = await remember_loop_state(bus, store, "run", states[1], kept)
        second = await store.last_event("run", LOOP_STATE_EVENT)
        assert second is not None and first is not None and second.id > first.id
        assert second.data == redact_json(states[1].model_dump(mode="json"), ())
        # Dot comes to hold the value: the same state is stored again, masked under it.
        env_file_path().write_text(f"LEARNED_KEY={_LEARNED}\n", encoding="utf-8")
        again: KeptLoopState | None = await remember_loop_state(bus, store, "run", states[1], kept)
        third = await store.last_event("run", LOOP_STATE_EVENT)
        assert again is not None and again is not kept and third is not None and third.id > second.id
        assert third.data == redact_json(states[1].model_dump(mode="json"), (_LEARNED,))
        assert _LEARNED not in dumps_compact(third.data)
        assert len(await store.events_of_kind("run", LOOP_STATE_EVENT, 10)) == 1
    finally:
        await store.close()


async def test_a_snapshot_of_an_older_and_of_a_newer_release_is_read(tmp_path: Path) -> None:
    """An older one has no facts of the run's calls (item 3786); a newer one may have a field this release has not, of
    its own or of the ledger, the ladder and the facts in it (item 3795)."""
    state: LoopState = _states()[-1]
    data: dict[str, JsonValue] = state.model_dump(mode="json")
    older: dict[str, JsonValue] = {name: value for name, value in data.items() if name not in ("facts", "used_tools")}
    newer: dict[str, JsonValue] = {
        name: {**value, "of_a_later_release": 1} if isinstance(value, dict) else value for name, value in data.items()
    }
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "images")
    try:
        bus: EventBus = EventBus(store)
        await bus.emit("older", LOOP_STATE_EVENT, older, True)
        await bus.emit("newer", LOOP_STATE_EVENT, {**newer, "of_a_later_release": 1}, True)
        read: LoopState | None = await load_loop_state(store, "older")
        assert read is not None and read.facts == new_facts()
        assert await load_loop_state(store, "newer") == state
    finally:
        await store.close()
