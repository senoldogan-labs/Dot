"""Item 4128: a wait's and a code run's shortened output keeps no piece of a secret Dot holds. The executor masks
whole values after a tool returns, so a cut inside the tool (a wait's 600 characters, an address check's 200, a code
run's head and tail) must be made on masked text, as a shell command's long output is (items 4058 and 4112). The
values here are made up."""

import asyncio
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from dotagent.codemode.runner import OutputWindow
from dotagent.core.errors import DotError
from dotagent.tools import waits
from dotagent.tools.context import ToolContext
from dotagent.tools.owned_shell import Ending
from dotagent.tools.waits import WaitArgs

_SECRET: str = "Qw7zX9kLm2Np5Rs8Tv3Wy6Ab1Cd4Ef7Gh0JkMn4P"
_OTHER: str = "Zx3Qw9Er8Ty7Ui6Op5As4Df3Gh2Jk1Lz9Xc8Vb7N"


def _no_piece(text: str, secret: str) -> None:
    """No 8 characters of ``secret`` in a row stand in ``text``."""
    pieces: list[str] = [secret[at : at + 8] for at in range(len(secret) - 7)]
    assert [piece for piece in pieces if piece in text] == [], text


def _held(monkeypatch: pytest.MonkeyPatch, module: Any) -> None:
    monkeypatch.setattr(module, "known_secrets", lambda *, filled: (_SECRET, _OTHER), raising=False)
    monkeypatch.setattr(module, "all_held_values", lambda: (), raising=False)


def _context(workspace: Path, web: Any = None) -> ToolContext:
    runtime: Any = SimpleNamespace(
        protected=(),
        dot_paths=(),
        shell_env={},
        desktop=SimpleNamespace(remote_hold=None),
        approvals=SimpleNamespace(free=False),
        sandbox=SimpleNamespace(for_run=lambda *args, **kwargs: SimpleNamespace(commands=())),
        web=web,
    )
    return ToolContext(
        runtime=runtime,
        browser=cast(Any, None),
        run_id="run_4128",
        agent_id=None,
        thread_id="thr_4128",
        mode="task",
        approvals="yolo",
        questions="leave",
        workspace=workspace,
        gate=cast(Any, None),
        cancel=asyncio.Event(),
        output_chars=12_000,
        facts=cast(Any, lambda: None),
    )


async def test_a_waits_command_output_is_masked_before_it_is_cut_to_what_is_seen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The secret lies across the head edge of the 600 characters a wait shows, and ``contains`` names it: the
    check still holds (it looks in the unmasked output), and what is seen holds no piece of it, not the text
    ``contains`` was given either."""
    output: bytes = ("a" * 370 + _SECRET + "b" * 400).encode()
    _held(monkeypatch, waits)
    monkeypatch.setattr(waits, "assess_shell", lambda *args: SimpleNamespace(fetches=False))
    monkeypatch.setattr(waits, "mentions_third_party", lambda *args: False)

    async def managed(argv: Any, cwd: Any, env: Any, run_id: Any, limit: Any, feed: Any, hold: Any) -> Any:
        feed(output)
        return 0, Ending.EXITED

    monkeypatch.setattr(waits, "managed_command", managed)
    check = waits._command_check(
        WaitArgs(command="test -f out.zip", contains=_SECRET), _context(tmp_path), "test -f out.zip"
    )
    held, seen, _untrusted = await check(60.0)
    assert held
    _no_piece(seen, _SECRET)


async def test_an_address_checks_error_is_masked_before_it_is_cut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: str = "a" * 100 + _SECRET + "b" * 100
    _held(monkeypatch, waits)

    async def get(url: str, most: int) -> Any:
        raise DotError(said, {})

    check = waits._url_check(
        WaitArgs(url="https://example.invalid/", contains=_SECRET),
        _context(tmp_path, web=SimpleNamespace(get=get)),
        "https://example.invalid/",
    )
    held, seen, _untrusted = await check(60.0)
    assert not held
    _no_piece(seen, _SECRET)


async def test_a_file_check_answers_with_or_without_the_text_and_echoes_none_of_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Opening a file with no link followed is macOS's; here the plain open stands in, as only the echo is judged.
    monkeypatch.setattr(waits, "_opened", lambda path: os.open(path, os.O_RDONLY))
    monkeypatch.setattr(waits, "holds_third_party", lambda *args: False)
    (tmp_path / "built.txt").write_text(f"done {_SECRET}\n", encoding="utf-8")
    check = waits._file_check(WaitArgs(file="built.txt", contains=_SECRET), _context(tmp_path), tmp_path / "built.txt")
    held, seen, _untrusted = await check(60.0)
    assert (held, seen) == (True, "there, with the text")
    _no_piece(seen, _SECRET)


def test_a_code_runs_head_and_tail_keep_no_piece_of_a_secret_the_cut_divided() -> None:
    """One secret lies across the head's edge, another across the tail's start, and a third whole in the head,
    where the result's own cut would divide it later: what the runner hands on is masked whole and at the edges."""
    window: OutputWindow = OutputWindow(96, 64)
    window.feed((_OTHER + "a" * 16 + _SECRET + "b" * 400 + _SECRET + "c" * 40).encode())
    shown: str = window.render_without((_SECRET, _OTHER), ())
    _no_piece(shown, _SECRET)
    _no_piece(shown, _OTHER)
    assert shown.count("***") == 3, shown


