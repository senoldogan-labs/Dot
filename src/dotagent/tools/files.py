"""File tools: read, write, edit, list and search, with path-aware risk classification."""

import asyncio
import codecs
import contextlib
import difflib
import errno
import heapq
import io
import os
import re
import secrets
import shutil
import stat
import threading
import time
from collections import OrderedDict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import BinaryIO, TextIO, cast
from weakref import WeakValueDictionary

from pydantic import AliasChoices, Field, JsonValue

from dotagent.agent.held_secrets import all_held_values
from dotagent.core.errors import DesktopError, InvalidValueError, ToolExecutionError, ToolInputError
from dotagent.core.held import held_folder, open_regular
from dotagent.core.images import EncodedImage, encode_image
from dotagent.core.logs import get_logger
from dotagent.core.mac_pool import mac_pool
from dotagent.core.photos import MACOS_IMAGE_SUFFIXES, drawn_by_macos
from dotagent.core.text import bom_encoding, mask_held_at_cut, truncate_middle, truncate_middle_from_ends
from dotagent.core.types import FrozenModel
from dotagent.office import OfficeKind, names_office_file, office_kind, office_text, unreadable_office_file
from dotagent.policy.paths import (
    CHANGES_DOT,
    CHANGES_GIT_CODE,
    CHANGES_LAUNCH_JOB,
    CHANGES_SHELL_START,
    PathClass,
    classify_path,
    expand_path,
    in_launch_agents,
    is_shell_start_file,
    runs_as_git_code,
)
from dotagent.policy.types import ActionInfo, Flag, Risk
from dotagent.secrets import known_secrets
from dotagent.tools.base import (
    ACTING_MODES,
    ALL_MODES,
    RegisteredTool,
    ToolArgs,
    ToolResult,
    fail,
    make_path_tool,
    mark_untrusted,
    ok,
    ok_with_images,
)
from dotagent.tools.context import ToolContext, run_sandbox
from dotagent.tools.third_party import holds_third_party, lists_third_party, matches_third_party
from dotagent.tools.write_turn import WriteStopped, WriteTurn, in_write_turn
from dotagent.undo.journal import JournalTarget, note_change, run_journal
from dotagent.web.pdf import PdfDocumentLike, PdfPageLike

_log = get_logger("dotagent.tools.files")

_IMAGE_SUFFIXES: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tiff", ".heic", ".heif"}
)
# What a new file the file tools make is given before the umask is taken off (:func:`replace_in`).
_NEW_FILE_MODE: int = 0o666
_DEFAULT_LINE_LIMIT: int = 2000
_MAX_LINE_CHARS: int = 2000
_TEXT_CHUNK_CHARS: int = 8192
_MAX_FILE_INPUT_BYTES: int = 64 * 1024 * 1024
_TOO_LARGE_TO_EDIT: str = "nothing was changed: the file is too large for edit_file; change it with the shell instead"
_TOO_LARGE_AFTER: str = (
    "nothing was changed: the edit would make the file too large for edit_file; use the shell instead"
)
# Line separators recognized by str.splitlines(), for the text extracted by a document reader.
_EXTRACTED_BREAK: re.Pattern[str] = re.compile(r"\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]")
_HEADROOM_CHARS: int = 200  # room next to a page for the line that says where it continues
_LIST_LIMIT: int = 300
_SKIPPED_DIRS: frozenset[str] = frozenset(
    {".git", "node_modules", "__pycache__", ".venv", ".mypy_cache", ".ruff_cache"}
)
_SEARCH_LINE_LIMIT: int = 300
# ripgrep ends with 2 when it met an error, also after the matches it found.
_RG_ERROR: int = 2
# What ripgrep puts after the start of a line it cut (``--max-columns-preview``).
_PREVIEW_CUT: re.Pattern[str] = re.compile(r" \[\.\.\. (?:omitted end of long line|\d+ more match(?:es)?)\]$")
# Its line for a path it did not read: "rg: <path>: [IO error for operation on <path>: ]<reason> (os error <n>)", with
# EPERM (1, the sandbox), EACCES (13, the permissions of the file) or EINTR (4: macOS breaks off now and then the
# reading of a folder of a large tree, such as those under ~/Library/Containers, which reads a moment later).
_UNREAD_PATH: re.Pattern[str] = re.compile(r"rg: (.+ \(os error (?:1|4|13)\))")
_UNREAD_SHOWN: int = 10
# Its lines for a pattern it cannot read as a regex (item 1988): "rg: regex parse error:", the pattern, a caret line and
# "error: <reason>"; or "rg: the literal "\n" is not allowed in a regex". Some go on with advice to pass a flag
# (--pcre2, --multiline) that search_files does not take, so the reason alone is kept.
_PARSE_REASON: re.Pattern[str] = re.compile(r"^error: (.+)$", re.MULTILINE)
_NOT_ALLOWED: re.Pattern[str] = re.compile(r"^rg: (the literal .+ is not allowed in a regex)$", re.MULTILINE)
# What the model is told of the syntax search_files reads, in the pattern's description and in the error of one it
# cannot read: models write Python's or PCRE's syntax, a look-ahead or a "\n" across lines.
_PATTERN_SYNTAX: str = (
    "Rust regex syntax, as ripgrep reads it: no look-around ((?=, (?!, (?<=, (?<!) and no backreferences, and a match "
    "lies within one line, so a pattern holds no \\n; escape ( ) [ ] { } . | * + ? ^ $ \\ to match them as text"
)
# Its line for a path given it that is not there (ENOENT), the model's own guess of a path (item 1283).
_MISSING_PATH: re.Pattern[str] = re.compile(
    r"rg: (.+?): (?:IO error for operation on .+: )?No such file or directory \(os error 2\)"
)
# What a file tool says when the path it was allowed to act on leads through a link now (item 681); another failure to
# open a folder of it (a file in a folder's place, no permission) is said as it is (:func:`_not_opened`).
_MOVED: str = (
    "the call was not run: a folder on its path is a link now, which it was not when the call was allowed; call the "
    "tool again"
)


def resolve_path(raw: str, ctx: ToolContext) -> Path:
    return expand_path(raw, ctx.workspace)


def read_flags(path: Path, ctx: ToolContext) -> tuple[Flag, ...]:
    return _read_flags(path, ctx.workspace, ctx.runtime.protected, ctx.runtime.dot_paths)


def _read_flags(
    path: Path, workspace: Path, protected: tuple[Path, ...], dot_paths: tuple[Path, ...]
) -> tuple[Flag, ...]:
    """The flags of reading the resolved ``path``: a protected location holds secrets."""
    path_class: PathClass = classify_path(path, workspace, protected, dot_paths)
    return ("secret_access",) if path_class == "protected" else ()


def _read_action(tool: str, path: Path, ctx: ToolContext, verb: str) -> ActionInfo:
    return read_action(tool, path, ctx.workspace, ctx.runtime.protected, ctx.runtime.dot_paths, verb)


def read_action(
    tool: str, path: Path, workspace: Path, protected: tuple[Path, ...], dot_paths: tuple[Path, ...], verb: str
) -> ActionInfo:
    """Reading the resolved ``path``: safe, but for a protected location, which holds secrets."""
    return ActionInfo(
        tool=tool,
        kind="read",
        risk="safe",
        summary=f"{verb} {path}",
        target=str(path),
        flags=_read_flags(path, workspace, protected, dot_paths),
    )


def _write_action(tool: str, path: Path, ctx: ToolContext, verb: str) -> ActionInfo:
    return write_action(tool, path, ctx.workspace, ctx.runtime.protected, ctx.runtime.dot_paths, verb)


