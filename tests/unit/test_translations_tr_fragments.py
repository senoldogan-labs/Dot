"""New Turkish strings live in per-feature JSON fragments, merged into TR in sorted order."""

import json
import runpy
from pathlib import Path

import pytest

_MODULE = runpy.run_path(str(Path(__file__).parents[2] / "ios/Next/scripts/translations_tr.py"))
_load = _MODULE["load_translation_fragments"]


def _write(directory: Path, name: str, entries: dict[str, str]) -> Path:
    path = directory / name
    path.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
    return path


def test_fragments_merge_in_sorted_file_order(tmp_path: Path) -> None:
    _write(tmp_path, "settings.json", {"Settings": "Ayarlar"})
    _write(tmp_path, "chat.json", {"Chat": "Sohbet", "Send": "Gönder"})
    assert _load(tmp_path) == {"Chat": "Sohbet", "Send": "Gönder", "Settings": "Ayarlar"}
    assert list(_load(tmp_path)) == ["Chat", "Send", "Settings"]


def test_the_same_value_in_two_fragments_is_fine(tmp_path: Path) -> None:
    _write(tmp_path, "a.json", {"Save": "Kaydet"})
    _write(tmp_path, "b.json", {"Save": "Kaydet"})
    assert _load(tmp_path) == {"Save": "Kaydet"}


def test_a_conflicting_duplicate_names_both_files(tmp_path: Path) -> None:
    _write(tmp_path, "a.json", {"Save": "Kaydet"})
    _write(tmp_path, "b.json", {"Save": "Sakla"})
    with pytest.raises(ValueError, match=r"a\.json.*b\.json|b\.json.*a\.json"):
        _load(tmp_path)


def test_a_fragment_that_is_not_a_string_table_names_the_file(tmp_path: Path) -> None:
    (tmp_path / "bad.json").write_text('{"Save": 3}', encoding="utf-8")
    with pytest.raises(ValueError, match=r"bad\.json"):
        _load(tmp_path)


def test_a_missing_fragment_folder_merges_nothing(tmp_path: Path) -> None:
    assert _load(tmp_path / "nope") == {}


def test_the_committed_fragments_are_already_in_tr() -> None:
    fragments = Path(__file__).parents[2] / "ios/Next/scripts/translations_tr"
    for key, value in _load(fragments).items():
        assert _MODULE["TR"][key] == value
