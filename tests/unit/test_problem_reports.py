"""Problem reports from the phone (item 3138): kept on the Mac in a folder of their own, with copies of the pictures the
phone uploaded first, written whole or not at all."""

import asyncio
import io
import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError

from dotagent.agent.attachments import StoredAttachment, store_attachment
from dotagent.core.errors import InvalidValueError, NotFoundError
from dotagent.problem_reports import (
    MAX_REPORT_PICTURES,
    ProblemReportRequest,
    ProblemReportView,
    ReportApp,
    keep_report,
    report_id,
)
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.phones import PairedPhones


def _png() -> bytes:
    out: io.BytesIO = io.BytesIO()
    Image.new("RGB", (4, 4), (200, 30, 30)).save(out, format="PNG")
    return out.getvalue()


_PNG: bytes = _png()
_APP: ReportApp = ReportApp(version="0.1.0", build="202612170412", system="iOS 27.2", model="iPhone18,2")
_NOW: datetime = datetime(2026, 12, 17, 4, 12, tzinfo=UTC)


def _request(text: str, attachment_ids: list[str]) -> ProblemReportRequest:
    return ProblemReportRequest(text=text, screen="ChatScreen", app=_APP, attachment_ids=attachment_ids)


def _picture(workspace: Path, name: str) -> StoredAttachment:
    return store_attachment(workspace, name, "image/png", _PNG)


def test_a_report_is_kept_with_copies_of_its_pictures_in_order(tmp_path: Path) -> None:
    workspace: Path = tmp_path / "workspace"
    folder: Path = tmp_path / "problem-reports"
    first: StoredAttachment = _picture(workspace, "screen.png")
    second: StoredAttachment = _picture(workspace, "other.png")

    request: ProblemReportRequest = _request("  The chat froze  ", [first.id, second.id])
    kept: ProblemReportView = keep_report(folder, workspace, request, _NOW)

    assert kept.pictures == 2
    assert kept.id.startswith("20261217-0412-")
    report_folder: Path = folder / kept.id
    assert sorted(path.name for path in report_folder.iterdir()) == ["picture-1.png", "picture-2.png", "report.json"]
    assert (report_folder / "picture-1.png").read_bytes() == _PNG
    saved: dict[str, object] = json.loads((report_folder / "report.json").read_text(encoding="utf-8"))
    assert saved["text"] == "The chat froze"
    assert saved["screen"] == "ChatScreen"
    assert saved["pictures"] == ["picture-1.png", "picture-2.png"]
    assert saved["app"] == _APP.model_dump()
    # The upload stays where it was; the report holds its own copy.
    assert Path(first.path).read_bytes() == _PNG


def test_a_report_without_words_or_pictures_is_refused(tmp_path: Path) -> None:
    with pytest.raises(InvalidValueError, match="a few words or a picture"):
        keep_report(tmp_path / "problem-reports", tmp_path / "workspace", _request("   ", []), _NOW)
    assert not (tmp_path / "problem-reports").exists()


def test_a_picture_that_is_no_image_is_refused_and_nothing_is_written(tmp_path: Path) -> None:
    workspace: Path = tmp_path / "workspace"
    folder: Path = tmp_path / "problem-reports"
    picture: StoredAttachment = _picture(workspace, "screen.png")
    text: StoredAttachment = store_attachment(workspace, "notes.txt", "text/plain", b"not a picture")

    with pytest.raises(InvalidValueError, match="must be images"):
        keep_report(folder, workspace, _request("broken", [picture.id, text.id]), _NOW)
    assert not folder.exists() or list(folder.iterdir()) == []


def test_an_unknown_upload_is_refused(tmp_path: Path) -> None:
    with pytest.raises(NotFoundError):
        keep_report(tmp_path / "problem-reports", tmp_path / "workspace", _request("x", ["att_0_00"]), _NOW)


def test_at_most_five_pictures_are_taken() -> None:
    with pytest.raises(ValidationError):
        _request("x", [f"att_{index}_00" for index in range(MAX_REPORT_PICTURES + 1)])


def test_the_id_sorts_by_time() -> None:
    assert report_id(_NOW, "3fa9") == "20261217-0412-3fa9"
    assert report_id(datetime(2026, 12, 17, 4, 13, tzinfo=UTC), "0000") > report_id(_NOW, "ffff")


async def test_a_paired_phone_sends_a_report_through_the_route(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The review of item 3138 asked for the route itself: a paired phone's report is kept (201), a body without the
    app is refused (422), and the report lands in the Dot home's ``problem-reports`` folder."""
    home: Path = tmp_path / "home"
    workspace: Path = tmp_path / "workspace"
    for name, folder in (("DOT_HOME", home), ("DOT_LOG_DIR", tmp_path / "logs"), ("DOT_CHROME_DIR", tmp_path / "c")):
        await asyncio.to_thread(folder.mkdir)
        monkeypatch.setenv(name, str(folder))
    phones: PairedPhones = PairedPhones.load(tmp_path / "phones.json")
    _, key = await phones.pair("Dot Next", 1000)
    runtime = MagicMock()
    runtime.config.server.reach = ()
    runtime.config.server.hook_hosts = ()
    runtime.config.voice.live = False
    runtime.phone = None
    runtime.workspace = workspace
    ctx: ServerContext = ServerContext(
        runtime=runtime,
        manager=MagicMock(),
        scheduler=None,
        token="test-installation-token",
        host="127.0.0.1",
        port=18767,
        started_at=0,
        stopping=asyncio.Event(),
        phones=phones,
    )
    picture: StoredAttachment = _picture(workspace, "screen.png")
    body: dict[str, object] = _request("The chat froze", [picture.id]).model_dump()
    phone: dict[str, str] = {"Authorization": f"Bearer {key}"}

    with TestClient(create_app(ctx), base_url="http://127.0.0.1:18767") as client:
        kept = client.post("/api/reports", json=body, headers=phone)
        refused = client.post("/api/reports", json={"text": "x", "screen": "", "attachment_ids": []}, headers=phone)

    assert kept.status_code == 201, kept.text
    assert kept.json()["pictures"] == 1
    assert (home / "problem-reports" / kept.json()["id"] / "picture-1.png").read_bytes() == _PNG
    assert refused.status_code == 422
