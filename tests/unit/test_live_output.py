"""Item 4021: a chat that watches a run sees what its command prints while it runs, through the masks a finished result
passes; what cannot be judged yet stays back, and the result the model reads is the same as before."""

import asyncio
import sys
import time
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from dotagent.agent import first_words
from dotagent.agent.first_text import record_first_text
from dotagent.config import load_default_config
from dotagent.desktop.remote_hold import RemoteHold
from dotagent.events import EventBus
from dotagent.policy.sandbox import NO_SEAL, SwitchedSandbox
from dotagent.store.db import Store
from dotagent.store.models import RunRecord
from dotagent.tools import live_output
from dotagent.tools.base import ToolResult
from dotagent.tools.context import ToolContext
from dotagent.tools.live_output import TOOL_OUTPUT_EVENT, LiveOutput, shown_text, telling
from dotagent.tools.shell import build_shell_tool

_BEGIN: str = "-----BEGIN RSA PRIVATE KEY-----\n"
_END: str = "-----END RSA PRIVATE KEY-----\n"
_BODY: str = "MIIEowIBAAKCAQEAx9vF0pTn3hQ2\n"


def _shown(*blocks: str, known: tuple[str, ...] = (), held: tuple[str, ...] = ()) -> str:
    output = LiveOutput()
    for block in blocks:
        output.feed(block.encode())
    return shown_text(output.printed(), known, held)


def _filler(lines: int) -> str:
    return "".join(f"compiled part {number} of the project\n" for number in range(lines))


def test_only_lines_that_ended_are_shown_and_a_rewritten_line_as_it_was_left() -> None:
    assert _shown("one\ntwo\nthr") == "one\ntwo"
    assert _shown("no line end yet") == ""
    assert _shown("start\n10%\r20%\r30%") == "start\n20%"
    assert _shown("a\r\nb\r\n") == "a\nb"
    assert _shown("\x1b[32mok\x1b[0m done\x07\n") == "ok done"


def test_the_end_of_a_long_output_is_shown_from_the_start_of_a_line() -> None:
    lines: list[str] = _shown(_filler(9_000)).split("\n")
    assert lines[-1] == "compiled part 8999 of the project"
    assert len(lines) == 20
    assert all(line.startswith("compiled part ") for line in lines)
    wide: list[str] = _shown("".join(f"{number} {'w' * 400}\n" for number in range(30))).split("\n")
    assert [line.split(" ")[0] for line in wide] == ["24", "25", "26", "27", "28", "29"]
    assert _shown("w" * 5_000 + "\n") == "w" * 2_500


def test_a_line_too_long_to_keep_is_left_out_whole() -> None:
    huge: str = "x" * 40_000
    assert _shown("before\n", huge, huge) == ""
    after: str = _shown("before\n", huge, huge, "xx its end\n", _filler(100))
    assert "its end" not in after
    assert after.endswith("compiled part 99 of the project")


def test_what_a_finished_result_masks_is_masked() -> None:
    assert _shown("API_TOKEN=abcd1234efgh\n") == "API_TOKEN=***"
    assert _shown("value is kiraz-dalinda-42\n", known=("kiraz-dalinda-42",)) == "value is ***"
    assert _shown("glued4711code\n", held=("4711",)) == "glued***code"
    # A colour inside the name or the value: what stands together once the colours are gone is judged again.
    assert _shown("API_TO\x1b[1mKEN=abcd1234efgh\n") == "API_TOKEN=***"
    assert "dalinda" not in _shown("kiraz-\x1b[1mdalinda-42\n", known=("kiraz-dalinda-42",))
    assert "abcd1234efgh" not in _shown("API_TOKEN=\rabcd1234efgh\n")


@pytest.mark.parametrize("between", [0, 300, 3_000])
def test_a_private_key_that_is_still_printed_is_never_shown_however_long_it_is(between: int) -> None:
    body: str = _BODY * between
    printed: str = _shown("before\n", _BEGIN, body, _BODY)
    assert "MII" not in printed
    after: str = _shown("before\n", _BEGIN, body, _BODY, _END, _filler(100))
    assert "MII" not in after
    assert after.endswith("compiled part 99 of the project")


def test_a_private_key_that_begins_in_a_line_too_long_to_keep_is_not_shown() -> None:
    assert "MII" not in _shown("x" * 70_000 + _BEGIN[:20], _BEGIN[20:] + _BODY * 5)
    assert "MII" not in _shown("x" * 70_000 + _BEGIN.strip() + "x" * 70_000, "\n" + _BODY * 5)


