"""Screenshot files follow the chats that own them; what nothing names any more is found and removed on request, and the
pages a delete frees go back to the disk once the file is compacted."""

import asyncio
import base64
import os
import sqlite3
import time
import tracemalloc
from collections.abc import Sequence
from pathlib import Path

import aiosqlite
import pytest
from structlog.testing import capture_logs

from dotagent.agent.compact import drop_old_images
from dotagent.core.errors import NotFoundError, RunConflict, StoreError
from dotagent.llm.types import ImageData, Message, user_message
from dotagent.store import db
from dotagent.store.db import Store, image_file_name
from dotagent.store.models import RunRecord, ThreadRecord


def _image(seed: bytes) -> ImageData:
    return ImageData(media_type="image/png", data_b64=base64.b64encode(seed).decode("ascii"))


def _names(folder: Path) -> set[str]:
    return {path.name for path in folder.iterdir()}


def _free_pages(database: Path) -> int:
    connection: sqlite3.Connection = sqlite3.connect(database)
    try:
        row: tuple[int] = connection.execute("PRAGMA freelist_count").fetchone()
        return int(row[0])
    finally:
        connection.close()


def _age(folder: Path, seconds: float) -> None:
    """Make every file in ``folder`` look as if it was last saved ``seconds`` ago."""
    then: float = time.time() - seconds
    for path in folder.iterdir():
        os.utime(path, (then, then))


async def test_deleting_a_thread_removes_its_screenshots_but_keeps_shared_ones(tmp_path: Path) -> None:
    images: Path = tmp_path / "images"
    store: Store = await Store.open(tmp_path / "dot.db", images)
    try:
        first: ThreadRecord = await store.create_thread("first", "test")
        second: ThreadRecord = await store.create_thread("second", "test")
        own, shared, from_event = _image(b"only the first"), _image(b"in both"), _image(b"named by an event")
        await store.append_messages(first.id, [user_message("a", (own, shared))])
        await store.append_messages(second.id, [user_message("b", (shared,))])
        run: RunRecord = await store.create_run(
            first.id,
            "goal",
            "task",
            "ollama:x",
            None,
            "test",
            "medium",
            "standard",
            None,
            "ask",
            False,
            None,
            None,
        )
        await store.add_event(run.id, "tool_result", {"images": await store.save_images([from_event])})
        await store.finish_run(run.id, "done", "Done.")
        assert _names(images) == {image_file_name(image) for image in (own, shared, from_event)}
        _age(images, 7200)
        assert await store.delete_threads([first.id]) == [first.id]
        assert _names(images) == {image_file_name(shared)}
    finally:
        await store.close()


async def test_a_screenshot_saved_again_just_now_stays_until_a_sweep_finds_it(tmp_path: Path) -> None:
    images: Path = tmp_path / "images"
    store: Store = await Store.open(tmp_path / "dot.db", images)
    try:
        thread: ThreadRecord = await store.create_thread("a thread", "test")
        seen_twice: ImageData = _image(b"seen twice")
        await store.append_messages(thread.id, [user_message("a", (seen_twice,))])
        _age(images, 7200)
        # A run in another chat takes the same screenshot: the file is the same one, and it is saved again.
        await store.save_images([seen_twice])
        await store.delete_threads([thread.id])
        assert _names(images) == {image_file_name(seen_twice)}
        found: list[Path] = await store.orphan_images(time.time() + 7200, 3600)
        assert [path.name for path in found] == [image_file_name(seen_twice)]
    finally:
        await store.close()


async def test_orphans_are_the_old_files_that_nothing_names(tmp_path: Path) -> None:
    images: Path = tmp_path / "images"
    store: Store = await Store.open(tmp_path / "dot.db", images)
    try:
        thread: ThreadRecord = await store.create_thread("a thread", "test")
        named, stale, fresh = _image(b"named by a message"), _image(b"stale"), _image(b"fresh")
        await store.append_messages(thread.id, [user_message("a", (named,))])
        await store.save_images([stale, fresh])
        now: float = time.time()
        os.utime(images / image_file_name(stale), (now - 7200, now - 7200))
        found: list[Path] = await store.orphan_images(now, 3600)
        assert [path.name for path in found] == [image_file_name(stale)]
        await store.remove_images(found, now - 3600)
        assert _names(images) == {image_file_name(named), image_file_name(fresh)}
    finally:
        await store.close()


