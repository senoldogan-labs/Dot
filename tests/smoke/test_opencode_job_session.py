"""Item 2718: a run another run handed its work to works in an OpenCode session of its own and leaves the chat's kept
session as it was (as Claude Code's, item 2475), so that a bot's fresh job starts a new session. A run of the chat
itself goes on in the chat's. A stand-in answers for OpenCode's server; the chat's kept session is a real file."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

import pytest
import pytest_asyncio

from dotagent.agent.handover import ChatSession, marked, read_chat, write_chat
from dotagent.llm.types import Message, user_message
from dotagent.opencode.run import _chat_path, _keep_session, _session_for
from dotagent.opencode.server import OpenCodeServer
from dotagent.store.db import Store
from dotagent.store.models import RunRecord, ThreadRecord

pytestmark = pytest.mark.asyncio

KEPT: ChatSession = ChatSession(session_id="ses-chat", seen=9, stopped=False, tainted=True)
# The chat's messages as far as the kept session saw them.
SAID: list[Message] = [user_message(f"Message {number}.", ()) for number in range(1, 10)]


@dataclass
class _Server:
    """What a run asks of OpenCode's server to find or make its session."""

    created: list[str] = field(default_factory=list)

    async def has_session(self, session_id: str, directory: Path) -> bool:
        return True

    async def create_session(self, directory: Path, title: str) -> str:
        self.created.append(title)
        return f"ses-new-{len(self.created)}"


@dataclass(frozen=True)
class Room:
    thread: ThreadRecord
    own: RunRecord
    handed: RunRecord
    directory: Path


@pytest_asyncio.fixture
async def room(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Room]:
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        thread: ThreadRecord = await store.create_thread("opencode", "test")
        own: RunRecord = await store.create_run(
            thread.id, "Talk.", "task", "opencode:big-pickle", None, "ui", "medium", "standard", None, "yolo", False,
            None, None,
        )  # fmt: skip
        handed: RunRecord = await store.create_run(
            thread.id, "A job.", "task", "opencode:big-pickle", own.id, "team", "medium", "standard", None, "yolo",
            False, None, None,
        )  # fmt: skip
        chat_file: Path = _chat_path(thread.id)
        await asyncio.to_thread(chat_file.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(write_chat, chat_file, KEPT)
        yield Room(thread=thread, own=own, handed=handed, directory=tmp_path)
    finally:
        await store.close()


async def test_a_run_handed_work_starts_a_session_of_its_own_and_leaves_the_chats_be(room: Room) -> None:
    server: _Server = _Server()
    started: ChatSession = await _session_for(cast(OpenCodeServer, server), room.handed, room.directory, "A job.", [])
    assert started == ChatSession(session_id="ses-new-1", seen=0, stopped=False, tainted=False)
    await _keep_session(room.handed, ChatSession(session_id="ses-new-1", seen=3, stopped=False, tainted=False))
    assert await asyncio.to_thread(read_chat, _chat_path(room.thread.id)) == KEPT


async def test_a_run_of_the_chat_goes_on_in_the_chats_session_and_keeps_its_own(room: Room) -> None:
    server: _Server = _Server()
    resumed: ChatSession = await _session_for(cast(OpenCodeServer, server), room.own, room.directory, "Talk.", SAID)
    assert resumed == KEPT and server.created == []
    after: ChatSession = ChatSession(session_id="ses-chat", seen=12, stopped=False, tainted=False)
    await _keep_session(room.own, after)
    assert await asyncio.to_thread(read_chat, _chat_path(room.thread.id)) == after


async def test_a_run_of_the_chat_finds_the_sessions_place_again_or_starts_anew(room: Room) -> None:
    """Item 4060: the stored chat written anew moves the session's place; without what it saw last, a new session."""
    server: _Server = _Server()
    opencode: OpenCodeServer = cast(OpenCodeServer, server)
    await asyncio.to_thread(write_chat, _chat_path(room.thread.id), marked(KEPT, SAID))
    moved: ChatSession = await _session_for(opencode, room.own, room.directory, "Talk.", SAID[5:])
    assert (moved.session_id, moved.seen) == ("ses-chat", 4)
    lost: ChatSession = await _session_for(opencode, room.own, room.directory, "Talk.", SAID[:3])
    assert lost == ChatSession(session_id="ses-new-1", seen=0, stopped=False, tainted=True)
