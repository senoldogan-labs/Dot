"""The words a chat's commands name paths with (item 4471): the ones ``shlex.split`` gives, cut without reading a
command a character at a time, and in time that grows with its length alone."""

import shlex
import sys
import time
from datetime import timedelta
from types import FrameType

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from dotagent.previews import paths

# Where words are hard to cut: the blanks a shell parts them at and those only ``str.split`` does, quotations, escapes,
# what looks like a comment, and letters whose lower case is longer than they are.
_PIECES: tuple[str, ...] = (
    "/", "/", "~/a", "$HOME/b", "x=", ">", ";", "#", "***", "\0", "ı", "İ", "ş/ğ", "😀",
    " ", " ", "\t", "\r", "\n", "\v", "\x1c", "\x85", "\u00a0", "\u2003", "'", "'", '"', '"', "\\", "\\",
)  # fmt: skip
_REPEATS: int = 100_000


def _shell_words(command: str) -> list[str]:
    """The words the paths were read from before item 4471."""
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


@settings(max_examples=1_000, deadline=timedelta(seconds=5), derandomize=True, database=None)
@given(st.lists(st.sampled_from(_PIECES) | st.characters(), max_size=24).map("".join))
@example('cat /a/b\' c\'"d e"\\ f \'/g\'/h "/i\\"\\\\\\j"')
@example("grep -c \"it's\" /a # don't /b\npython3 - <<'EOF'\nopen('/c d')\nEOF")
@example("cp /a \\\n  /b\\\n/c '' \"\"/d")
@example('echo \'left open /a "/b c"')
@example('echo "left open \\" /a')
@example("ls /a \\")
def test_a_command_s_words_are_the_ones_shlex_gives(command: str) -> None:
    assert paths.path_words(command) == [word for word in _shell_words(command) if "/" in word]


@pytest.mark.parametrize("piece", ["'", '"', "\\", '"\\', "'\"", '"\\"" ', "a'b\"c\\", "/", " ", "\\\n"])
def test_a_line_made_to_be_slow_is_cut_in_linear_time(piece: str) -> None:
    for end in ("", "'", '"', "\\"):
        started: float = time.process_time()
        paths.path_words(piece * _REPEATS + end)
        assert time.process_time() - started < 1.0, (piece, end)


def test_a_command_is_not_read_a_character_at_a_time() -> None:
    """More than half of what a question about one file name cost in a busy chat went so."""
    command: str = "cd /Users/owner/site && python3 - <<'EOF'\n" + "print('hello')\n" * 1_000 + "EOF"
    calls: int = 0

    def counted(_: FrameType, event: str, __: object) -> None:
        nonlocal calls
        calls += event in ("call", "c_call")

    sys.setprofile(counted)
    try:
        named: tuple[str, ...] = paths.command_paths(command)
    finally:
        sys.setprofile(None)
    assert named == ("/Users/owner/site",)
    assert calls < 100, f"{calls} calls for {len(command)} characters"
