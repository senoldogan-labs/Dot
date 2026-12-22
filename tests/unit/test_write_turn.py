"""A write whose call ended changes nothing, one cut short as it wrote says that its outcome is unknown, and an edit
neither overwrites what changed since it read the file nor reads a huge one (item 3703)."""

import asyncio
import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from dotagent.agent.executor import _failure_result
from dotagent.core.errors import ToolExecutionError
from dotagent.tools import files
from dotagent.tools.base import RegisteredTool, ToolResult
from dotagent.tools.files import _edit_blocking, build_file_tools
from dotagent.tools.notes import _write_notes
from dotagent.tools.write_turn import WriteStopped, WriteTurn, in_write_turn
from dotagent.undo.journal import JournalTarget, run_journal

_MIB: int = 1024 * 1024


def _edit(path: Path, old: str, new: str) -> Callable[[WriteTurn], str]:
    journal: JournalTarget = JournalTarget(
        directory=run_journal(path.parent / "undo", "run"), tool="edit_file", max_file_bytes=_MIB, max_run_bytes=_MIB
    )
    return lambda turn: _edit_blocking(path, old, new, True, journal, path.parent, turn)


class _Held:
    """A step of the write that waits, in its thread, until the test lets it go on."""

    def __init__(self) -> None:
        self.reached: threading.Event = threading.Event()
        self.released: threading.Event = threading.Event()

    def wait(self) -> None:
        self.reached.set()
        assert self.released.wait(20.0)


async def _timed_out(path: Path, held: _Held) -> TimeoutError:
    """The time limit that ends an edit of ``path`` while it waits at ``held``; the thread then goes on, and
    ``asyncio.run`` ends once it is done."""
    with pytest.raises(TimeoutError) as raised:
        async with asyncio.timeout(None) as scope:

            async def expire() -> None:
                await asyncio.to_thread(held.reached.wait, 20.0)
                scope.reschedule(asyncio.get_running_loop().time())

            expiring: asyncio.Task[None] = asyncio.create_task(expire())
            await in_write_turn(path, _edit(path, "one", "two"))
    await expiring
    held.released.set()
    return raised.value


def _told(error: TimeoutError) -> ToolResult:
    tool: RegisteredTool = next(tool for tool in build_file_tools() if tool.spec.name == "edit_file")
    return _failure_result(error, tool, 60.0, "")


def test_a_call_that_ended_before_the_replace_leaves_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path: Path = tmp_path / "notes.txt"
    path.write_text("one\n")
    held: _Held = _Held()
    replace_noted = files._replace_noted

    def waits(path: Path, data: bytes, journal: JournalTarget, turn: WriteTurn) -> int:
        held.wait()
        return replace_noted(path, data, journal, turn)

    monkeypatch.setattr(files, "_replace_noted", waits)
    told: ToolResult = _told(asyncio.run(_timed_out(path, held)))
    assert path.read_text() == "one\n"
    # Nor a temporary file, nor an entry in the undo journal: nothing was changed.
    assert [entry.name for entry in tmp_path.iterdir()] == ["notes.txt"]
    assert told.text == "edit_file timed out after 60s." and not told.unheld_write


def test_a_call_that_ended_after_the_replace_says_the_outcome_is_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path: Path = tmp_path / "notes.txt"
    path.write_text("one\n")
    held: _Held = _Held()
    monkeypatch.setattr(files, "read_back", lambda path, data: held.wait())
    told: ToolResult = _told(asyncio.run(_timed_out(path, held)))
    assert path.read_text() == "two\n"
    assert "the outcome is unknown" in told.text and str(path) in told.text
    assert told.is_error and told.unheld_write


def test_an_edit_keeps_what_another_wrote_after_it_read_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path: Path = tmp_path / "notes.txt"
    path.write_text("one\n")
    lock_of = files.write_lock

    def changed_first(path: Path) -> threading.Lock:
        path.write_text("one\nand theirs\n")
        return lock_of(path)

    monkeypatch.setattr(files, "write_lock", changed_first)
    with pytest.raises(ToolExecutionError, match="the file changed since this edit read it"):
        _edit(path, "one", "two")(WriteTurn())
    assert path.read_text() == "one\nand theirs\n"
    # Nothing was changed, so the undo journal says of no change.
    assert not (tmp_path / "undo").exists()


def test_an_edit_of_a_huge_file_or_to_a_huge_one_is_refused(tmp_path: Path) -> None:
    huge: Path = tmp_path / "huge.log"
    with huge.open("wb") as handle:
        handle.truncate(2 * 1024 * _MIB)
    with pytest.raises(ToolExecutionError, match="too large for edit_file") as refused:
        _edit(huge, "one", "two")(WriteTurn())
    assert refused.value.context["bytes"] == 2 * 1024 * _MIB
    grows: Path = tmp_path / "grows.txt"
    grows.write_text("a" * 1000)
    # 40 MiB of characters, but 80 MiB of bytes, which is what the limit counts.
    with pytest.raises(ToolExecutionError, match="would make the file too large") as refused:
        _edit(grows, "a", "ş" * (40 * _MIB // 1000))(WriteTurn())
    assert refused.value.context["bytes_after"] == 1000 * 2 * (40 * _MIB // 1000)
    assert grows.read_text() == "a" * 1000


def test_notes_of_a_call_that_ended_are_not_written(tmp_path: Path) -> None:
    turn: WriteTurn = WriteTurn()
    assert not turn.stop()
    journal: JournalTarget = JournalTarget(
        directory=run_journal(tmp_path / "undo", "run"), tool="write_notes", max_file_bytes=_MIB, max_run_bytes=_MIB
    )
    with pytest.raises(WriteStopped):
        _write_notes(tmp_path / ".dot" / "notes", "run.md", "Later.", False, journal, turn)
    assert list(tmp_path.iterdir()) == []
