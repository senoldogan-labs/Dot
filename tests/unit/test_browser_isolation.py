"""An eval attempt gets its own home and Chrome directory, and the process environment comes back (item 805)."""

from __future__ import annotations

import os
from pathlib import Path

from dotagent.core.paths import browser_app_dir
from dotagent.evals.runner import eval_environment, scratch_home


def test_an_eval_attempt_gets_a_home_and_a_chrome_directory_under_it() -> None:
    before_home: str | None = os.environ.get("DOT_HOME")
    before_chrome: str | None = os.environ.get("DOT_CHROME_DIR")
    copies: Path = browser_app_dir()
    with scratch_home() as home, eval_environment(home, {}):
        assert os.environ["DOT_HOME"] == str(home)
        chrome = Path(os.environ["DOT_CHROME_DIR"])
        assert chrome == home / "chrome"
        assert chrome.parent == home
        assert browser_app_dir() == copies, "macOS reads a copy of its own through, 16 to 20 s for each attempt"
    assert os.environ.get("DOT_HOME") == before_home
    assert os.environ.get("DOT_CHROME_DIR") == before_chrome
    assert browser_app_dir() == copies