def write_action(
    tool: str, path: Path, workspace: Path, protected: tuple[Path, ...], dot_paths: tuple[Path, ...], verb: str
) -> ActionInfo:
    """Writing the resolved ``path``, as the policy weighs it by where the path is."""
    path_class: PathClass = classify_path(path, workspace, protected, dot_paths)
    risk: Risk
    flags: tuple[Flag, ...]
    summary: str = f"{verb} {path}"
    if path_class not in ("dot", "protected") and runs_as_git_code(path):
        # A repository's config and hooks run the next time git does: a change of them is one of what runs on the Mac.
        risk, flags, summary = "high", ("self_change",), f"{summary} ({CHANGES_GIT_CODE})"
    elif path_class not in ("dot", "protected", "system") and in_launch_agents(path):
        # A job there runs at every login outside the sandbox (item 2646): every preset asks. Dot's own are ``dot``.
        outside: tuple[Flag, ...] = () if path_class in ("workspace", "temp") else ("outside_workspace",)
        risk, flags, summary = "high", ("launch_job", *outside), f"{summary} ({CHANGES_LAUNCH_JOB})"
    elif path_class not in ("dot", "protected", "system") and is_shell_start_file(path):
        # The shell runs it at every start outside the sandbox (item 3972): weighed as a write in the home folder.
        outside = () if path_class in ("workspace", "temp") else ("outside_workspace",)
        risk, flags, summary = "medium", ("shell_start", *outside), f"{summary} ({CHANGES_SHELL_START})"
    elif path_class in ("workspace", "temp"):
        risk, flags = "low", ()
    elif path_class == "home":
        risk, flags = "medium", ("outside_workspace",)
    elif path_class == "system":
        risk, flags = "high", ("system_settings", "outside_workspace")
    elif path_class == "dot":
        risk, flags, summary = "high", ("self_change",), f"{summary} ({CHANGES_DOT})"
    else:
        risk, flags = "high", ("secret_access",)
    return ActionInfo(tool=tool, kind="write", risk=risk, summary=summary, target=str(path), flags=flags)


# PDF text kept for the next part of the same file (item 4280), keyed by path, size, mtime in ns and inode.
_PDF_KEPT_BYTES: int = 32 * 1024 * 1024
# How long a part goes on to the next page that is a picture (item 4461), well inside the time ``read_file`` has: one
# takes half a second, and many times that on a busy Mac.
_PICTURES_S: float = 25.0
# What heads the words of such a page, those of the next one that has a text of its own, and what is said of a picture
# that gave none.
_FROM_PICTURE: str = "[read from the picture of page "
_OWN_TEXT: str = "[own text of page "
_NO_WORDS: re.Pattern[str] = re.compile(r"\[page \d+ is a picture ")
_BREAK_ENDS: str = "\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029"


@dataclass(frozen=True)
class _PdfKept:
    """The texts of a PDF's first ``read`` of ``pages`` pages, those that have any, with their lines and bytes."""

    pages: int
    read: int
    texts: tuple[str, ...]
    lines: int
    size: int


_PDF_KEPT: OrderedDict[tuple[str, int, int, int], _PdfKept] = OrderedDict()
_PDF_LOCK: threading.Lock = threading.Lock()


def _open_pdf(path: Path, data: bytes) -> PdfDocumentLike:
    # PDFKit is macOS's: loaded when a PDF is read, so the file tools load where it is not (item 1270).
    from Foundation import NSData
    from Quartz import PDFDocument

    document = PDFDocument.alloc().initWithData_(NSData.dataWithBytes_length_(data, len(data)))
    if document is None:
        raise ToolExecutionError("the PDF could not be opened", {"path": str(path)})
    return cast(PdfDocumentLike, document)


def _pdf_part(handle: BinaryIO, path: Path, offset: int, limit: int, budget: int) -> tuple[str, bool]:
    """The PDF's text from its first page to past the part asked for, and whether that is the whole of it: pages
    are read one at a time and kept, so the next part reads none again (item 4280). Nothing is held while a file is
    read, so a PDF on a dead disk holds up no other. Blocking."""
    status: os.stat_result = os.fstat(handle.fileno())
    key: tuple[str, int, int, int] = (str(path), status.st_size, status.st_mtime_ns, status.st_ino)
    want: int = offset + limit + 1  # the line after the part is what says it goes on
    with _PDF_LOCK:
        kept: _PdfKept | None = _PDF_KEPT.get(key)
        if kept is not None:
            _PDF_KEPT.move_to_end(key)
    if kept is None or (kept.lines < want and kept.read < kept.pages):
        with mac_pool():
            document: PdfDocumentLike = _open_pdf(path, _bounded_payload(handle, path))
            if document.isLocked():
                raise ToolExecutionError("the PDF is password protected", {"path": str(path)})
            kept = _pdf_read_on(document, kept, offset, want, budget)
        _keep_pdf(key, kept)
    return "\n".join(kept.texts), kept.read >= kept.pages


def _pdf_read_on(document: PdfDocumentLike, kept: _PdfKept | None, offset: int, want: int, budget: int) -> _PdfKept:
    """``kept`` with the pages of ``document`` after it read until it holds ``want`` lines or the document ends. A page
    with no text of its own is read from its picture (item 4461), and none is begun once the part from ``offset`` has
    the ``budget`` characters it can show or ``_PICTURES_S`` have passed."""
    texts: list[str] = [] if kept is None else list(kept.texts)
    read, lines, size = (0, 0, 0) if kept is None else (kept.read, kept.lines, kept.size)
    pages: int = document.pageCount()
    in_hand: int = sum(len(line) for line in islice(_extracted_lines("\n".join(texts)), offset - 1, None))
    until: float = time.monotonic() + _PICTURES_S
    while lines < want and read < pages:
        page = document.pageAtIndex_(read)
        text: str = "" if page is None else str(page.string() or "")  # not the NSString behind it
        if page is not None and not text.strip():
            if in_hand >= budget or time.monotonic() > until:
                break
            text = _picture_text(page, read + 1)
        elif text and texts and texts[-1].startswith(_FROM_PICTURE):
            text = f"{_OWN_TEXT}{read + 1}]\n{text}"
        read += 1
        if not text:
            continue
        in_hand += len(text) if lines >= offset - 1 else 0
        # The join after a page that ends in a break is a blank line, but for a return, which makes one with it.
        lines += 1 if texts and texts[-1][-1] in _BREAK_ENDS and texts[-1][-1] != "\r" else 0
        lines += len(_EXTRACTED_BREAK.findall(text)) + (0 if text[-1] in _BREAK_ENDS else 1)
        texts.append(text)
        size += len(text.encode()) + 1
    return _PdfKept(pages, read, tuple(texts), lines, size)


def _picture_text(page: PdfPageLike, number: int) -> str:
    """What stands on the picture of ``page``, headed by its ``number`` and by what may be wrong in it; "" for a page
    with nothing drawn on it."""
    try:
        words: str | None = _picture_words(page, number)
    except (DesktopError, InvalidValueError) as error:
        _log.warning("pdf_page_unread", page=number, error=str(error))
        return f"[page {number} is a picture this Mac could not read: {error.message}]"
    if words is None:
        return ""
    if not words:
        return f"[page {number} is a picture with no words this Mac could read]"
    rows: str = ", and so may what shares a row" if "\t" in words else ""
    return f"{_FROM_PICTURE}{number}: a letter may be wrong{rows}]\n{words}"


def _picture_words(page: PdfPageLike, number: int) -> str | None:
    """:func:`dotagent.previews.scans.page_words` of ``page``, asked for once more when Vision fails: what is known of
    the page then is kept as long as the file stands."""
    # Core Graphics and Vision are macOS's: loaded when a page is a picture, as PDFKit is (item 1270).
    from dotagent.previews.scans import page_words

    try:
        return page_words(page.pageRef())
    except DesktopError as error:
        _log.warning("pdf_page_tried_again", page=number, error=str(error))
        return page_words(page.pageRef())


def _picture_begun_before(text: str, offset: int) -> str:
    """The line that heads the page a part from line ``offset`` begins within, when that page was read from its picture:
    the part before it has it, and what may be wrong here is said here too."""
    head, line = "", ""
    for line in islice(_extracted_lines(text), offset):
        head = line if line.startswith((_FROM_PICTURE, _OWN_TEXT)) or _NO_WORDS.match(line) else head
    return f"{head}\n" if head.startswith(_FROM_PICTURE) and line != head else ""


def _keep_pdf(key: tuple[str, int, int, int], kept: _PdfKept) -> None:
    """Keep ``kept`` for the next part, unless one read meanwhile holds more of the file: ``_PDF_KEPT_BYTES`` at most,
    the newest kept; one file over that alone is not."""
    with _PDF_LOCK:
        there: _PdfKept | None = _PDF_KEPT.pop(key, None)
        newest: _PdfKept = there if there is not None and there.read > kept.read else kept
        if newest.size > _PDF_KEPT_BYTES:
            return
        _PDF_KEPT[key] = newest
        while sum(one.size for one in _PDF_KEPT.values()) > _PDF_KEPT_BYTES:
            _PDF_KEPT.popitem(last=False)


