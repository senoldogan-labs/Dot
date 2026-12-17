"""Pure helpers of :mod:`dotagent.channels.inbox` (item 3316)."""

import stat
from pathlib import Path

import pytest

from dotagent.agent.attachments import MAX_ATTACHMENT_BYTES, MAX_MEDIA_BYTES
from dotagent.channels import inbox


def _row(
    path: str = "/attachments/photo.jpg",
    name: str = "photo.jpg",
    mime: str = "image/jpeg",
    uti: str = "",
    size: int = 4,
    sticker: bool = False,
) -> inbox.RowFile:
    return inbox.RowFile(path=path, name=name, mime=mime, uti=uti, size=size, sticker=sticker)


def test_byte_limit_respects_kind_and_remaining_room() -> None:
    assert inbox._byte_limit(None, MAX_MEDIA_BYTES) == MAX_ATTACHMENT_BYTES
    assert inbox._byte_limit("video", MAX_MEDIA_BYTES + 10) == MAX_MEDIA_BYTES
    assert inbox._byte_limit("audio", 512) == 512
    assert inbox._byte_limit(None, 512) == 512


def test_stat_unread_checks_regular_file_size_and_download_state() -> None:
    assert inbox._stat_unread(stat.S_IFDIR | 0o755, 100, 100, 1000) == "elsewhere"
    assert inbox._stat_unread(stat.S_IFIFO | 0o644, 100, 100, 1000) == "elsewhere"
    assert inbox._stat_unread(stat.S_IFREG | 0o644, 101, 200, 100) == "too_large"
    assert inbox._stat_unread(stat.S_IFREG | 0o644, 0, 0, 100) == "coming"
    assert inbox._stat_unread(stat.S_IFREG | 0o644, 50, 100, 100) == "coming"
    assert inbox._stat_unread(stat.S_IFREG | 0o644, 100, 100, 100) is None
    assert inbox._stat_unread(stat.S_IFREG | 0o644, 10, 0, 100) is None


def test_needs_drawing_matches_drawn_suffixes_and_other_image_types() -> None:
    assert inbox._needs_drawing(_row(name="IMG_1.HEIC", mime=""))
    assert inbox._needs_drawing(_row(name="scan.TIFF", mime=""))
    assert inbox._needs_drawing(_row(name="icon.bmp", mime="image/bmp"))
    assert not inbox._needs_drawing(_row(name="photo.jpg", mime="image/jpeg"))
    assert not inbox._needs_drawing(_row(name="pic.webp", mime="image/webp"))
    assert not inbox._needs_drawing(_row(name="doc.pdf", mime="application/pdf"))


def test_media_type_keeps_declared_or_derives_from_name() -> None:
    assert inbox._media_type("video", "clip.mov", "video/quicktime") == "video/quicktime"
    assert inbox._media_type("audio", "Audio Message.CAF", "") == "audio/caf"
    assert inbox._media_type("audio", "voice", "") == "audio/unknown"


def test_package_handles_media_drawn_images_and_unreadable_draws(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = b"heic-bytes"
    png = b"\x89PNG-drawn"
    voice = inbox._package(_row(name="voice", mime=""), "voice", "audio", b"abc")
    assert voice == inbox.Incoming("voice", "audio/unknown", b"abc")

    monkeypatch.setattr(inbox, "drawn_by_macos", lambda data: data)
    assert inbox._package(_row(name="IMG.HEIC", mime="image/heic"), "IMG.HEIC", None, raw) == "unreadable"

    monkeypatch.setattr(inbox, "drawn_by_macos", lambda data: png)
    drawn = inbox._package(_row(name="IMG.HEIC", mime="image/heic"), "IMG.HEIC", None, raw)
    assert drawn == inbox.Incoming("IMG.png", "image/png", png)


def test_read_file_rejects_stickers_directories_and_incomplete_files(tmp_path: Path) -> None:
    root = tmp_path / "Attachments"
    root.mkdir()
    folder = root / "subdir"
    folder.mkdir()
    partial = root / "partial.jpg"
    partial.write_bytes(b"123")
    empty = root / "empty.jpg"
    empty.write_bytes(b"")

    assert inbox.read_file(_row(path=str(partial), sticker=True), root, tmp_path, 100) == "unreadable"
    assert inbox.read_file(_row(path=str(folder), name="subdir"), root, tmp_path, 100) == "elsewhere"
    assert inbox.read_file(_row(path=str(partial), name="", size=10), root, tmp_path, 100) == "coming"
    assert inbox.read_file(_row(path=str(empty), name="empty.jpg", size=0), root, tmp_path, 100) == "coming"
    loaded = inbox.read_file(_row(path=str(partial), name="", size=3), root, tmp_path, 100)
    assert loaded == inbox.Incoming("partial.jpg", "image/jpeg", b"123")