async def _run_in(store: Store, thread: ThreadRecord) -> RunRecord:
    return await store.create_run(
        thread.id, "goal", "task", "ollama:x", None, "test", "medium", "standard", None, "ask", False, None, None
    )


async def test_a_sweep_keeps_what_any_stored_text_names_without_holding_the_texts(tmp_path: Path) -> None:
    """Item 4439: ``dotx prune`` held every message and event in memory at once to find the names. Half of these events
    name a screenshot, so neither passing over the others nor reading in parts would do alone."""
    images: Path = tmp_path / "images"
    store: Store = await Store.open(tmp_path / "dot.db", images)
    try:
        thread: ThreadRecord = await store.create_thread("a thread", "test")
        in_message, kept_aside, in_event, orphan = (
            _image(seed) for seed in (b"message", b"aside", b"event", b"orphan")
        )
        # A type without an extension of its own is stored as ``.bin``.
        unknown: ImageData = ImageData(media_type="image/tiff", data_b64=base64.b64encode(b"tiff").decode("ascii"))
        await store.append_messages(thread.id, [user_message("önce", (kept_aside,))])
        run: RunRecord = await _run_in(store, thread)
        await store.replace_messages(thread.id, [user_message("şimdi", (in_message,))])
        await store.save_images([in_event, unknown, orphan])
        other: str = image_file_name(_image(b"a file that is not there"))
        await store._db.executemany(
            "INSERT INTO events(run_id, ts, kind, data) VALUES (?, 0, 'note', ?)",
            [
                (run.id, f'{{"text":"{"x" * 20_000}{number}","file":"{other if number % 2 else ""}"}}')
                for number in range(2000)
            ],
        )
        await store._db.commit()
        await store.add_event(run.id, "note", {"text": f"İşte 📷 “{image_file_name(in_event)}”"})
        await store.add_event(run.id, "tool_result", {"images": [image_file_name(unknown)]})
        _age(images, 7200)
        tracemalloc.start()
        try:
            found: list[Path] = await store.orphan_images(time.time(), 3600)
            peak: int = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        assert [path.name for path in found] == [image_file_name(orphan)]
        assert peak < 8_000_000  # of 40 MB of events, 20 MB of which name a file
    finally:
        await store.close()


async def test_a_sweep_finds_the_files_a_whole_read_of_the_store_finds(tmp_path: Path) -> None:
    """Item 4439: only the texts with an extension of a stored file are read, a part at a time, and what a prune deletes
    is what it deleted when it read every text whole. Names of each extension stand in each of the three places, past
    the first part too, beside names that are cut, joined, in capitals or escaped."""
    images: Path = tmp_path / "images"
    store: Store = await Store.open(tmp_path / "dot.db", images)
    try:
        texts: list[str] = []
        shapes: tuple[str, ...] = ('{{"file":"{0}"}}', "ş{0}", "“{0}”", "{0}x", "a{0}", "/{0}?", "\\n{0}", "{0}\0")
        for number in range(600):
            name: str = f"{number:024x}.{('png', 'jpg', 'webp', 'gif', 'bin', 'PNG', 'txt')[number % 7]}"
            (images / name).write_bytes(b"x")
            # Every third file is named nowhere.
            texts.append("no file" if number % 3 == 0 else shapes[number % len(shapes)].format(name))
        await store._db.executemany(
            "INSERT INTO events(run_id, ts, kind, data) VALUES ('r', 0, 'note', ?)", [(text,) for text in texts[::3]]
        )
        await store._db.executemany(
            "INSERT INTO events(run_id, ts, kind, data) VALUES ('r', 0, 'note', ?)", [(text,) for text in texts[1::3]]
        )
        for table, version, part in (("messages(", "", texts[2::6]), ("message_archive(version, ", "1, ", texts[5::6])):
            await store._db.executemany(
                f"INSERT INTO {table}thread_id, seq, body) VALUES ({version}'t', ?, ?)", list(enumerate(part))
            )
        await store._db.commit()
        _age(images, 7200)
        whole: set[str] = db.image_names_in(texts)
        assert await store.referenced_images() == whole
        found: list[Path] = await store.orphan_images(time.time(), 3600)
        files: set[str] = {name for name in _names(images) if db.image_names_in([name])}
        assert 100 < len(whole) < len(files)
        assert {path.name for path in found} == files - whole
    finally:
        await store.close()