def _not_opened(path: Path, error: OSError) -> ToolExecutionError:
    """Why a folder on ``path`` could not be opened: a link that came on the path since the call was allowed, which
    calling again decides anew, or what the system said. Blocking."""
    # macOS says ELOOP, or ENOTDIR where a link stands in a folder's place: the folders on the path tell which.
    if error.errno in (errno.ELOOP, errno.ENOTDIR) and any(folder.is_symlink() for folder in path.parents):
        return ToolExecutionError(_MOVED, {"path": str(path), "error": str(error)})
    return ToolExecutionError(f"a folder on the path cannot be opened: {error.strerror}", {"path": str(path)})


def missing_path(path: Path) -> dict[str, JsonValue]:
    """What the error of a ``path`` that is not there says (item 3959): the path, and the nearest folder above it that
    is there, which shows the part that is wrong. It names nothing in that folder: the call was allowed the path alone.
    Blocking."""
    return {"path": str(path), "nearest_existing_folder": str(next(up for up in path.parents if up.is_dir()))}


def _opened(path: Path) -> int:
    """A descriptor of the regular file at the resolved ``path`` to read, opened with no link followed along it (item
    681): a link a command of the run put on the way since the call was allowed, a named pipe, a device or a folder is
    refused, saying so. Blocking."""
    try:
        folder: int = held_folder(path.parent)
    except FileNotFoundError as exc:
        raise ToolExecutionError("file does not exist", missing_path(path)) from exc
    except OSError as exc:
        raise _not_opened(path, exc) from exc
    try:
        try:
            status: os.stat_result = os.stat(path.name, dir_fd=folder, follow_symlinks=False)
        except FileNotFoundError as exc:
            raise ToolExecutionError("file does not exist", missing_path(path)) from exc
        if stat.S_ISDIR(status.st_mode):
            raise ToolExecutionError("path is a directory; use list_dir", {"path": str(path)})
        try:
            return open_regular(folder, path.name)
        except OSError as exc:
            raise ToolExecutionError(
                "not a file Dot reads: a link, a named pipe or a device", {"path": str(path), "error": str(exc)}
            ) from exc
    finally:
        os.close(folder)


def _numbered(lines: Iterator[str], path: Path, offset: int, limit: int, budget: int, more_beyond: bool) -> str:
    """The lines of ``path`` from ``offset`` (1-based), numbered, cut by line count and by character budget, with the
    offset to go on from. ``more_beyond`` says lines follow the ones given, which were not read (item 4280)."""
    shown: list[str] = []
    used: int = 0
    more: bool = False
    for index, line in enumerate(islice(lines, offset - 1, offset - 1 + limit)):
        rendered: str = f"{offset + index:>6}\t{truncate_middle(line.rstrip(chr(10)), _MAX_LINE_CHARS)}"
        if used + len(rendered) > budget and shown:
            more = True
            break
        shown.append(rendered)
        used += len(rendered) + 1
    else:
        more = more_beyond or next(lines, None) is not None
    if not shown:
        if more_beyond:
            return f"(line {offset} is not reached yet: the same call again goes on with the pages before it) {path}"
        return f"(empty file or offset {offset} is past the end) {path}"
    last: int = offset + len(shown) - 1
    if more:
        return "\n".join(shown) + f"\n[showing lines {offset}-{last}; pass offset={last + 1} to continue]"
    return "\n".join(shown) + f"\n[lines {offset}-{last}; end of file]"


def _file_lines(handle: TextIO) -> Iterator[str]:
    """Read universal-newline text in bounded chunks, keeping the head and tail of an overlong line."""
    while chunk := handle.readline(_TEXT_CHUNK_CHARS):
        if chunk.endswith("\n") or len(chunk) < _TEXT_CHUNK_CHARS:
            yield chunk
            continue
        prefix: str = chunk[:_MAX_LINE_CHARS]
        suffix: str = chunk[-_MAX_LINE_CHARS:]
        length: int = len(chunk)
        while chunk := handle.readline(_TEXT_CHUNK_CHARS):
            part: str = chunk.removesuffix("\n")
            length += len(part)
            suffix = (suffix + part)[-_MAX_LINE_CHARS:]
            if chunk.endswith("\n"):
                break
        yield truncate_middle_from_ends(prefix, suffix, length, _MAX_LINE_CHARS)


def _extracted_lines(text: str) -> Iterator[str]:
    """Page extracted text with the same line separators as ``str.splitlines()``."""
    start: int = 0
    for boundary in _EXTRACTED_BREAK.finditer(text):
        yield text[start : boundary.start()]
        start = boundary.end()
    if start < len(text):
        yield text[start:]


def _bounded_payload(handle: BinaryIO, path: Path) -> bytes:
    """Read a file for a reader that needs all its bytes, checking both its size and the actual read."""
    size: int = handle.seek(0, os.SEEK_END)
    if size <= _MAX_FILE_INPUT_BYTES:
        handle.seek(0)
        data: bytes = handle.read(_MAX_FILE_INPUT_BYTES + 1)
        size = len(data)
        if size <= _MAX_FILE_INPUT_BYTES:
            return data
    raise ToolExecutionError(
        "file is too large to read in full",
        {
            "path": str(path),
            "bytes": size,
            "limit": _MAX_FILE_INPUT_BYTES,
        },
    )


def _text_encoding(head: bytes) -> str | None:
    """What to read a file that starts with ``head`` as, ``None`` for a binary one. UTF-16 after its byte order mark
    is text (item 4329, Excel's "Unicode Text") when what follows reads as UTF-16 with no NUL character."""
    if bom_encoding(head) != "utf-16":
        return None if b"\0" in head else "utf-8"
    try:
        # Not the final part: the head may end in the middle of a character.
        text: str = codecs.getincrementaldecoder("utf-16")().decode(head)
    except UnicodeDecodeError:
        return None
    return None if "\0" in text else "utf-16"


def _read_blocking(path: Path, offset: int, limit: int, budget: int, max_edge: int, quality: int) -> ToolResult:
    with os.fdopen(_opened(path), "rb") as handle:
        return _read_held(handle, path, offset, limit, budget, max_edge, quality)


def _read_held(
    handle: BinaryIO, path: Path, offset: int, limit: int, budget: int, max_edge: int, quality: int
) -> ToolResult:
    """What ``read_file`` shows of the file open in ``handle``, which is the one at ``path``."""
    suffix: str = path.suffix.lower()
    if suffix in _IMAGE_SUFFIXES:
        raw: bytes = _bounded_payload(handle, path)
        drawn: bytes = drawn_by_macos(raw) if suffix in MACOS_IMAGE_SUFFIXES else raw
        encoded: EncodedImage = encode_image(drawn, max_edge, quality)
        return ok_with_images(f"Image {path.name}: {encoded.source_width}x{encoded.source_height}px", (encoded.image,))
    if suffix == ".pdf":
        # A PDF is paged by its lines like a text file's; only a part's pages are read (item 4280).
        text, whole = _pdf_part(handle, path, offset, limit, budget)
        if not text and whole:
            return ok("(the PDF contains no extractable text)")
        shown: str = _numbered(_extracted_lines(text), path, offset, limit, budget, not whole)
        return ok(f"{_picture_begun_before(text, offset)}{shown}")
    if names_office_file(path.name):
        # A Word, Excel or PowerPoint file reads as its text (dotagent.office), paged by its lines like a PDF's.
        head: bytes = handle.read(8)
        unreadable: str | None = unreadable_office_file(path.name, head)
        if unreadable is not None:
            raise ToolExecutionError(unreadable, {"path": str(path)})
        office: OfficeKind | None = office_kind(path.name, head)
        if office is not None:
            written: str = office_text(office, _bounded_payload(handle, path))
            if not written:
                return ok("(the file holds no text)")
            return ok(_numbered(_extracted_lines(written), path, offset, limit, budget, False))
    handle.seek(0)
    encoding: str | None = _text_encoding(handle.read(8192))
    if encoding is None:
        return ok(f"Binary file ({os.fstat(handle.fileno()).st_size} bytes): {path}")
    handle.seek(0)
    text_handle: io.TextIOWrapper = io.TextIOWrapper(handle, encoding=encoding, errors="replace")
    return ok(_numbered(_file_lines(text_handle), path, offset, limit, budget, False))


class ReadFileArgs(ToolArgs):
    path: str = Field(description="File to read. Relative paths resolve against the workspace.")
    offset: int | None = Field(default=None, ge=1, description="First line to return (1-based).")
    limit: int | None = Field(default=None, ge=1, description="Maximum number of lines to return.")


