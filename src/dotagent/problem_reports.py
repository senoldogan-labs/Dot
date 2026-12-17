"""Problem reports from the phone (item 3138): the owner shakes the iPhone, Dot Next takes a picture of the screen, the
owner adds a few words and more pictures, and the report is kept on the Mac.

A report is a folder of its own under ``<dot home>/problem-reports/<id>/``: ``report.json`` (the words, the app and
phone it came from, when, and the pictures' file names) beside the pictures, copied out of the uploads the phone made
first (``POST /api/attachments``), so a report keeps them after the uploads are tidied. Nothing leaves the Mac: the
team reads the folder there. The pictures can show the owner's chats, so they are never sent anywhere by Dot.
"""

import json
import secrets
import shutil
from datetime import datetime
from pathlib import Path

from pydantic import Field

from dotagent.agent.attachments import StoredAttachment, load_attachment
from dotagent.core.errors import InvalidValueError
from dotagent.core.types import FrozenModel

# Screens a report may carry: enough to show a problem over a few screens, small enough to send over a phone's link.
MAX_REPORT_PICTURES: int = 5
MAX_REPORT_CHARS: int = 4000
_META: str = "report.json"


class ReportApp(FrozenModel):
    """The app and phone a report came from, as Dot Next says them."""

    version: str = Field(max_length=40)
    build: str = Field(max_length=40)
    system: str = Field(max_length=40)
    model: str = Field(max_length=60)


class ProblemReportRequest(FrozenModel):
    """``POST /api/reports``: the owner's words, where it happened, the app, and the uploaded pictures in order."""

    text: str = Field(max_length=MAX_REPORT_CHARS)
    screen: str = Field(max_length=200)
    app: ReportApp
    attachment_ids: list[str] = Field(max_length=MAX_REPORT_PICTURES)


class ProblemReport(FrozenModel):
    """A kept report, as ``report.json`` holds it."""

    id: str
    created_at: float
    text: str
    screen: str
    app: ReportApp
    pictures: list[str]


class ProblemReportView(FrozenModel):
    """What the phone is told: the report's id, which the owner can name to the team."""

    id: str
    pictures: int


def report_id(now: datetime, token: str) -> str:
    """``20261217-0412-3fa9``: sortable by time, unique by the random tail (pure)."""
    return f"{now.strftime('%Y%m%d-%H%M')}-{token}"


def picture_name(index: int, stored: StoredAttachment) -> str:
    """``picture-1.jpg``: the report's own name for its ``index``-th picture, with the upload's extension (pure)."""
    extension: str = Path(stored.name).suffix.lower() or ".jpg"
    return f"picture-{index + 1}{extension}"


def check_request(request: ProblemReportRequest) -> None:
    """A report says something: words or at least one picture (pure)."""
    if not request.text.strip() and not request.attachment_ids:
        raise InvalidValueError("a report needs a few words or a picture", {})


def keep_report(folder: Path, workspace: Path, request: ProblemReportRequest, now: datetime) -> ProblemReportView:
    """Write the report under ``folder`` and copy its pictures in. Only images are taken. A report is written whole or
    not at all: it is made in a hidden folder and renamed into place. Blocking file work: call it off the event loop."""
    check_request(request)
    uploads: list[StoredAttachment] = [load_attachment(workspace, upload) for upload in request.attachment_ids]
    for upload in uploads:
        if upload.kind != "image":
            raise InvalidValueError("a report's pictures must be images", {"attachment_id": upload.id})
    identifier: str = report_id(now, secrets.token_hex(2))
    folder.mkdir(parents=True, exist_ok=True)
    staging: Path = folder / f".{identifier}"
    staging.mkdir(mode=0o700)
    names: list[str] = [picture_name(index, upload) for index, upload in enumerate(uploads)]
    report: ProblemReport = ProblemReport(
        id=identifier,
        created_at=now.timestamp(),
        text=request.text.strip(),
        screen=request.screen,
        app=request.app,
        pictures=names,
    )
    try:
        _fill(staging, uploads, report)
    except BaseException:
        shutil.rmtree(staging)
        raise
    staging.rename(folder / identifier)
    return ProblemReportView(id=identifier, pictures=len(names))


def _fill(staging: Path, uploads: list[StoredAttachment], report: ProblemReport) -> None:
    """Copy the pictures and write ``report.json`` into the hidden staging folder."""
    for upload, name in zip(uploads, report.pictures, strict=True):
        shutil.copyfile(upload.path, staging / name)
    (staging / _META).write_text(json.dumps(report.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")
