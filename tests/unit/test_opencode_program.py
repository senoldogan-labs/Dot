"""Which OpenCode Dot uses (item 3949): the configured one when Dot can work with it, else a supported one that is
installed elsewhere (the owner's phone showed "too old" for a configured copy left behind while a good one stood
beside it). The programs are stand-ins in folders of the test's own; the owner's are never looked at."""

from pathlib import Path

import pytest

from dotagent.opencode import server
from dotagent.opencode.server import find_program, resolve_program


def _program(folder: Path, says: str) -> Path:
    folder.mkdir()
    path: Path = folder / "opencode"
    path.write_text(f"#!/bin/sh\necho '{says}'\n", encoding="utf-8")
    path.chmod(0o755)
    return path


@pytest.fixture(autouse=True)
def _alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("DOT_OPENCODE", raising=False)
    monkeypatch.setattr(server, "_PLACES", ())


async def _resolved(configured: str, *folders: Path) -> Path | None:
    return await resolve_program(configured, {"PATH": ":".join(str(one.parent) for one in folders)}, 30.0)


async def test_a_configured_program_dot_cannot_work_with_gives_way_to_a_supported_one(tmp_path: Path) -> None:
    old: Path = _program(tmp_path / "old", "1.19.6")
    mute: Path = _program(tmp_path / "mute", "no version here")
    good: Path = _program(tmp_path / "good", "opencode v2.6.7")
    assert await _resolved(str(old), old, mute, good) == good
    assert await _resolved(str(tmp_path / "gone" / "opencode"), good) == good
    assert await _resolved(str(mute), good) == good


async def test_the_configured_program_is_kept_when_it_works_or_nothing_else_does(tmp_path: Path) -> None:
    good: Path = _program(tmp_path / "good", "2.6.4")
    newer: Path = _program(tmp_path / "newer", "2.7.0")
    old: Path = _program(tmp_path / "old", "1.19.6")
    assert await _resolved(str(good), newer) == good
    assert await _resolved(str(old), old) == old
    assert await _resolved(str(tmp_path / "gone" / "opencode"), old) is None


async def test_the_program_dot_opencode_names_is_kept_as_it_is(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    old: Path = _program(tmp_path / "old", "1.19.6")
    good: Path = _program(tmp_path / "good", "2.6.7")
    monkeypatch.setenv("DOT_OPENCODE", str(old))
    assert await _resolved("opencode", good) == old


def test_a_relative_folder_of_the_path_is_not_looked_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3960: the name was still looked for in relative and empty folders of the PATH, against Dot's own folder."""
    good: Path = _program(tmp_path / "good", "opencode v2.6.7")
    monkeypatch.chdir(_program(tmp_path / "here", "opencode v2.6.7").parent)
    for path in ("../here", "", "."):
        assert find_program("opencode", f"{path}:{good.parent}") == good