def test_a_list_of_secrets_is_held_back_until_it_closes() -> None:
    first: str = "loaded\nAPI_TOKEN = [\n    'zeytin-dali-81',\n"
    assert _shown(first) == "loaded"
    whole: str = _shown(first, "    'q7w8e9r0t1y2',\n]\ndone\n")
    assert "zeytin" not in whole and "q7w8e9" not in whole
    assert whole.endswith("done")
    # A bracket that never closes holds nothing back for good.
    assert _shown("password = f(\n", _filler(100)).endswith("compiled part 99 of the project")


def test_each_line_of_a_known_secret_of_several_lines_is_masked_as_it_comes() -> None:
    secret: str = "ilk satir gizli\nikinci satir gizli\nson"
    assert _shown("ilk satir gizli\n", known=(secret,)) == ""
    assert _shown("ikinci satir gizli\n", held=(secret,)) == "***"
    # The marker of a known key stays a marker: another key under it is still one.
    key: str = _BEGIN + _BODY + _END
    assert "other" not in _shown(_BEGIN, "other0key1body2\n", known=(key,))


@pytest.mark.parametrize(
    ("secret", "printed"),
    [
        ("endpoint: db.internal\npassword:\n  notused-xyz", "password: Zz9OtherSecret77\n"),
        ("Bearer\nfiller-line-1", "got Bearer abcdEFGH1234Zz9OtherSecret77\n"),
        ("admin\nQwerty-Long-Pass-1", "DB_PASSWORD=admin-Zz9OtherSecret77\n"),
        ("password\nsomethinglonger-123", "password=Zz9OtherSecret77\n"),
        ("curl\nsomethinglonger-123", "curl -u bob:Zz9OtherSecret77 https://x\n"),
        ("-----\nsecond-line-xyz", _BEGIN + "Zz9OtherSecret77\n" + _END),
    ],
)
def test_a_line_of_one_secret_does_not_uncover_another(secret: str, printed: str) -> None:
    for blocks in ((printed,), tuple(printed.splitlines(keepends=True))):
        assert "Zz9OtherSecret77" not in _shown(*blocks, known=(secret,))
        assert "Zz9OtherSecret77" not in _shown(*blocks, held=(secret,))


def test_a_secret_of_several_lines_is_held_back_from_its_first_line() -> None:
    # Lines too short to be masked alone, one the finished mask would only half hide, and line ends of two characters.
    for secret in ("ab1\ncd2", "ab1\r\ncd2", "API_TOKEN=abcd1234 and more\nof it"):
        first, end = secret[: secret.index("\n") + 1], secret[secret.index("\n") + 1 :]
        assert _shown("before\nx " + first, held=(secret,)) == "before\nx"
        assert _shown("before\nx " + first, end + " y\n", held=(secret,)) == "before\nx *** y"
        assert _shown("before\nx " + first, "another line\n", held=(secret,)).endswith("another line")


def test_the_first_lines_left_after_a_cut_are_read_and_not_shown() -> None:
    # The list began before what is kept; a progress bar makes the rest one short line, so its values would be near.
    bar: str = "".join(f"{number}%\r" for number in range(12_000))
    shown: str = _shown("API_TOKEN = [\n" + "'zeytin-dali-81',\n" * 300 + bar + "\n")
    assert "zeytin" not in shown


def test_judging_a_full_window_is_quick() -> None:
    output = LiveOutput()
    output.feed(("password = f(a(b[c{ token: x\n" * 3_000).encode())
    started: float = time.process_time()
    shown_text(output.printed(), (), ())
    assert time.process_time() - started < 1.0