def _read_file_tool() -> RegisteredTool:
    def classify(args: ReadFileArgs, ctx: ToolContext) -> ActionInfo:
        return _read_action("read_file", resolve_path(args.path, ctx), ctx, "Read")

    async def run(args: ReadFileArgs, ctx: ToolContext, authorized: ActionInfo) -> ToolResult:
        desktop = ctx.runtime.config.desktop
        # The path as it was checked (item 681), not resolved again.
        path: Path = Path(authorized.target)
        read: ToolResult = await asyncio.to_thread(
            _read_blocking,
            path,
            args.offset or 1,
            args.limit or _DEFAULT_LINE_LIMIT,
            ctx.output_chars - _HEADROOM_CHARS,
            desktop.screenshot_max_edge,
            desktop.jpeg_quality,
        )
        # A page a crawl kept, an MCP answer kept whole and what a command fetched are read back as third parties'
        # (items 494 and 4058).
        return mark_untrusted(read) if holds_third_party(path, ctx.workspace) else read

    return make_path_tool(
        name="read_file",
        description=(
            "Read a text file with line numbers (also images, PDFs and Word, Excel and PowerPoint files). Use "
            "offset/limit for large files."
        ),
        args_model=ReadFileArgs,
        modes=ALL_MODES,
        parallel_safe=True,
        timeout_s=60.0,
        classify=classify,
        run=run,
    )


def journal_for(ctx: ToolContext, tool: str) -> JournalTarget:
    """Where ``tool`` notes a change of this run for ``dotx undo``, and how much it may copy."""
    return JournalTarget(
        directory=run_journal(ctx.runtime.undo_dir, ctx.run_id),
        tool=tool,
        max_file_bytes=ctx.runtime.config.agent.undo_max_file_bytes,
        max_run_bytes=ctx.runtime.config.agent.undo_max_run_bytes,
    )


def replace_in(folder: int, name: str, data: bytes, turn: WriteTurn) -> None:
    """Put ``data`` in the file ``name`` of the open folder ``folder`` through a temporary file beside it that takes
    its place at once: what is at ``name`` is replaced, never followed. A file that is there keeps its permission bits;
    a new one gets those of any program's new file, ``0o666`` less the umask, which the kernel takes off as it makes
    the file (item 556: a private ``0o600`` was no one's choice). Once the call of ``turn`` has ended, nothing is
    replaced (item 3703). Blocking."""
    try:
        held: os.stat_result | None = os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        held = None
    temp: str = f".{name}.{secrets.token_hex(8)}"
    handle: int = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, _NEW_FILE_MODE, dir_fd=folder)
    try:
        with os.fdopen(handle, "wb") as stream:
            if held is not None and stat.S_ISREG(held.st_mode):
                os.fchmod(stream.fileno(), held.st_mode & 0o777)
            stream.write(data)
        turn.begin()
        os.replace(temp, name, src_dir_fd=folder, dst_dir_fd=folder)
    except (OSError, WriteStopped):
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp, dir_fd=folder)
        raise


def atomic_write(path: Path, content: str, journal: JournalTarget) -> int:
    """Replace ``path`` with ``content`` through a temporary file (:func:`replace_in`). The change is noted in
    ``journal`` first; when that fails, the file is not changed."""
    return atomic_write_bytes(path, content.encode("utf-8"), journal, WriteTurn())


# One lock for each file being written (item 3703): between an edit's look that the file is still what it read and the
# replace, no other write of Dot's gets in. Per file, so a write that hangs on a dead disk holds up no other file's.
_writing: WeakValueDictionary[Path, threading.Lock] = WeakValueDictionary()
_writing_guard: threading.Lock = threading.Lock()


def write_lock(path: Path) -> threading.Lock:
    """The lock of the resolved ``path``, kept while a write holds or awaits it."""
    with _writing_guard:
        lock: threading.Lock = _writing.get(path) or threading.Lock()
        _writing[path] = lock
        return lock


def atomic_write_bytes(path: Path, data: bytes, journal: JournalTarget, turn: WriteTurn) -> int:
    """:func:`atomic_write` for bytes: a picture, which no text encoding makes."""
    with write_lock(path):
        return _replace_noted(path, data, journal, turn)


def _replace_read(path: Path, held: bytes, data: bytes, journal: JournalTarget, turn: WriteTurn) -> None:
    """:func:`atomic_write_bytes` for a change worked out from ``held``, the bytes read from ``path`` before it:
    refused when it holds anything else by now (item 3703), so what another program or run wrote there meanwhile stays.
    Its bytes are compared, since a time stamp also moves when nothing in the file did. Read back (:func:`read_back`)
    before another write of Dot's gets in."""
    with write_lock(path):
        if _held_bytes(path, len(held) + 1) != held:
            raise ToolExecutionError(
                "nothing was changed: the file changed since this edit read it; read it again and repeat the edit",
                {"path": str(path)},
            )
        _replace_noted(path, data, journal, turn)
        read_back(path, data)


def _replace_noted(path: Path, data: bytes, journal: JournalTarget, turn: WriteTurn) -> int:
    """Note the change of ``path`` in ``journal`` and replace it with ``data``, the file's lock held. A call that has
    ended notes no change and makes no folder (item 3836)."""
    with contextlib.suppress(FileNotFoundError, NotADirectoryError):
        if stat.S_ISDIR(os.lstat(path).st_mode):
            raise ToolExecutionError("path is a directory", {"path": str(path)})
    turn.check()
    note_change(journal, path, data)
    # Each folder opened in the one above, searched alone (a folder one may write in but not list is written too) and
    # never followed when it is a link: the path is the one checked, and a link a command put on it since is refused
    # (item 681).
    try:
        folder: int = held_folder(path.parent, make=True)
    except OSError as exc:
        raise _not_opened(path, exc) from exc
    try:
        replace_in(folder, path.name, data, turn)
    finally:
        os.close(folder)
    return len(data)


def _held_bytes(path: Path, most: int) -> bytes:
    """The first ``most`` bytes the regular file at the resolved ``path`` holds, opened as ``read_file`` opens it
    (:func:`_opened`): one more than are expected tells a longer file too, and never takes in a huge one. Blocking."""
    with os.fdopen(_opened(path), "rb") as handle:
        try:
            return handle.read(most)
        except OSError as exc:
            raise ToolExecutionError("the file could not be read", {"path": str(path), "error": str(exc)}) from exc


class ReadBackError(ToolExecutionError):
    """A write that changed its file but whose read-back did not show the bytes it meant (item 2568)."""


def read_back(path: Path, data: bytes) -> None:
    """Read the file at ``path`` back from disk after a write and raise unless it holds ``data``, the very bytes the
    write meant to put there (item 2568): a write so read back is held by its own record, and one that is not is a
    failed call, never a quiet success. It says that the bytes landed, not that they are the right ones. Blocking."""
    try:
        held: bytes = _held_bytes(path, len(data) + 1)
    except ToolExecutionError as exc:
        raise ReadBackError(
            "the file could not be read back after the write, so the write is not shown to have held; read it",
            {"path": str(path), "written_bytes": len(data), "error": exc.message},
        ) from exc
    if held != data:
        raise ReadBackError(
            "the file read back after the write does not hold the bytes written (something else changed it, or the "
            "disk did not keep them); read it, and write it again if it is wrong",
            {"path": str(path), "written_bytes": len(data), "read_bytes": len(held)},
        )


def held_write(text: str) -> ToolResult:
    """The result of a write that :func:`read_back` found held: its own record, so it leaves no act open (item 2568)."""
    return ok(text).model_copy(update={"read_back": True})


def unheld_write(error: ReadBackError) -> ToolResult:
    """The result of a write whose read-back failed: a failed call, with the error and its context, that still leaves
    the write's file act open, as the file on disk changed (item 2568)."""
    return fail(str(error)).model_copy(update={"unheld_write": True})


def _write_blocking(path: Path, content: str, journal: JournalTarget, turn: WriteTurn) -> int:
    """Write ``content`` to ``path`` (:func:`atomic_write`) and read it back (:func:`read_back`) before another write of
    Dot's gets in: the bytes written."""
    data: bytes = content.encode("utf-8")
    with write_lock(path):
        written: int = _replace_noted(path, data, journal, turn)
        read_back(path, data)
    return written


