"""A Word document or a presentation as it prints: the PDF that LibreOffice makes of it, for the phone (item 4271). iOS
draws an Office file with a reader of its own, which loses a table's borders, widths and shading, the header's place
and the font, so a finished offer looked broken there. The PDF is drawn alike everywhere.

A document may come from anywhere, so the program that reads it runs fenced (:data:`_FENCE`): it writes in a folder of
its own that goes with it, reads nothing of a home folder but the fonts installed there, reaches no network (a picture
the document only links to is left out), starts no other program, signals none, and finds no service of macOS (the
clipboard, the keychain, another application by Apple Events) but the one it does not start without."""

import asyncio
import contextlib
import hashlib
import os
import shutil
import tempfile
from collections import OrderedDict
from collections.abc import Sequence
from pathlib import Path

from dotagent.core.command import command_within
from dotagent.core.errors import InvalidValueError, RepairError
from dotagent.core.held import held_folder, open_regular
from dotagent.core.logs import get_logger
from dotagent.office import OFFICE_SUFFIXES, OfficeKind, office_refusal
from dotagent.policy.sandbox import SANDBOX_EXEC

log = get_logger(__name__)

_PROGRAM: str = "LibreOffice.app"
_PDF: str = "document.pdf"
# Measured on the owner's Mac: 2.5 s for a page, most of it the start.
PRINT_TIMEOUT_S: float = 60.0
# The PDFs last made are held, so that a document opened again is there at once.
_KEPT_BYTES: int = 32 * 1024 * 1024
# What a log keeps of what the program said of a document it did not print.
_SAID_KEPT: int = 500
# The most of a PDF that is read: what the phone takes at most (``printedFile``).
_PDF_BYTES: int = 30 * 1024 * 1024
# Where LibreOffice puts the socket named in the fence below; outside the print's own folder, so the print removes
# it itself when it ends, however it ends (item 4291).
_SOCKET_FOLDER: Path = Path("/private/tmp")
# LibreOffice will not start without its socket in /tmp, by which a second start hands its files to the first. It is
# named after the profile's folder (``_socket_mark``), so the print makes its own and can neither reach nor remove the
# socket of a LibreOffice the user has open, which runs outside the fence.
_FENCE: str = """(version 1)
(allow default)
(deny network*)
(allow network-bind (local unix-socket))
(deny file-write*)
(allow file-write* (subpath (param "WORK")))
(allow file-write* (regex (string-append "^/private/tmp/OSL_PIPE_([0-9]+_)?SingleOfficeIPC_" (param "SOCKET") "$")))
(allow file-write-data (literal "/private/tmp") (literal "/dev/null"))
(deny file-read* (subpath "/Users") (subpath "/Volumes") (subpath (param "HOME")))
(allow file-read* (subpath (param "WORK")) (subpath (param "FONTS")) (subpath (param "PROGRAM")))
(deny process-exec*)
(allow process-exec* (subpath (param "PROGRAM")))
(deny signal)
(allow signal (target self))
(deny lsopen)
(deny job-creation)
(deny mach-lookup)
(allow mach-lookup (global-name "com.apple.coreservices.launchservicesd"))
"""


def office_program(roots: Sequence[Path]) -> Path | None:
    """LibreOffice in the first of ``roots`` that holds it, its links followed; ``None`` on a Mac without it."""
    return next(((root / _PROGRAM).resolve() for root in roots if (root / _PROGRAM).is_dir()), None)


def _made(suffix: str, data: bytes) -> tuple[Path, Path]:
    """A folder of its own for one print, its links followed as the fence matches them, and the document in it."""
    work: Path = Path(tempfile.mkdtemp(prefix="dot-printed-")).resolve()
    document: Path = (work / _PDF).with_suffix(suffix)
    document.write_bytes(data)
    (work / "home").mkdir()
    return work, document


def _pdf_of(work: Path) -> bytes | None:
    """The PDF the print left in ``work``; ``None`` when it left none. Its writer read a stranger's document: a link in
    the PDF's place is not followed, and one that is too long is not read."""
    folder: int = held_folder(work)
    try:
        descriptor: int = open_regular(folder, _PDF)
    except OSError:
        return None
    finally:
        os.close(folder)
    with os.fdopen(descriptor, "rb") as file:
        data: bytes = file.read(_PDF_BYTES + 1)
    return data if len(data) <= _PDF_BYTES else None


def _profile(work: Path) -> str:
    return (work / "profile").as_uri()


def _socket_mark(profile: str) -> str:
    """What the name of LibreOffice's socket ends in for the profile at the address ``profile``: the MD5 of its UTF-16
    letters, each byte in hexadecimal without a zero before it (``CreateMD5FromString`` of its ``desktop`` module)."""
    digest: bytes = hashlib.md5(profile.encode("utf-16-le"), usedforsecurity=False).digest()
    return "".join(f"{byte:x}" for byte in digest)