@pytest.fixture
async def bus(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[EventBus]:
    (tmp_path / "home").mkdir()
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(live_output, "_EVERY_S", 0.1)
    store = await Store.open(tmp_path / "events.sqlite3", tmp_path / "images")
    try:
        yield EventBus(store)
    finally:
        await store.close()


def _context(tmp_path: Path, bus: EventBus) -> ToolContext:
    runtime: Any = SimpleNamespace(
        bus=bus,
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
        run_id="run_live",
        agent_id=None,
        thread_id="thr_live",
        mode="task",
        approvals="yolo",
        questions="leave",
        workspace=tmp_path,
        gate=cast(Any, None),
        cancel=asyncio.Event(),
        output_chars=20_000,
        facts=cast(Any, lambda: None),
        call_id="call_1",
    )


async def _run(ctx: ToolContext, command: str) -> ToolResult:
    prepared = await build_shell_tool().prepare({"command": command}, ctx)
    return await prepared.run(ctx)


@pytest.mark.macos
@pytest.mark.skipif(sys.platform != "darwin", reason="the managed shell records and reads its group on macOS")
async def test_a_watched_command_is_told_while_it_runs_and_not_after(tmp_path: Path, bus: EventBus) -> None:
    command: str = "echo first; echo API_TOKEN=abcd1234efgh; sleep 0.6; echo second; sleep 0.6"
    async with bus.subscribe_thread("thr_live", {"run_live"}) as feed, bus.subscribe("another") as other:
        result: ToolResult = await _run(_context(tmp_path, bus), command)
        told = feed.waiting()
        await asyncio.sleep(0.3)
        assert feed.waiting() == [] and other.waiting() == []
    texts: list[object] = [event.data["text"] for event in told]
    assert texts[-2:] == ["first\nAPI_TOKEN=***", "first\nAPI_TOKEN=***\nsecond"]
    # A slow Mac may be told of the first line before the second one is written (item 4162).
    assert texts[:-2] in ([], ["first"])
    assert all(event.data.keys() == {"call_id", "text"} and event.data["call_id"] == "call_1" for event in told)
    assert all(event.kind == TOOL_OUTPUT_EVENT and event.id == 0 for event in told)
    # The result is the command's own, unmasked here: the executor masks it as before.
    assert result.text.split("\n")[1:] == ["first", "API_TOKEN=abcd1234efgh", "second"]


async def test_waiting_for_the_first_words_is_not_watching(bus: EventBus, monkeypatch: pytest.MonkeyPatch) -> None:
    async def no_line(*_: object) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(first_words, "_spoken_line", no_line)
    run: RunRecord = RunRecord.model_construct(id="run_live", created_at=0.0, model="scripted", source="ui")
    runtime: Any = SimpleNamespace(bus=bus, main_model=SimpleNamespace(current=lambda: "scripted"))
    waiting = [
        asyncio.create_task(record_first_text(bus, run)),
        asyncio.create_task(first_words.tell_first_words(runtime, run)),
    ]
    try:
        await asyncio.sleep(0.2)
        assert not any(task.done() for task in waiting) and bus.watched("run_live", "delta")
        assert not bus.watched("run_live", TOOL_OUTPUT_EVENT)
    finally:
        for task in waiting:
            task.cancel()
        await asyncio.wait(waiting)


async def test_text_that_is_held_back_again_is_taken_off_the_screen(
    tmp_path: Path, bus: EventBus, monkeypatch: pytest.MonkeyPatch
) -> None:
    judged = iter(["", "one", "", ""])
    monkeypatch.setattr(live_output, "_judged", lambda _: next(judged, ""))
    output: LiveOutput = LiveOutput()
    async with bus.subscribe("run_live") as feed, telling(_context(tmp_path, bus), output):
        for _ in range(5):
            output.feed(b"more\n")
            await asyncio.sleep(0.12)
        told = feed.waiting()
    assert [event.data["text"] for event in told] == ["one", ""]


async def test_a_stop_that_comes_as_the_command_ends_is_not_lost(tmp_path: Path, bus: EventBus) -> None:
    async def command() -> None:
        async with telling(_context(tmp_path, bus), LiveOutput()):
            await asyncio.sleep(0.01)
            asyncio.get_running_loop().call_soon(work.cancel)

    work = asyncio.create_task(command())
    await asyncio.wait({work})
    assert work.cancelled()


@pytest.mark.macos
@pytest.mark.skipif(sys.platform != "darwin", reason="the managed shell records and reads its group on macOS")
async def test_nothing_is_made_for_nobody_and_a_fault_does_not_end_the_command(
    tmp_path: Path, bus: EventBus, monkeypatch: pytest.MonkeyPatch
) -> None:
    judged: list[int] = []

    def broken(_: object) -> str:
        judged.append(1)
        raise ValueError("fixture fault")

    monkeypatch.setattr(live_output, "_judged", broken)
    unwatched: ToolResult = await _run(_context(tmp_path, bus), "echo one; sleep 0.4; echo two")
    assert judged == []
    async with bus.subscribe("run_live") as feed:
        watched: ToolResult = await _run(_context(tmp_path, bus), "echo one; sleep 0.4; echo two")
        assert feed.waiting() == []
    assert judged == [1]
    assert unwatched.text.split("\n")[1:] == watched.text.split("\n")[1:] == ["one", "two"]
