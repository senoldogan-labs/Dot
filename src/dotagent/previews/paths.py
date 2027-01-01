"""Which files the panel beside a chat shows, how it shows each, and which it opens in their application on the Mac.

The panel shows a file under the workspace, or under the home folder outside any hidden folder and outside
``~/Library``, except for the folders cloud drives keep the files they sync in (OneDrive and the others in
``~/Library/CloudStorage``, iCloud Drive in ``~/Library/Mobile Documents``). A path is judged once its links are
followed, so a link cannot lead out of those places. Dot's own files (its database, its token, its keys) are in
``~/Library/Application Support/Dot`` and never shown, the workspace in it aside.

What the panel draws is told by the file's first bytes, its suffix aside for Office files and tables: a PDF, an image
of a kind every browser draws, a video or a sound it plays (item 2671), a Word document, an Excel workbook, a
presentation, a CSV or TSV table, or text. A file of any other kind is ``other``: the panel shows its facts.

A path that is neither absolute nor under ``~/`` is a file of the workspace, as an agent names one it made in a message
(``README.md``, ``site/index.html``): the workspace's own, else the newest file in it whose path ends so (item 1077).
When the chat it was named in is known, a bare or relative name is first matched against the paths that chat's own runs
wrote or read (``named``, newest first), so a file made outside the workspace opens by its bare name too, and then
against the folders its commands ran in or named (``in_folders``, item 4037); every match still passes the same place
rules, and with no chat the workspace search is all there is (item 3307).

Only documents open in their application (``OPENED_SUFFIXES``): a script, a page or an application would run.
"""

import os
import re
from collections import deque
from collections.abc import Callable, Collection, Iterable, Sequence
from functools import cache
from pathlib import Path
from typing import Literal

from dotagent.core.errors import InvalidValueError, NotFoundError
from dotagent.core.logs import get_logger
from dotagent.office import OfficeKind, office_kind, unreadable_office_file
from dotagent.web.text import document_kind

type ShownKind = Literal[
    "pdf", "image", "video", "audio", "document", "workbook", "presentation", "table", "text", "other"
]
# The first bytes a file is told by.
HEAD_BYTES: int = 4096
# The images every browser draws, by their first bytes (a WebP file's are RIFF, its size, then WEBP).
_IMAGE_MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)
# The brands of a file of the ISO media format (``ftyp``) that hold a picture, not a video: HEIC and AVIF photos, JPEG
# 2000 pictures and Canon's raw photos.
_PICTURE_BRANDS: frozenset[bytes] = frozenset(
    {
        b"heic",
        b"heix",
        b"hevc",
        b"hevx",
        b"heim",
        b"heis",
        b"mif1",
        b"msf1",
        b"avif",
        b"avis",
        b"jp2 ",
        b"jpx ",
        b"crx ",
    }
)
# The brands of a file of the ISO media format that hold a sound alone: Apple's M4A, audiobook and protected song.
_SOUND_BRANDS: frozenset[bytes] = frozenset({b"M4A ", b"M4B ", b"M4P "})
# The sounds a player plays, by their first bytes (a WAV file's are RIFF, its size, then WAVE; an AIFF file's FORM, its
# size, then AIFF).
_SOUND_MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"ID3", "audio/mpeg"),
    (b"OggS", "audio/ogg"),
    (b"fLaC", "audio/flac"),
)
# A table's cells are split by its suffix's delimiter.
TABLE_DELIMITERS: dict[str, str] = {".csv": ",", ".tsv": "\t"}
OPENED_SUFFIXES: frozenset[str] = frozenset(
    {
        ".pdf",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".heic",
        ".mp4",
        ".mov",
        ".m4v",
        ".mp3",
        ".m4a",
        ".wav",
        ".docx",
        ".doc",
        ".xlsx",
        ".xlsm",
        ".xls",
        ".pptx",
        ".ppt",
        ".pages",
        ".numbers",
        ".key",
        ".odt",
        ".ods",
        ".odp",
        ".rtf",
        ".csv",
        ".tsv",
        ".txt",
        ".md",
        ".json",
        ".log",
        ".yaml",
        ".yml",
    }
)
# The folders of ~/Library that hold a person's own files: those cloud drives sync. Names of ~/Library are compared
# without their case, as the Mac's disk finds a file whatever case its path is written in (item 215).
_LIBRARY: str = "library"
# The ways a command writes the home folder before a path, read as ``~/``.
_HOME_VARIABLE: tuple[str, ...] = ("$HOME/", "${HOME}/")
_CLOUD_FOLDERS: frozenset[str] = frozenset({"cloudstorage", "mobile documents"})
# What ``shlex.split`` reads in a command beside plain characters: a quotation, and a character after a ``\``. These
# patterns give back nothing they took, so a line made to be slow is read once too.
_QUOTATION: str = r"""'[^']*+'|"(?:[^"\\]++|\\.)*+"|\\."""
_QUOTED: re.Pattern[str] = re.compile(_QUOTATION, re.DOTALL)
_WORD: re.Pattern[str] = re.compile(rf"""(?:[^ \t\r\n'"\\]++|{_QUOTATION})++""", re.DOTALL)
# A command with no quotation left open and no ``\`` at its end.
_CLOSED: re.Pattern[str] = re.compile(rf"""(?:[^'"\\]++|{_QUOTATION})*+""", re.DOTALL)
# What a ``\`` escapes in double quotes; before another character there it stands for itself.
_ESCAPED: re.Pattern[str] = re.compile(r"""\\(["\\])""")


