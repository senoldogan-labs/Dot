"""Item 4061: the calls of a run on another program's agent as its chat keeps them, on a real store."""

from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio

from dotagent.agent.compact import repair_history
from dotagent.agent.handover import ChatCalls
from dotagent.claude_code.run import _Follow
from dotagent.llm.types import Message, ToolCall, user_message
from dotagent.store.db import Store

_KEY: str = "sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789"


def _call(call_id: str, name: str, value: str) -> ToolCall:
    return ToolCall(id=call_id, name=name, arguments={"value": value})


@pytest_asyncio.fixture
async def chat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[ChatCalls]:
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        yield ChatCalls(store, (await store.create_thread("calls", "test")).id, 100, False)
    finally:
        await store.close()


async def _stored(chat: ChatCalls) -> list[Message]:
    return await chat.store.load_messages(chat.thread_id, 0)


@pytest.mark.asyncio
async def test_calls_at_once_stay_paired_whatever_order_they_end_in_and_a_message_comes_between_none(
    chat: ChatCalls,
) -> None:
    one, two = _call("a", "read_file", "one"), _call("b", "read_file", "two")
    await chat.begins(one)
    await chat.begins(two)
    await chat.store.append_messages(chat.thread_id, [user_message("Also this.", ())])
    await chat.ended(two, "second", ())
    await chat.ended(one, "first " + "x" * 500, ())
    stored: list[Message] = await _stored(chat)
    assert [m.role for m in stored] == ["assistant", "tool", "assistant", "tool", "user"] and chat.rows == 4
    assert stored[1].content.startswith("first ") and len(stored[1].content) < 200 and stored[3].content == "second"
    assert repair_history(stored) == stored


@pytest.mark.asyncio
async def test_secrets_are_masked_in_what_is_stored_and_the_finish_is_left_to_the_answer(chat: ChatCalls) -> None:
    call: ToolCall = _call("a", "shell", f"curl -H {_KEY}")
    await chat.begins(call)
    await chat.begins(_call("f", "finish", "done"))
    await chat.ended(_call("f", "finish", "done"), "ok", ())
    stored: list[Message] = await _stored(chat)
    assert len(stored) == 2 and _KEY not in str(stored[0].tool_calls[0].arguments), stored


@pytest.mark.asyncio
async def test_a_result_whose_call_the_chat_no_longer_holds_changes_nothing(chat: ChatCalls) -> None:
    call: ToolCall = _call("a", "read_file", "one")
    await chat.begins(call)
    await chat.store.replace_messages(chat.thread_id, [user_message("Rewound.", ())])
    await chat.ended(call, "late", ())
    assert [m.content for m in await _stored(chat)] == ["Rewound."]


@pytest.mark.asyncio
async def test_a_result_that_cannot_be_stored_does_not_become_the_calls_error(
    chat: ChatCalls, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The call ran: an error here would have the model run it again."""
    call: ToolCall = _call("a", "shell", "send")
    await chat.begins(call)

    async def full(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(chat.store, "fill_result", full)
    await chat.ended(call, "sent", ())


@pytest.mark.parametrize(
    ("pending", "inited", "dropped", "heard"),
    [
        ([], True, False, 5),
        # A message sent and not taken in, a program not yet sent what the cut one never took, a message no session has.
        (["steer"], True, False, 2),
        ([], False, False, 2),
        ([], True, True, 2),
    ],
)
def test_the_session_is_counted_whole_only_when_it_has_every_message(
    pending: list[str], inited: bool, dropped: bool, heard: int
) -> None:
    follow: SimpleNamespace = SimpleNamespace(
        heard=2, length=5, pending=pending, waiting=[], inited=inited, dropped=dropped
    )
    assert _Follow.heard_now.fget(follow) == heard  # type: ignore[attr-defined]  # a property
