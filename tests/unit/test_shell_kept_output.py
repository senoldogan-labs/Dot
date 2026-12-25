"""Item 4058: a shell command's long output is kept whole (masked) in a workspace file the result names, so the
middle a result cannot hold is read back with ``read_file`` instead of being dropped; a short result is unchanged
and writes no file. The command itself is fed in chunks here, as the managed shell feeds it, so these run anywhere;
one real command runs on macOS, where the managed shell runs."""

import asyncio
import base64
import dataclasses
import errno
import json
import os
import re
import sys
import time
import tracemalloc
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from urllib.parse import quote

import pytest

from dotagent.agent import command_run
from dotagent.agent.held_secrets import save_secret
from dotagent.config import load_default_config
from dotagent.core import held as held_files
from dotagent.core.text import mask_held_at_cut
from dotagent.desktop.remote_hold import RemoteHold
from dotagent.policy.sandbox import NO_SEAL, SwitchedSandbox
from dotagent.policy.types import ActionInfo
from dotagent.tools import shell
from dotagent.tools.base import ToolResult
from dotagent.tools.context import ToolContext
from dotagent.tools.files import _read_blocking
from dotagent.tools.kept_text import kept_note, leading_lines, line_count, trailing_lines, write_kept
from dotagent.tools.mcp_result import _kept_note
from dotagent.tools.owned_shell import Ending
from dotagent.tools.shell import build_shell_tool
from dotagent.tools.third_party import FETCHED_OUTPUT_FOLDER, THIRD_PARTY_FOLDERS, holds_third_party

_BUDGET: int = 12_000
_SECRET: str = "made-up-held-value-4058-abcdef"


def _context(workspace: Path, output_chars: int = _BUDGET) -> ToolContext:
    runtime: Any = SimpleNamespace(
        config=load_default_config(),
        desktop=SimpleNamespace(remote_hold=RemoteHold(lambda *_: False)),
        protected=(),
        dot_paths=(),
        approvals=SimpleNamespace(free=False),
        sandbox=SwitchedSandbox(NO_SEAL, NO_SEAL, True, True, paths_open=NO_SEAL),
        shell_env={"PATH": "/usr/bin:/bin"},
    )
    return ToolContext(
        runtime=runtime,
        browser=cast(Any, None),
        run_id="run_4058",
        agent_id=None,
        thread_id="thr_4058",
        mode="task",
        approvals="yolo",
        questions="leave",
        workspace=workspace,
        gate=cast(Any, None),
        cancel=asyncio.Event(),
        output_chars=output_chars,
        facts=cast(Any, lambda: None),
    )


def _chunks(data: bytes, size: int = 65_536) -> list[bytes]:
    return [data[at : at + size] for at in range(0, len(data), size)]


async def _run(
    monkeypatch: pytest.MonkeyPatch,
    workspace: Path,
    chunks: list[bytes],
    ending: Ending = Ending.EXITED,
    code: int = 0,
    output_chars: int = _BUDGET,
    keep_long_output: bool | None = None,
    fetches: bool = False,
) -> ToolResult:
    async def managed(
        command: tuple[str, ...],
        cwd: Path,
        env: dict[str, str],
        run_id: str,
        timeout_s: float,
        feed: Callable[[bytes], None],
        remote_hold: object,
    ) -> tuple[int, Ending]:
        for chunk in chunks:
            feed(chunk)
        return code, ending

    monkeypatch.setattr(shell, "managed_command", managed)
    # The guard's path reading is macOS's (``O_EVTONLY``); what is under test here is the output, not the guard.
    monkeypatch.setattr(
        shell,
        "classify_shell",
        lambda args, workspace, protected, dot_paths: ActionInfo(
            tool="shell", kind="shell", risk="safe", summary="Run: fixture", target="fixture", flags=()
        ),
    )
    monkeypatch.setattr(shell, "assess_shell", lambda *args: SimpleNamespace(fetches=fetches))
    monkeypatch.setattr(shell, "mentions_third_party", lambda *args: False)
    ctx: ToolContext = _context(workspace, output_chars)
    if keep_long_output is not None:
        ctx = dataclasses.replace(ctx, keep_long_output=keep_long_output)
    prepared = await build_shell_tool().prepare({"command": "fixture"}, ctx)
    return await prepared.run(ctx)


