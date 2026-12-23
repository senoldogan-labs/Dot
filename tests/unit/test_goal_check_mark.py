"""The goal check's mark is written by the daemon (``store/endings.py``) and read by the iPhone, which shows a
run's answer without the note under it (item 2130). The two copies must be the same words: a change to the daemon's
alone would put the note back under every answer, with no other test failing (item 2130's review)."""

import json
import re
from pathlib import Path

from dotagent.store.endings import GOAL_CHECK_MARK

ROOT: Path = Path(__file__).resolve().parents[2]
_PHONE: Path = ROOT / "ios" / "DotEngine" / "Sources" / "DotEngine" / "Sync" / "MessageActions.swift"


def _literal(path: Path, pattern: str) -> str:
    """The string literal ``pattern`` finds in ``path``, its escapes read as JSON reads them."""
    found: re.Match[str] | None = re.search(pattern, path.read_text(encoding="utf-8"))
    assert found is not None, f"{path} holds no goal check mark"
    words: object = json.loads(f'"{found.group(1)}"')
    assert isinstance(words, str)
    return words


def test_the_phone_reads_the_mark_the_daemon_writes() -> None:
    assert _literal(_PHONE, r'let goalCheckMark: String = "((?:[^"\\]|\\.)*)"') == GOAL_CHECK_MARK