class WriteFileArgs(ToolArgs):
    path: str = Field(description="File to create or overwrite. Parent directories are created.")
    # Read by the name Anthropic's text editor tool gives it too (item 1902): Claude models sent ``file_text`` five
    # times in two days on the owner's Mac, each call refused and sent again.
    content: str = Field(
        validation_alias=AliasChoices("content", "file_text"), description="Complete new content of the file."
    )


def _write_file_tool() -> RegisteredTool:
    def classify(args: WriteFileArgs, ctx: ToolContext) -> ActionInfo:
        return _write_action("write_file", resolve_path(args.path, ctx), ctx, "Write")

    async def run(args: WriteFileArgs, ctx: ToolContext, authorized: ActionInfo) -> ToolResult:
        path: Path = Path(authorized.target)
        try:
            journal: JournalTarget = journal_for(ctx, "write_file")
            written: int = await in_write_turn(path, lambda turn: _write_blocking(path, args.content, journal, turn))
        except ReadBackError as exc:
            return unheld_write(exc)
        lines: int = args.content.count(chr(10)) + 1
        return held_write(f"Wrote {written} bytes ({lines} lines) to {path}; read back, the file holds them")

    return make_path_tool(
        name="write_file",
        description=(
            "Create or overwrite a file with the given content. Prefer edit_file for small changes. The change goes "
            "into the undo journal: it shows in Changes and can be undone."
        ),
        args_model=WriteFileArgs,
        modes=ACTING_MODES,
        parallel_safe=False,
        timeout_s=60.0,
        classify=classify,
        run=run,
    )


# How many lines an ambiguous edit names at most (item 1181).
_MAX_LINES_NAMED: int = 20
# How much of a file the search for the lines closest to a text that is not there reads (item 3703): weighing each of
# millions of lines, or one of megabytes, would take the call's whole time.
_MAX_LINES_WEIGHED: int = 20_000
_MAX_CHARS_WEIGHED: int = 4 * 1024 * 1024


class EditFileArgs(ToolArgs):
    path: str = Field(description="File to edit.")
    # Never empty (item 556): an empty text is found between every two characters, and replace_all wrote new there.
    # The names other agents' edit tools give them are read too (item 879): on the owner's Mac a model sent
    # ``new_text`` or ``new_string`` 17 times in two days, each a call refused and sent again.
    old: str = Field(
        min_length=1,
        validation_alias=AliasChoices("old", "old_text", "old_string"),
        description="Exact text to replace, including whitespace. Must be unique unless replace_all.",
    )
    new: str = Field(validation_alias=AliasChoices("new", "new_text", "new_string"), description="Replacement text.")
    replace_all: bool = Field(default=False, description="Replace every occurrence instead of requiring uniqueness.")


def _closest_lines(text: str, needle: str) -> str:
    """The lines of ``text`` closest to the first of ``needle``, among its first :data:`_MAX_LINES_WEIGHED` that are no
    longer than a line ``read_file`` shows whole."""
    stripped: str = needle.strip()
    first: str = stripped.splitlines()[0][:_MAX_LINE_CHARS] if stripped else ""
    lines: list[str] = text[:_MAX_CHARS_WEIGHED].splitlines()[:_MAX_LINES_WEIGHED]
    candidates: list[str] = difflib.get_close_matches(
        first, [line.strip() for line in lines if len(line) <= _MAX_LINE_CHARS], n=3, cutoff=0.6
    )
    return "; ".join(repr(candidate) for candidate in candidates)


def _lines_of(text: str, needle: str) -> list[int]:
    """The line (1-based) where each of the first ``_MAX_LINES_NAMED`` occurrences of ``needle`` in ``text`` starts,
    counted as :meth:`str.count` counts them (item 1181): an ambiguous edit names where its text is, so the model widens
    it from the lines it read rather than reading the file again. Numbers only, so a third party's file says nothing of
    its own through them."""
    found: list[int] = []
    line: int = 1
    counted: int = 0
    start: int = text.find(needle)
    while start != -1 and len(found) < _MAX_LINES_NAMED:
        line += text.count("\n", counted, start)
        counted = start
        found.append(line)
        start = text.find(needle, start + len(needle))
    return found


def _crlf_only(text: str) -> bool:
    """Whether ``text`` breaks its lines, every one of them, with CRLF."""
    return "\r\n" in text and "\n" not in text.replace("\r\n", "")


def _with_crlf(snippet: str) -> str:
    """``snippet`` with its lines broken by CRLF."""
    return snippet.replace("\r\n", "\n").replace("\n", "\r\n")


def _editable_bytes(path: Path) -> bytes:
    """What the file at ``path`` holds, for an edit of it; one too large is refused before it is read (item 3703)."""
    with os.fdopen(_opened(path), "rb") as handle:
        try:
            return _bounded_payload(handle, path)
        except ToolExecutionError as exc:
            raise ToolExecutionError(_TOO_LARGE_TO_EDIT, exc.context) from exc


def _raise_if_too_large(path: Path, held: bytes, old: str, new: str, replaced: int) -> None:
    """Refuse an edit of ``held`` whose result would be larger than a file ``edit_file`` takes, before it is built."""
    size: int = len(held) + replaced * (len(new.encode("utf-8")) - len(old.encode("utf-8")))
    if size > _MAX_FILE_INPUT_BYTES:
        raise ToolExecutionError(
            _TOO_LARGE_AFTER, {"path": str(path), "bytes_after": size, "limit": _MAX_FILE_INPUT_BYTES}
        )


def _edit_blocking(
    path: Path, old: str, new: str, replace_all: bool, journal: JournalTarget, workspace: Path, turn: WriteTurn
) -> str:
    """Replace ``old`` with ``new`` in the file and leave every other byte as it was: a file that breaks its lines with
    CRLF keeps them, and the old and the new text are taken with CRLF too (``read_file`` shows lines without it). Only
    UTF-8 text is edited; a file in another encoding is refused, saying so, rather than guessed at. When ``old`` is not
    found, the error names the file's closest lines, but for a file third parties wrote (item 494): an error does not
    mark the run untrusted."""
    held: bytes = _editable_bytes(path)
    try:
        text: str = held.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ToolExecutionError(
            "the file is not UTF-8 text, the only kind edit_file changes; change it with the shell instead",
            {"path": str(path), "byte_offset": exc.start},
        ) from exc
    if _crlf_only(text):
        old, new = _with_crlf(old), _with_crlf(new)
    occurrences: int = text.count(old)
    if occurrences == 0:
        closest: dict[str, str] = (
            {} if holds_third_party(path, workspace) else {"closest_lines": _closest_lines(text, old)}
        )
        raise ToolExecutionError(
            "the text to replace was not found; re-read the file and copy it exactly", {"path": str(path), **closest}
        )
    if occurrences > 1 and not replace_all:
        at_lines: list[JsonValue] = list(_lines_of(text, old))
        raise ToolExecutionError(
            f"the text occurs {occurrences} times; add surrounding context or set replace_all",
            {"path": str(path), "at_lines": at_lines},
        )
    _raise_if_too_large(path, held, old, new, occurrences)
    data: bytes = (text.replace(old, new) if replace_all else text.replace(old, new, 1)).encode("utf-8")
    _replace_read(path, held, data, journal, turn)
    return (
        f"Edited {path}: replaced {occurrences if replace_all else 1} occurrence(s); read back, the file holds the "
        "change"
    )


def _edit_file_tool() -> RegisteredTool:
    def classify(args: EditFileArgs, ctx: ToolContext) -> ActionInfo:
        return _write_action("edit_file", resolve_path(args.path, ctx), ctx, "Edit")

    async def run(args: EditFileArgs, ctx: ToolContext, authorized: ActionInfo) -> ToolResult:
        path: Path = Path(authorized.target)
        journal: JournalTarget = journal_for(ctx, "edit_file")
        try:
            message: str = await in_write_turn(
                path,
                lambda turn: _edit_blocking(path, args.old, args.new, args.replace_all, journal, ctx.workspace, turn),
            )
        except ReadBackError as exc:
            return unheld_write(exc)
        return held_write(message)

    return make_path_tool(
        name="edit_file",
        description=(
            "Replace exact text in a file. Fails if the text is missing or ambiguous, so copy it verbatim. The change "
            "goes into the undo journal: it shows in Changes and can be undone."
        ),
        args_model=EditFileArgs,
        modes=ACTING_MODES,
        parallel_safe=False,
        timeout_s=60.0,
        classify=classify,
        run=run,
    )


class ListDirArgs(ToolArgs):
    path: str = Field(description="Directory to list.")
    depth: int | None = Field(default=None, ge=1, le=4, description="How many levels to descend (default 1).")


