"""Text too long for one result, kept in a file in the workspace (items 494 and 4058): an MCP answer and a shell
command's output are kept the same way, in a folder of their own, and the result shows what fits and says where the
rest is and the line to read on from. The caller masks the text before it is kept; nothing here reads it."""

import contextlib
import os
import re
import time
from pathlib import Path

from dotagent.core.held import workspace_folder, write_new

_NAME_CHARS: int = 60
_UNSAFE_NAME: re.Pattern[str] = re.compile(r"[^A-Za-z0-9_.-]+")
# The end of a name :func:`kept_file_name` gives: when it was kept, and the start of the nonce.
_KEPT_NAME: re.Pattern[str] = re.compile(r"-\d{8}-\d{6}-[0-9a-f]{1,6}\.txt$")


# The line ends ``read_file`` counts (its universal newlines): a kept file is read back by its lines, so they are
# counted and cut here the same way, and no other separator (a form feed, a line separator) makes a line of it.
_LINE_END: re.Pattern[str] = re.compile(r"\r\n|\r|\n")


def _lines(body: str) -> list[tuple[int, int, int]]:
    """The lines of ``body`` as ``read_file`` reads them: each line's start, its end without its line end, and the
    next line's start. A body ending in a line end has no line after it."""
    lines: list[tuple[int, int, int]] = []
    start: int = 0
    for end in _LINE_END.finditer(body):
        lines.append((start, end.start(), end.end()))
        start = end.end()
    if start < len(body):
        lines.append((start, len(body), len(body)))
    return lines


def line_count(body: str) -> int:
    """How many lines ``read_file`` reads in ``body``."""
    return len(_lines(body))


def leading_lines(body: str, budget: int) -> tuple[str, int]:
    """The whole lines at the start of ``body`` that ``budget`` characters hold, and how many they are; when not even
    the first does, its first ``budget`` characters and 0. What is shown is a slice of ``body``, its own line ends
    kept, never rewritten."""
    lines: list[tuple[int, int, int]] = _lines(body)
    for count, (_start, _end, after) in enumerate(lines):
        if after > budget:
            return (body[: lines[count - 1][1]], count) if count else (body[:budget], 0)
    return body, len(lines)


def trailing_lines(body: str, budget: int) -> tuple[str, int]:
    """The whole lines at the end of ``body`` that ``budget`` characters hold, and how many they are; when not even
    the last does, its last ``budget`` characters and 0. A slice of ``body``, as :func:`leading_lines` shows."""
    lines: list[tuple[int, int, int]] = _lines(body)
    used: int = 0
    for count, (start, end, after) in enumerate(reversed(lines)):
        used += (end - start) + max(after - end, 1)
        if used > budget:
            if not count:
                return (body[-budget:] if budget else "", 0)
            return body[lines[len(lines) - count][0] : lines[-1][1]], count
    return body, len(lines)


def kept_file_name(parts: tuple[str, ...], nonce: str) -> str:
    """The name of a kept file: ``parts`` made safe, when it was kept, and the start of ``nonce``, so two kept in the
    same second are two files."""

    def safe(name: str) -> str:
        return _UNSAFE_NAME.sub("_", name)[:_NAME_CHARS]

    return f"{'-'.join(safe(part) for part in parts)}-{time.strftime('%Y%m%d-%H%M%S')}-{nonce[:6]}.txt"


def write_kept(workspace: Path, folder_name: str, name: str, body: str) -> Path:
    """Keep ``body`` as the new file ``name`` in the workspace's folder ``folder_name``, made and opened with no link
    followed on the way (item 681): a link a command of the run put there does not have the daemon write elsewhere.
    A write that fails part way leaves no partial file behind (:func:`write_new`). Blocking."""
    folder: int = workspace_folder(workspace, (folder_name,), make=True)
    try:
        write_new(folder, name, body.encode("utf-8"))
    finally:
        os.close(folder)
    return workspace / folder_name / name


def drop_old(workspace: Path, folder_name: str, before: float) -> None:
    """Take away the files :func:`kept_file_name` named in the workspace's folder ``folder_name`` that were last written
    before ``before`` (epoch seconds). The names are read by the folder's path, and each file is looked at and taken
    away through the held folder, so a link put in the folder's place loses nothing elsewhere. Blocking."""
    folder: int = workspace_folder(workspace, (folder_name,), make=True)
    try:
        for name in os.listdir(workspace / folder_name):
            if _KEPT_NAME.search(name) is None:
                continue
            with contextlib.suppress(FileNotFoundError):
                if os.stat(name, dir_fd=folder, follow_symlinks=False).st_mtime < before:
                    os.unlink(name, dir_fd=folder)
    finally:
        os.close(folder)


def kept_note(path: Path, body: str, offset: int, above: str, subject: str, kept: str, closing: str) -> str:
    """Dot's words after what a result shows of a text kept in ``path``: how long it is, what is above (``above``),
    where ``kept`` is, and how to read the rest from ``offset``. ``subject`` names the text ("The answer", "The
    output"); ``closing`` is what else there is to say of the file, or ""."""
    total: int = line_count(body)
    return (
        f"[{subject} is {len(body)} characters in {total} lines, more than one result holds: {above}, and {kept} "
        f"is in {path}. Read on with read_file at offset={offset}, search it with search_files, or cut a long line "
        f"with shell (jq, head -c).{f' {closing}' if closing else ''}]"
    )
