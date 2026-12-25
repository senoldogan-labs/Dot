"""Synchronizing localization inputs must not churn equivalent translator comments."""

import json
import runpy
import subprocess
from pathlib import Path

import pytest

_SYNC = runpy.run_path(str(Path(__file__).parents[2] / "ios/Next/scripts/sync_strings.py"))


def test_catalog_writing_is_stable_without_dropping_translator_context() -> None:
    first = {"strings": {"File": {"comment": "Title\nAction\nTitle", "localizations": {"tr": "Dosya"}}}}
    second = {"strings": {"File": {"comment": "Action\nTitle", "localizations": {"tr": "Dosya"}}}}
    normalized: str = _SYNC["stable_catalog"](first)
    assert normalized == _SYNC["stable_catalog"](second)
    assert normalized == _SYNC["stable_catalog"](json.loads(normalized))
    assert json.loads(normalized)["strings"]["File"] == second["strings"]["File"]


def test_extraction_sorts_only_the_strings_data_of_the_app_and_its_extensions(tmp_path: Path) -> None:
    names = (
        "DotNextShare.build/path with spaces/Z.stringsdata",
        "DotNext.build/B.stringsdata",
        "DotNext.build/A.stringsdata",
        "DotNextLiveActivity.build/C.stringsdata",
        "DotNext.build/ExtractedAppShortcutsMetadata.stringsdata",
        "Unrelated.build/X.stringsdata",
    )
    for name in names:
        path: Path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    assert _SYNC["extracted_files"](tmp_path) == [tmp_path / name for name in sorted(names[:4])]


def test_the_strings_of_a_deleted_file_are_not_read_from_a_kept_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4276: a kept build may hold a record of a file that is gone. Read, it would hide a stale key, or ask for one
    that was rightly taken out."""
    source: Path = tmp_path / "Chat.swift"
    source.touch()
    build: Path = tmp_path / "DotNext.build"
    build.mkdir()
    for name, path in (("Chat", source), ("Deleted", tmp_path / "Deleted.swift")):
        (build / f"{name}.stringsdata").write_text(json.dumps({"source": str(path), "tables": {}, "version": 1}))
    catalog: Path = tmp_path / "Localizable.xcstrings"
    catalog.write_text('{"strings": {}}', encoding="utf-8")
    asked: list[list[object]] = []
    monkeypatch.setattr(subprocess, "run", lambda command, check: asked.append(command))
    assert _SYNC["main"](tmp_path, catalog) == 0
    assert asked == [["xcrun", "xcstringstool", "sync", catalog, "--stringsdata", build / "Chat.stringsdata"]]

    (build / "Chat.stringsdata").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="names no source file"):
        _SYNC["main"](tmp_path, catalog)