log = get_logger(__name__)

# The files of the workspace that have a case-folded name.
type FilesNamed = Callable[[str], Sequence[Path]]
# The entries the search of the workspace for a file named by the end of its path looks at at most, so that a name in
# a big workspace (a project and its packages) is found in a moment or not at all.
_SEARCHED_ENTRIES: int = 20_000
# The folders the search does not go into: the packages a project installs and the files a build makes, which hold
# tens of thousands of entries and no file an agent names in a message.
_SKIPPED_FOLDERS: frozenset[str] = frozenset(
    {"node_modules", "__pycache__", "venv", "site-packages", "Pods", "DerivedData", "target", "bower_components"}
)


def whole_path(raw: str) -> bool:
    """Whether ``raw`` is absolute or under ``~/``: it says by itself where its file is."""
    return raw.startswith(("/", "~/"))


def _absolute(whole: str, home: Path) -> str:
    """``whole`` (absolute or under ``~/``) with ``~/`` read as ``home``."""
    return str(home / whole.removeprefix("~/")) if whole.startswith("~/") else whole


def _named(raw: str, home: Path, workspace: Path, files: FilesNamed) -> Path:
    path: Path = Path(_absolute(raw, home))
    return path if path.is_absolute() else _in_workspace(raw, workspace, files)


def _workspace_parts(raw: str) -> tuple[str, ...]:
    """The case-folded parts of the relative workspace path ``raw``; ``InvalidValueError`` when ``raw`` climbs out
    (``..``) or names nothing."""
    parts: tuple[str, ...] = Path(raw).parts
    if not parts or ".." in parts:
        raise InvalidValueError("a path in the workspace names a file in it", {"path": raw})
    return tuple(part.casefold() for part in parts)


def _searched_folder(name: str) -> bool:
    """Whether the workspace search walks into a folder named ``name``: neither hidden nor in ``_SKIPPED_FOLDERS``."""
    return not name.startswith(".") and name not in _SKIPPED_FOLDERS


def _ends_with_parts(path: Path, wanted: tuple[str, ...]) -> bool:
    """Whether ``path`` ends with the case-folded ``wanted`` parts, its case aside."""
    return tuple(part.casefold() for part in path.parts[-len(wanted) :]) == wanted


def _folder_entries(folder: Path) -> list[os.DirEntry[str]]:
    """The entries of ``folder``, or none when the disk will not read it."""
    try:
        return list(os.scandir(folder))
    except OSError as error:
        log.warning("workspace_folder_unread", folder=str(folder), error=error.strerror)
        return []


def _matching_entries(entries: Sequence[os.DirEntry[str]], names: Collection[str]) -> tuple[list[Path], list[Path]]:
    """The subfolders to walk next and the non-link files with one of the case-folded ``names`` among ``entries``."""
    folders: list[Path] = []
    matches: list[Path] = []
    for entry in entries:
        # A link is left out: one that leads nowhere, or to a file the panel refuses, would hide a file it shows.
        if entry.is_symlink():
            continue
        if entry.is_dir():
            if _searched_folder(entry.name):
                folders.append(Path(entry.path))
        elif entry.name.casefold() in names:
            matches.append(Path(entry.path))
    return folders, matches


