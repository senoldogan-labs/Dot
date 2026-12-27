"""What the file tools make of a few inputs they read wrong before item 556: an empty text to replace, which edit_file
found between every two characters; an iPhone's photo (HEIC), which read_file could not draw; and a new file, which
write_file made private where any program makes it with the usual permission bits."""

import base64
import codecs
import errno
import io
import os
import random
import shutil
import stat
import tracemalloc
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from dotagent.core.errors import ToolExecutionError, ToolInputError
from dotagent.core.text import truncate_middle
from dotagent.tools import files
from dotagent.tools.base import RegisteredTool, ToolResult
from dotagent.tools.files import _read_blocking, atomic_write, build_file_tools
from dotagent.undo.journal import JournalTarget

MIB: int = 1024 * 1024
# A 16 by 12 picture in HEIC, as macOS's ImageIO writes it: the format an iPhone keeps its photos in.
HEIC: bytes = base64.b64decode(
    "AAAAJGZ0eXBoZWljAAAAAG1pZjFNaVBybWlhZk1pSEJoZWljAAABhm1ldGEAAAAAAAAAIWhkbHIAAAAAAAAAAHBpY3QAAAAAAAAAAAAAAAAAAAAA"
    "JGRpbmYAAAAcZHJlZgAAAAAAAAABAAAADHVybCAAAAABAAAADnBpdG0AAAAAAAEAAAAjaWluZgAAAAAAAQAAABVpbmZlAgAAAAABAABodmMxAAAA"
    "AOZpcHJwAAAAxWlwY28AAAATY29scm5jbHgAAgACAAaAAAAADGNsbGkAywBAAAAAFGlzcGUAAAAAAAAAEAAAAAwAAAAJaXJvdAAAAAAQcGl4aQAA"
    "AAADCAgIAAAAcWh2Y0MBA3AAAACwAAAAAAAe8AD8/fj4AAALA6AAAQAXQAEMAf//A3AAAAMAsAAAAwAAAwAecCShAAEAI0IBAQNwAAADALAAAAMA"
    "AAMAHqAUIEHAkw3iHuRZVNwICBgCogABAAlEAcBhcshAUyQAAAAZaXBtYQAAAAAAAAABAAEGgQIDBYaEAAAAHmlsb2MAAAAARAAAAQABAAAAAQAA"
    "AboAAAA+AAAAAW1kYXQAAAAAAAAATgAAADooAa+i+kaBfP/9iT//8cfsvuY59V/+o58j2L8v98RPdMsmf6Ag+cI52SAQ12G/yrQIvYV+CtwhJsiu"
)
# A 16 by 12 picture stored as it is and turned a quarter on show, as an iPhone stores a photo taken upright.
HEIC_ON_ITS_SIDE: bytes = base64.b64decode(
    "AAAAJGZ0eXBoZWljAAAAAG1pZjFNaVBybWlhZk1pSEJoZWljAAABw21ldGEAAAAAAAAAIWhkbHIAAAAAAAAAAHBpY3QAAAAAAAAAAAAAAAAAAAAAJGRp"
    "bmYAAAAcZHJlZgAAAAAAAAABAAAADHVybCAAAAABAAAADnBpdG0AAAAAAAEAAAA4aWluZgAAAAAAAgAAABVpbmZlAgAAAAABAABodmMxAAAAABVpbmZl"
    "AgAAAQACAABFeGlmAAAAABppcmVmAAAAAAAAAA5jZHNjAAIAAQABAAAA5mlwcnAAAADFaXBjbwAAABNjb2xybmNseAACAAIABoAAAAAMY2xsaQDLAEAA"
    "AAAUaXNwZQAAAAAAAAAQAAAADAAAAAlpcm90AwAAABBwaXhpAAAAAAMICAgAAABxaHZjQwEDcAAAALAAAAAAAB7wAPz9+PgAAAsDoAABABdAAQwB//8D"
    "cAAAAwCwAAADAAADAB5wJKEAAQAjQgEBA3AAAAMAsAAAAwAAAwAeoBQgQcCTDeIe5FlU3AgIGAKiAAEACUQBwGFyyEBTJAAAABlpcG1hAAAAAAAAAAEA"
    "AQaBAgMFhoQAAAAsaWxvYwAAAABEAAACAAEAAAABAAACGwAAAEkAAgAAAAEAAAH3AAAAJAAAAAFtZGF0AAAAAAAAAH0AAAAGRXhpZgAATU0AKgAAAAgA"
    "AQESAAMAAAABAAYAAAAAAAAAAABFKAGvo1kaYiP/EL/4f2WCprf3aDTT0H3Yw//+Z2X2/07SZMVt//MMlf+rY+PTqqyhiGg9Yxqnv9yft+Hkv7q1u4LZ"
    "XrnA"
)


