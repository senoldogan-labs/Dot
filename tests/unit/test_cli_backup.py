"""``dotx backup now`` and ``dotx backup list`` (item 526), on a Dot home of the test's own."""

import gzip
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
import zstandard

from dotagent import cli_backup
from dotagent.cli import build_parser, parse_command
from dotagent.cli_backup import dispatch
from dotagent.cli_commands import BackupListCommand, BackupNowCommand
from dotagent.core.errors import StoreError


def test_the_commands_are_parsed() -> None:
    assert parse_command(build_parser(), ["backup", "now"]) == BackupNowCommand(name="backup-now")
    assert parse_command(build_parser(), ["backup", "list"]) == BackupListCommand(name="backup-list")


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A Dot home of the test's own, with a database in it."""
    home: Path = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("DOT_HOME", str(home))
    connection: sqlite3.Connection = sqlite3.connect(home / "dot.sqlite3")
    try:
        connection.execute("CREATE TABLE notes (body TEXT)")
        connection.executemany("INSERT INTO notes VALUES (?)", [("one",), ("two",), ("note" * 32768,)])
        connection.commit()
    finally:
        connection.close()
    return home


async def test_backup_now_copies_the_database_and_list_lists_it(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert await dispatch(BackupListCommand(name="backup-list")) == 0
    assert f"No copies in {home / 'backups'}." in capsys.readouterr().out
    assert await dispatch(BackupNowCommand(name="backup-now")) == 0
    made: str = capsys.readouterr().out
    assert made.startswith(f"Copied the database to {home / 'backups'}/dot-") and made.rstrip().endswith("MiB).")
    folder = home / "backups"
    legacy = folder / "dot-20200101-000000.sqlite3.gz"
    legacy.write_bytes(gzip.compress((home / "dot.sqlite3").read_bytes()))
    assert await dispatch(BackupListCommand(name="backup-list")) == 0
    listed: str = capsys.readouterr().out
    assert listed.startswith(f"2 copies in {folder}, newest first:")
    assert ".sqlite3.zst" in listed and legacy.name in listed
    for copy in folder.iterdir():
        output = home / f"{copy.suffix[1:]}-restored.sqlite3"
        assert await dispatch(parse_command(build_parser(), ["backup", "unpack", str(copy), str(output)])) == 0
        with closing(sqlite3.connect(output)) as restored:
            assert restored.execute("SELECT body FROM notes ORDER BY rowid").fetchall() == [
                ("one",),
                ("two",),
                ("note" * 32768,),
            ]
        assert output.stat().st_mode & 0o777 == 0o600


async def test_unpacking_never_replaces_a_file_that_is_there(home: Path) -> None:
    copy = home / "whole.sqlite3.zst"
    copy.write_bytes(zstandard.ZstdCompressor(write_checksum=True).compress((home / "dot.sqlite3").read_bytes()))
    kept = home / "kept.sqlite3"
    kept.write_bytes(b"the owner's own")
    with pytest.raises(StoreError, match="already exists"):
        await dispatch(parse_command(build_parser(), ["backup", "unpack", str(copy), str(kept)]))
    assert kept.read_bytes() == b"the owner's own"
    assert not [name for name in os.listdir(home) if name.startswith(".dot-unpack-")]


async def test_a_copy_is_not_unpacked_beside_the_log_of_the_database_it_replaces(home: Path) -> None:
    """SQLite plays a log it finds into the database beside it, so what was written after the copy came back (item
    4289)."""
    database = home / "dot.sqlite3"
    with closing(sqlite3.connect(database)) as writing:
        writing.execute("PRAGMA journal_mode = WAL")
        copy = home / "whole.sqlite3.gz"
        copy.write_bytes(gzip.compress(database.read_bytes()))
        writing.execute("INSERT INTO notes VALUES ('written after the copy')")
        writing.commit()
        log: bytes = (home / "dot.sqlite3-wal").read_bytes()
    database.unlink()
    left = home / "dot.sqlite3-wal"
    left.write_bytes(log)
    command = parse_command(build_parser(), ["backup", "unpack", str(copy), str(database)])
    with pytest.raises(StoreError, match="log is beside the output") as refused:
        await dispatch(command)
    assert str(left) in refused.value.message and not database.exists() and left.read_bytes() == log
    left.rename(home / "aside")
    assert await dispatch(command) == 0
    with closing(sqlite3.connect(database)) as restored:
        assert restored.execute("SELECT count(*) FROM notes").fetchone() == (3,)


async def test_cut_copy_never_publishes_a_database(home: Path) -> None:
    copy = home / "cut.sqlite3.zst"
    copy.write_bytes(zstandard.ZstdCompressor(write_checksum=True).compress((home / "dot.sqlite3").read_bytes())[:-1])
    output = home / "unpacked.sqlite3"
    command = parse_command(build_parser(), ["backup", "unpack", str(copy), str(output)])
    with pytest.raises(StoreError, match="incomplete"):
        await dispatch(command)
    assert not output.exists()


async def test_a_folder_that_cannot_be_written_ends_with_dot_s_error(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(database: Path, folder: Path, partial: Path, now: float) -> None:
        raise PermissionError(13, "Operation not permitted", str(folder))

    monkeypatch.setattr(cli_backup, "make_backup", refused)
    with pytest.raises(StoreError, match="could not be made or listed") as failed:
        await dispatch(BackupNowCommand(name="backup-now"))
    assert failed.value.context["error_type"] == "PermissionError"
