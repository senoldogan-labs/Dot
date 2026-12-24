"""A cut skill read or proof check keeps the results of the calls that had ended (item 3787), as a cut step of the
model's does (items 159 and 552): the thread then shows what already ran, so a resumed run does not run it again."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from structlog.testing import capture_logs

from dotagent.agent import loop
from dotagent.agent.executor import ToolOutcome
from dotagent.core.errors import RunCancelled
from dotagent.llm.types import Message
from dotagent.skills.types import Skill
from dotagent.store.models import ProofCheck
from dotagent.tools.base import ToolResult
from dotagent.tools.registry import ToolRegistry


class _Store:
    """The thread's messages, kept in order; ``fail_kept`` makes keeping a tool result fail."""

    def __init__(self, fail_kept: bool = False) -> None:
        self.appended: list[Message] = []
        self.fail_kept = fail_kept

    async def append_messages(self, thread_id: str, messages: list[Message]) -> None:
        if self.fail_kept and any(message.role == "tool" for message in messages):
            raise RuntimeError("the store cannot write")
        self.appended.extend(messages)

    async def goals_of(self, run_ids: list[str]) -> dict[str, str]:
        return {}


def _agent(store: _Store) -> Any:
    return SimpleNamespace(
        runtime=SimpleNamespace(
            store=store,
            config=SimpleNamespace(shell=SimpleNamespace(max_timeout_s=1800)),
            bus=SimpleNamespace(emit=_emit),
        ),
        run=SimpleNamespace(id="run_1", thread_id="thread_1", parent_run_id=None, mode="task", goal="do it"),
        gate=object(),
        opening=SimpleNamespace(resumed=None),
        cancel=asyncio.Event(),
    )


async def _emit(*args: object) -> None:
    return None


async def _cut(
    calls: Any,
    registry: Any,
    hidden: Any,
    offered: Any,
    cut_last: bool,
    context: Any,
    gate: Any,
    parallelism: int,
    ended: Any,
) -> Any:
    """One call ends, then the run is stopped before the next one does."""
    ended(
        ToolOutcome(
            call=calls[0],
            result=ToolResult(text="the first call ended", images=(), is_error=False),
            seconds=0.1,
            action=None,
        )
    )
    raise asyncio.CancelledError


def _kept(store: _Store) -> list[Message]:
    return [message for message in store.appended if message.role == "tool"]


async def test_a_cut_skill_read_keeps_the_skill_that_had_been_read(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _Store()
    monkeypatch.setattr(loop, "execute_calls", _cut)
    monkeypatch.setattr(loop, "list_playbooks", lambda root: ())
    monkeypatch.setattr(loop, "same_goal_playbooks", lambda goal, entries, goals, offered: ("first", "second"))
    offered = tuple(
        Skill(name=name, description=name, root=Path(name), body=name, source="home") for name in ("first", "second")
    )
    with pytest.raises(asyncio.CancelledError):
        await loop._read_same_goal_skills(
            _agent(store),
            [],
            ToolRegistry(tools={"skill": cast(Any, object())}),
            cast(Any, SimpleNamespace()),
            offered,
            True,
            set(),
        )
    kept = _kept(store)
    assert [message.tool_call_id for message in kept] == ["call_skill_0_run_1"]
    assert kept[0].content == "the first call ended"


async def test_a_cut_proof_check_keeps_the_check_that_had_ended(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _Store()
    monkeypatch.setattr(loop, "execute_calls", _cut)
    checks = (
        ProofCheck(command="true", timeout_s=10, by="owner"),
        ProofCheck(command="false", timeout_s=10, by="owner"),
    )
    with pytest.raises(asyncio.CancelledError):
        await loop._run_proof(
            _agent(store),
            [],
            ToolRegistry(tools={"shell": cast(Any, object())}),
            cast(Any, SimpleNamespace()),
            True,
            checks,
            1,
        )
    kept = _kept(store)
    assert [message.tool_call_id for message in kept] == ["call_proof_1_0_run_1"]
    assert kept[0].content == "the first call ended"


async def test_a_stop_as_the_last_check_ends_keeps_what_every_check_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The stop wins over what the checks came to, so the caller never sees their results (item 3795)."""
    store = _Store()
    agent = _agent(store)

    async def stopped_as_it_ends(calls: Any, *others: Any) -> list[ToolOutcome]:
        agent.cancel.set()
        return [
            ToolOutcome(
                call=call, result=ToolResult(text="it ran", images=(), is_error=False), seconds=0.1, action=None
            )
            for call in calls
        ]

    monkeypatch.setattr(loop, "execute_calls", stopped_as_it_ends)
    checks = (ProofCheck(command="true", timeout_s=10, by="owner"),)
    with pytest.raises(RunCancelled):
        await loop._run_proof(
            agent,
            [],
            ToolRegistry(tools={"shell": cast(Any, object())}),
            cast(Any, SimpleNamespace()),
            True,
            checks,
            1,
        )
    assert [(message.tool_call_id, message.content) for message in _kept(store)] == [("call_proof_1_0_run_1", "it ran")]


async def test_a_keeping_failure_is_logged_and_the_cut_still_goes_on(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _Store(fail_kept=True)
    monkeypatch.setattr(loop, "execute_calls", _cut)
    checks = (ProofCheck(command="true", timeout_s=10, by="owner"),)
    with capture_logs() as logs, pytest.raises(asyncio.CancelledError):
        await loop._run_proof(
            _agent(store),
            [],
            ToolRegistry(tools={"shell": cast(Any, object())}),
            cast(Any, SimpleNamespace()),
            True,
            checks,
            1,
        )
    assert any(
        entry.get("event") == "ended_calls_not_kept" and "the store cannot write" in str(entry.get("error"))
        for entry in logs
    )