async def test_a_sweep_stopped_part_way_leaves_the_store_free(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 4439: the sweep's question stays open between its parts, and an open one refuses ``VACUUM`` and holds the
    write lock."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        await store._db.executemany(
            "INSERT INTO events(run_id, ts, kind, data) VALUES ('r', 0, 'note', ?)", [(".png",)] * 500
        )
        await store._db.commit()

        def stopped(texts: Sequence[str]) -> set[str]:
            raise asyncio.CancelledError

        monkeypatch.setattr(db, "image_names_in", stopped)
        with pytest.raises(asyncio.CancelledError) as raised:
            await store.referenced_images()
        await asyncio.wait_for(store.compact(), 30)
        assert raised.tb is not None  # held until here, and with it a question left open
    finally:
        await store.close()


async def test_compact_gives_free_pages_back_and_later_deletes_keep_doing_so(tmp_path: Path) -> None:
    database: Path = tmp_path / "dot.db"
    store: Store = await Store.open(database, tmp_path / "images")
    try:
        threads: list[ThreadRecord] = [await store.create_thread(f"thread {number}", "test") for number in range(30)]
        for thread in threads:
            await store.append_messages(thread.id, [user_message("x" * 20_000, ())])
        await store.delete_threads([thread.id for thread in threads])
        assert _free_pages(database) > 0
        assert await store.reclaimable_bytes() > 0
        await store.compact()
        assert _free_pages(database) == 0
        assert await store.reclaimable_bytes() == 0
        late: ThreadRecord = await store.create_thread("late", "test")
        await store.append_messages(late.id, [user_message("y" * 200_000, ())])
        await store.delete_threads([late.id])
        assert _free_pages(database) == 0
    finally:
        await store.close()


async def test_a_screenshot_left_cut_short_under_its_name_is_written_again_whole(tmp_path: Path) -> None:
    folder: Path = tmp_path / "screenshots"
    store: Store = await Store.open(tmp_path / "dot.sqlite3", folder)
    try:
        image: ImageData = _image(b"the whole screenshot")
        # What a write stopped part way left under the image's name.
        (folder / image_file_name(image)).write_bytes(b"the whole")
        thread: ThreadRecord = await store.create_thread("t", "test")
        await store.append_messages(thread.id, [user_message("look", (image,))])
        assert (folder / image_file_name(image)).read_bytes() == b"the whole screenshot"
        assert _names(folder) == {image_file_name(image)}
    finally:
        await store.close()


async def test_a_chat_whose_delete_is_refused_keeps_its_screenshots(tmp_path: Path) -> None:
    """Item 183: a delete refused because a run works on the chat (item 179) removes nothing, its files neither."""
    images: Path = tmp_path / "images"
    store: Store = await Store.open(tmp_path / "dot.db", images)
    try:
        thread: ThreadRecord = await store.create_thread("at work", "test")
        await store.append_messages(thread.id, [user_message("a", (_image(b"of a chat at work"),))])
        run: RunRecord = await store.create_run(
            thread.id,
            "goal",
            "task",
            "ollama:x",
            None,
            "test",
            "medium",
            "standard",
            None,
            "ask",
            False,
            None,
            None,
        )
        await store.add_event(run.id, "tool_result", {"images": await store.save_images([_image(b"of its run")])})
        _age(images, 7200)
        kept: set[str] = _names(images)
        with pytest.raises(RunConflict):
            await store.delete_threads([thread.id])
        assert _names(images) == kept
        assert (await store.get_thread(thread.id)).id == thread.id
    finally:
        await store.close()


