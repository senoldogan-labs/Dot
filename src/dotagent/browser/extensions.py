"""Unpacked Chrome extensions in Dot's own Chrome (item 2322).

A run loads an extension (a folder with a ``manifest.json``) into the Chrome Dot drives, never into a Chrome it starts
itself: there it would have no live view, no step records and no vault fill. Chrome loads it over the DevTools
Protocol (``Extensions.loadUnpacked``) on the pipe Playwright started Chrome with; branded Chrome ignores
``--load-extension`` since 137. Measured on Google Chrome 158 (2026-12-01, a throwaway profile): the call works on that
pipe with no further switch, the extension's MV3 service worker runs although Dot's launch blocks the service workers
of pages (Playwright's ``service_workers="block"`` only replaces ``navigator.serviceWorker.register`` in pages), and an
extension loaded so is gone when Chrome next starts.

So Dot keeps what a run loaded in the profile (:data:`RECORD_NAME`) and loads it again each time it starts Chrome on
that profile, until a run removes it. Chrome loads a copy Dot made of the folder (:func:`copy_extension`), kept in the
profile, which a run's commands may neither read nor change: the code that runs at the next start is the code that was
approved, not whatever the folder holds by then. Dot's own Chrome only: the Chrome of the owner (attach mode) is theirs.
"""

import hashlib
import os
import re
import secrets
import shutil
import stat
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ConfigDict, JsonValue, ValidationError

from dotagent.core.errors import BrowserError
from dotagent.core.files import write_whole
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel

_log = get_logger("dotagent.browser.extensions")

MANIFEST_NAME: str = "manifest.json"
# The record of the extensions a run loaded, and the folder of the copies Chrome loads, both in the profile's own
# folder beside Chrome's (as ``dot-keychain`` is): a run's commands reach neither (the profile is a guarded path).
RECORD_NAME: str = "dot-extensions.json"
COPIES_NAME: str = "dot-extensions"
# The largest extension Dot copies: an extension is scripts, a manifest and a few pictures; a folder past these is not
# one (a home folder named by mistake), and is refused before it is copied.
MAX_EXTENSION_BYTES: int = 64 * 1024 * 1024
MAX_EXTENSION_FILES: int = 5000
# What a copy leaves out: a cloned repository's history is no part of the extension Chrome loads.
_LEFT_OUT: tuple[str, ...] = (".git",)
_NOT_IN_A_FOLDER_NAME: re.Pattern[str] = re.compile(r"[^A-Za-z0-9_-]+")
_FOLDER_NAME_CHARS: int = 40
_SOURCE_HASH_CHARS: int = 12
_COPY_MODE: int = 0o700
# Why Dot's Chrome loads no extension while the iPhone is on (item 2363): an extension's MV3 service worker sends
# requests that neither Dot's route nor its Fetch guard reads, so it would reach WebDriverAgent, which asks for no
# password, past the phone tools' handover and rules.
PHONE_ON_REFUSAL: str = (
    "Dot's browser loads no extension while the iPhone is on ([phone] enabled): an extension's service worker sends "
    "requests no rule of Dot reads, and would reach WebDriverAgent on the phone. Those loaded before stay recorded and "
    "load again once the phone is off (Settings › Devices)"
)


class LoadedExtension(FrozenModel):
    """An extension a run loaded into Dot's Chrome: Chrome's id for it, its name and version as Chrome read them from
    its manifest, the folder the run named and the copy of it Chrome loads."""

    id: str
    name: str
    version: str
    source: str
    folder: str


class ExtensionRecord(FrozenModel):
    """What the profile keeps of the extensions loaded into it, loaded again at each start of Chrome."""

    extensions: tuple[LoadedExtension, ...]


class TreeFacts(FrozenModel):
    """What a folder holds, as far as a copy of it is judged: how many files, how many bytes, and the links in it."""

    files: int
    size: int
    links: tuple[str, ...]