def fenced(program: Path, home: Path, work: Path) -> list[str]:
    """The words that start a program of the application ``program`` in the fence, before its own. The paths must be
    resolved: the fence matches the path a file has."""
    named: dict[str, str] = {
        "WORK": str(work),
        "HOME": str(home),
        "FONTS": str(home / "Library" / "Fonts"),
        "PROGRAM": str(program),
        "SOCKET": _socket_mark(_profile(work)),
    }
    return [SANDBOX_EXEC, "-p", _FENCE, *(word for name, value in named.items() for word in ("-D", f"{name}={value}"))]


async def _printed(program: Path, home: Path, work: Path, document: Path) -> bytes:
    argv: list[str] = [
        *fenced(program, home, work),
        str(program / "Contents" / "MacOS" / "soffice"),
        f"-env:UserInstallation={_profile(work)}",
        "--headless",
        "--norestore",
        "--convert-to",
        "pdf",
        "--outdir",
        str(work),
        str(document),
    ]
    env: dict[str, str] = {"HOME": str(work / "home"), "TMPDIR": str(work), "PATH": "/usr/bin:/bin"}
    try:
        said: str = await command_within(argv, work, env, PRINT_TIMEOUT_S)
    except RepairError as error:
        log.warning(
            "document_not_printed",
            kind=document.suffix,
            error=error.message,
            code=error.context.get("code"),
            said=str(error.context.get("stderr", ""))[-_SAID_KEPT:],
        )
        raise InvalidValueError("the Mac could not draw the document", {"kind": document.suffix}) from error
    pdf: bytes | None = await asyncio.to_thread(_pdf_of, work)
    # It ends well too when it could not read the document: only the file says that there is a PDF.
    if pdf is None:
        log.warning("document_not_printed", kind=document.suffix, said=said[-_SAID_KEPT:])
        raise InvalidValueError("the Mac could not draw the document", {"kind": document.suffix})
    return pdf


def _sockets(work: Path) -> tuple[Path, Path]:
    """The two names the fence allows this print's socket in :data:`_SOCKET_FOLDER`: with the user's id before it, as
    LibreOffice names it, and without. The mark comes from the print's own folder, so neither name can be the socket
    of a LibreOffice the user has open or of another print."""
    mark: str = _socket_mark(_profile(work))
    return (
        _SOCKET_FOLDER / f"OSL_PIPE_{os.getuid()}_SingleOfficeIPC_{mark}",
        _SOCKET_FOLDER / f"OSL_PIPE_SingleOfficeIPC_{mark}",
    )


def _tidy(work: Path) -> None:
    """Nothing of one print left behind: its socket, which LibreOffice removes only when it ends well, and its
    folder. Blocking file work."""
    for path in _sockets(work):
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)
    shutil.rmtree(work, ignore_errors=True)


class OfficePrinter:
    """The way to LibreOffice: one document at a time, the PDFs last made held."""

    def __init__(self, roots: Sequence[Path], home: Path) -> None:
        self._roots: tuple[Path, ...] = tuple(roots)
        self._home: Path = home
        self._one: asyncio.Lock = asyncio.Lock()
        self._kept: OrderedDict[str, bytes] = OrderedDict()

    async def printed(self, suffix: str, data: bytes) -> bytes:
        """The PDF of the document ``data``, whose name ends in ``suffix``. ``InvalidValueError`` when the Mac has no
        LibreOffice or it could not read the document."""
        key: str = hashlib.sha256(suffix.encode() + b"\0" + data).hexdigest()
        async with self._one:
            if key in self._kept:
                self._kept.move_to_end(key)
                return self._kept[key]
            program: Path | None = office_program(self._roots)
            if program is None:
                raise InvalidValueError("LibreOffice, which draws the document, is not on the Mac", {})
            kind: OfficeKind | None = OFFICE_SUFFIXES.get(suffix)
            if kind is None or kind == "workbook":
                raise InvalidValueError("the file is no document that prints as it looks", {"kind": suffix})
            # What Dot refuses to read itself, a package that unpacks to very much, is not handed to LibreOffice to
            # work on either (item 4291); the phone gets the plain answer it gets without a converter and shows the
            # file its own way.
            refusal: str | None = await asyncio.to_thread(office_refusal, kind, data)
            if refusal is not None:
                raise InvalidValueError(refusal, {"kind": suffix})
            work, document = await asyncio.to_thread(_made, suffix, data)
            try:
                pdf: bytes = await _printed(program, self._home, work, document)
            finally:
                await asyncio.shield(asyncio.to_thread(_tidy, work))
            self._kept[key] = pdf
            while sum(map(len, self._kept.values())) > _KEPT_BYTES:
                self._kept.popitem(last=False)
            return pdf
