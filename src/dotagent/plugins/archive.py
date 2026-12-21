"""Caps checked while a plugin's ``tar.gz`` streams (item 3678): raw members, expanded bytes, ratio and ``SKILL.md``."""

import gzip
import io
import tarfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from dotagent.core.errors import ArchiveRefused

MAX_MEMBERS: int = 25_000
MAX_EXPANDED_BYTES: int = 256 * 2**20
RATIO_FACTOR: int = 100
RATIO_GRACE_BYTES: int = 2**20
MAX_SKILL_MD_BYTES: int = 2**20
# What a member may add to the stream besides its data: its header, an extended (pax or GNU) header for a long name,
# and the padding of its data to a whole block. The archive's own global header and end blocks fit in the trailer.
HEADER_ALLOWANCE_BYTES: int = 2048
TRAILER_ALLOWANCE_BYTES: int = 64 * 2**10


def expanded_limit(archive: Path) -> int:
    """The most bytes the files of ``archive`` may unpack to: 100 times its compressed size, at least 1 MiB and at
    most 256 MiB."""
    return min(MAX_EXPANDED_BYTES, max(RATIO_GRACE_BYTES, RATIO_FACTOR * archive.stat().st_size))


class _CappedStream:
    """The decompressed stream of a ``tar.gz`` that refuses to go past ``cap`` bytes. tarfile reads an extended header
    whole into memory before it hands over the member it describes, so the member caps alone cannot bound it."""

    def __init__(self, source: gzip.GzipFile, cap: int, context: dict[str, str]) -> None:
        self._source: gzip.GzipFile = source
        self._cap: int = cap
        self._context: dict[str, str] = context

    def _check(self) -> None:
        position: int = self._source.tell()
        if position > self._cap:
            raise ArchiveRefused(
                "the plugin's archive unpacks to more than its caps allow",
                {**self._context, "stream_bytes": str(position), "cap_bytes": str(self._cap)},
            )

    def read(self, size: int, /) -> bytes:
        allowed: int = self._cap - self._source.tell() + 1
        data: bytes = self._source.read(allowed if size < 0 else min(size, allowed))
        self._check()
        return data

    def seek(self, pos: int, /) -> int:
        position: int = self._source.seek(pos)
        self._check()
        return position

    def tell(self) -> int:
        return self._source.tell()

    def write(self, b: bytes, /) -> int:
        raise io.UnsupportedOperation("a plugin's archive is read only")

    def close(self) -> None:
        self._source.close()


@contextmanager
def open_archive(archive: Path, context: dict[str, str]) -> Iterator[tarfile.TarFile]:
    """``archive``, a ``tar.gz``, open for reading with its decompressed stream capped at what
    :func:`checked_members` can let through, so no header or member expands it past that. Raises ArchiveRefused when
    a read goes past the cap, and OSError, EOFError or tarfile.TarError when the archive cannot be read."""
    cap: int = expanded_limit(archive) + HEADER_ALLOWANCE_BYTES * MAX_MEMBERS + TRAILER_ALLOWANCE_BYTES
    with (
        gzip.open(archive, "rb") as source,
        tarfile.open(fileobj=_CappedStream(source, cap, context), mode="r:") as tar,
    ):
        yield tar


def checked_members(
    archive: Path,
    tar: tarfile.TarFile,
    context: dict[str, str],
    kept: Callable[[str], bool],
) -> Iterator[tarfile.TarInfo]:
    """Yield the members of ``tar`` (opened with :func:`open_archive`) after checking the archive's caps, paths, links
    and special entries. ``kept`` says whether Dot unpacks or reads a member; a link or device it does not is passed
    over. Raises ArchiveRefused, naming the member, at the first violation; nothing outside the archive is touched."""
    limit: int = expanded_limit(archive)
    expanded: int = 0
    for count, member in enumerate(tar, start=1):
        where: dict[str, str] = {**context, "member": member.name}
        if count > MAX_MEMBERS:
            raise ArchiveRefused(f"the plugin's archive holds more than {MAX_MEMBERS} members", where)
        if member.offset_data > expanded + HEADER_ALLOWANCE_BYTES * count + TRAILER_ALLOWANCE_BYTES:
            raise ArchiveRefused(
                "the plugin's archive holds headers larger than its members need",
                {**where, "offset_bytes": str(member.offset_data), "expanded_bytes": str(expanded)},
            )
        path: PurePosixPath = PurePosixPath(member.name)
        if path.is_absolute() or ".." in path.parts:
            raise ArchiveRefused("the plugin's archive holds a path that leads out of its folder", where)
        if kept(member.name):
            refuse_unsupported_kind(member, where)
        if member.isreg():
            refuse_oversized_skill(member, path, where)
            expanded += member.size
            refuse_over_limit(expanded, limit, where)
        yield member


def refuse_unsupported_kind(member: tarfile.TarInfo, where: dict[str, str]) -> None:
    """Raise ArchiveRefused when a member Dot unpacks or reads is a link or anything but a file or folder."""
    if member.issym() or member.islnk():
        raise ArchiveRefused("the plugin's archive holds a link, which Dot does not install", where)
    if not (member.isreg() or member.isdir()):
        raise ArchiveRefused("the plugin's archive holds something that is neither a file nor a folder", where)


def refuse_oversized_skill(member: tarfile.TarInfo, path: PurePosixPath, where: dict[str, str]) -> None:
    """Raise ArchiveRefused when a SKILL.md member is larger than MAX_SKILL_MD_BYTES."""
    if path.name == "SKILL.md" and member.size > MAX_SKILL_MD_BYTES:
        raise ArchiveRefused(
            f"the plugin's SKILL.md is larger than {MAX_SKILL_MD_BYTES // 2**20} MiB",
            {**where, "size_bytes": str(member.size)},
        )


def refuse_over_limit(expanded: int, limit: int, where: dict[str, str]) -> None:
    """Raise ArchiveRefused when the members seen so far unpack to more than ``limit`` bytes."""
    if expanded > limit:
        raise ArchiveRefused(
            f"the plugin's archive unpacks to more than {limit} bytes (100 times its compressed size, "
            f"at least {RATIO_GRACE_BYTES // 2**20} MiB and at most {MAX_EXPANDED_BYTES // 2**20} MiB)",
            {**where, "expanded_bytes": str(expanded), "limit_bytes": str(limit)},
        )