# A folder opened to be listed: never through a link (item 681).
_LISTED: int = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _entry_line(entry: os.DirEntry[str], indent: str, directory: int) -> str:
    """A line of the listing for ``entry`` in the open folder ``directory``, read without following it: a link says
    where it leads, read from the link itself, and is never looked into."""
    try:
        status: os.stat_result = entry.stat(follow_symlinks=False)
    except OSError:
        return f"{indent}{entry.name}"
    if stat.S_ISLNK(status.st_mode):
        try:
            leads: str = os.readlink(entry.name, dir_fd=directory)
        except OSError:
            return f"{indent}{entry.name}  (link)"
        return f"{indent}{entry.name} -> {leads}  (link)"
    if stat.S_ISDIR(status.st_mode):
        return f"{indent}{entry.name}/"
    return f"{indent}{entry.name}  ({status.st_size} B)"


def _listed_folder(root: Path) -> int:
    """A descriptor of the folder at the resolved ``root``, to list: the folders above held (:func:`held_folder`), the
    folder itself opened in the last of them with no link followed. Blocking."""
    if root.parent == root:
        return os.open(root, _LISTED)
    above: int = held_folder(root.parent)
    try:
        return os.open(root.name, _LISTED, dir_fd=above)
    finally:
        os.close(above)


def _needs_parent_link_check(error: OSError) -> bool:
    """Whether opening a listed path failed in a way that a symlinked parent explains."""
    return isinstance(error, NotADirectoryError) or error.errno in (errno.ELOOP, errno.ENOTDIR)


def _list_open_error(root: Path, error: OSError, *, root_is_link: bool, parent_is_link: bool) -> ToolExecutionError:
    """Why ``list_dir`` could not open ``root``: missing, moved behind a link, a file, or another folder error."""
    if isinstance(error, FileNotFoundError):
        return ToolExecutionError("path does not exist", missing_path(root))
    if root_is_link or (parent_is_link and error.errno in (errno.ELOOP, errno.ENOTDIR)):
        return ToolExecutionError(_MOVED, {"path": str(root), "error": str(error)})
    if isinstance(error, NotADirectoryError) and not parent_is_link:
        return ToolExecutionError("path is not a directory", {"path": str(root)})
    return ToolExecutionError(f"a folder on the path cannot be opened: {error.strerror}", {"path": str(root)})


def _open_listed_root(root: Path) -> int:
    """Open ``root`` for ``list_dir``, refusing any link on the way without following it. Blocking."""
    try:
        return _listed_folder(root)
    except FileNotFoundError as exc:
        raise _list_open_error(root, exc, root_is_link=False, parent_is_link=False) from exc
    except OSError as exc:
        root_is_link: bool = root.is_symlink()
        check_parents: bool = not root_is_link and _needs_parent_link_check(exc)
        parent_is_link: bool = any(parent.is_symlink() for parent in root.parents) if check_parents else False
        raise _list_open_error(root, exc, root_is_link=root_is_link, parent_is_link=parent_is_link) from exc


def _entry_order(is_dir: bool, name: str) -> tuple[bool, str]:
    """Sort key placing directories before other entries, then case-insensitively by ``name``."""
    return (not is_dir, name.lower())


def _unreadable_line(level: int, reason: str | None) -> str:
    """The listing line for a folder at ``level`` that could not be opened or read."""
    return f"{'  ' * level}[unreadable: {reason}]"


def _can_descend(name: str, level: int, depth: int) -> bool:
    """Whether a subfolder named ``name`` at ``level`` is entered for a walk of ``depth``."""
    return level + 1 < depth and name not in _SKIPPED_DIRS


def _capped_listing(lines: list[str], limit: int) -> list[str]:
    """``lines``, with the cap notice at the end when ``limit`` stopped the walk."""
    if len(lines) < limit:
        return list(lines)
    return [*lines, f"[listing capped at {limit} entries]"]


def _entry_lines(directory: int, entry: os.DirEntry[str], level: int, depth: int, count: int, limit: int) -> list[str]:
    """The listing line for ``entry`` in ``directory`` and, when entered, the lines below it. Blocking."""
    head: str = _entry_line(entry, "  " * level, directory)
    if not _can_descend(entry.name, level, depth) or not entry.is_dir(follow_symlinks=False):
        return [head]
    try:
        inner: int = os.open(entry.name, _LISTED, dir_fd=directory)
    except OSError as exc:
        return [head, _unreadable_line(level + 1, exc.strerror)]
    try:
        return [head, *_walk_directory(inner, level + 1, depth, count + 1, limit)]
    finally:
        os.close(inner)


def _walk_directory(directory: int, level: int, depth: int, count: int, limit: int) -> list[str]:
    """The lines listed under the open ``directory`` at ``level``, stopping once ``limit`` is reached. Of the folder's
    entries, no more are held than the lines still free: each takes at least one. Blocking."""
    try:
        with os.scandir(directory) as listed:
            entries: list[os.DirEntry[str]] = heapq.nsmallest(
                limit - count,
                listed,
                key=lambda entry: _entry_order(entry.is_dir(follow_symlinks=False), entry.name),
            )
    except OSError as exc:
        return [_unreadable_line(level, exc.strerror)]
    lines: list[str] = []
    for entry in entries:
        if count + len(lines) >= limit:
            break
        lines.extend(_entry_lines(directory, entry, level, depth, count + len(lines), limit))
    return lines


def _walk(root: Path, depth: int) -> list[str]:
    """The listing of the folder at the resolved ``root``, opened and walked with no link followed (item 681): a link a
    command of the run put on the way since the call was allowed is refused, and a link inside is listed, not
    entered. Blocking."""
    limit: int = _LIST_LIMIT
    folder: int = _open_listed_root(root)
    try:
        lines: list[str] = _walk_directory(folder, 0, depth, 0, limit)
    finally:
        os.close(folder)
    return _capped_listing(lines, limit)


def _list_dir_tool() -> RegisteredTool:
    def classify(args: ListDirArgs, ctx: ToolContext) -> ActionInfo:
        return _read_action("list_dir", resolve_path(args.path, ctx), ctx, "List")

    async def run(args: ListDirArgs, ctx: ToolContext, authorized: ActionInfo) -> ToolResult:
        # The path as it was checked (item 681), not resolved again.
        path: Path = Path(authorized.target)
        depth: int = args.depth or 1
        lines: list[str] = await asyncio.to_thread(_walk, path, depth)
        listed: ToolResult = ok(f"{path}\n" + ("\n".join(lines) if lines else "(empty)"))
        # The name of a page or a download was chosen by others too (item 3896).
        named: bool = bool(lines) and await asyncio.to_thread(lists_third_party, path, depth, ctx.workspace)
        return mark_untrusted(listed) if named else listed

    return make_path_tool(
        name="list_dir",
        description="List a directory (directories first). Use depth for a shallow tree.",
        args_model=ListDirArgs,
        modes=ALL_MODES,
        parallel_safe=True,
        timeout_s=30.0,
        classify=classify,
        run=run,
    )


class RgOutput(FrozenModel):
    """What ripgrep answered: its exit code, what it printed and what it said of the paths it did not read. ``capped``
    when it printed more than :data:`_RG_STDOUT_BYTES` and was ended: ``stdout`` then holds whole lines only, the first
    ones, and ``code`` is 0, as for a search that found matches. When what it said passed :data:`_RG_STDERR_BYTES`,
    ``stderr`` holds the first whole lines of it and ``stderr_cut_lines`` how many lines it said; None when whole."""

    code: int | None
    stdout: str
    stderr: str
    stderr_cut_lines: int | None
    capped: bool


class RgErrors(FrozenModel):
    """What ripgrep said on stderr: the first bytes of it, how many lines it said, and whether ``kept`` is cut."""

    kept: bytes
    lines: int
    cut: bool


class Unread(FrozenModel):
    """The paths ripgrep said it did not read. When only the first of what it said was kept, ``paths`` are not all of
    them and ``cut_lines`` is how many lines it said; None when ``paths`` is all of them."""

    paths: tuple[str, ...]
    cut_lines: int | None


# The most of ripgrep's output kept (item 1956): a search for a word in a tree that holds it everywhere printed 397 MB
# to the call, which the tool then decoded and split into 1.8 M lines to show 300 of them: 1.8 GB of the daemon's
# memory. At about 70 bytes a line this is some 30 000 matches, a hundred times what is shown.
_RG_STDOUT_BYTES: int = 2 * 1024 * 1024
# What it says of the paths it did not read is a line each, and only the first few are listed; the rest is read and let
# go, as ripgrep blocks on a stderr nobody reads.
_RG_STDERR_BYTES: int = 256 * 1024
_RG_CHUNK_BYTES: int = 64 * 1024