def _journal(tmp_path: Path) -> JournalTarget:
    return JournalTarget(directory=tmp_path / "undo", tool="write_file", max_file_bytes=MIB, max_run_bytes=MIB)


def _umask() -> int:
    current: int = os.umask(0o022)
    os.umask(current)
    return current


async def test_an_empty_text_to_replace_is_refused_before_anything_runs() -> None:
    tool: RegisteredTool = next(tool for tool in build_file_tools() if tool.spec.name == "edit_file")
    with pytest.raises(ToolInputError, match="old"):
        await tool.prepare({"path": "a.txt", "old": "", "new": "X", "replace_all": True}, SimpleNamespace())  # type: ignore[arg-type]


def test_a_secret_a_long_line_is_cut_in_leaves_no_piece() -> None:
    """ripgrep cuts the line before any mask of the whole value sees it."""
    secret: str = "kX9-qT27vLmZp4Rw8sYd"
    cut: str = f"a.json:1:token={secret[:12]} [... omitted end of long line]"
    assert files.mask_previews([cut, "a.py:2:whole"], (), (secret,)) == [
        "a.json:1:token=*** [... omitted end of long line]",
        "a.py:2:whole",
    ]


@pytest.mark.skipif(shutil.which("rg") is None, reason="needs ripgrep")
async def test_a_match_in_a_long_line_shows_the_start_of_the_line(tmp_path: Path) -> None:
    """Item 4329: a line over 300 characters was only said to be left out."""
    (tmp_path / "long.csv").write_text("needle," + "x" * 400 + "\n", encoding="utf-8")
    arguments: list[str] = files._search_rg_arguments(files.SearchFilesArgs(pattern="needle"), tmp_path)
    searched: files.RgOutput = await files.run_rg(arguments, (), tmp_path, dict(os.environ))
    assert ":1:needle,xxx" in searched.stdout


@pytest.mark.parametrize(
    "mark_and_codec", [(codecs.BOM_UTF16_LE, "utf-16-le"), (codecs.BOM_UTF16_BE, "utf-16-be")], ids=["le", "be"]
)
def test_a_utf16_text_file_with_its_byte_order_mark_is_read_as_text(
    tmp_path: Path, mark_and_codec: tuple[bytes, str]
) -> None:
    """Item 4329: Excel's "Unicode Text" was called a binary file."""
    mark, codec = mark_and_codec
    sheet: Path = tmp_path / "sheet.txt"
    sheet.write_bytes(mark + "Name\tTotal\r\nÖzge\t12\r\n".encode(codec))
    read: ToolResult = _read_blocking(sheet, 1, 100, 10_000, 1568, 80)
    assert read.text == "     1\tName\tTotal\n     2\tÖzge\t12\n[lines 1-2; end of file]"


@pytest.mark.parametrize("data", [b"\0\0\1\0" * 4, bytes(range(256))], ids=["nul_character", "no_utf16"])
def test_a_binary_file_that_starts_like_a_byte_order_mark_stays_binary(tmp_path: Path, data: bytes) -> None:
    blob: Path = tmp_path / "blob.bin"
    blob.write_bytes(codecs.BOM_UTF16_LE + data)
    read: ToolResult = _read_blocking(blob, 1, 100, 10_000, 1568, 80)
    assert read.text.startswith("Binary file (")


@pytest.mark.macos
def test_a_heic_photo_is_read_as_an_image(tmp_path: Path) -> None:
    photo: Path = tmp_path / "IMG_0001.HEIC"
    photo.write_bytes(HEIC)
    read: ToolResult = _read_blocking(photo, 1, 100, 10_000, 1568, 80)
    assert (read.is_error, read.text, len(read.images)) == (False, "Image IMG_0001.HEIC: 16x12px", 1)


def test_read_file_consumes_only_a_page_and_rejects_oversized_binary_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    consumed: int = 0

    def lines() -> Iterator[str]:
        nonlocal consumed
        for index in range(1, 2001):
            consumed += 1
            yield f"line {index}\n"

    path: Path = tmp_path / "lines.txt"
    page: str = files._numbered(lines(), path, 5, 2000, 29, False)
    assert page.splitlines() == ["     5\tline 5", "     6\tline 6", "[showing lines 5-6; pass offset=7 to continue]"]
    assert consumed == 7

    class BoundedLines(io.StringIO):
        def readline(self, size: int = -1) -> str:
            assert 0 < size <= 8192
            return super().readline(size)

    long_line: str = "ä" * 9999 + "end"
    with BoundedLines(f"before\r\n{long_line}\r\nafter", newline=None) as handle:
        assert [line.rstrip("\n") for line in files._file_lines(handle)] == [
            "before",
            truncate_middle(long_line, 2000),
            "after",
        ]

    class OversizedPayload(io.BytesIO):
        def read(self, size: int = -1) -> bytes:
            pytest.fail("the oversized payload must be rejected before reading it")

        def fileno(self) -> int:
            return held.fileno()

    binary: io.BytesIO = OversizedPayload(b"%PDF-" + bytes(256))
    monkeypatch.setattr(files, "_MAX_FILE_INPUT_BYTES", 64)
    with Path(__file__).open("rb") as held, pytest.raises(ToolExecutionError, match="too large"):
        files._read_held(binary, tmp_path / "oversized.pdf", 1, 10, 2000, 512, 80)