def test_a_code_runs_cut_hides_a_secret_that_shares_a_piece_with_another() -> None:
    """The other secret stands whole inside the piece the cut left of this one at both edges: masking it whole
    first would break each piece and leave the rest of it standing (item 4235)."""
    other: str = _SECRET[4:12]
    window: OutputWindow = OutputWindow(96, 64)
    window.feed(("a" * 80 + _SECRET + "b" * 400 + _SECRET + "c" * 44).encode())
    shown: str = window.render_without((_SECRET, other), ())
    pieces: list[str] = [value[at : at + 4] for value in (_SECRET, other) for at in range(len(value) - 3)]
    assert [piece for piece in pieces if piece in shown] == [], shown
    assert shown.count("***") == 2, shown
    # The tool says the home folder as `~` afterwards: a value that begins with it is found at the cut as it is printed.
    path: str = "~/.ssh/id_7f3a"
    window = OutputWindow(96, 64)
    window.feed(f"{Path.home()}{path[1:]}:Qw7zX9kL".rjust(96).encode() + b"b" * 400)
    shown = window.render_without(("7f3a:Qw7zX9kLm2Np5Rs8", path, "Qw7zX9kL"), ())
    assert "id_" not in shown, shown


async def test_a_waits_window_cut_is_masked_even_when_spaces_make_what_is_seen_short(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Past the window's cap the middle is dropped and a secret can lie across its head edge; stripped of the
    spaces around it, what is seen is short, and the fragment is masked all the same."""
    output: bytes = b" " * (65_536 - 20) + _SECRET.encode() + b" " * 300_000
    _held(monkeypatch, waits)
    monkeypatch.setattr(waits, "assess_shell", lambda *args: SimpleNamespace(fetches=False))
    monkeypatch.setattr(waits, "mentions_third_party", lambda *args: False)

    async def managed(argv: Any, cwd: Any, env: Any, run_id: Any, limit: Any, feed: Any, hold: Any) -> Any:
        feed(output)
        return 0, Ending.EXITED

    monkeypatch.setattr(waits, "managed_command", managed)
    check = waits._command_check(WaitArgs(command="test -f out.zip"), _context(tmp_path), "test -f out.zip")
    _held_flag, seen, _untrusted = await check(60.0)
    _no_piece(seen, _SECRET)


def test_a_code_runs_head_and_tail_are_decoded_together_when_nothing_was_dropped() -> None:
    """Item 4241: the head ended inside a letter of two bytes and the tail began with its rest; decoded apart,
    the value read with two replacement characters and no mask found it, though no byte was dropped."""
    window: OutputWindow = OutputWindow(4, 64)
    window.feed("x Pässword-4235-made-up y".encode())
    assert window.dropped == 0
    assert window.render_without((), ("Pässword-4235-made-up",)) == "x *** y"


def test_a_code_runs_home_value_is_looked_for_written_out_whether_or_not_it_was_cut() -> None:
    """Item 4241: a value beginning ``~/`` was looked for with the home folder written out only past the cut, and
    a card's value not at all; a run that fits the window showed it as printed."""
    path: str = "~/secret-4241-abcdef"
    printed: bytes = f"{Path.home()}/secret-4241-abcdef end".encode()
    for known, held in (((path,), ()), ((), (path,))):
        window: OutputWindow = OutputWindow(96, 64)
        window.feed(printed)
        assert window.render_without(known, held) == "*** end"
    window = OutputWindow(96, 64)
    window.feed(f"{Path.home()}/secret-4241-abcdef".encode() + b"b" * 400)
    assert "secret-4241" not in window.render_without((), (path,))
