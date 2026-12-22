"""What a restart of Dot cut off in the chat of a channel is told on the channel once (item 3880), and an answer that
surely did not go is sent again: on a real runtime and run manager with a scripted model, a ``chat.db`` the test writes
and a runner that stands for ``osascript``."""

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import pytest
import pytest_asyncio
from channel_stand_ins import PROVIDER, FakeMacos, Osascript, Replies, finish
from messages_db import MessagesDb

from dotagent.agent.manager import RunManager
from dotagent.channels import router as router_module
from dotagent.channels.handles import STATE_KEY, ImessageState
from dotagent.channels.inbox import Incoming
from dotagent.channels.service import Channels
from dotagent.config import load_config
from dotagent.core.errors import DesktopError
from dotagent.core.retry import RetryPolicy
from dotagent.desktop.script import ScriptLanguage
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.runtime import Runtime, build_runtime, close_runtime

pytestmark = pytest.mark.asyncio(loop_scope="module")

PHONE: str = "+358401234567"
_WAIT_S: float = 30.0
_CUT: str = "Dot restarted and the work was cut off. Messages waiting: 1. Open Dot to continue."
_LOST: str = "A message of yours may not have started before Dot restarted. Send it again if you still want it."


@pytest_asyncio.fixture(loop_scope="module")
async def replies() -> Replies:
    return Replies()


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home: Path = tmp_path / "home"
    home.mkdir()
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n[agent]'
        "\ngoal_mode = false\n"
        "\n[memory]\nembed_enabled = false\n\n[channels]\nimessage = true\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("DOT_HOME", str(home))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    return home


@pytest_asyncio.fixture(loop_scope="module")
async def runtime(home: Path, replies: Replies) -> AsyncIterator[Runtime]:
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(PROVIDER, replies)
    await built.store.kv_set(STATE_KEY, ImessageState(handles=(PHONE,), cursor=0, reply_to=PHONE).model_dump_json())
    try:
        yield built
    finally:
        await close_runtime(built)


class Daemon:
    """One start of Dot, as far as its runs and its channels go."""

    def __init__(self, runtime: Runtime, messages: MessagesDb, home: Path, osascript: Osascript) -> None:
        self.manager: RunManager = RunManager(runtime)
        self.osascript: Osascript = osascript
        self.channels: Channels = Channels(
            runtime,
            self.manager,
            "127.0.0.1",
            8765,
            script=osascript,
            messages_db=messages.path,
            macos=FakeMacos(),
            poll_s=0.05,
            home=home,
            staging=home / "Pictures" / "Dot",
        )

    async def start(self) -> None:
        """In the order the daemon starts (``server.daemon``)."""
        await self.manager.recover()
        await self.manager.resume_safe()
        await self.manager.hold_queues_left_without_a_run()
        await self.channels.start()

    async def stop(self) -> None:
        await self.channels.stop()
        await self.manager.shutdown()

    @property
    def said(self) -> list[str]:
        return [text.lstrip("\u200b") for _, text in self.osascript.sent]


async def _until(condition: Callable[[], bool], what: str) -> None:
    deadline: float = time.monotonic() + _WAIT_S
    while not condition():
        assert time.monotonic() < deadline, f"not in {_WAIT_S:g} s: {what}"
        await asyncio.sleep(0.02)


async def test_work_a_restart_cut_off_with_a_message_waiting_is_told_on_the_channel_once(
    runtime: Runtime, replies: Replies, tmp_path: Path
) -> None:
    messages: MessagesDb = MessagesDb(tmp_path / "chat.db")
    chat: int = messages.chat(PHONE)
    replies.gate = asyncio.Event()
    first: Daemon = Daemon(runtime, messages, tmp_path, Osascript())
    await first.start()
    messages.message(chat, "find me ten leads", at=time.time())
    await _until(lambda: replies.asked == 1, "the run is at work")
    messages.message(chat, "and then write to them", at=time.time())
    await _until(lambda: any(text.startswith("Queued") for text in first.said), "the second message waits")
    await first.stop()

    second: Daemon = Daemon(runtime, messages, tmp_path, Osascript())
    await second.start()
    await _until(lambda: bool(second.said), "the line of the restart")
    await asyncio.sleep(0.2)
    await second.stop()
    assert second.said == [_CUT]
    assert [handle for handle, _ in second.osascript.sent] == [PHONE]

    third: Daemon = Daemon(runtime, messages, tmp_path, Osascript())
    await third.start()
    await asyncio.sleep(0.2)
    await third.stop()
    assert third.said == []


async def test_a_message_a_restart_came_in_the_middle_of_is_told_once(runtime: Runtime, tmp_path: Path) -> None:
    messages: MessagesDb = MessagesDb(tmp_path / "chat.db")
    chat: int = messages.chat(PHONE)
    first: Daemon = Daemon(runtime, messages, tmp_path, Osascript())
    await first.channels.imessage.load()
    messages.message(chat, "book the table", at=time.time())
    reached: asyncio.Event = asyncio.Event()

    async def never(text: str, files: tuple[Incoming, ...]) -> None:
        reached.set()
        await asyncio.Event().wait()

    polling: asyncio.Task[None] = asyncio.create_task(first.channels.imessage.poll(never))
    await asyncio.wait_for(reached.wait(), _WAIT_S)
    polling.cancel()
    await asyncio.gather(polling, return_exceptions=True)

    second: Daemon = Daemon(runtime, messages, tmp_path, Osascript())
    await second.start()
    await _until(lambda: bool(second.said), "the line of the lost message")
    await second.stop()
    third: Daemon = Daemon(runtime, messages, tmp_path, Osascript())
    await third.start()
    await asyncio.sleep(0.2)
    await third.stop()
    assert (second.said, third.said) == ([_LOST], [])


class _Refusing(Osascript):
    """Fails the first sends as ``error`` says, then takes them."""

    def __init__(self, error: DesktopError, times: int) -> None:
        super().__init__()
        self.tries: int = 0
        self._refusal: DesktopError = error
        self._times: int = times

    async def __call__(
        self,
        language: ScriptLanguage,
        script: str,
        argv: tuple[str, ...],
        confinement: tuple[str, ...],
        timeout_s: float,
    ) -> str:
        self.tries += 1
        if self.tries <= self._times:
            raise self._refusal
        return await super().__call__(language, script, argv, confinement, timeout_s)


@pytest.mark.parametrize(
    ("error", "tries", "arrived"),
    [
        (DesktopError("osascript failed", {"stderr": "execution error: Messages is not running. (-600)"}), 3, 1),
        (DesktopError("osascript did not finish within 30 s", {}), 1, 0),
    ],
)
async def test_an_answer_is_sent_again_only_when_it_surely_did_not_go(
    runtime: Runtime,
    replies: Replies,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: DesktopError,
    tries: int,
    arrived: int,
) -> None:
    monkeypatch.setattr(router_module, "SEND_AGAIN", RetryPolicy(attempts=3, base_delay_s=0.01, max_delay_s=0.02))
    messages: MessagesDb = MessagesDb(tmp_path / "chat.db")
    osascript: _Refusing = _Refusing(error, 2)
    daemon: Daemon = Daemon(runtime, messages, tmp_path, osascript)
    await daemon.start()
    replies.push(finish("Sunny."))
    await daemon.channels.router.inbound("imessage", "what is the weather?")
    await _until(lambda: osascript.tries >= tries, "the sends of the answer")
    await daemon.channels.router.settled()
    await asyncio.sleep(0.2)
    await daemon.stop()
    assert (osascript.tries, daemon.said) == (tries, ["Sunny."] * arrived)