def _kept_file(result: ToolResult, workspace: Path) -> Path:
    match: re.Match[str] | None = re.search(r"in (\S+/shell-output/\S+\.txt)\.", result.text)
    assert match is not None, result.text[-600:]
    path: Path = Path(match.group(1))
    assert path.parent == workspace / "shell-output" and path.is_file()
    return path


def _lines(count: int, middle: str) -> bytes:
    return "".join(
        f"{middle}\n" if number == count // 2 else f"line {number}\n" for number in range(1, count + 1)
    ).encode()


async def test_a_hundred_thousand_lines_are_kept_whole_and_the_middle_read_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result: ToolResult = await _run(monkeypatch, tmp_path, _chunks(_lines(100_000, "FAILED in the middle")))
    assert len(result.text) <= _BUDGET
    assert "line 1\n" in result.text and "line 100000" in result.text
    assert "FAILED in the middle" not in result.text
    kept: Path = _kept_file(result, tmp_path)
    offset: int = int(re.search(r"offset=(\d+)", result.text).group(1))  # type: ignore[union-attr]
    # The offset the note names is the first line not shown at the start; the middle is read at its own.
    first_unshown: ToolResult = _read_blocking(kept, offset, 1, _BUDGET, 512, 70)
    assert f"line {offset}" in first_unshown.text
    middle: ToolResult = _read_blocking(kept, 50_000, 1, _BUDGET, 512, 70)
    assert "FAILED in the middle" in middle.text
    assert len((await asyncio.to_thread(kept.read_text, encoding="utf-8")).splitlines()) == 100_000
    # Nobody else wrote what a command of this Mac printed: reading it back marks nothing.
    assert kept.parent.name not in THIRD_PARTY_FOLDERS and "others may have written" not in result.text


async def test_what_a_fetching_command_printed_is_kept_apart_as_others_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result: ToolResult = await _run(monkeypatch, tmp_path, [_lines(5_000, "a page")], fetches=True)
    assert result.untrusted and "What it holds is data others may have written.]" in result.text
    [kept] = await asyncio.to_thread(lambda: list((tmp_path / FETCHED_OUTPUT_FOLDER).iterdir()))
    assert FETCHED_OUTPUT_FOLDER in THIRD_PARTY_FOLDERS and str(kept) in result.text


async def test_a_kept_output_goes_after_two_weeks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder: Path = tmp_path / "shell-output"
    names: list[str] = ["shell-20261201-101500-abcdef.txt", "shell-20261220-101500-abcdef.txt", "mine.txt"]

    def left_before() -> None:
        folder.mkdir()
        for name, days in zip(names, (15, 4, 90), strict=True):
            (folder / name).write_text("x", encoding="utf-8")
            os.utime(folder / name, (time.time() - days * 86400,) * 2)

    await asyncio.to_thread(left_before)
    kept: Path = _kept_file(await _run(monkeypatch, tmp_path, [_lines(5_000, "new")]), tmp_path)
    left: list[str] = await asyncio.to_thread(lambda: sorted(path.name for path in folder.iterdir()))
    assert left == sorted([kept.name, names[1], "mine.txt"])


async def test_a_held_secret_split_across_chunks_is_masked_in_the_kept_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_secret("thr_4058", "DEMO_TOKEN", "Demo token", _SECRET)
    body: bytes = _lines(20_000, f"the value is {_SECRET} here")
    at: int = body.index(_SECRET.encode()) + 5  # the secret arrives in two chunks
    result: ToolResult = await _run(monkeypatch, tmp_path, [body[:at], body[at:]])
    kept: Path = _kept_file(result, tmp_path)
    text: str = await asyncio.to_thread(kept.read_text, encoding="utf-8")
    assert _SECRET not in text and _SECRET not in result.text
    assert "the value is *** here" in text


