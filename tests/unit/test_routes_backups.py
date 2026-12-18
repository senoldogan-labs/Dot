"""``GET /api/system/backups`` (item 3389): the phone reads when the Mac's last copy of the database was made, how
many are kept and each shown copy's name, time and size, newest first and capped, with the recovery directions;
no path, no file contents, and a folder that cannot be read answered typed, not as a 500."""

import asyncio
import calendar
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dotagent.config import StoreConfig
from dotagent.server import routes_backups
from dotagent.server.context import ServerContext
from dotagent.server.routes_backups import SHOWN_MOST, backups_router


def _client(folder: Path) -> TestClient:
    runtime = MagicMock()
    runtime.config.store = StoreConfig(
        retention_days=30,
        backup_every_hours=1,
        backup_dir=str(folder),
        backup_keep_hourly=24,
        backup_keep_days=14,
        min_free_gb=0,
    )
    ctx: ServerContext = ServerContext(
        runtime=runtime,
        manager=MagicMock(),
        scheduler=None,
        token="test-token",
        host="127.0.0.1",
        port=18767,
        started_at=0,
        stopping=asyncio.Event(),
    )
    app: FastAPI = FastAPI()
    app.include_router(backups_router(ctx))
    return TestClient(app)


def _copy(folder: Path, stamp: str, size: int) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"dot-{stamp}.sqlite3.gz").write_bytes(b"x" * size)


def test_no_backup_yet_is_answered_typed_not_as_an_error(tmp_path: Path) -> None:
    folder: Path = tmp_path / "backups"
    answered = _client(folder).get("/api/system/backups")
    assert answered.status_code == 200
    body = answered.json()
    assert body["state"] == "none"
    assert body["last_made_at"] is None
    assert body["kept"] == 0
    assert body["copies"] == []
    assert body["problem"] is None
    assert "dotx service uninstall" in body["recovery"]
    assert "dotx service install" in body["recovery"]
    assert "dot.sqlite3-wal" in body["recovery"] and "dot.sqlite3-shm" in body["recovery"]
    assert str(tmp_path) not in answered.text


def test_copies_are_newest_first_capped_with_name_time_and_size(tmp_path: Path) -> None:
    folder: Path = tmp_path / "backups"
    for hour in range(SHOWN_MOST + 2):
        _copy(folder, f"20261217-{hour:02d}0000", 100 + hour)
    answered = _client(folder).get("/api/system/backups")
    assert answered.status_code == 200
    body = answered.json()
    assert body["state"] == "ok"
    assert body["kept"] == SHOWN_MOST + 2
    assert len(body["copies"]) == SHOWN_MOST
    newest: float = float(calendar.timegm(time.strptime("20261217-110000", "%Y%m%d-%H%M%S")))
    assert body["last_made_at"] == newest
    assert body["copies"][0] == {
        "name": "dot-20261217-110000.sqlite3.gz",
        "made_at": newest,
        "size": 111,
    }
    made: list[float] = [copy["made_at"] for copy in body["copies"]]
    assert made == sorted(made, reverse=True)
    assert body["problem"] is None
    assert str(tmp_path) not in answered.text


def test_one_copy_is_the_last_one_made(tmp_path: Path) -> None:
    folder: Path = tmp_path / "backups"
    _copy(folder, "20261216-093000", 42)
    body = _client(folder).get("/api/system/backups").json()
    assert body["state"] == "ok"
    assert body["kept"] == 1
    assert body["copies"] == [
        {
            "name": "dot-20261216-093000.sqlite3.gz",
            "made_at": float(calendar.timegm(time.strptime("20261216-093000", "%Y%m%d-%H%M%S"))),
            "size": 42,
        }
    ]
    assert body["last_made_at"] == body["copies"][0]["made_at"]


def test_an_unreadable_folder_is_a_typed_reason_not_a_500(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder: Path = tmp_path / "backups"
    folder.mkdir()

    def refused(_folder: Path) -> list:
        raise PermissionError(13, "Operation not permitted", str(folder))

    monkeypatch.setattr(routes_backups, "list_backups", refused)
    answered = _client(folder).get("/api/system/backups")
    assert answered.status_code == 200
    body = answered.json()
    assert body["state"] == "unreadable"
    assert body["last_made_at"] is None
    assert body["kept"] is None
    assert body["copies"] == []
    assert "PermissionError" in body["problem"]
    assert str(tmp_path) not in answered.text


def test_a_backups_path_that_is_a_file_is_typed_not_none(tmp_path: Path) -> None:
    """Item 3440: a regular file where the copies' folder should be answers ``unreadable`` with what is wrong, not
    ``none``; the path itself is never sent to the phone."""
    folder: Path = tmp_path / "backups"
    folder.write_text("not a folder", encoding="utf-8")
    answered = _client(folder).get("/api/system/backups")
    assert answered.status_code == 200
    body = answered.json()
    assert body["state"] == "unreadable"
    assert body["last_made_at"] is None
    assert body["kept"] is None
    assert body["copies"] == []
    assert "not a folder" in body["problem"]
    assert str(tmp_path) not in answered.text
