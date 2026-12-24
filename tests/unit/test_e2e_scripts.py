"""The e2e scripts' daemon-side checks (item 4110): a `check` at the end of a pipe runs in a subshell, so
`fail=1` there is lost and a failed check printed FAIL yet the script exited 0. Every script whose check
reads its JSON from a pipe leaves the mark file e2e_chats.sh began (item 3310), read before it exits; and
no e2e script pipes xcodebuild into a filter, which loses its failure the same way. No phone: each
script's own `check` and its own closing lines are run here with JSON that must fail, and must pass."""

import re
import subprocess
from pathlib import Path

import pytest

_SCRIPTS: Path = Path(__file__).resolve().parents[2] / "ios" / "Next" / "scripts"
# The scripts whose check reads the daemon's answer from a pipe (e2e_activity.sh reads a file in this
# shell instead, so its fail=1 counts as it stands).
_PIPED: tuple[str, ...] = ("e2e_bots.sh", "e2e_chat_actions.sh", "e2e_chats.sh", "e2e_settings.sh")


def _run_check(name: str, answer: str) -> subprocess.CompletedProcess[str]:
    """The script's own check function and closing lines, fed `answer` through a pipe as its curl does."""
    text: str = (_SCRIPTS / name).read_text(encoding="utf-8")
    check: re.Match[str] | None = re.search(r"^check\(\) \{\n(?:.*\n)*?\}\n", text, re.MULTILINE)
    assert check is not None, name
    closing: str = "\n".join(
        line for line in text.splitlines() if line.strip().startswith('if [ -e "$t/check-failed" ]')
    )
    closing += "\nexit $fail\n"
    probe: str = (
        "t=$(mktemp -d)\nfail=0\n"
        + check.group(0)
        + f"printf '%s' '{answer}' | check probe 'd[\"x\"] == 2'\n"
        + closing
    )
    return subprocess.run(["sh", "-c", probe], capture_output=True, text=True, check=False, timeout=30)


@pytest.mark.parametrize("name", _PIPED)
def test_a_failed_check_fails_the_script_and_a_passing_one_does_not(name: str) -> None:
    failed = _run_check(name, '{"x": 1}')
    assert failed.returncode != 0, (name, failed.stdout, failed.stderr)
    assert "FAIL  probe" in failed.stderr
    passed = _run_check(name, '{"x": 2}')
    assert passed.returncode == 0, (name, passed.stdout, passed.stderr)
    assert "ok    probe" in passed.stdout


def test_every_piped_check_is_found_and_no_e2e_script_pipes_xcodebuild_into_a_filter() -> None:
    """The list above is every e2e script that pipes into check, so a new one cannot slip past this file;
    and xcodebuild's own failure is never a filter's to lose (its status is kept, as e2e_bots.sh does)."""
    piped: set[str] = {
        path.name for path in _SCRIPTS.glob("e2e_*.sh") if re.search(r"\|\s*check\b", path.read_text(encoding="utf-8"))
    }
    assert piped == set(_PIPED)
    for path in sorted(_SCRIPTS.glob("e2e_*.sh")):
        # A command goes on over its lines that end in a backslash: read as the one line the shell reads.
        for line in path.read_text(encoding="utf-8").replace("\\\n", " ").splitlines():
            assert not re.search(r"(?<![\w/\".-])xcodebuild\s[^|]*\|(?!\|)", line), (path.name, line)