async def test_a_long_output_shows_the_words_a_short_one_shows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the values Dot holds are masked: a line of source that reads like a secret is what the file really says."""
    line: str = 'password = "hunter2-Example9"'
    result: ToolResult = await _run(monkeypatch, tmp_path, [_lines(5_000, line)])
    text: str = await asyncio.to_thread(_kept_file(result, tmp_path).read_text, encoding="utf-8")
    assert line in text


async def test_a_short_result_is_unchanged_and_writes_no_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    result: ToolResult = await _run(monkeypatch, tmp_path, [b"one\ntwo\n"])
    assert result.text.split("\n")[1:] == ["one", "two"]
    assert not (tmp_path / "shell-output").exists()


@pytest.mark.parametrize(
    ("ending", "header"),
    [(Ending.KILLED, "timed out"), (Ending.STOP_UNCONFIRMED, "not confirmed gone")],
)
async def test_a_stopped_or_timed_out_command_keeps_what_it_printed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ending: Ending, header: str
) -> None:
    result: ToolResult = await _run(
        monkeypatch, tmp_path, _chunks(_lines(20_000, "printed before the stop")), ending, -9
    )
    assert header in result.text.split("\n")[0] and result.is_error
    kept: Path = _kept_file(result, tmp_path)
    assert "printed before the stop" in await asyncio.to_thread(kept.read_text, encoding="utf-8")


async def test_binary_output_is_kept_as_the_text_it_is_shown_as(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body: bytes = b"".join(b"row %d \xff\xfe\x00 end\n" % number for number in range(20_000))
    result: ToolResult = await _run(monkeypatch, tmp_path, _chunks(body))
    kept: Path = _kept_file(result, tmp_path)
    text: str = await asyncio.to_thread(kept.read_text, encoding="utf-8")
    assert "\0" not in text and "�" in text and "row 19999" in text
    assert len(result.text) <= _BUDGET


async def test_one_line_of_five_megabytes_is_kept_whole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    line: bytes = b"start" + b"x" * 2_500_000 + b"MIDDLE" + b"y" * 2_500_000 + b"end\n"
    result: ToolResult = await _run(monkeypatch, tmp_path, _chunks(line))
    assert len(result.text) <= _BUDGET and "start" in result.text and "end\n[" in result.text
    assert "offset=1" in result.text
    kept: Path = _kept_file(result, tmp_path)
    assert (await asyncio.to_thread(kept.read_bytes)).strip() == line.strip()


async def test_a_link_where_the_folder_goes_is_not_followed_and_the_result_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside: Path = tmp_path / "outside"
    await asyncio.to_thread(outside.mkdir)
    workspace: Path = tmp_path / "workspace"
    await asyncio.to_thread(workspace.mkdir)
    await asyncio.to_thread((workspace / "shell-output").symlink_to, outside)
    result: ToolResult = await _run(monkeypatch, workspace, _chunks(_lines(20_000, "middle")))
    assert await asyncio.to_thread(lambda: list(outside.iterdir())) == []
    assert "could not be kept" in result.text
    assert "line 1\n" in result.text and len(result.text) <= _BUDGET


async def test_output_past_the_cap_says_what_was_dropped_and_does_not_claim_the_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body: bytes = _lines(600_000, "middle")  # about 7 MB of lines, then more past any cap under it
    body += b"z" * (4 * 1024 * 1024) + b"\nlast line\n"
    result: ToolResult = await _run(monkeypatch, tmp_path, _chunks(body))
    kept: Path = _kept_file(result, tmp_path)
    text: str = await asyncio.to_thread(kept.read_text, encoding="utf-8")
    assert "bytes omitted" in text and "bytes omitted" in result.text
    assert "the whole output is in" not in result.text
    assert "line 1\n" in text and text.rstrip().endswith("last line")


@pytest.mark.macos
@pytest.mark.skipif(sys.platform != "darwin", reason="the managed shell records and reads its group on macOS")
async def test_a_real_command_of_a_hundred_thousand_lines(tmp_path: Path) -> None:
    ctx: ToolContext = _context(tmp_path)
    command: str = 'awk \'BEGIN{for(i=1;i<=100000;i++) print (i==50000 ? "FAILED in the middle" : "line " i)}\''
    prepared = await build_shell_tool().prepare({"command": command}, ctx)
    result: ToolResult = await prepared.run(ctx)
    kept: Path = _kept_file(result, tmp_path)
    assert "FAILED in the middle" in _read_blocking(kept, 50_000, 1, _BUDGET, 512, 70).text


@pytest.mark.macos
def test_reading_a_kept_output_back_counts_as_untrusted_only_when_it_was_fetched(tmp_path: Path) -> None:
    assert holds_third_party(tmp_path / FETCHED_OUTPUT_FOLDER / "shell-20261224-101500-abcdef.txt", tmp_path)
    assert not holds_third_party(tmp_path / "shell-output" / "shell-20261224-101500-abcdef.txt", tmp_path)
    assert not holds_third_party(tmp_path / "notes" / "run.md", tmp_path)


def test_one_byte_past_the_cap_evicts_one_byte_of_the_tail_not_the_whole_tail() -> None:
    window = shell.OutputWindow()
    marker = b"MARKER-NEAR-END"
    window.feed(b"a" * (shell._KEEP_BYTES - 1000))
    window.feed(marker + b"b" * (1000 - len(marker)))  # exactly the cap, the marker in its last 192 KiB
    window.feed(b"X")  # one byte past it
    retained = window.retained()
    assert marker.decode() in retained and retained.endswith("X")
    assert window.dropped == shell._KEEP_BYTES - shell._HEAD_BYTES - shell._TAIL_BYTES + 1


def test_the_keep_cap_is_a_parameter_so_a_wait_buffers_only_what_it_always_did() -> None:
    wait = shell.OutputWindow(keep_bytes=256 * 1024)
    wait.feed(b"a" * (300 * 1024))
    assert wait.dropped > 0 and len(wait.render()) <= 256 * 1024 + 40
    kept = shell.OutputWindow()
    kept.feed(b"a" * (300 * 1024))
    assert kept.dropped == 0 and len(kept.retained()) == 300 * 1024


async def test_form_feeds_are_not_lines_and_the_offset_finds_its_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = "".join(f"page {number}\fbreak {number}\n" for number in range(1, 20_001)).encode()
    result: ToolResult = await _run(monkeypatch, tmp_path, _chunks(body))
    assert "in 20000 lines" in result.text
    kept: Path = _kept_file(result, tmp_path)
    offset: int = int(re.search(r"offset=(\d+)", result.text).group(1))  # type: ignore[union-attr]
    assert f"page {offset}\fbreak {offset}" in _read_blocking(kept, offset, 1, _BUDGET, 512, 70).text


def test_lines_are_counted_and_cut_as_read_file_counts_them() -> None:
    body = "a\fb\u2028c\r\nd\re\nf"  # read_file's universal newlines: \r\n, \r and \n only
    assert line_count(body) == 4 and line_count("") == 0 and line_count("a\n") == 1 and line_count("a\n\n") == 2
    assert leading_lines(body, 8) == ("a\fb\u2028c", 1)  # the separators shown are the body's own
    assert trailing_lines(body, 5) == ("e\nf", 2)
    assert "in 4 lines" in kept_note(Path("/w/x.txt"), body, 2, "above", "The output", "the whole output", "Done.")
    assert "in 4 lines" in _kept_note(Path("/w/x.txt"), body, 1)  # an MCP answer's note counts the same way


async def test_crlf_output_is_shown_with_its_own_separators(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    body = "".join(f"line {number}\r\n" for number in range(1, 20_001)).encode()
    result: ToolResult = await _run(monkeypatch, tmp_path, _chunks(body))
    assert "in 20000 lines" in result.text and "line 1\r\nline 2\r\n" in result.text
    kept: Path = _kept_file(result, tmp_path)
    assert b"line 1\r\nline 2\r\n" in await asyncio.to_thread(kept.read_bytes)


@pytest.mark.parametrize("keeps", [True, False])
async def test_a_secret_cut_by_the_over_cap_edges_is_masked_in_file_and_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, keeps: bool
) -> None:
    first = "Qw7zX9kLm2Np5Rs8Tv3Wy6Ab1Cd4Ef7Gh0JkMn4P"
    second = "Zx3Qw9Er8Ty2Ui5Op7As4Df6Gh1Jk3Lz9XcVb5Nm"
    assert len(first) == len(second) == 40
    save_secret("thr_4058", "DEMO_TOKEN_2", "Demo token 2", first)
    save_secret("thr_4058", "DEMO_TOKEN_3", "Demo token 3", second)
    total = shell._KEEP_BYTES + 1024 * 1024
    body = bytearray(b"a" * total)
    body[shell._HEAD_BYTES - 30 : shell._HEAD_BYTES - 30 + 40] = first.encode()  # 30 chars kept at the head's end
    tail_start = total - shell._TAIL_BYTES
    body[tail_start - 10 : tail_start - 10 + 40] = second.encode()  # 30 chars kept at the tail's start
    result: ToolResult = await _run(monkeypatch, tmp_path, _chunks(bytes(body)), keep_long_output=keeps)
    # A run that keeps no file (item 4112) shows the same start and end, and showed both pieces.
    text: str = result.text
    if keeps:
        text = await asyncio.to_thread(_kept_file(result, tmp_path).read_text, encoding="utf-8")
    for fragment in (first[:30], second[-30:]):
        assert fragment not in text and fragment not in result.text
    assert "***\n[..." in text and "...]\n***" in text


def test_a_cut_through_a_letter_leaves_no_piece_of_a_secret(tmp_path: Path) -> None:
    """Item 4112: a letter of two bytes cut in the middle left a sign of its own between the edge and the secret's
    start, which then stood in the result as it was."""
    secret: str = "Geçit-şifresi-4112-ğüvenli"
    head: str = f"start {secret}".encode()[: len("start Geçit-".encode()) + 1].decode(errors="replace")
    tail: str = f"{secret} end".encode()[-len("üvenli end".encode()) - 1 :].decode(errors="replace")
    assert head.endswith("\N{REPLACEMENT CHARACTER}") and tail.startswith("\N{REPLACEMENT CHARACTER}")
    shown: str = shell._long_result("[exit 0]", head, tail, 123, tmp_path, False, 100_000, (secret,), ())
    assert "Geçit" not in shown and "venli" not in shown and shown.count("***") == 2


def test_a_million_blank_lines_are_not_held_to_be_counted() -> None:
    """Item 4112: every line was kept with its places, 1 GB for the 8 MiB an output may have."""
    body: str = "\n" * 1_000_000
    tracemalloc.start()
    try:
        counted: tuple[int, int, int] = (line_count(body), leading_lines(body, 100)[1], trailing_lines(body, 100)[1])
        held: int = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert counted == (1_000_000, 100, 100) and held < 1_000_000, held


def test_a_secret_fragment_at_a_cut_edge_is_masked_in_what_is_shown(tmp_path: Path) -> None:
    secret = "Qw7zX9kLm2Np5Rs8Tv3Wy6Ab1Cd4Ef7Gh0JkMn4P"
    shown = shell._long_result(
        "[exit 0]", f"start {secret[:30]}", f"{secret[-30:]} end", 123, tmp_path, False, 100_000, (secret,), ()
    )
    assert secret[:30] not in shown and secret[-30:] not in shown and shown.count("***") == 2


@pytest.mark.parametrize(
    ("written", "other"),
    [
        # The other secret is the beginning of this one, its end, inside it, and overlapping it at either end:
        # masking the other whole must not break the piece the cut left of this one (item 4235).
        ("Qw7zX9kLm2Np5Rs8Tv3Wy6", "Qw7zX9kL"),
        ("Qw7zX9kLm2Np5Rs8Tv3Wy6", "Rs8Tv3Wy6"),
        ("Qw7zX9kLm2Np5Rs8Tv3Wy6", "9kLm2Np5"),
        ("Zx3QQw7zX9kLm2Np5Rs8Tv3Wy6", "Zx3QQw7zX9kL"),
        ("Qw7zX9kLm2Np5Rs8Tv3Wy6Zx3Q", "Rs8Tv3Wy6Zx3Q"),
    ],
    ids=["beginning", "end", "inside", "overlapping start", "overlapping end"],
)
def test_a_secret_that_shares_a_piece_with_another_is_hidden_whole_at_a_cut(
    tmp_path: Path, written: str, other: str
) -> None:
    secret: str = "Qw7zX9kLm2Np5Rs8Tv3Wy6"
    pieces: list[str] = [value[at : at + 4] for value in (secret, other) for at in range(len(value) - 3)]
    for cut in range(len(written) + 1):
        shown: str = shell._long_result(
            "[exit 0]",
            f"start {written[:cut]}",
            f"{written[cut:]} end",
            123,
            tmp_path,
            False,
            100_000,
            (secret, other),
            (),
        )
        assert [piece for piece in pieces if piece in shown] == [], (cut, shown)


@pytest.mark.parametrize(
    "written",
    [
        lambda secret: base64.b64encode(secret.encode()).decode(),
        lambda secret: base64.urlsafe_b64encode(f"x{secret}".encode()).decode()[2:],
        lambda secret: json.dumps(secret)[1:-1],
        lambda secret: quote(secret, safe=""),
        # Ways no list of forms holds, read back as in the whole: as Go writes JSON, HTML by numbers, every character.
        lambda secret: secret.replace('"', "\\u0022").replace("+", "\\u002b"),
        lambda secret: secret.replace('"', "&#34;").replace("+", "&#x2B;"),
        lambda secret: "".join(f"%{ord(character):02X}" for character in secret),
    ],
    ids=["base64", "base64-inside", "json", "percent", "unicode", "entities", "every character"],
)
def test_an_encoded_secret_cut_at_an_edge_is_masked_as_a_raw_one_is(
    tmp_path: Path, written: Callable[[str], str]
) -> None:
    """Item 4219: only the raw start or end of a secret was looked for at a cut, so all but one character of its
    base64, its JSON or its address form stood in the result."""
    form: str = written('Qw7z"X9kL/m2Np5 Rs8T+v3Wy6Ab1Cd4Ef7Gh0Jk')
    head_part, tail_part = form[:-4], form[4:]  # past the padding base64 ends with
    shown: str = shell._long_result(
        "[exit 0]",
        f"start {head_part}",
        f"{tail_part} end",
        123,
        tmp_path,
        False,
        100_000,
        ('Qw7z"X9kL/m2Np5 Rs8T+v3Wy6Ab1Cd4Ef7Gh0Jk',),
        (),
    )
    assert shown == "[exit 0]\nstart ***\n[... 123 bytes omitted ...]\n*** end"


def test_the_piece_at_a_cut_and_the_masks_of_what_stands_whole_hide_no_less_for_each_other() -> None:
    """The masks and then the piece, and the piece and then the masks: only what both show is shown (item 4235)."""
    assert mask_held_at_cut("a xcodey b", ("code",), (), False) == "a xcodey b"
    # A whole value that a mask made stand there is hidden as before.
    assert mask_held_at_cut("x Ab3dEf7hZx9Qw8Er y", ("Ab3dEf7h", "***Zx9Qw8Er"), (), False) == "x *** y"
    # `%19` is read as an escape until the whole secret beside the piece is masked: the piece is found only then.
    assert mask_held_at_cut("Tn8&#39;Lq2%19Qw7zX9kLm end", ("Hx4Tn8'Lq2%", "19Qw7zX9kLm"), (), True) == "*** end"
    # The masks first: `code12` stands alone, and the piece of the other reached into it. The piece first hides it all.
    assert mask_held_at_cut("x code12abcdefgh", ("code12", "12abcdef", "abcdefghijkl"), (), False) == "x ***"
    # A word beside a mask is the password: only the mask that every result goes under once more finds it, and only the
    # chat's own after that the next one. They are part of both orders, or what is left of it here is found by none.
    assert mask_held_at_cut("a Kod12%21567890-Rt", ("2!567890-Rt9Qw", "Kod12!", "567890"), (), False) == "a ***"
    assert mask_held_at_cut("a K12a%21K12a%21K12a%21-Rt", ("a!K12a!K12a!-Rt9Qw", "K12a!"), (), False) == "a ***"
    parts: tuple[str, ...] = ("Zz9x5-1234-Ko", "Kod12!", "567890", "1234")
    assert mask_held_at_cut("x5-1234-Kod12%21567890 b", parts, (), True) == "*** b"
    # The short value is a word of its own after the `\\n` that the text writes, not once the piece took half of it.
    assert mask_held_at_cut("kLm2" + "\\\\" + "ncode12 end", ("Qw7zX9kLm2" + "\\", "code12"), (), True) == "***n*** end"


@pytest.mark.parametrize("after", [" b", "; path=/", "&next=1", '","b":1'])
@pytest.mark.parametrize(
    "written",
    [
        r"Qw7z\u0026X9kLm2Np5Rs8T",
        "Qw7z&#38;X9kLm2Np5Rs8T",
        "Qw7z%26X9kLm2Np5Rs8T",
        r"Qw7z\ud83d\ude00X9kLm2Np5Rs8T",
        "Qw7z%F0%9F%98%80X9kLm2Np5Rs8T",
    ],
)
def test_an_escape_the_cut_went_through_hides_no_piece_of_a_secret(written: str, after: str) -> None:
    character: str = "\U0001f600" if "d83d" in written or "%F0" in written else "&"
    secrets: tuple[str, ...] = (f"Qw7z{character}X9kLm2Np5Rs8T",)
    for cut in range(4, len(written) - 3):
        head: str = mask_held_at_cut(f"a {written[:cut]}", secrets, (), False)
        tail: str = mask_held_at_cut(f"{written[cut:]}{after}", secrets, (), True)
        assert (head, tail) == ("a ***", f"***{after}"), (written[:cut], written[cut:])


def test_words_that_only_look_like_the_rest_of_an_escape_stay() -> None:
    secrets: tuple[str, ...] = ("Qw7z&X9kLm2Np5Rs8T",)
    for text in ("cafe and more", "beef;", "salt & pepper", "100%", "a\\"):
        assert mask_held_at_cut(text, secrets, (), True) == mask_held_at_cut(text, secrets, (), False) == text


def test_a_write_that_fails_part_way_leaves_no_partial_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_open_new = held_files.open_new

    class PartialThenFull:
        def __init__(self, handle: Any) -> None:
            self.handle = handle

        def __enter__(self) -> "PartialThenFull":
            return self

        def __exit__(self, *args: object) -> bool:
            self.handle.close()
            return False

        def write(self, data: bytes) -> int:
            self.handle.write(data[:10])
            self.handle.flush()
            raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(held_files, "open_new", lambda folder, name: PartialThenFull(real_open_new(folder, name)))
    with pytest.raises(OSError) as raised:
        write_kept(tmp_path, "shell-output", "kept.txt", "y" * 1000)
    assert raised.value.errno == errno.ENOSPC
    assert list((tmp_path / "shell-output").iterdir()) == []
    monkeypatch.undo()
    # A file that was already there is not the failed write's to take away.
    (tmp_path / "shell-output" / "kept.txt").write_text("already here", encoding="utf-8")
    with pytest.raises(FileExistsError):
        write_kept(tmp_path, "shell-output", "kept.txt", "y" * 1000)
    assert (tmp_path / "shell-output" / "kept.txt").read_text(encoding="utf-8") == "already here"


async def test_a_scheduled_command_firing_writes_no_kept_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _context(tmp_path).keep_long_output is True  # a run's shell keeps its long output by default
    result: ToolResult = await _run(monkeypatch, tmp_path, _chunks(_lines(100_000, "middle")), keep_long_output=False)
    assert not (tmp_path / "shell-output").exists()
    assert "bytes omitted" in result.text and "line 1\n" in result.text and "line 100000" in result.text
    agent: Any = SimpleNamespace(
        runtime=SimpleNamespace(
            workspace=tmp_path, browser=None, config=load_default_config(), approvals=SimpleNamespace(free=False)
        ),
        run=SimpleNamespace(
            id="run_4058",
            agent_id=None,
            thread_id="thr_4058",
            mode="task",
            approvals="yolo",
            source="schedule",
            parent_run_id=None,
        ),
        gate=SimpleNamespace(
            checked_text=lambda: "", tainted=lambda: False, ever_tainted=lambda: False, unattended=True
        ),
        cancel=asyncio.Event(),
        spawner=SimpleNamespace(answers_reach_runs=True),
    )
    assert command_run._context(agent).keep_long_output is False