class ChromeExtension(BaseModel):
    """An unpacked extension as Chrome lists it (``Extensions.getExtensions``); what else Chrome says is not read."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    id: str
    name: str
    version: str


class ChromeExtensions(BaseModel):
    """Chrome's answer to ``Extensions.getExtensions``."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    extensions: tuple[ChromeExtension, ...]


class ChromeLoaded(BaseModel):
    """Chrome's answer to ``Extensions.loadUnpacked``: the id of the extension it loaded."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    id: str


def chrome_answer[M: BaseModel](model: type[M], method: str, answer: dict[str, JsonValue]) -> M:
    """Chrome's ``answer`` to ``method`` read as ``model``; an answer of another shape is a :class:`BrowserError` that
    carries it."""
    try:
        return model.model_validate(answer)
    except ValidationError as error:
        raise BrowserError(
            f"Chrome answered {method} in a form Dot does not know",
            {"method": method, "answer": answer, "error": str(error)},
        ) from error


def loaded_from(listing: dict[str, JsonValue], extension_id: str, source: Path, folder: Path) -> LoadedExtension:
    """The record of the extension ``extension_id`` that Chrome just loaded from ``folder`` (the copy of ``source``),
    with its name and version as Chrome's ``listing`` gives them."""
    for listed in chrome_answer(ChromeExtensions, "Extensions.getExtensions", listing).extensions:
        if listed.id == extension_id:
            return LoadedExtension(
                id=listed.id, name=listed.name, version=listed.version, source=str(source), folder=str(folder)
            )
    raise BrowserError(
        "Chrome said it loaded the extension but does not list it",
        {"extension_id": extension_id, "folder": str(folder), "listing": listing},
    )


def copy_folder_name(source: Path) -> str:
    """The name of the copy of the extension folder ``source`` (resolved): its own name made safe, and a hash of its
    whole path, so that two folders of one name keep two copies and the same folder always has the same copy. Chrome
    derives an unpacked extension's id from the path it loads, so the id stays the same across loads and starts."""
    readable: str = _NOT_IN_A_FOLDER_NAME.sub("-", source.name).strip("-")[:_FOLDER_NAME_CHARS] or "extension"
    digest: str = hashlib.sha256(str(source).encode("utf-8")).hexdigest()[:_SOURCE_HASH_CHARS]
    return f"{readable}-{digest}"


def with_loaded(records: tuple[LoadedExtension, ...], loaded: LoadedExtension) -> tuple[LoadedExtension, ...]:
    """``records`` with ``loaded`` in it: in the place of a record of the same id or the same copy (the folder loaded
    again), else last."""
    kept: tuple[LoadedExtension, ...] = tuple(
        record for record in records if record.id != loaded.id and record.folder != loaded.folder
    )
    return (*kept, loaded)


def without(records: tuple[LoadedExtension, ...], extension_id: str) -> tuple[LoadedExtension, ...]:
    """``records`` without the extension ``extension_id``."""
    return tuple(record for record in records if record.id != extension_id)


def find_record(records: tuple[LoadedExtension, ...], extension_id: str) -> LoadedExtension:
    """The record of ``extension_id``; an error that lists the ids there are when it is not one of them."""
    for record in records:
        if record.id == extension_id:
            return record
    raise BrowserError(
        f"no extension {extension_id} was loaded into Dot's browser",
        {"extension_id": extension_id, "loaded": [record.id for record in records]},
    )


def refusal_of(facts: TreeFacts, source: Path) -> BrowserError | None:
    """Why the folder ``source``, holding ``facts``, is not copied as an extension, ``None`` when it may be: a link in
    it (Chrome would follow it out of the copy to a file nobody approved), or more files or bytes than an extension
    has."""
    if facts.links:
        return BrowserError(
            "the extension folder holds symbolic links or special files, which Dot does not load: copy the files they "
            "point to into the folder instead",
            {"path": str(source), "links": list(facts.links[:10])},
        )
    if facts.files > MAX_EXTENSION_FILES or facts.size > MAX_EXTENSION_BYTES:
        return BrowserError(
            f"the folder is too large to be an extension (at most {MAX_EXTENSION_FILES} files and "
            f"{MAX_EXTENSION_BYTES // (1024 * 1024)} MB): name the folder that holds its manifest.json",
            {"path": str(source), "files": facts.files, "bytes": facts.size},
        )
    return None