def _search_workspace(names: Collection[str], workspace: Path) -> dict[str, list[Path]]:
    """Every non-link file under ``workspace`` with one of the case-folded ``names``, by its name: one walk for them
    all, folder by folder from the top up to ``_SEARCHED_ENTRIES`` entries."""
    found: dict[str, list[Path]] = {name: [] for name in names}
    seen: int = 0
    waiting: deque[Path] = deque([workspace])
    while waiting and seen <= _SEARCHED_ENTRIES:
        entries: list[os.DirEntry[str]] = _folder_entries(waiting.popleft())
        seen += len(entries)
        folders, matches = _matching_entries(entries, names)
        waiting.extend(folders)
        for match in matches:
            found[match.name.casefold()].append(match)
    if waiting:
        log.warning("workspace_search_cut", names=sorted(names), searched=seen, found=sum(map(len, found.values())))
    return found


def _files_named(names: Collection[str], workspace: Path) -> FilesNamed:
    """The files of ``workspace`` with one of the case-folded ``names``, by that name, from one walk for them all, made
    when the first is asked for."""

    @cache
    def walked() -> dict[str, list[Path]]:
        return _search_workspace(names, workspace)

    return lambda name: walked()[name]


def _in_workspace(raw: str, workspace: Path, files: FilesNamed) -> Path:
    """The file of the workspace the relative path ``raw`` names (module docstring): ``workspace / raw`` when it is a
    file, else the newest file (no link) whose path ends with ``raw``'s parts, its case aside. The search goes folder
    by folder from the top (item 1088: a walk that went down into a project's packages first spent the
    ``_SEARCHED_ENTRIES`` there and found none of the agents' own files), past hidden folders and the packages
    and builds of ``_SKIPPED_FOLDERS``. ``NotFoundError`` when there is none; ``InvalidValueError`` for a path that
    climbs out (``..``) or names nothing."""
    wanted: tuple[str, ...] = _workspace_parts(raw)
    direct: Path = workspace / raw
    if direct.is_file():
        return direct
    found: list[Path] = [file for file in files(wanted[-1]) if _ends_with_parts(file, wanted)]
    if not found:
        raise NotFoundError("there is no such file in the workspace", {"path": raw, "workspace": str(workspace)})
    return max(found, key=lambda candidate: candidate.stat().st_mtime_ns)


def _within(path: Path, root: Path) -> tuple[str, ...] | None:
    """The parts of ``path`` under ``root``, or ``None`` when it is not under it; names are compared without their case,
    as in ~/Library, so the workspace is the workspace in any case too."""
    count: int = len(root.parts)
    head: tuple[str, ...] = path.parts[:count]
    if len(head) < count or any(
        part.casefold() != name.casefold() for part, name in zip(head, root.parts, strict=True)
    ):
        return None
    return path.parts[count:]


def relative_in(path: Path, folder: Path) -> str | None:
    """``path`` (its links followed, as ``located_file`` gives it) named from ``folder``, or ``None`` when it is not
    in that folder: never a path that climbs out of it (item 4056)."""
    parts: tuple[str, ...] | None = _within(path, folder.resolve())
    return "/".join(parts) if parts else None


def _from_home(word: str) -> str:
    """``word`` with a leading ``$HOME/`` read as ``~/``."""
    return next((f"~/{word.removeprefix(name)}" for name in _HOME_VARIABLE if word.startswith(name)), word)


def _spelled(quoted: re.Match[str]) -> str:
    """What a quotation or an escaped character stands for."""
    text: str = quoted[0]
    if text.startswith("\\"):
        return text[1]
    return text[1:-1] if text.startswith("'") else _ESCAPED.sub(r"\1", text[1:-1])


def path_words(command: str) -> list[str]:
    """The words of ``command`` that hold a ``/``, as ``shlex.split`` gives them; where it refuses a command (one with a
    quotation left open), what stands between the blanks. Not by ``shlex``, which takes each character by itself: a
    quarter of a second for the commands of a busy chat (item 4471). Pure."""
    if _CLOSED.fullmatch(command) is None:
        return [word for word in command.split() if "/" in word]
    return [_QUOTED.sub(_spelled, word) for word in _WORD.findall(command) if "/" in word]


def command_paths(command: str) -> tuple[str, ...]:
    """The absolute and ``~/`` paths a shell command names, as its words give them (a redirect's ``>`` or an
    assignment's ``name=`` before one aside, ``$HOME/`` read as ``~/``): where a run's shell wrote or read, for item
    3307's matching. A redacted word (``***``) names nothing. Pure."""
    found: list[str] = []
    for word in path_words(command):
        cleaned: str = _from_home(word.lstrip("><|&;()"))
        name, sign, value = cleaned.partition("=")
        value = _from_home(value)
        if sign and name.replace("_", "").isalnum() and (value.startswith("/") or value.startswith("~/")):
            cleaned = value
        if (cleaned.startswith("/") or cleaned.startswith("~/")) and "***" not in cleaned and "\0" not in cleaned:
            found.append(cleaned.rstrip(";,)"))
    return tuple(found)


