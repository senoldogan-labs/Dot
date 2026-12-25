"""A build kept from another run goes on only when a source it did not change has the time it had then."""

import importlib.util
import os
import shutil
import time
from pathlib import Path
from types import ModuleType

_SCRIPT: Path = Path(__file__).resolve().parents[2] / "scripts" / "settled_times.py"


def _settled_times() -> ModuleType:
    spec = importlib.util.spec_from_file_location("settled_times", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _times(root: Path) -> dict[str, int]:
    return {str(path.relative_to(root)): path.stat().st_mtime_ns for path in [root, *root.rglob("*")]}


def test_two_checkouts_agree_on_every_time_but_those_of_what_changed(tmp_path: Path) -> None:
    script = _settled_times()
    first, second = tmp_path / "first", tmp_path / "second"
    (first / "App").mkdir(parents=True)
    (first / "Icons.xcassets").mkdir()
    (first / "App" / "Chat.swift").write_text("let words = 1\n", encoding="utf-8")
    (first / "App" / "Home.swift").write_text("let words = 2\n", encoding="utf-8")
    (first / "Icons.xcassets" / "a.png").write_bytes(b"\x89PNG")
    shutil.copytree(first, second)
    for number, path in enumerate(second.rglob("*")):  # written at other moments, as a checkout writes them
        os.utime(path, (number, number))
    assert script.settle(first) == script.settle(second) == 3
    assert _times(first) == _times(second)
    assert all(moment < time.time_ns() for moment in _times(first).values())

    # Same length, other words: only this file changed.
    (second / "App" / "Chat.swift").write_text("let words = 9\n", encoding="utf-8")
    # A new picture changes the catalogue that is read whole.
    (second / "Icons.xcassets" / "b.png").write_bytes(b"\x89PNG")
    script.settle(second)
    before, after = _times(first), _times(second)
    assert {name for name in before if before[name] != after[name]} == {"App/Chat.swift", "Icons.xcassets"}
