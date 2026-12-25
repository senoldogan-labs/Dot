"""A document printed for the phone (item 4271): the fence its reader runs in. The route is in ``test_server.py``."""

import asyncio
import socket
import sys
import uuid
from pathlib import Path

import pytest

from dotagent.core.command import command_within
from dotagent.core.errors import InvalidValueError
from dotagent.previews.printed import OfficePrinter, fenced

# Its installation stands for the application's folder.
_PYTHON: Path = Path(sys.executable).resolve()
# What a document that took its reader over would try. Python stands for the application, and each act that goes through
# is printed.
_TRIES: str = """
import os, pathlib, signal, socket, subprocess, sys
work, home, port, pipe, pid = sys.argv[1:]
acts = {
    "reads-its-folder": lambda: pathlib.Path(work, "own.txt").read_text(),
    "writes-its-folder": lambda: pathlib.Path(work, "made.txt").write_text("x"),
    "reads-the-home": lambda: pathlib.Path(home, "private.txt").read_text(),
    "writes-the-home": lambda: pathlib.Path(home, "made.txt").write_text("x"),
    "reaches-the-network": lambda: socket.create_connection(("127.0.0.1", int(port)), 5),
    "reaches-an-open-office": lambda: socket.socket(socket.AF_UNIX).connect(pipe),
    "removes-its-socket": lambda: os.unlink(pipe),
    "signals-a-program": lambda: os.kill(int(pid), signal.SIGCONT),
    "starts-a-program": lambda: subprocess.run(["/usr/bin/true"], check=True),
}
for name, act in acts.items():
    try:
        act()
    except OSError:
        continue
    print(name)
"""


async def _through(before: list[str], home: Path, work: Path) -> list[str]:
    """The acts that go through for a program started by the words ``before``, a LibreOffice open beside it."""
    pipe: Path = Path(f"/private/tmp/OSL_PIPE_501_SingleOfficeIPC_{uuid.uuid4().hex}")
    other: asyncio.subprocess.Process = await asyncio.create_subprocess_exec("/bin/sleep", "30")
    try:
        with socket.create_server(("127.0.0.1", 0)) as listener, socket.socket(socket.AF_UNIX) as office:
            office.bind(str(pipe))
            office.listen()
            words: list[str] = [str(work), str(home), str(listener.getsockname()[1]), str(pipe), str(other.pid)]
            said: str = await command_within([*before, str(_PYTHON), "-I", "-c", _TRIES, *words], work, {}, 20.0)
    finally:
        other.kill()
        await other.wait()
        await asyncio.to_thread(pipe.unlink, missing_ok=True)
    return said.split()


async def test_a_document_reader_reaches_its_own_folder_and_nothing_else(tmp_path: Path) -> None:
    home, work = tmp_path / "home", tmp_path / "work"
    for folder, name in ((home, "private.txt"), (work, "own.txt")):
        folder.mkdir()
        (folder / name).write_text("words\n")
    assert len(await _through([], home, work)) == 9, "each goes through without the fence"
    assert await _through(fenced(_PYTHON.parents[1], home, work), home, work) == [
        "reads-its-folder",
        "writes-its-folder",
    ]


async def test_a_mac_without_the_program_says_so(tmp_path: Path) -> None:
    with pytest.raises(InvalidValueError, match="LibreOffice"):
        await OfficePrinter((tmp_path,), tmp_path).printed(".docx", b"")