def in_folders(raw: str, folders: Sequence[str]) -> tuple[str, ...]:
    """The paths the relative ``raw`` would have in each of ``folders`` (absolute or under ``~/``), in their order, for
    ``located_file``'s ``named``: a command that ran in a folder, or named one, may have made the file there (item
    4037). One that names no file is passed over there. Pure."""
    return tuple(f"{folder.rstrip('/')}/{raw}" for folder in folders)


def _gone(path: str) -> bool:
    """Whether the kernel says at once that nothing is at ``path``. ``Path.resolve`` finds the same with a call for each
    folder on the way. Whatever else it says (a folder Dot may not look into) is left to that to judge."""
    try:
        os.stat(path)
    except OSError as error:
        return isinstance(error, FileNotFoundError | NotADirectoryError)
    return False


def _from_named(
    raw: str, home: Path, workspace: Path, named: Iterable[str], files: FilesNamed
) -> Path | InvalidValueError | None:
    """The newest of ``named`` (the paths a chat's runs wrote or read, newest first) whose path ends with the
    relative ``raw``'s parts, its case aside, when the panel shows it; the refusal when the newest match is in a
    place it does not show; ``None`` when none matches or every match is gone."""
    wanted: tuple[str, ...] = tuple(part.casefold() for part in Path(raw).parts)
    if not wanted or ".." in wanted:
        return None
    refusal: InvalidValueError | None = None
    for candidate in named:
        if not candidate or "***" in candidate or "\0" in candidate:
            continue
        # The last part alone first: a long chat names thousands of paths, and the phone asks for many names at once.
        if candidate.rstrip("/").rpartition("/")[2].casefold() != wanted[-1]:
            continue
        # Most folders a command named hold no such file.
        if whole_path(candidate) and _gone(_absolute(candidate.rstrip("/"), home)):
            continue
        parts: tuple[str, ...] = Path(candidate.removeprefix("~/")).parts
        if tuple(part.casefold() for part in parts[-len(wanted) :]) != wanted:
            continue
        try:
            return _located(candidate, home, workspace, files)
        except NotFoundError:
            continue
        except InvalidValueError as error:
            refusal = refusal or error
    return refusal


def located_file(raw: str, home: Path, workspace: Path, named: Iterable[str] = ()) -> Path:
    """The file ``raw`` names (``~/`` standing for ``home``, a relative path a file of ``workspace``), its links
    followed, when it is in a place the panel shows files of. A relative ``raw`` first matches ``named`` (item
    3307, module docstring), then the workspace as before; a match in a place the panel does not show is refused
    with its reason when the workspace holds no file of that name either. ``NotFoundError`` when there is no such
    file; ``InvalidValueError`` when it is no file, is elsewhere (and where), or its path cannot be followed."""
    return _located_file(raw, home, workspace, named, _files_named((Path(raw).name.casefold(),), workspace))


def files_found(
    raws: Sequence[str], home: Path, workspace: Path, named: Sequence[str], folders: Sequence[str]
) -> list[bool]:
    """For each of ``raws``, whether ``located_file`` finds it by the paths ``named`` and by those it would have in
    ``folders`` (``in_folders``). What serves them all is read once (item 4471): which of ``folders`` are there, and the
    workspace."""
    there: list[str] = [folder for folder in folders if not _gone(f"{_absolute(folder, home)}/.")]
    files: FilesNamed = _files_named({Path(raw).name.casefold() for raw in raws}, workspace)

    def found(raw: str) -> bool:
        try:
            _located_file(raw, home, workspace, (*named, *in_folders(raw, there)), files)
        except (NotFoundError, InvalidValueError):
            return False
        return True

    return [found(raw) for raw in raws]


def _located_file(raw: str, home: Path, workspace: Path, named: Iterable[str], files: FilesNamed) -> Path:
    if whole_path(raw):
        return _located(raw, home, workspace, files)
    matched: Path | InvalidValueError | None = _from_named(raw, home, workspace, named, files)
    if isinstance(matched, Path):
        return matched
    try:
        return _located(raw, home, workspace, files)
    except NotFoundError:
        if matched is not None:
            raise matched from None
        raise