def missed_note(missed: dict[str, str]) -> str:
    """What a chat's first tab says of the recorded extensions this start of Dot's Chrome did not load (item 2322)."""
    ids: str = ", ".join(sorted(missed))
    return f"extensions a run loaded were not loaded again as Dot's browser started ({ids})"


def not_reloaded_note(records: tuple[LoadedExtension, ...], missed: dict[str, str]) -> str:
    """What the owner is told on the Mac of the recorded extensions a start of Dot's Chrome did not load: each by name,
    with Chrome's reason."""
    return "; ".join(f"{record.name}: {missed[record.id]}" for record in records if record.id in missed)


def damaged_note(reason: str) -> str:
    """What a chat's first tab says when the record of the extensions could not be read as Dot's Chrome started."""
    return f"no extension a run loaded was loaded as Dot's browser started: {reason}"


def set_aside_record(profile: Path) -> Path:
    """Move the record of the extensions, which cannot be read, out of the way, kept beside it for the owner to look
    at: the next start reads none and loads none, and a load writes a new one. Blocking."""
    aside: Path = profile / f"dot-extensions.damaged-{secrets.token_hex(4)}.json"
    os.replace(profile / RECORD_NAME, aside)
    return aside


def read_records(profile: Path) -> tuple[LoadedExtension, ...]:
    """The extensions recorded in ``profile`` (none when it has no record). Blocking."""
    path: Path = profile / RECORD_NAME
    try:
        text: str = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ()
    except OSError as error:
        raise BrowserError(
            "the record of the extensions of Dot's browser could not be read", {"path": str(path), "error": str(error)}
        ) from error
    try:
        return ExtensionRecord.model_validate_json(text).extensions
    except ValidationError as error:
        raise BrowserError(
            "the record of the extensions of Dot's browser is damaged: remove the file and load the extensions again",
            {"path": str(path), "error": str(error)},
        ) from error


def write_records(profile: Path, records: tuple[LoadedExtension, ...]) -> None:
    """Keep ``records`` as the extensions of ``profile``, the file written whole or not at all. Blocking."""
    write_whole(profile / RECORD_NAME, ExtensionRecord(extensions=records).model_dump_json(indent=2) + "\n")


def tree_facts(folder: Path) -> TreeFacts:
    """What ``folder`` holds, no link followed and the history of a repository left out: a link, or anything that is
    neither a folder nor a regular file (a pipe would hold the copy up), is listed as a link. Blocking."""
    files: int = 0
    size: int = 0
    links: list[str] = []
    for root, dirs, names in os.walk(folder, followlinks=False):
        dirs[:] = [name for name in dirs if name not in _LEFT_OUT]
        for name in dirs:
            if (Path(root) / name).is_symlink():
                links.append(str((Path(root) / name).relative_to(folder)))
        for name in names:
            entry: Path = Path(root) / name
            status: os.stat_result = entry.lstat()
            if stat.S_ISREG(status.st_mode):
                files += 1
                size += status.st_size
            else:
                links.append(str(entry.relative_to(folder)))
    return TreeFacts(files=files, size=size, links=tuple(links))


class PlacedCopy(FrozenModel):
    """A new copy of an extension folder put where Chrome loads it from, and the earlier copy of the same folder, moved
    aside until Chrome has loaded the new one (:func:`keep_copy`) or put back when it has not (:func:`undo_copy`)."""

    folder: str
    previous: str | None


def _copy_failed(source: Path, error: OSError) -> BrowserError:
    return BrowserError("the extension folder could not be copied", {"path": str(source), "error": str(error)})