@pytest.mark.macos
def test_a_heic_photo_stored_on_its_side_is_read_as_it_is_held(tmp_path: Path) -> None:
    photo: Path = tmp_path / "IMG_0002.HEIC"
    photo.write_bytes(HEIC_ON_ITS_SIDE)
    read: ToolResult = _read_blocking(photo, 1, 100, 10_000, 1568, 80)
    assert (read.is_error, read.text, len(read.images)) == (False, "Image IMG_0002.HEIC: 12x16px", 1)


@pytest.mark.macos
def test_a_new_file_gets_the_usual_permission_bits_and_a_file_that_was_there_keeps_its_own(tmp_path: Path) -> None:
    made: Path = tmp_path / "site" / "index.html"
    atomic_write(made, "<p>Hello</p>\n", _journal(tmp_path))
    kept: Path = tmp_path / "private.txt"
    kept.write_text("one\n", encoding="utf-8")
    kept.chmod(0o600)
    atomic_write(kept, "two\n", _journal(tmp_path))
    assert stat.S_IMODE(made.stat().st_mode) == 0o666 & ~_umask()
    assert stat.S_IMODE(kept.stat().st_mode) == 0o600
    assert sorted(entry.name for entry in made.parent.iterdir()) == ["index.html"]


def test_walk_pure_helpers_classify_open_errors_order_skip_and_cap_entries(tmp_path: Path) -> None:
    target: Path = tmp_path / "notes"
    no_file: OSError = FileNotFoundError(errno.ENOENT, "No such file", str(target))
    missing: ToolExecutionError = files._list_open_error(target, no_file, root_is_link=False, parent_is_link=False)
    assert (missing.message, missing.context) == (
        "path does not exist",
        {"path": str(target), "nearest_existing_folder": str(tmp_path)},
    )
    loop: OSError = OSError(errno.ELOOP, "Too many levels of symbolic links")
    moved: ToolExecutionError = files._list_open_error(target, loop, root_is_link=False, parent_is_link=True)
    assert "is a link now" in moved.message and moved.context["path"] == str(target)
    not_dir_err: OSError = NotADirectoryError(errno.ENOTDIR, "Not a directory")
    not_dir: ToolExecutionError = files._list_open_error(target, not_dir_err, root_is_link=False, parent_is_link=False)
    assert not_dir.message == "path is not a directory"
    denied_err: OSError = PermissionError(errno.EACCES, "Permission denied")
    denied: ToolExecutionError = files._list_open_error(target, denied_err, root_is_link=False, parent_is_link=False)
    assert denied.message == "a folder on the path cannot be opened: Permission denied"
    assert not files._needs_parent_link_check(denied_err)
    assert files._needs_parent_link_check(loop)
    items: list[tuple[bool, str]] = [(False, "zeta.txt"), (True, "Beta"), (False, "Alpha.txt"), (True, "alpha")]
    ordered: list[str] = [name for _, name in sorted(items, key=lambda item: files._entry_order(item[0], item[1]))]
    assert ordered == ["alpha", "Beta", "Alpha.txt", "zeta.txt"]
    assert files._can_descend("src", 0, 2)
    assert not files._can_descend("src", 1, 2)
    assert not files._can_descend(".git", 0, 4)
    assert files._unreadable_line(2, "Permission denied") == "    [unreadable: Permission denied]"
    assert files._capped_listing(["a.txt  (1 B)"], 2) == ["a.txt  (1 B)"]
    assert files._capped_listing(["a/", "b/"], 2) == ["a/", "b/", "[listing capped at 2 entries]"]