def _located(raw: str, home: Path, workspace: Path, files: FilesNamed) -> Path:
    try:
        path: Path = _named(raw, home, workspace, files).resolve(strict=True)
    except (FileNotFoundError, NotADirectoryError) as error:
        # A file where the path needs a folder names no file either.
        raise NotFoundError("there is no such file", {"path": raw}) from error
    except OSError as error:
        # Links that lead round in a loop, or a folder this Mac does not let Dot look into, were a 500 (the outside
        # audit of 2026-10-17, S13).
        raise InvalidValueError(
            f"the path cannot be followed: {error.strerror}", {"path": raw, "errno": error.errno}
        ) from error
    if not path.is_file():
        raise InvalidValueError("the path is no file", {"path": raw})
    if _within(path, workspace.resolve()) is not None:
        return path
    parts: tuple[str, ...] | None = _within(path, home.resolve())
    if parts is None:
        raise InvalidValueError("the file is outside your home folder", {"path": raw})
    if any(part.startswith(".") for part in parts):
        raise InvalidValueError("the file is in a hidden folder", {"path": raw})
    if parts[0].casefold() == _LIBRARY and (len(parts) < 3 or parts[1].casefold() not in _CLOUD_FOLDERS):
        raise InvalidValueError("the file is among the files of an application", {"path": raw})
    return path


def image_type(head: bytes) -> str | None:
    """The media type of an image every browser draws, by its first bytes, or ``None``."""
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return next((media_type for magic, media_type in _IMAGE_MAGIC if head.startswith(magic)), None)


def _iso_media_type(head: bytes) -> str | None:
    """The media type of a file of the ISO media format (MP4, MOV, M4A, 3GP) by its ``ftyp`` brand; ``None`` for one
    that holds a picture (HEIC, AVIF)."""
    brand: bytes = head[8:12]
    if brand in _PICTURE_BRANDS:
        return None
    if brand in _SOUND_BRANDS:
        return "audio/mp4"
    if brand == b"qt  ":
        return "video/quicktime"
    if brand.startswith(b"3g"):
        return "video/3gpp"
    return "video/mp4"


def _mpeg_audio_type(head: bytes) -> str | None:
    """The media type of an MP3 or AAC stream with no tag before it, by the sync of its first frame; ``None`` for other
    bytes. An MP3 frame's second byte names a layer (bits 1 and 2 not both 0); an AAC (ADTS) frame's names none. A text
    that begins with UTF-16's little-endian mark (FF FE: Excel's "Unicode Text" export, a .csv or a .txt) is no sound,
    though its bytes pass for an MP3 sync."""
    if len(head) < 2 or head[0] != 0xFF or head[1] & 0xE0 != 0xE0 or head[:2] == b"\xff\xfe":
        return None
    if head[1] & 0xF6 == 0xF0:
        return "audio/aac"
    return "audio/mpeg" if head[1] & 0x06 != 0 else None


def playable_type(head: bytes) -> str | None:
    """The media type of a video or a sound by its first bytes, ``video/...`` or ``audio/...``, or ``None`` when they
    are of neither (item 2671): MP4, MOV, M4V, 3GP, WebM and Matroska videos; M4A, MP3, AAC, WAV, AIFF, FLAC and Ogg
    sounds."""
    if head[4:8] == b"ftyp":
        return _iso_media_type(head)
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm" if b"webm" in head[:64] else "video/x-matroska"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "audio/wav"
    if head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"):
        return "audio/aiff"
    found: str | None = next((media_type for magic, media_type in _SOUND_MAGIC if head.startswith(magic)), None)
    return found if found is not None else _mpeg_audio_type(head)


def shown_kind(path: Path, head: bytes) -> ShownKind:
    """How the panel shows the file at ``path`` whose first bytes are ``head``: ``other`` for a kind it shows by its
    facts alone. ``InvalidValueError`` for an Office file it cannot read, and why."""
    office: OfficeKind | None = office_kind(path.name, head)
    if office is not None:
        return office
    unreadable: str | None = unreadable_office_file(path.name, head)
    if unreadable is not None:
        raise InvalidValueError(unreadable, {"path": str(path)})
    if image_type(head) is not None:
        return "image"
    played: str | None = playable_type(head)
    if played is not None:
        return "video" if played.startswith("video/") else "audio"
    match document_kind("", head):
        case "pdf":
            return "pdf"
        case "text" | "html":
            return "table" if path.suffix.lower() in TABLE_DELIMITERS else "text"
        case "binary":
            return "table" if path.suffix.lower() in TABLE_DELIMITERS else "other"


def opens_on_mac(path: Path) -> bool:
    """Whether the file at ``path`` is a document that may open in its application on the Mac."""
    return path.suffix.lower() in OPENED_SUFFIXES
