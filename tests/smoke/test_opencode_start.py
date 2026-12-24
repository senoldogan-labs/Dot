"""A start of OpenCode's server that hangs (item 1092): one start on 2026-11-09 read its config and then answered
nothing for the 60 s Dot waits. The server is started afresh once; a second start that hangs too fails the run with
what the process was doing and what it wrote. A stand-in program plays OpenCode: nothing here reaches outside this
Mac."""

import asyncio
import os
import signal
import sys
import time
from pathlib import Path

import pytest

from dotagent.config import OpenCodeConfig, load_default_config
from dotagent.core.errors import OpenCodeStartTimedOut
from dotagent.core.paths import process_groups_dir
from dotagent.opencode import server as server_module
from dotagent.opencode.server import OpenCodeServer
from dotagent.process_groups import process_seen

pytestmark = pytest.mark.asyncio

# The stand-in: each start counted in a file; the starts up to ``hangs`` write a line and answer nothing, as the hung
# start did, and the next one answers every request with 200 (its info, and an empty list of MCP servers). A bare socket
# and no site packages (``-IS``), so that it answers in a moment on a loaded runner (``http.server`` and its imports
# took longer than the start's deadline there).
_STAND_IN: str = """#!{python} -IS
import os, socket, sys, time
if sys.argv[1:] == ["--version"]:
    print("opencode v2.6.4")
    sys.exit()
count = {count!r}
starts = int(open(count).read()) + 1 if os.path.exists(count) else 1
open(count, "w").write(str(starts))
print("loading config", flush=True)
if starts <= {hangs}:
    time.sleep(600)
port = int(sys.argv[sys.argv.index("--port") + 1])
server = socket.socket()
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind(("127.0.0.1", port))
server.listen(8)
print("server password stand-in", flush=True)
while True:
    client, _ = server.accept()
    asked = b""
    while b"\\r\\n\\r\\n" not in asked:
        part = client.recv(4096)
        if not part:
            break
        asked += part
    body = b'{{"version": "2.6.4"}}' if b" /api/info" in asked.split(b"\\r\\n", 1)[0] else b'{{"data": []}}'
    head = "HTTP/1.1 200 OK\\r\\nContent-Type: application/json\\r\\n"
    head += "Content-Length: %d\\r\\nConnection: close\\r\\n\\r\\n"
    client.sendall((head % len(body)).encode() + body)
    client.close()
"""


def _stand_in(tmp_path: Path, hangs: int, monkeypatch: pytest.MonkeyPatch) -> Path:
    count: Path = tmp_path / "starts"
    program: Path = tmp_path / "opencode"
    program.write_text(_STAND_IN.format(python=sys.executable, count=str(count), hangs=hangs), encoding="utf-8")
    program.chmod(0o755)
    monkeypatch.setenv("DOT_OPENCODE", str(program))
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DOT_LOG_DIR", str(tmp_path / "logs"))
    (tmp_path / "logs").mkdir()
    return count


# How long a start that answers may take: room for a runner loaded far past its cores (load 30 on the gate), as the
# first start of the test waits it out whole. A start of the test that both hang never answers, so it waits less.
_ANSWERING_START_S: float = 30.0
_HANGING_START_S: float = 3.0
# How long a process may take to go: past the 30 s after which the server is looked at anyway, which is when a Python
# whose wait for a process also waits for its output (3.13 of before June 2026) sees its end.
_GONE_S: float = 45.0


def _server_idle(start_timeout_s: float, idle_stop_s: float) -> OpenCodeServer:
    config: OpenCodeConfig = OpenCodeConfig(
        command="opencode",
        start_timeout_s=start_timeout_s,
        idle_stop_s=idle_stop_s,
        models_ttl_s=60.0,
        silence_s=600.0,
    )
    return OpenCodeServer(config, {"PATH": "/usr/bin:/bin"})


def _server(start_timeout_s: float) -> OpenCodeServer:
    return _server_idle(start_timeout_s, 600.0)


