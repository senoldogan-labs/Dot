"""tests/conftest.py's ``--files-from`` (item 2740): a gate shard collects its folder with its listed files alone, and a
list that would run nothing by mistake stops the run instead of passing."""

import os
import subprocess
import sys
from pathlib import Path

_ROOT: Path = Path(__file__).resolve().parents[2]


def _pytest(listed: list[str], tmp_path: Path) -> subprocess.CompletedProcess[str]:
    files: Path = tmp_path / "files.txt"
    files.write_text("".join(f"{name}\n" for name in listed), encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-m", "pytest", "tests/unit", "--files-from", str(files), "-q", "-p", "no:cacheprovider"],
        cwd=_ROOT,
        env={**os.environ, "PYTEST_ADDOPTS": ""},
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def test_a_listed_file_runs_alone_and_a_list_of_nothing_runs_nothing_by_mistake(tmp_path: Path) -> None:
    alone = _pytest(["tests/unit/test_prose_ci.py"], tmp_path)
    assert alone.returncode == 0, alone.stdout + alone.stderr
    assert "passed" in alone.stdout and "test_ui_ci" not in alone.stdout
    # An empty list, a misspelt path, and a file under a folder not given each stop the run (4, a usage error).
    for listed in ([], ["tests/unit/test_no_such_file.py"], ["tests/smoke/test_access.py"]):
        stopped = _pytest(listed, tmp_path)
        assert stopped.returncode == 4, (listed, stopped.stdout + stopped.stderr)
        assert "--files-from" in stopped.stderr, listed