def _put_back(previous: Path, destination: Path) -> None:
    """Put the earlier copy back where Chrome loads it from, beside a failure that is raised anyway: a failure of this
    is logged, so that it does not hide the first. Blocking."""
    try:
        os.replace(previous, destination)
    except OSError as error:
        _log.error(
            "browser_extension_copy_not_put_back",
            previous=str(previous),
            destination=str(destination),
            error=str(error),
        )


def _left_behind(function: Callable[..., object], path: str, error: BaseException) -> None:
    """A part of a staging copy that could not be deleted, logged rather than raised over the failure under way."""
    _log.warning("browser_extension_staging_left", path=path, step=function.__name__, error=str(error))


def place_copy(source: Path, profile: Path) -> PlacedCopy:
    """Copy the extension folder ``source`` (resolved) to where Chrome loads it from, the earlier copy of it moved
    aside, not deleted. The folder must hold a ``manifest.json``, no link, and no more than an extension does; the copy
    is judged again once made, so that a link put into the folder while it was copied is not loaded. Blocking."""
    if not source.is_dir():
        raise BrowserError(
            "the extension path is not a folder: name the folder that holds its manifest.json", {"path": str(source)}
        )
    manifest: Path = source / MANIFEST_NAME
    if manifest.is_symlink() or not manifest.is_file():
        raise BrowserError(
            "the folder holds no manifest.json: name the folder of the unpacked extension (the one with its "
            "manifest.json; a repository may keep it in a subfolder such as dist or extension)",
            {"path": str(source)},
        )
    copies: Path = profile / COPIES_NAME
    destination: Path = copies / copy_folder_name(source)
    token: str = secrets.token_hex(4)
    staging: Path = copies / f".{destination.name}.{token}"
    previous: Path = copies / f".{destination.name}.previous-{token}"
    try:
        refused: BrowserError | None = refusal_of(tree_facts(source), source)
        if refused is not None:
            raise refused
        copies.mkdir(mode=_COPY_MODE, parents=True, exist_ok=True)
        try:
            shutil.copytree(source, staging, symlinks=True, ignore=shutil.ignore_patterns(*_LEFT_OUT))
            refused = refusal_of(tree_facts(staging), source)
            if refused is not None:
                raise refused
            had_previous: bool = destination.exists()
            if had_previous:
                os.replace(destination, previous)
            os.replace(staging, destination)
        finally:
            # The earlier copy moved aside and no new copy in its place: it goes back, so that the record still names a
            # copy Chrome loaded.
            if previous.exists() and not destination.exists():
                _put_back(previous, destination)
            if staging.exists():
                shutil.rmtree(staging, onexc=_left_behind)
    except OSError as error:
        raise _copy_failed(source, error) from error
    return PlacedCopy(folder=str(destination), previous=str(previous) if had_previous else None)


def keep_copy(placed: PlacedCopy) -> None:
    """Chrome loaded the new copy: the earlier one goes. Blocking."""
    if placed.previous is not None:
        shutil.rmtree(placed.previous)


def undo_copy(placed: PlacedCopy) -> None:
    """Chrome did not load the new copy: it goes, and the earlier copy, if there was one, is put back where it was, so
    that the record still names the copy Chrome last loaded and a first load that failed leaves nothing behind.
    Blocking."""
    shutil.rmtree(placed.folder)
    if placed.previous is not None:
        os.replace(placed.previous, placed.folder)


def remove_copy(profile: Path, record: LoadedExtension) -> None:
    """Delete the copy of ``record``, one of the profile's copies (a record names no other folder). Blocking."""
    folder: Path = Path(record.folder)
    if folder.parent != profile / COPIES_NAME:
        raise BrowserError(
            "the record of an extension names a folder outside the profile's copies; it was not deleted",
            {"folder": record.folder, "profile": str(profile)},
        )
    if folder.exists():
        shutil.rmtree(folder)
