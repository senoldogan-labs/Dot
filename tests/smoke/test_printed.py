"""A document printed for the phone (item 4271): the fence its reader runs in. The route is in ``test_server.py``."""

import asyncio
import io
import os
import socket
import struct
import sys
import tempfile
import uuid
import zipfile
from collections.abc import Iterator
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


def _stand_in(tmp_path: Path, body: str) -> Path:
    """A LibreOffice that is ``body``, a Python program: the folder a printer looks in for it."""
    program: Path = tmp_path / "LibreOffice.app" / "Contents" / "MacOS" / "soffice"
    program.parent.mkdir(parents=True)
    program.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    program.chmod(0o755)
    return tmp_path


def _package(part: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as package:
        package.writestr("word/document.xml", part)
    return buffer.getvalue()


async def test_a_swollen_document_is_not_handed_to_the_reader(tmp_path: Path) -> None:
    marker: Path = tmp_path / "ran"
    roots: Path = _stand_in(
        tmp_path / "apps",
        f"import pathlib\npathlib.Path({str(marker)!r}).write_text('x')\n",
    )
    swollen: bytes = _package(b"a" * (20 * 1024 * 1024))
    assert len(swollen) < 100 * 1024
    with pytest.raises(InvalidValueError, match="unpacks to 20 MB"):
        await OfficePrinter((roots,), tmp_path).printed(".docx", swollen)
    assert not await asyncio.to_thread(marker.exists)
    # Without a reader the same file gets the plain answer every document gets.
    with pytest.raises(InvalidValueError, match="LibreOffice"):
        await OfficePrinter((tmp_path / "none",), tmp_path).printed(".docx", swollen)


async def test_a_document_that_lies_about_its_size_is_not_handed_on(tmp_path: Path) -> None:
    marker: Path = tmp_path / "ran"
    roots: Path = _stand_in(
        tmp_path / "apps",
        f"import pathlib\npathlib.Path({str(marker)!r}).write_text('x')\n",
    )
    lying: bytearray = bytearray(_package(b"a" * (20 * 1024 * 1024)))
    at: int = lying.find(b"PK\x01\x02")
    struct.pack_into("<I", lying, at + 24, 100)
    with pytest.raises(InvalidValueError, match="cannot be read"):
        await OfficePrinter((roots,), tmp_path).printed(".docx", bytes(lying))
    assert not await asyncio.to_thread(marker.exists)


async def test_a_document_no_zip_reader_takes_is_refused_in_words(tmp_path: Path) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as package:
        package.writestr("word/\u00e9.xml", b"<x/>")
    # The name says it is UTF-8 and is not: ``zipfile`` raises what is no error of a package.
    broken: bytes = buffer.getvalue().replace("\u00e9".encode(), b"\xff\xff")
    roots: Path = _stand_in(tmp_path / "apps", "")
    with pytest.raises(InvalidValueError, match="cannot be read"):
        await OfficePrinter((roots,), tmp_path).printed(".docx", broken)


_SOCKET_READER: str = """
import hashlib, os, pathlib, socket, sys, time
profile = next(word.split("=", 1)[1] for word in sys.argv if word.startswith("-env:UserInstallation="))
mark = "".join(f"{byte:x}" for byte in hashlib.md5(profile.encode("utf-16-le")).digest())
folder = pathlib.Path(os.environ["SOCKET_FOLDER"])
pipe = socket.socket(socket.AF_UNIX)
pipe.bind(str(folder / f"OSL_PIPE_{os.getuid()}_SingleOfficeIPC_{mark}"))
pipe.listen()
ending = os.environ["ENDING"]
if ending == "slow":
    time.sleep(30)
elif ending == "drawn":
    out = pathlib.Path(sys.argv[sys.argv.index("--outdir") + 1])
    (out / "document.pdf").write_bytes(b"%PDF-1.4 made up")
elif ending == "failed":
    sys.exit(1)
"""


@pytest.fixture
def sockets() -> Iterator[Path]:
    """A folder for a socket, whose path is short or it does not bind at all."""
    with tempfile.TemporaryDirectory(prefix="dot-sock-", dir="/tmp") as folder:
        yield Path(folder)


@pytest.mark.parametrize("ending", ["slow", "drawn", "failed"])
async def test_nothing_of_a_print_stays_behind_however_it_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sockets: Path, ending: str
) -> None:
    from dotagent.previews import printed as printed_module

    monkeypatch.setattr(printed_module, "_SOCKET_FOLDER", sockets)
    monkeypatch.setattr(printed_module, "fenced", lambda *args: [])
    monkeypatch.setattr(printed_module, "PRINT_TIMEOUT_S", 3.0)
    monkeypatch.setenv("SOCKET_FOLDER", str(sockets))
    monkeypatch.setenv("ENDING", ending)
    # The reader's environment is the print's own; the two words above reach it through the fence's place.
    real_within = printed_module.command_within

    async def within(argv, cwd, env, timeout_s):  # type: ignore[no-untyped-def]
        return await real_within(
            argv, cwd, {**env, "SOCKET_FOLDER": os.environ["SOCKET_FOLDER"], "ENDING": os.environ["ENDING"]}, timeout_s
        )

    monkeypatch.setattr(printed_module, "command_within", within)
    roots: Path = _stand_in(tmp_path / "apps", _SOCKET_READER)
    printer = OfficePrinter((roots,), tmp_path)
    if ending == "drawn":
        assert (await printer.printed(".docx", _package(b"<x/>"))).startswith(b"%PDF")
    else:
        with pytest.raises(InvalidValueError, match="could not draw"):
            await printer.printed(".docx", _package(b"<x/>"))
    assert await asyncio.to_thread(lambda: list(sockets.iterdir())) == []
