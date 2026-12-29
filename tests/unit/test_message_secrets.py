"""A secret the owner adds to a message (item 4421): the message carries its name alone, and the chat whose run reads
the message has the value in its commands, for a day. The values are made up; every file is in a home of the test's."""

import json
import time
from pathlib import Path
from typing import Any, cast

import pytest

from dotagent import secrets
from dotagent.agent import held_secrets as held
from dotagent.agent.attachments import (
    StoredAttachment,
    attachment_summary,
    load_attachment,
    message_with_attachments,
    store_attachment,
    store_secret,
)
from dotagent.core.errors import InvalidValueError
from dotagent.core.text import mask_known
from dotagent.runtime import Runtime

VALUE: str = "made-up-token-item-4421"
CHAT: str = "thr_test_4421"
# A message with no picture asks nothing of the runtime.
_NO_RUNTIME: Runtime = cast(Any, None)


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(secrets, "_filled", frozenset())


async def _read(files: list[StoredAttachment], chat: str) -> str:
    return (await message_with_attachments(_NO_RUNTIME, chat, None, "Deploy it.", files, True)).content


async def test_the_run_reads_the_name_and_the_chats_commands_the_value(tmp_path: Path) -> None:
    kept: StoredAttachment = store_secret(tmp_path, "DEPLOY_KEY", f" {VALUE}\n")
    assert load_attachment(tmp_path, kept.id) == kept
    # Until a run reads the message no chat has it, and it is masked already.
    assert held.held_values(CHAT) == {} and held.held_threads() == set()
    assert VALUE not in mask_known(f"printed {VALUE}", secrets.known_secrets(filled=True))
    note: StoredAttachment = store_attachment(tmp_path, "notes.txt", "text/plain", b"Use the blue one.")

    told: str = await _read([kept, note], CHAT)

    assert told.startswith("Deploy it.") and "$DEPLOY_KEY" in told
    assert "attached 1 file(s)" in told and "Use the blue one." in told
    assert held.held_values(CHAT) == {"DEPLOY_KEY": VALUE} and held.held_threads() == {CHAT}
    said: str = told + json.dumps(attachment_summary([kept])) + kept.model_dump_json()
    assert VALUE not in said
    assert not [path for path in (tmp_path / "attachments").rglob("*") if path.is_file() and VALUE in path.read_text()]


async def test_the_same_message_in_another_chat_brings_its_secret_along(tmp_path: Path) -> None:
    kept: StoredAttachment = store_secret(tmp_path, "DEPLOY_KEY", VALUE)
    await _read([kept], CHAT)
    held.forget_thread_secrets(CHAT)
    await _read([kept], "thr_branch_4421")
    assert held.held_values("thr_branch_4421") == {"DEPLOY_KEY": VALUE}


async def test_a_secret_whose_day_has_passed_is_said_to_be_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept: StoredAttachment = store_secret(tmp_path, "DEPLOY_KEY", VALUE)
    later: float = time.time() + held.HOLD_S + 1
    monkeypatch.setattr(held.time, "time", lambda: later)
    told: str = await _read([kept], CHAT)
    assert "$DEPLOY_KEY is no longer held" in told and "read it by that name" not in told
    assert held.held_values(CHAT) == {}


@pytest.mark.parametrize(("name", "value"), [("PATH", VALUE), ("deploy key", VALUE), ("DEPLOY_KEY", "abc")])
def test_a_name_or_a_value_no_card_would_take_leaves_nothing(tmp_path: Path, name: str, value: str) -> None:
    with pytest.raises(InvalidValueError):
        store_secret(tmp_path, name, value)
    assert not (tmp_path / "attachments").exists() and not list(held.held_dir().glob("*.json"))
