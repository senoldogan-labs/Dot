"""Synchronizing localization inputs must not churn equivalent translator comments."""

import json
import runpy
from pathlib import Path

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