async def _read_up_to(stream: asyncio.StreamReader, limit: int) -> tuple[bytes, bool]:
    """What ``stream`` gives, up to ``limit`` bytes, and whether it gave more: the rest is not read."""
    chunks: list[bytes] = []
    size: int = 0
    while True:
        chunk: bytes = await stream.read(_RG_CHUNK_BYTES)
        if chunk == b"":
            return b"".join(chunks), False
        chunks.append(chunk)
        size += len(chunk)
        if size > limit:
            return b"".join(chunks)[:limit], True


async def _drain_keeping(stream: asyncio.StreamReader, limit: int) -> RgErrors:
    """What ``stream`` gives, the first ``limit`` bytes of it kept and all its lines counted; the rest is read and let
    go, so that the process that writes to it never blocks on a full pipe."""
    kept: list[bytes] = []
    size: int = 0
    ended: int = 0
    last: bytes = b"\n"
    while True:
        chunk: bytes = await stream.read(_RG_CHUNK_BYTES)
        if chunk == b"":
            # A last line with no newline is a line too.
            lines: int = ended + (0 if last == b"\n" else 1)
            return RgErrors(kept=b"".join(kept), lines=lines, cut=size > limit)
        if size < limit:
            kept.append(chunk[: limit - size])
        size += len(chunk)
        ended += chunk.count(b"\n")
        last = chunk[-1:]


async def run_rg(arguments: list[str], confinement: tuple[str, ...], workspace: Path, env: dict[str, str]) -> RgOutput:
    """Run ripgrep in ``workspace``, started by ``confinement`` (the words of the run's sandbox, or none), and read its
    output as it comes, no more than :data:`_RG_STDOUT_BYTES` of it: a search that prints more is ended, and says so."""
    executable: str | None = shutil.which("rg", path=env.get("PATH"))
    if executable is None:
        raise ToolExecutionError("ripgrep (rg) is not installed or not on PATH", {"hint": "brew install ripgrep"})
    process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
        *confinement,
        executable,
        *arguments,
        cwd=str(workspace),
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    if process.stdout is None or process.stderr is None:
        raise ToolExecutionError("ripgrep was started without its output pipes", {"arguments": " ".join(arguments)})
    errors: asyncio.Task[RgErrors] = asyncio.create_task(_drain_keeping(process.stderr, _RG_STDERR_BYTES))
    try:
        out, capped = await _read_up_to(process.stdout, _RG_STDOUT_BYTES)
        if capped:
            # Enough was read: ripgrep is ended before it finishes walking and printing, which it could not, its
            # output no longer read.
            with contextlib.suppress(ProcessLookupError):
                process.kill()
        said_of: RgErrors = await errors
        await process.wait()
    finally:
        errors.cancel()
        # A tool timeout or a stopped run cancels the wait, not the search: end it so it stops walking the disk.
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
    text: str = out.decode("utf-8", errors="replace")
    if capped:
        # Whole lines only: the last one was cut where the cap fell.
        text = text[: text.rfind("\n") + 1]
    # Whole lines only: the last one was cut where the cap fell, and a line `_unread` cannot read fails the search.
    err: bytes = said_of.kept[: said_of.kept.rfind(b"\n") + 1] if said_of.cut else said_of.kept
    said: str = err.decode("utf-8", errors="replace")
    # A search ended at the cap has the exit code of one that found matches, 0, or 2 when it had said something of its
    # paths by then (the ones it did not read), as ripgrep's own would be.
    code: int | None = (_RG_ERROR if said_of.cut or said.strip() != "" else 0) if capped else process.returncode
    cut_lines: int | None = said_of.lines if said_of.cut else None
    return RgOutput(code=code, stdout=text, stderr=said, stderr_cut_lines=cut_lines, capped=capped)


def _cut_note(noun: str) -> str:
    """The line that says a search was ended at the cap of its output (:data:`_RG_STDOUT_BYTES`), so that how many more
    ``noun`` there are is not known."""
    mib: int = _RG_STDOUT_BYTES // (1024 * 1024)
    return f"\n[the search was ended at {mib} MiB of output: more {noun} are not shown, narrow it]"


def _capped(lines: list[str], noun: str) -> str:
    shown: list[str] = lines[:_SEARCH_LINE_LIMIT]
    suffix: str = f"\n[{len(lines) - len(shown)} more {noun} not shown]" if len(lines) > len(shown) else ""
    return "\n".join(shown) + suffix


def _unread(stderr: str) -> list[str] | None:
    """What ripgrep said of the paths it did not read, because it was not allowed to (the sandbox of a run refuses Dot's
    own files and the protected locations, macOS the folders it guards) or because macOS broke off the reading, when
    that is all it said; None when it said anything else, such as a pattern it cannot read or a path that does not
    exist."""
    lines: list[str] = [line for line in stderr.splitlines() if line.strip() != ""]
    said: list[str] = [found.group(1) for line in lines if (found := _UNREAD_PATH.fullmatch(line)) is not None]
    return said if lines and len(said) == len(lines) else None


def _not_read(searched: RgOutput) -> Unread | None:
    """What a search that met an error did not read, when paths it did not read are all that ripgrep is seen to have
    said; None when it met none, or said something else. A first line past what is kept leaves nothing to see, which
    is told rather than taken for a failure."""
    if searched.code != _RG_ERROR:
        return None
    if searched.stderr_cut_lines is not None and searched.stderr == "":
        return Unread(paths=(), cut_lines=searched.stderr_cut_lines)
    paths: list[str] | None = _unread(searched.stderr)
    return None if paths is None else Unread(paths=tuple(paths), cut_lines=searched.stderr_cut_lines)


def _pattern_fault(stderr: str) -> str | None:
    """ripgrep's reason the pattern it was given is not a regex it reads (item 1988), when that is what it said; None
    when it said anything else."""
    if stderr.startswith("rg: regex parse error:"):
        reason: re.Match[str] | None = _PARSE_REASON.search(stderr)
        return reason.group(1) if reason is not None else "regex parse error"
    literal: re.Match[str] | None = _NOT_ALLOWED.search(stderr)
    return literal.group(1) if literal is not None else None


def _missing(stderr: str, target: Path) -> bool:
    """Whether all ripgrep said is that ``target``, the path it was given, is not there (item 1283): the search fails
    as ``list_dir`` and ``read_file`` do for a path that does not exist, rather than as a failure of ripgrep's own. A
    file gone from below it while it read is still said as it is."""
    lines: list[str] = [line for line in stderr.splitlines() if line.strip() != ""]
    named: list[str] = [found.group(1) for line in lines if (found := _MISSING_PATH.fullmatch(line)) is not None]
    return lines != [] and len(named) == len(lines) and set(named) == {str(target)}


def _with_unread(found: str, unread: Unread) -> str:
    """``found``, with a note of the paths that were not read, so that what they hold is known to be left out."""
    kib: int = _RG_STDERR_BYTES // 1024
    if not unread.paths:
        return (
            f"{found}\n[ripgrep met an error that is not known: its first line is longer than the {kib} KiB kept of "
            "its error output, so paths may not have been read]"
        )
    shown: tuple[str, ...] = unread.paths[:_UNREAD_SHOWN]
    least: str = "" if unread.cut_lines is None else "at least "
    hidden: int = len(unread.paths) - len(shown)
    more: str = f"\n[{least}{hidden} more not shown]" if hidden else ""
    listed: str = "\n".join(shown)
    noted: str = f"{found}\n[Not read, so not in this answer ({least}{len(unread.paths)}):\n{listed}{more}]"
    if unread.cut_lines is None:
        return noted
    return (
        f"{noted}\n[ripgrep's error output ran to {unread.cut_lines} lines and only the first {kib} KiB were read: "
        "what the rest says, another error too, is not known]"
    )


class SearchFilesArgs(ToolArgs):
    # Also read as ``query`` (item 1176): on the owner's Mac a run on the Claude plan sent it four times, each call
    # refused and sent again.
    pattern: str = Field(
        validation_alias=AliasChoices("pattern", "query"),
        description=f"Regular expression to search for in file contents, in {_PATTERN_SYNTAX}.",
    )
    path: str | None = Field(default=None, description="Directory or file to search. Defaults to the workspace.")
    glob: str | None = Field(default=None, description="Only search files matching this glob, e.g. '*.py'.")
    ignore_case: bool = Field(default=False, description="Case-insensitive match.")


