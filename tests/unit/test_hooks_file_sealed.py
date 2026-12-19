"""The hooks file a removed feature left on disk stays sealed from every run (item 3260): webhook routines are gone,
but an owner's ``hooks.json`` keeps its hook secrets until the owner deletes it, so no run may read or change it or
its lock. Found by the pre-push review of item 3260, which deleted the test that held this seal with the feature."""

from pathlib import Path

import pytest

from dotagent.config import load_default_config
from dotagent.runtime import _guarded_files


def test_the_old_hooks_file_and_its_lock_are_among_what_a_run_may_neither_read_nor_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    guarded = _guarded_files(load_default_config())
    assert tmp_path / "hooks.json" in guarded
    assert tmp_path / "hooks.json.lock" in guarded
