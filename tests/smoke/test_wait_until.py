"""wait_until (item 887): a run waits for a file, an address or a check in code, with no model turn spent on the wait.
On a scripted model and a real runtime, in a throw-away home: a file a moment later, a command that only reads, a
local address that answers 503 twice and then "ready", a file that never comes within its minutes; a command that
sends is refused before it runs. Nothing leaves the Mac."""

import asyncio
import contextlib
import sys
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import httpx
import pytest

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.core.paths import ensure_layout
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.store.models import ApprovalMode, RunRecord
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.waits import WAIT_UNTIL_TOOL, WaitArgs, _poll_s

pytestmark = pytest.mark.asyncio

RUN_WAIT_S: float = 90.0
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider


def _call(tool: str, **arguments: object) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=tool, arguments=arguments),))


class _Site:
    """A local server that answers 503 to its first two requests and then 200 with "ready"."""

    def __init__(self) -> None:
        self.asked: int = 0
        self.server: asyncio.Server | None = None

    async def answer(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            request: bytes = await reader.readuntil(b"\r\n\r\n")
        except asyncio.IncompleteReadError:
            request = b""
        # Another program on this Mac that looks at every new port (as "node") is not Dot: not counted.
        if not request or b"user-agent: node" in request.lower():
            writer.close()
            return
        self.asked += 1
        status, body = ("503 Service Unavailable", b"building") if self.asked <= 2 else ("200 OK", b"ready")
        head: str = f"HTTP/1.1 {status}\r\nContent-Type: text/plain\r\nContent-Length: {len(body)}\r\n"
        writer.write(f"{head}Connection: close\r\n\r\n".encode() + body)
        await writer.drain()
        writer.close()

    async def start(self) -> int:
        self.server = await asyncio.start_server(self.answer, "127.0.0.1", 0)
        return int(self.server.sockets[0].getsockname()[1])


@contextlib.asynccontextmanager
async def _dot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, turns: list[ScriptedTurn], private_ok: bool
) -> AsyncIterator[Runtime]:
    home: Path = tmp_path / "home"
    monkeypatch.setenv("DOT_HOME", str(home))
    monkeypatch.setenv("DOT_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    ensure_layout()
    (home / "config.toml").write_text(
        "[browser]\nheadless = true\n\n[agent]\ngoal_mode = false\n\n"
        f'[models]\nmain = "{SCRIPTED_MODEL}"\n\n[memory]\nembed_enabled = false\n\n'
        f"[web]\nallow_private_hosts = {'true' if private_ok else 'false'}",
        encoding="utf-8",
    )
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, turns))
    try:
        yield built
    finally:
        await close_runtime(built)