def _search_target(path: str | None, ctx: ToolContext) -> Path:
    """The resolved directory or file a search walks: ``path`` when given, else the workspace, resolved too so that a
    link in its own spelling is not taken for one put there since."""
    return resolve_path(path or ".", ctx)


def _refuse_linked(target: Path) -> None:
    """Raise when a link is on the authorized ``target`` now: ripgrep follows the links of a path it is given."""
    if any(part.is_symlink() for part in (target, *target.parents)):
        raise ToolExecutionError(_MOVED, {"path": str(target)})


async def _search_authorized(arguments: list[str], target: Path, ctx: ToolContext) -> RgOutput:
    """Run ripgrep for a search of the authorized ``target``, refused when a link is on it before or after (item 3707).
    ripgrep takes a path, not a folder held open as the other file tools do, so the look after it keeps back what a link
    that came since the first one led it to."""
    _refuse_linked(target)
    searched: RgOutput = await run_rg(arguments, run_sandbox(ctx).search, ctx.workspace, ctx.runtime.shell_env)
    _refuse_linked(target)
    return searched


def _search_rg_arguments(args: SearchFilesArgs, target: Path) -> list[str]:
    """The ripgrep arguments for ``search_files`` on ``target``."""
    options: list[str] = ["--line-number", "--no-heading", "--color", "never", "--max-columns", "300"]
    # A longer line is shown to that column, not only said to be left out (item 4329).
    options.append("--max-columns-preview")
    if args.ignore_case:
        options.append("-i")
    if args.glob:
        options.extend(["-g", args.glob])
    return [*options, "-e", args.pattern, "--", str(target)]


def _search_matches_text(lines: list[str], *, capped: bool, unread: Unread | None) -> str:
    """The formatted match lines of ``search_files``, with any cap note and unreadable paths."""
    cut: str = _cut_note("matches") if capped else ""
    rendered: str = _capped(lines, "matches") + cut
    if unread is None:
        return rendered
    return _with_unread(rendered if any(line.strip() for line in lines) else "No matches.", unread)


def _search_rg_error(code: int | None, stderr: str, pattern: str, target: Path) -> ToolExecutionError | ToolInputError:
    """The tool error for a failed ``search_files`` ripgrep exit once unreadable-path exits are ruled out."""
    if code == _RG_ERROR and _missing(stderr, target):
        return ToolExecutionError("path does not exist", missing_path(target))
    if code == _RG_ERROR and (fault := _pattern_fault(stderr)) is not None:
        # The model's pattern, not a failure of ripgrep's own (item 1988): told as an error of the call's input.
        return ToolInputError(
            f"The pattern has a regex syntax error ({fault}). search_files reads {_PATTERN_SYNTAX}.",
            {"pattern": pattern},
        )
    return ToolExecutionError("ripgrep failed", {"exit": code, "stderr": stderr[:500], "pattern": pattern})


def mask_previews(lines: Sequence[str], known: Sequence[str], held: Sequence[str]) -> list[str]:
    """ripgrep's ``lines`` with the piece of a secret masked that stands where it cut a long one: no mask of the whole
    value sees it there (item 4329)."""
    masked: list[str] = []
    for line in lines:
        cut: re.Match[str] | None = _PREVIEW_CUT.search(line)
        masked.append(
            line
            if cut is None
            else mask_held_at_cut(line[: cut.start()], known, held, at_start=False) + line[cut.start() :]
        )
    return masked


async def _masked_search(searched: RgOutput) -> RgOutput:
    """``searched`` with its cut lines masked (:func:`mask_previews`)."""
    known: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
    held: tuple[str, ...] = await asyncio.to_thread(all_held_values)
    lines: list[str] = await asyncio.to_thread(mask_previews, searched.stdout.splitlines(), known, held)
    return searched.model_copy(update={"stdout": "\n".join(lines)})


def _search_files_result(searched: RgOutput, pattern: str, target: Path, workspace: Path) -> ToolResult:
    """Turn ripgrep's ``searched`` output into ``search_files``'s result or raise its tool error."""
    if searched.code == 1:
        return ok("No matches.")
    unread: Unread | None = _not_read(searched)
    if searched.code != 0 and unread is None:
        raise _search_rg_error(searched.code, searched.stderr, pattern, target)
    lines: list[str] = searched.stdout.splitlines()
    found: ToolResult = ok(_search_matches_text(lines, capped=searched.capped, unread=unread))
    # A match in a page a crawl kept, an MCP answer kept whole or what a command fetched is read back as third
    # parties' (items 494 and 4058).
    return _marked_by_paths(found, lines, unread, target, workspace)


def _marked_by_paths(
    found: ToolResult, lines: list[str], unread: Unread | None, target: Path, workspace: Path
) -> ToolResult:
    """``found``, untrusted when a line it shows of ripgrep's answer ``lines``, or a path that could not be read, is a
    third-party file's."""
    shown: list[str] = lines[:_SEARCH_LINE_LIMIT]
    named: list[str] = shown if unread is None else [*shown, *unread.paths]
    return mark_untrusted(found) if matches_third_party(named, target, workspace) else found


def _search_files_tool() -> RegisteredTool:
    def classify(args: SearchFilesArgs, ctx: ToolContext) -> ActionInfo:
        return _read_action("search_files", _search_target(args.path, ctx), ctx, "Search in")

    async def run(args: SearchFilesArgs, ctx: ToolContext, authorized: ActionInfo) -> ToolResult:
        # The path as it was checked (item 681), not resolved again.
        target: Path = Path(authorized.target)
        searched: RgOutput = await _search_authorized(_search_rg_arguments(args, target), target, ctx)
        return _search_files_result(await _masked_search(searched), args.pattern, target, ctx.workspace)

    return make_path_tool(
        name="search_files",
        description="Search file contents with ripgrep (regex). Returns path:line:text.",
        args_model=SearchFilesArgs,
        modes=ALL_MODES,
        parallel_safe=True,
        timeout_s=60.0,
        classify=classify,
        run=run,
    )


class FindFilesArgs(ToolArgs):
    glob: str = Field(description="Glob such as '**/*.py' or '*.md'.")
    path: str | None = Field(default=None, description="Directory to search. Defaults to the workspace.")


def _find_files_tool() -> RegisteredTool:
    def classify(args: FindFilesArgs, ctx: ToolContext) -> ActionInfo:
        return _read_action("find_files", _search_target(args.path, ctx), ctx, "Find files in")

    async def run(args: FindFilesArgs, ctx: ToolContext, authorized: ActionInfo) -> ToolResult:
        # The path as it was checked (item 681), not resolved again.
        target: Path = Path(authorized.target)
        searched: RgOutput = await _search_authorized(
            ["--files", "--hidden", "-g", args.glob, "--", str(target)], target, ctx
        )
        code, stdout, stderr = searched.code, searched.stdout, searched.stderr
        if code == 1:
            return ok("No files matched.")
        cut: str = _cut_note("files") if searched.capped else ""
        unread: Unread | None = _not_read(searched)
        if unread is not None:
            read: list[str] = sorted(stdout.splitlines())
            found: str = _capped(read, "files") + cut if stdout.strip() != "" else "No files matched."
            return _marked_by_paths(ok(_with_unread(found, unread)), read, unread, target, ctx.workspace)
        if code == _RG_ERROR and _missing(stderr, target):
            raise ToolExecutionError("path does not exist", missing_path(target))
        if code != 0:
            raise ToolExecutionError("ripgrep failed", {"exit": code, "stderr": stderr[:500], "glob": args.glob})
        files: list[str] = sorted(stdout.splitlines())
        return _marked_by_paths(ok(_capped(files, "files") + cut), files, None, target, ctx.workspace)

    return make_path_tool(
        name="find_files",
        description="Find files by glob pattern (respects .gitignore).",
        args_model=FindFilesArgs,
        modes=ALL_MODES,
        parallel_safe=True,
        timeout_s=60.0,
        classify=classify,
        run=run,
    )


def build_file_tools() -> tuple[RegisteredTool, ...]:
    return (
        _read_file_tool(),
        _write_file_tool(),
        _edit_file_tool(),
        _list_dir_tool(),
        _search_files_tool(),
        _find_files_tool(),
    )