async def test_a_start_that_hangs_is_started_afresh_and_the_run_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    count: Path = _stand_in(tmp_path, 1, monkeypatch)
    server: OpenCodeServer = _server(_ANSWERING_START_S)
    try:
        await server.drop_mcp(tmp_path, "dot_1a2b3c4d")
    finally:
        await server.aclose()
    assert await asyncio.to_thread(count.read_text) == "2"


async def test_a_second_start_that_hangs_fails_with_what_the_process_did_and_wrote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    count: Path = _stand_in(tmp_path, 2, monkeypatch)
    server: OpenCodeServer = _server(_HANGING_START_S)
    try:
        with pytest.raises(OpenCodeStartTimedOut) as raised:
            await server.drop_mcp(tmp_path, "dot_1a2b3c4d")
    finally:
        await server.aclose()
    assert await asyncio.to_thread(count.read_text) == "2"
    context = raised.value.context
    # A process asleep (S), not one at work: the line ps gives, and the line the program wrote before it hung.
    assert str(context["process"]).startswith("S"), context
    assert "loading config" in str(context["output"])
    assert len(str(context["load"]).split()) == 3


async def test_a_server_stops_soon_after_its_last_run_and_not_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await asyncio.to_thread(_stand_in, tmp_path, 0, monkeypatch)
    monkeypatch.setattr(server_module, "_IDLE_CHECK_S", 0.05)
    server: OpenCodeServer = _server_idle(_ANSWERING_START_S, 0.2)
    try:
        async with server.hold():
            await server.drop_mcp(tmp_path, "dot_1a2b3c4d")
            live = server._live
            assert live is not None
            # Longer than the idle time, with a run still at work.
            await asyncio.sleep(0.5)
            assert live.process.returncode is None
        async with asyncio.timeout(_GONE_S):
            await live.process.wait()
    finally:
        await server.aclose()


async def test_the_shipped_idle_time_is_short() -> None:
    """The server holds 340 MB: it does not stay for ten minutes after a run (item 4164)."""
    assert load_default_config().providers.opencode.idle_stop_s <= 60.0


# What the server started, in its group: one that takes no notice of SIGTERM, as a program that hangs does.
_CHILD: str = """
import subprocess
child = subprocess.Popen(["/bin/sh", "-c", "trap '' TERM; while :; do sleep 1; done"])
open({pid!r}, "w").write(str(child.pid))
"""


def _wait_gone(pid: int) -> None:
    deadline: float = time.monotonic() + _GONE_S
    while process_seen(pid) is not None:
        assert time.monotonic() < deadline, f"process {pid} is still there"
        time.sleep(0.01)


@pytest.mark.skipif(sys.platform != "darwin", reason="process groups are written down on macOS alone")
@pytest.mark.parametrize("died", [False, True], ids=["stopped", "died by itself"])
async def test_what_the_server_started_ends_with_it(
    died: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await asyncio.to_thread(_stand_in, tmp_path, 0, monkeypatch)
    program: Path = tmp_path / "opencode"
    pid_file: Path = tmp_path / "child"
    text: str = await asyncio.to_thread(program.read_text, encoding="utf-8")
    text = text.replace("port = int(", _CHILD.format(pid=str(pid_file)) + "port = int(", 1)
    await asyncio.to_thread(program.write_text, text, encoding="utf-8")
    server: OpenCodeServer = _server(_ANSWERING_START_S)
    try:
        await server.drop_mcp(tmp_path, "dot_1a2b3c4d")
        child: int = int(await asyncio.to_thread(pid_file.read_text))
        assert process_seen(child) is not None
        (written,) = await asyncio.to_thread(lambda: list(process_groups_dir().iterdir()))
        if died:
            os.kill(int(written.stem), signal.SIGKILL)
            await asyncio.to_thread(_wait_gone, int(written.stem))
            # Nobody asks the server for anything more, nor closes it.
            await asyncio.to_thread(_wait_gone, child)
    finally:
        await server.aclose()
    await asyncio.to_thread(_wait_gone, child)
    assert not await asyncio.to_thread(lambda: list(process_groups_dir().iterdir()))