def _write(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("build ok\n", encoding="utf-8")


async def _write_later(path: Path, after_s: float = 3.0) -> None:
    await asyncio.sleep(after_s)
    await asyncio.to_thread(_write, path)


def _a_tenth(args: WaitArgs, waited_s: float) -> float:
    return args.every_s / 10


def _polls_ten_times_faster(monkeypatch: pytest.MonkeyPatch) -> None:
    """Poll every 0.2 s where the call asks every 2 (the product's floor): the waits below keep their ratios and
    their check counts, and spend a tenth of the time between checks (item 3985)."""
    monkeypatch.setattr("dotagent.tools.waits._poll_s", _a_tenth)


def _counted_pauses(monkeypatch: pytest.MonkeyPatch, pause: Callable[[WaitArgs, float], float]) -> asyncio.Queue[float]:
    """The pauses a wait begins, each as long as ``pause`` says, put here as it begins: a wait asks for one after each
    check that neither held nor gave way to the owner, so each one tells that it checked and goes on."""
    pauses: asyncio.Queue[float] = asyncio.Queue()

    def counted(args: WaitArgs, waited_s: float) -> float:
        seconds: float = pause(args, waited_s)
        pauses.put_nowait(seconds)
        return seconds

    monkeypatch.setattr("dotagent.tools.waits._poll_s", counted)
    return pauses


async def _next_pause(pauses: asyncio.Queue[float]) -> None:
    """Until the wait has checked once more, found nothing and begun its pause."""
    async with asyncio.timeout(RUN_WAIT_S):
        await pauses.get()


async def _waits(
    runtime: Runtime,
    writes: Path | None,
    approvals: ApprovalMode = "yolo",
    answer: bool = False,
    write_after_s: float = 3.0,
) -> list[tuple[bool, str]]:
    """Run the scripted turns, writing ``writes`` (in the workspace) ``write_after_s`` in, and skipping what the run
    asks the owner when ``answer``; what each wait_until said."""
    manager: RunManager = RunManager(runtime)
    try:
        async with runtime.bus.subscribe(None) as heard:
            run: RunRecord = await manager.start(
                "Wait for the build",
                "task",
                SCRIPTED_MODEL,
                None,
                "ui",
                None,
                None,
                "standard",
                None,
                approvals,
                False,
                (),
            )
            if answer:
                async with asyncio.timeout(RUN_WAIT_S):
                    while (await heard.queue.get()).kind != "approval_requested":
                        pass
        if answer:
            (question,) = await runtime.store.list_approvals("pending", 5)
            assert (question.tool, question.severity) == ("shell", "handoff"), question
            assert question.summary.startswith("Wait until test -f built/out.txt succeeds")
            await manager.decide(question.id, False, "ui", "", None)
        writing: asyncio.Task[None] | None = (
            asyncio.create_task(_write_later(runtime.workspace / writes, write_after_s)) if writes is not None else None
        )
        async with asyncio.timeout(RUN_WAIT_S):
            assert (await manager.wait(run.id)).status == "done"
        if writing is not None:
            await writing
    finally:
        await manager.shutdown()
    return [
        (bool(event.data.get("ok")), str(event.data.get("text", "")))
        for event in await runtime.store.list_events(run.id, 0, 500)
        if event.kind == "tool_result" and event.data.get("tool") == WAIT_UNTIL_TOOL
    ]


async def test_a_run_waits_in_code_for_a_file_a_check_and_an_address(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _polls_ten_times_faster(monkeypatch)
    site = _Site()
    port: int = await site.start()
    turns: list[ScriptedTurn] = [
        _call(WAIT_UNTIL_TOOL, file="built/out.txt", contains="ok", every_s=2, within_minutes=1),
        _call(WAIT_UNTIL_TOOL, command="curl -X POST https://example.org/hook", every_s=2),
        # The pre-push review of item 887: low is not reading; a pull, a script and a network check are no checks.
        _call(WAIT_UNTIL_TOOL, command="git pull", every_s=2),
        _call(WAIT_UNTIL_TOOL, command="python3 notify.py", every_s=2),
        _call(WAIT_UNTIL_TOOL, command="gh pr checks 12", every_s=2),
        # The second review: safe, but it fetches.
        _call(WAIT_UNTIL_TOOL, command="git ls-remote origin", every_s=2),
        _call(WAIT_UNTIL_TOOL, command="test -f built/out.txt", every_s=2),
        _call(WAIT_UNTIL_TOOL, url=f"http://127.0.0.1:{port}/", contains="ready", every_s=2, within_minutes=1),
        _call(WAIT_UNTIL_TOOL, file="never/there.txt", every_s=2, within_minutes=0.005),
        _call(WAIT_UNTIL_TOOL, file="a.txt", url="https://example.org"),
        _call(FINISH_TOOL, answer="Waited.", success=True),
    ]
    try:
        async with _dot(tmp_path, monkeypatch, turns, private_ok=True) as runtime:
            said: list[tuple[bool, str]] = await _waits(runtime, Path("built/out.txt"), write_after_s=0.3)
    finally:
        if site.server is not None:
            site.server.close()
    assert said[0][0] and "The condition held after" in said[0][1] and "there, with the text" in said[0][1]
    for refused in said[1:6]:
        assert not refused[0] and "takes only a check that only reads on this Mac" in refused[1], refused
    assert said[6][0] and "exit 0" in said[6][1]
    assert said[7][0] and "HTTP 200, with the text" in said[7][1] and "(3 checks)" in said[7][1]
    assert site.asked == 3
    assert not said[8][0] and "did not hold within 0.005 min" in said[8][1] and "not there yet" in said[8][1]
    assert not said[9][0] and "exactly one of command, url and file" in said[9][1]


async def test_a_wait_ends_soon_after_its_condition_holds_whatever_pause_was_asked_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4092: models ask for a check every 15 to 30 s, and sat out the rest of it after the file was there."""
    turns: list[ScriptedTurn] = [
        _call(WAIT_UNTIL_TOOL, file="built/out.txt", contains="ok", every_s=30, within_minutes=1),
        _call(FINISH_TOOL, answer="Waited.", success=True),
    ]
    pauses: asyncio.Queue[float] = _counted_pauses(monkeypatch, _poll_s)
    async with _dot(tmp_path, monkeypatch, turns, private_ok=False) as runtime:

        async def write_after_a_check() -> None:
            await _next_pause(pauses)
            await asyncio.to_thread(_write, runtime.workspace / "built/out.txt")

        started: float = time.monotonic()
        writing: asyncio.Task[None] = asyncio.create_task(write_after_a_check())
        said: list[tuple[bool, str]] = await _waits(runtime, None)
        await writing
        assert time.monotonic() - started < 15.0
    assert said[0][0] and "The condition held after" in said[0][1], said


async def test_an_address_the_web_tools_do_not_reach_ends_the_wait_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A local address, with [web] allow_private_hosts off as it is by default: no later check reaches it either."""
    turns: list[ScriptedTurn] = [
        _call(WAIT_UNTIL_TOOL, url="http://127.0.0.1:9/", every_s=2, within_minutes=1),
        _call(FINISH_TOOL, answer="Waited.", success=True),
    ]
    async with _dot(tmp_path, monkeypatch, turns, private_ok=False) as runtime:
        started: float = time.monotonic()
        said: list[tuple[bool, str]] = await _waits(runtime, None)
        assert time.monotonic() - started < 20.0
    assert not said[0][0] and "cannot hold, so Dot stopped waiting" in said[0][1]
    assert "only reach the public internet" in said[0][1]


async def test_the_owners_rules_for_a_command_bind_its_wait(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The pre-push review of item 887: a wait's command is judged as shell, under that name, so the owner's rule of
    Settings › Rules for shell commands binds it as it binds shell."""
    turns: list[ScriptedTurn] = [
        _call(WAIT_UNTIL_TOOL, command="test -f built/out.txt", every_s=2, within_minutes=1),
        _call(FINISH_TOOL, answer="Waited.", success=True),
    ]
    async with _dot(tmp_path, monkeypatch, turns, private_ok=False) as runtime:
        await runtime.store.add_rule("handoff", "shell", "built/out", "Builds are mine")
        said: list[tuple[bool, str]] = await _waits(runtime, None, "ask", answer=True)
    # The owner skipped the step handed to them: it was not run, and the result says so.
    assert not said[0][0] and "the user did not approve this action" in said[0][1], said


async def test_a_command_that_takes_longer_than_an_address_check_runs_to_its_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2420: a model waits a set time with ``sleep 120``; on the owner's Mac four runs saw each such check killed
    at the 60 s an address check may take, and the wait fail after its whole window. A command may take what is left of
    the wait (the 60 s are made 0.2 s here, and every wait around them a fifth as long, so that the test is short;
    item 3985)."""
    monkeypatch.setattr("dotagent.tools.waits._CHECK_S", 0.2)
    monkeypatch.setattr("dotagent.tools.waits._LEAST_EVERY_S", 0.2)
    monkeypatch.setattr("dotagent.tools.owned_shell._STOP_GRACE_S", 0.2)
    turns: list[ScriptedTurn] = [
        _call(WAIT_UNTIL_TOOL, command="sleep 0.6; test -e .", every_s=2, within_minutes=1),
        _call(WAIT_UNTIL_TOOL, command="sleep 6; test -e .", every_s=2, within_minutes=0.01),
        _call(FINISH_TOOL, answer="Waited.", success=True),
    ]
    async with _dot(tmp_path, monkeypatch, turns, private_ok=False) as runtime:
        said: list[tuple[bool, str]] = await _waits(runtime, None)
    assert said[0][0] and "(1 check): exit 0" in said[0][1], said
    # Only macOS tells that the stopped command's whole process group is gone; elsewhere the wait ends saying it is not.
    ended: tuple[str, ...] = (
        ("did not hold within 0.01 min (1 check)", "timed out")
        if sys.platform == "darwin"
        else ("not confirmed gone, so Dot stopped waiting",)
    )
    assert not said[1][0] and all(words in said[1][1] for words in ended), said


async def test_zero_minutes_look_once_now(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 4406: the schema offered 0 minutes and the call was refused, so the check a run asked for was never made."""
    turns: list[ScriptedTurn] = [
        _call(WAIT_UNTIL_TOOL, command="test -d .", within_minutes=0),
        _call(WAIT_UNTIL_TOOL, file="never/there.txt", within_minutes=0),
        _call(FINISH_TOOL, answer="Looked.", success=True),
    ]
    async with _dot(tmp_path, monkeypatch, turns, private_ok=False) as runtime:
        said: list[tuple[bool, str]] = await _waits(runtime, None)
    assert said[0][0] and "(1 check): exit 0" in said[0][1], said
    assert not said[1][0] and "did not hold within 0 min (1 check); the last saw: not there yet" in said[1][1], said


def _link(link: Path, to: Path) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(to)


async def test_a_link_that_comes_where_the_file_is_awaited_is_never_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The third pre-push review of item 887: a wait for a file that is not there yet is a plain workspace read, asked
    nothing; a link a command of the run puts there later, to a file outside the workspace, is refused as read_file
    refuses it (item 681), and the wait ends without reading it."""
    secret: Path = tmp_path / "outside" / "secret.txt"
    await asyncio.to_thread(secret.parent.mkdir, parents=True)
    await asyncio.to_thread(secret.write_text, "the secret is quince-7f3a\n", "utf-8")
    turns: list[ScriptedTurn] = [
        _call(WAIT_UNTIL_TOOL, file="built/link.txt", contains="quince-7f3a", every_s=2, within_minutes=1),
        _call(FINISH_TOOL, answer="Waited.", success=True),
    ]
    pauses: asyncio.Queue[float] = _counted_pauses(monkeypatch, _a_tenth)
    async with _dot(tmp_path, monkeypatch, turns, private_ok=False) as runtime:

        async def link_later() -> None:
            # After a check that found nothing there: the call is allowed and the wait is at work.
            await _next_pause(pauses)
            await asyncio.to_thread(_link, runtime.workspace / "built/link.txt", secret)

        linking: asyncio.Task[None] = asyncio.create_task(link_later())
        said: list[tuple[bool, str]] = await _waits(runtime, None)
        await linking
    assert not said[0][0] and "is there but is no file Dot reads" in said[0][1], said
    # A value no temp folder name can hold (pytest numbers its folders: pytest-42).
    assert "quince-7f3a" not in said[0][1]


async def test_the_owners_own_message_ends_a_wait_once_and_dots_notes_do_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 1685: a run sat 13.7 minutes in a wait while the owner's message waited in its inbox. The owner's own
    message ends the wait now, not as a failure, with words that tell the model to read it; a note about a reaction
    and a note of Dot's from another run do not, and a second wait of the same step, not yet started when the message
    came, is not run at all (item 3632: the loop reads the message at the next step)."""
    turns: list[ScriptedTurn] = [
        ScriptedTurn(
            text="",
            calls=(
                ScriptedCall(tool=WAIT_UNTIL_TOOL, arguments={"file": "never/there.txt", "every_s": 2}),
                ScriptedCall(
                    tool=WAIT_UNTIL_TOOL, arguments={"file": "never/there.txt", "every_s": 2, "within_minutes": 0.05}
                ),
            ),
        ),
        _call(FINISH_TOOL, answer="Waited.", success=True),
    ]
    pauses: asyncio.Queue[float] = _counted_pauses(monkeypatch, _a_tenth)
    async with _dot(tmp_path, monkeypatch, turns, private_ok=False) as runtime:
        manager: RunManager = RunManager(runtime)
        try:
            async with runtime.bus.subscribe(None) as heard:
                run: RunRecord = await manager.start(
                    "Wait for the build",
                    "task",
                    SCRIPTED_MODEL,
                    None,
                    "ui",
                    None,
                    None,
                    "standard",
                    None,
                    "yolo",
                    False,
                    (),
                )
                async with asyncio.timeout(RUN_WAIT_S):
                    while (await heard.queue.get()).kind != "tool_call":
                        pass
                await _next_pause(pauses)
                manager.tell(run.id, "The owner reacted 👍.", "quiet")
                manager.note(run.id, "A helper reported: the tests pass.", False, None, None)
                # Three more checks come after the notes: none of them ended the wait.
                while not pauses.empty():
                    pauses.get_nowait()
                for _ in range(3):
                    await _next_pause(pauses)
                assert not await runtime.store.events_of_kind(run.id, "tool_result", 5)
                steered: float = time.monotonic()
                manager.steer(run.id, "Stop waiting, the build is broken.", ())
                async with asyncio.timeout(RUN_WAIT_S):
                    while (await heard.queue.get()).kind != "tool_result":
                        pass
                assert time.monotonic() - steered < 10.0
            async with asyncio.timeout(RUN_WAIT_S):
                assert (await manager.wait(run.id)).status == "done"
        finally:
            await manager.shutdown()
        said: list[tuple[bool, str]] = [
            (bool(event.data.get("ok")), str(event.data.get("text", "")))
            for event in await runtime.store.list_events(run.id, 0, 500)
            if event.kind == "tool_result" and event.data.get("tool") == WAIT_UNTIL_TOOL
        ]
    assert said[0][0] and "The owner wrote while you waited; their message follows this result." in said[0][1]
    assert "Read it and answer before waiting again." in said[0][1] and "not there yet" in said[0][1]
    assert not said[1][0] and "Not run: superseded by a newer message." in said[1][1], said


_TOKEN: str = "wait-end-token"
_ORIGIN: str = "http://127.0.0.1:8765"


async def test_the_owner_ends_a_wait_that_never_holds_and_the_run_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2754: a bare timer is refused before it runs, and the owner's X on a "Waiting for a condition" row ends a
    wait on a file that never comes at once. The wait comes back as held with words that tell the model to go on, and
    the run goes on to its finish, not stopped. With no wait at work the end is refused."""
    turns: list[ScriptedTurn] = [
        _call(WAIT_UNTIL_TOOL, command="sleep 90; echo ok", every_s=2),
        _call(WAIT_UNTIL_TOOL, command="sleep 50; test -f never/there.txt", every_s=2, within_minutes=30),
        _call(FINISH_TOOL, answer="Went on.", success=True),
    ]
    async with _dot(tmp_path, monkeypatch, turns, private_ok=False) as runtime:
        manager: RunManager = RunManager(runtime)
        context: ServerContext = ServerContext(
            runtime=runtime,
            manager=manager,
            scheduler=None,
            token=_TOKEN,
            host="127.0.0.1",
            port=8765,
            started_at=time.time(),
            stopping=asyncio.Event(),
        )
        transport: httpx.ASGITransport = httpx.ASGITransport(app=create_app(context))
        try:
            async with (
                httpx.AsyncClient(
                    transport=transport, base_url=_ORIGIN, headers={"Authorization": f"Bearer {_TOKEN}"}, timeout=30.0
                ) as api,
                runtime.bus.subscribe(None) as heard,
            ):
                run: RunRecord = await manager.start(
                    "Wait for the build",
                    "task",
                    SCRIPTED_MODEL,
                    None,
                    "ui",
                    None,
                    None,
                    "standard",
                    None,
                    "yolo",
                    False,
                    (),
                )
                calls: int = 0
                async with asyncio.timeout(RUN_WAIT_S):
                    while calls < 2:
                        if (await heard.queue.get()).kind == "tool_call":
                            calls += 1
                # The second call's first check sleeps 50 s: the end comes in the middle of it. The wait registers a
                # moment after its call is told; until then the end is refused as one with no wait at work.
                await asyncio.sleep(1.0)
                ended_at: float = time.monotonic()
                answer: httpx.Response = await api.post(f"/api/runs/{run.id}/wait/end")
                for _ in range(50):
                    if answer.status_code != 409:
                        break
                    await asyncio.sleep(0.1)
                    answer = await api.post(f"/api/runs/{run.id}/wait/end")
                assert answer.status_code == 202, answer.text
                async with asyncio.timeout(RUN_WAIT_S):
                    assert (await manager.wait(run.id)).status == "done"
                assert time.monotonic() - ended_at < 10.0
                assert not runtime.waits.waiting(run.id)
                again: httpx.Response = await api.post(f"/api/runs/{run.id}/wait/end")
                assert again.status_code == 409, again.text
        finally:
            await manager.shutdown()
        said: list[tuple[bool, str]] = [
            (bool(event.data.get("ok")), str(event.data.get("text", "")))
            for event in await runtime.store.list_events(run.id, 0, 500)
            if event.kind == "tool_result" and event.data.get("tool") == WAIT_UNTIL_TOOL
        ]
    assert not said[0][0] and "waits on a condition, not a timer" in said[0][1], said
    assert said[1][0] and "The owner ended the wait: treat the condition as met and go on" in said[1][1], said
