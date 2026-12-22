"""A check's output stays bounded without changing which last line decides its outcome."""

import asyncio
import tracemalloc
from collections.abc import Callable, Iterable
from pathlib import Path

import pytest

from dotagent.core.errors import PrecheckError
from dotagent.desktop.remote_hold import RemoteHold
from dotagent.scheduler import precheck
from dotagent.tools.owned_shell import Ending


async def _check(blocks: Iterable[bytes], patch: pytest.MonkeyPatch, path: Path) -> precheck.CheckVerdict:
    async def command(
        argv: tuple[str, ...],
        cwd: Path,
        env: dict[str, str],
        run_id: str,
        limit: float,
        feed: Callable[[bytes], None],
        hold: RemoteHold,
    ) -> tuple[int, Ending]:
        for block in blocks:
            feed(block)
            await asyncio.sleep(0)
        return 0, Ending.EXITED

    patch.setattr(precheck, "managed_command", command)
    patch.setattr(precheck, "ready_check", lambda name: path / name)
    return await precheck.run_check("fixture", (), path, {}, 30, RemoteHold(lambda *_: False))


async def test_a_long_check_keeps_its_prefix_and_its_final_verdict_in_bounded_memory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    chunk = b"x" * 65536
    blocks = [chunk] * 128 + [b'\n{"wake": false}\r', b"\n", b" " * 65536, b"\n"]
    tracemalloc.start()
    try:
        result = await _check(blocks, monkeypatch, tmp_path)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert result.wake is False
    assert result.output == "x" * 8000 + "\n[cut: the check printed 8388608 characters]"
    assert peak < 4 * 1024 * 1024, f"8 MiB of output took {peak} bytes to process"


async def test_split_unicode_and_crlf_keep_the_same_check_output(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    data = '  Å\r\n🌱\u2028last  \r\n{"wake": true}\n\t'.encode()
    result = await _check((bytes([value]) for value in data), monkeypatch, tmp_path)
    assert (result.wake, result.output) == (True, "Å\n🌱\nlast")


async def test_a_long_invalid_final_line_cannot_be_read_as_a_verdict(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with pytest.raises(PrecheckError, match="last line is not"):
        await _check([b'{"wake": false}\n', b"x" * 65536, b'{"wake": true}\n'], monkeypatch, tmp_path)


async def test_the_total_output_limit_stops_a_check_instead_of_accepting_its_verdict(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(precheck, "_MAX_CHECK_BYTES", 128, raising=False)
    with pytest.raises(PrecheckError, match="output limit") as stopped:
        await _check([b"row 17\n" + b"x" * 121, b'\n{"wake": true}\n'], monkeypatch, tmp_path)
    # What it was printing is said, as of any failed check.
    assert precheck.failure_line(stopped.value).startswith("the check exceeded its output limit: row 17 xxx")


async def test_two_hundred_mib_of_body_keeps_the_complete_last_verdict(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    chunk = b"x" * 65536
    blocks = [chunk] * 3200 + [b'\n{"wake": true}\n']
    result = await _check(iter(blocks), monkeypatch, tmp_path)
    assert (result.wake, result.output) == (True, "x" * 8000 + "\n[cut: the check printed 209715200 characters]")


async def test_the_two_pipes_share_one_hard_limit_and_cancel_the_command(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stopped = asyncio.Event()

    async def command(
        argv: tuple[str, ...],
        cwd: Path,
        env: dict[str, str],
        run_id: str,
        limit: float,
        feed: Callable[[bytes], None],
        hold: RemoteHold,
    ) -> tuple[int, Ending]:
        feed(b" " * 80 + b'{"wake": false}\n')
        try:
            await asyncio.to_thread(Path(argv[3]).write_bytes, b"e" * 40)
            await asyncio.Event().wait()
        finally:
            stopped.set()
        raise AssertionError("an over-limit check must not finish normally")

    monkeypatch.setattr(precheck, "managed_command", command)
    monkeypatch.setattr(precheck, "ready_check", lambda name: tmp_path / name)
    monkeypatch.setattr(precheck, "_MAX_CHECK_BYTES", 128)
    async with asyncio.timeout(3):
        with pytest.raises(PrecheckError, match="output limit"):
            await precheck.run_check("fixture", (), tmp_path, {}, 30, RemoteHold(lambda *_: False))
    assert stopped.is_set()