def test_search_files_pure_helpers_build_args_format_matches_and_classify_errors(tmp_path: Path) -> None:
    target: Path = tmp_path / "src"
    plain: files.SearchFilesArgs = files.SearchFilesArgs(pattern="needle")
    assert files._search_rg_arguments(plain, target) == [
        "--line-number",
        "--no-heading",
        "--color",
        "never",
        "--max-columns",
        "300",
        "--max-columns-preview",
        "-e",
        "needle",
        "--",
        str(target),
    ]
    filtered: files.SearchFilesArgs = files.SearchFilesArgs(pattern="needle", glob="*.py", ignore_case=True)
    assert files._search_rg_arguments(filtered, target)[6:10] == ["--max-columns-preview", "-i", "-g", "*.py"]
    assert files._search_matches_text(["a.py:1:needle"], capped=False, unread=None) == "a.py:1:needle"
    capped_text: str = files._search_matches_text(["a.py:1:needle"], capped=True, unread=None)
    assert capped_text == "a.py:1:needle" + files._cut_note("matches")
    unread_item: files.Unread = files.Unread(
        paths=(f"{target}/secret: Permission denied (os error 13)",), cut_lines=None
    )
    empty_unread: str = files._search_matches_text(["   "], capped=False, unread=unread_item)
    assert empty_unread.startswith("No matches.\n[Not read, so not in this answer (1):\n")
    matched_unread: str = files._search_matches_text(["a.py:1:needle"], capped=False, unread=unread_item)
    assert matched_unread.startswith("a.py:1:needle\n[Not read, so not in this answer (1):\n")
    missing_stderr: str = f"rg: {target}: No such file or directory (os error 2)\n"
    missing_err: Exception = files._search_rg_error(2, missing_stderr, "needle", target)
    assert isinstance(missing_err, ToolExecutionError)
    assert (missing_err.message, missing_err.context) == ("path does not exist", files.missing_path(target))
    assert files.missing_path(tmp_path / "gone" / "a.py")["nearest_existing_folder"] == str(tmp_path)
    syntax_err: Exception = files._search_rg_error(2, "rg: regex parse error:\nerror: unclosed group\n", "(", target)
    assert isinstance(syntax_err, ToolInputError) and "unclosed group" in syntax_err.message
    literal_stderr: str = 'rg: the literal "\\n" is not allowed in a regex\n'
    literal_err: Exception = files._search_rg_error(2, literal_stderr, "\\n", target)
    assert isinstance(literal_err, ToolInputError) and "not allowed in a regex" in literal_err.message
    failed_err: Exception = files._search_rg_error(2, "rg: unexpected failure\n", "needle", target)
    assert isinstance(failed_err, ToolExecutionError) and failed_err.message == "ripgrep failed"


def _every_line(folder: int, level: int, depth: int) -> list[str]:
    """The listing as ``list_dir`` made it before item 3713, the whole of each folder held and sorted, with no cap."""
    with os.scandir(folder) as listed:
        entries: list[os.DirEntry[str]] = sorted(
            listed, key=lambda entry: files._entry_order(entry.is_dir(follow_symlinks=False), entry.name)
        )
    lines: list[str] = []
    for entry in entries:
        lines.append(files._entry_line(entry, "  " * level, folder))
        if files._can_descend(entry.name, level, depth) and entry.is_dir(follow_symlinks=False):
            inner: int = os.open(entry.name, os.O_RDONLY, dir_fd=folder)
            try:
                lines.extend(_every_line(inner, level + 1, depth))
            finally:
                os.close(inner)
    return lines


def test_a_listing_that_holds_only_what_it_can_show_says_what_one_of_the_whole_folders_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    random_tree: random.Random = random.Random(3713)
    folders: list[Path] = [tmp_path]
    for number in range(60):
        made: Path = random_tree.choice(folders) / f"{random_tree.choice('aBcD_.')}{number}"
        if random_tree.random() < 0.3:
            made.mkdir()
            folders.append(made)
        else:
            made.write_text("x" * number, encoding="utf-8")
    (tmp_path / "out").symlink_to(tmp_path)
    for depth in (1, 4):
        folder: int = os.open(tmp_path, os.O_RDONLY)
        try:
            whole: list[str] = _every_line(folder, 0, depth)
        finally:
            os.close(folder)
        for limit in range(1, len(whole) + 2):
            monkeypatch.setattr(files, "_LIST_LIMIT", limit)
            assert files._walk(tmp_path, depth) == files._capped_listing(whole[:limit], limit), (depth, limit)


def test_a_listing_of_a_large_folder_holds_no_more_entries_than_it_can_show(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for number in range(5000):
        (tmp_path / f"f{number:04}").touch()
    monkeypatch.setattr(files, "_LIST_LIMIT", 10)
    tracemalloc.start()
    try:
        lines: list[str] = files._walk(tmp_path, 1)
        peak: int = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert lines[0] == "f0000  (0 B)" and len(lines) == 11
    # The 5,000 entries held at once take more than this by their names alone, some 50 bytes each.
    assert peak < 100_000, peak