async def test_a_file_that_cannot_be_removed_after_a_committed_delete_is_logged_not_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    images: Path = tmp_path / "images"
    store: Store = await Store.open(tmp_path / "dot.db", images)
    try:
        thread: ThreadRecord = await store.create_thread("a thread", "test")
        await store.append_messages(thread.id, [user_message("a", (_image(b"stuck"),))])
        _age(images, 7200)

        async def refusing(paths: Sequence[Path], unchanged_since: float) -> None:
            raise StoreError("some screenshot files could not be removed", {"files": ["x.png: Permission denied"]})

        monkeypatch.setattr(store, "remove_images", refusing)
        with capture_logs() as logs:
            assert await store.delete_threads([thread.id]) == [thread.id]
        assert [entry["event"] for entry in logs] == ["screenshot_files_not_removed"]
        assert logs[0]["files"] == ["x.png: Permission denied"]
        with pytest.raises(NotFoundError):
            await store.get_thread(thread.id)
    finally:
        await store.close()


async def test_a_file_an_event_past_the_first_part_names_is_kept_and_a_failed_read_keeps_them_all(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 686: the events are read a part at a time by their id; a file named only by an event of a later part is
    still named. A read that fails leaves every file and is logged: the delete is done."""
    monkeypatch.setattr(db, "_ROWS_PER_READ", 2)
    images: Path = tmp_path / "images"
    store: Store = await Store.open(tmp_path / "dot.db", images)
    try:
        doomed: ThreadRecord = await store.create_thread("doomed", "test")
        kept: ThreadRecord = await store.create_thread("kept", "test")
        own, shared = _image(b"only the doomed chat"), _image(b"named by a late event")
        await store.append_messages(doomed.id, [user_message("a", (own, shared))])
        run: RunRecord = await store.create_run(
            kept.id,
            "goal",
            "task",
            "ollama:x",
            None,
            "test",
            "medium",
            "standard",
            None,
            "ask",
            False,
            None,
            None,
        )
        for number in range(5):
            await store.add_event(run.id, "note", {"text": f"event {number}"})
        await store.add_event(run.id, "tool_result", {"images": [image_file_name(shared)]})
        await store.finish_run(run.id, "done", "Done.")
        _age(images, 7200)
        assert await store.delete_threads([doomed.id]) == [doomed.id]
        assert _names(images) == {image_file_name(shared)}

        again: ThreadRecord = await store.create_thread("again", "test")
        await store.append_messages(again.id, [user_message("b", (_image(b"left after a failed read"),))])
        _age(images, 7200)
        read = store._all

        async def failing(sql: str, params: tuple[object, ...]) -> list[object]:
            if sql.startswith("SELECT body AS text FROM messages"):
                raise sqlite3.OperationalError("database is locked")
            return await read(sql, params)

        monkeypatch.setattr(store, "_all", failing)
        before: set[str] = _names(images)
        with capture_logs() as logs:
            assert await store.delete_threads([again.id]) == [again.id]
        assert "screenshot_files_not_released" in [entry["event"] for entry in logs]
        assert _names(images) == before
    finally:
        await store.close()


async def test_a_delete_reads_out_only_the_texts_that_hold_an_extension_of_the_freed_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4428: releasing one picture read every message and event of the account into Python. Of every kind of file,
    each of the three places is asked for the texts with that extension alone, and the names in them are found; the
    events still come a part at a time, however few of them match, so that no question holds the writers long."""
    monkeypatch.setattr(db, "_ROWS_PER_READ", 2)
    kinds: tuple[str, ...] = ("png", "jpg", "webp", "gif", "bin")
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        named: dict[str, set[str]] = {kind: set() for kind in kinds}
        for at, (table, columns) in enumerate(
            (
                ("events(ts, run_id, kind, data)", "?, 'run', 'note', ?"),
                ("messages(seq, thread_id, body)", "?, 'chat', ?"),
                ("message_archive(seq, thread_id, version, body)", "?, 'chat', 1, ?"),
            )
        ):
            for number, kind in enumerate(kinds):
                name: str = f"{at * 10 + number:024x}.{kind}"
                named[kind].add(name)
                rows = [
                    (number * 3, "plain words"),
                    (number * 3 + 1, f'{{"file":"{name}"}}'),
                    (number * 3 + 2, "a.txt"),
                ]
                await store._db.executemany(f"INSERT INTO {table} VALUES({columns})", rows)
        await store._db.commit()
        read = store._all
        texts: list[str] = []
        parts: list[int] = []

        async def watched(sql: str, params: tuple[object, ...]) -> list[aiosqlite.Row]:
            rows = await read(sql, params)
            texts.extend(str(row["text"]) for row in rows if row["text"] is not None)
            if "FROM events" in sql:
                parts.append(len(rows))
            return rows

        monkeypatch.setattr(store, "_all", watched)
        for asked in (*((kind,) for kind in kinds), ("png", "bin")):
            texts.clear()
            parts.clear()
            wanted: set[str] = {name for kind in asked for name in named[kind]}
            assert await store._named_images(wanted | {f"{'f' * 24}.{asked[0]}"}) == wanted
            assert len(texts) == len(wanted), texts
            assert len(parts) == 9
    finally:
        await store.close()


async def test_a_screenshot_whose_file_is_gone_is_left_out_and_the_chat_reads_back(tmp_path: Path) -> None:
    """Item 824: a folder deleted by mistake took screenshot files on 2026-10-22, and each run of their chats failed on
    "a stored screenshot file is missing". The message is read back without the screenshot, and the log says so."""
    images: Path = tmp_path / "images"
    store: Store = await Store.open(tmp_path / "dot.db", images)
    try:
        thread: ThreadRecord = await store.create_thread("chat", "test")
        gone, kept = _image(b"gone"), _image(b"kept")
        await store.append_messages(thread.id, [user_message("look", (gone, kept))])
        (images / image_file_name(gone)).unlink()
        with capture_logs() as logs:
            # Both kept, so the missing file is read for and said missing, not left out by the limit (item 3651).
            history: list[Message] = await store.load_messages(thread.id, 2)
    finally:
        await store.close()
    assert [message.images for message in history] == [(kept,)]
    # The model is told that a picture was there.
    assert history[0].content == f"look\n{db.MISSING_SCREENSHOT}"
    assert [entry["event"] for entry in logs] == ["screenshot_missing"]


async def test_a_reload_with_a_gone_file_keeps_the_limit_note_last_for_a_later_trim(tmp_path: Path) -> None:
    """Item 3651: a reload that both leaves a screenshot out by the limit and finds another file gone ends with the
    limit's note, so a later live trim merges into it instead of stacking a second one after the missing-file note."""
    images: Path = tmp_path / "images"
    store: Store = await Store.open(tmp_path / "dot.db", images)
    try:
        thread: ThreadRecord = await store.create_thread("chat", "test")
        old, gone, kept = _image(b"old"), _image(b"gone"), _image(b"kept")
        await store.append_messages(thread.id, [user_message("look", (old, gone, kept))])
        (images / image_file_name(gone)).unlink()
        [reloaded] = await store.load_messages(thread.id, 2)
    finally:
        await store.close()
    assert reloaded.images == (kept,)
    assert reloaded.content == (
        f"look\n{db.MISSING_SCREENSHOT}\n[1 screenshot omitted: only the newest screenshots are sent]"
    )
    [again] = drop_old_images([reloaded], 0)
    assert (
        again.content == f"look\n{db.MISSING_SCREENSHOT}\n[2 screenshots omitted: only the newest screenshots are sent]"
    )
