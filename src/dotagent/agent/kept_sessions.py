"""The sessions other programs' agents work in, one file a chat, go with what the chat loses (item 4287).

A chat's OpenCode and Claude Code sessions are kept outside the store (items 283 and 1013), and a long one's file holds
Dot's note of the chat, its words shortened. A rewind lets both go (item 282), and so does the chat's deletion."""

import asyncio
from pathlib import Path

from dotagent.claude_code.run import forget_chat as forget_claude_chat
from dotagent.core.logs import get_logger
from dotagent.core.paths import claude_code_dir, opencode_dir
from dotagent.opencode.run import forget_chat as forget_opencode_chat
from dotagent.runtime import Runtime

log = get_logger(__name__)


async def forget_sessions(runtime: Runtime, thread_id: str) -> None:
    """Let the sessions of the chat ``thread_id`` go, and the note being written ahead of its next message (item 4275),
    which would else be kept after them."""
    await runtime.notes_ahead.drop(thread_id)
    await asyncio.to_thread(forget_opencode_chat, thread_id)
    await asyncio.to_thread(forget_claude_chat, thread_id)


def _kept_chats() -> set[str]:
    """The chats a session is kept of. Blocking."""
    folders: tuple[Path, Path] = (claude_code_dir() / "chats", opencode_dir() / "chats")
    return {kept.stem for folder in folders for kept in folder.glob("*.json")}


async def forget_gone_chats(runtime: Runtime) -> None:
    """Let the sessions of every chat the store no longer holds go: whatever deleted the chat, its tasks with it, and
    when. One that cannot be removed is logged and tried again by the next deletion or start."""
    kept: set[str] = await asyncio.to_thread(_kept_chats) | runtime.notes_ahead.chats()
    gone: list[str] = await runtime.store.chats_gone(kept)
    for thread_id in gone:
        try:
            await forget_sessions(runtime, thread_id)
        except OSError as error:
            log.warning("chat_session_not_forgotten", thread_id=thread_id, error=str(error))
    if gone:
        log.info("chat_sessions_forgotten", chats=len(gone))
