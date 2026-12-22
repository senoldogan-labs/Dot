"""Private restart receipts observe, never adopt, work in the original process group only."""

import ctypes
import fcntl
import math
import os
import sys
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from stat import S_ISREG
from struct import Struct
from subprocess import Popen
from tempfile import mkstemp
from threading import Event, Lock
from typing import IO
from uuid import UUID, uuid4

from dotagent.core.files import _sync_directory
from dotagent.core.logs import get_logger
from dotagent.core.paths import dot_home
from dotagent.process_groups import process_seen

log = get_logger(__name__)
_PREFIX = ".managed-shell-v1-"
_PENDING = b"P"
_VERSION = b"R2"
_HEADER = Struct("!2s16sId")
_MAX_STATE = _HEADER.size + 11
_MAX_RESTART_PROOFS = 64
_lock = Lock()
_active: dict[Path, "Receipt"] = {}
GATE = """
import json, os, signal, sys
if sys.stdin.buffer.read(1) != b"\\x01": sys.exit(125)
with os.fdopen(int(sys.argv[1]), "rb") as packet: argv, cwd, env = json.load(packet)
with open(os.devnull, "rb") as empty: os.dup2(empty.fileno(), 0)
os.chdir(cwd)
for number in (signal.SIGPIPE, signal.SIGXFSZ): signal.signal(number, signal.SIG_DFL)
os.execvpe(argv[0], argv, env)
"""


@cache
def _boot_id() -> bytes:
    query = getattr(ctypes.CDLL(None, use_errno=True), "sysctlbyname", None)
    if query is None:
        raise OSError("the kernel boot session is unavailable")
    query.argtypes = (ctypes.c_char_p, *(ctypes.c_void_p,) * 3, ctypes.c_size_t)
    value = ctypes.create_string_buffer(37)
    size = ctypes.c_size_t(len(value))
    if query(b"kern.bootsessionuuid", value, ctypes.byref(size), None, 0) != 0 or size.value != len(value):
        raise OSError("the kernel boot session could not be read")
    return UUID(value.value.decode("ascii")).bytes


@dataclass(frozen=True)
class Owner:
    pid: int
    started: float
    boot: bytes

    def encode(self) -> bytes:
        return _HEADER.pack(_VERSION, self.boot, self.pid, self.started)


def _owner() -> Owner | None:
    if sys.platform != "darwin":
        return None
    pid = os.getpid()
    seen = process_seen(pid)
    if seen is None:
        raise OSError("the managed shell owner could not be read")
    return Owner(pid, seen.started, _boot_id())


def _read_owner(state: bytes) -> Owner:
    if len(state) < _HEADER.size:
        raise ValueError("the managed shell owner is missing or legacy")
    version, boot, pid, started = _HEADER.unpack_from(state)
    if version != _VERSION or not 1 < pid < 2**31 or not math.isfinite(started) or started <= 0:
        raise ValueError("invalid managed shell owner")
    return Owner(pid, started, boot)


@dataclass(frozen=True)
class Receipt:
    path: Path
    file: IO[bytes]
    owner: Owner | None

    def close(self) -> None:
        with _lock:
            _active.pop(self.path, None)
            self.file.close()

    def retire(self) -> None:
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            log.warning("managed_shell_receipt_retirement_failed")


def _save(file: IO[bytes], state: bytes) -> None:
    file.write(state)
    file.flush()
    os.fsync(file.fileno())


def prepare() -> Receipt:
    home, owner = dot_home(), _owner()
    fd, temp = mkstemp(dir=home, prefix=".opening-shell-")
    receipt = Receipt(home / f"{_PREFIX}{uuid4().hex}", os.fdopen(fd, "w+b"), owner)
    published = False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        _save(receipt.file, (owner.encode() if owner is not None else b"") + _PENDING)
        with _lock:
            _active[receipt.path] = receipt
        os.replace(temp, receipt.path)  # Publish the already locked inode, not an unlocked placeholder.
        published = True
        _sync_directory(home)
    except OSError:
        if published:
            receipt.retire()
        receipt.close()
        Path(temp).unlink(missing_ok=True)
        raise
    return receipt


@dataclass
class BeforeChild(Exception):
    error: Exception


def start_gated(
    start: Callable[[], Popen[bytes]], record_legacy: Callable[[int], None]
) -> tuple[Popen[bytes], Receipt, Exception | None]:
    receipt = prepare()
    try:
        child = start()
    except BeforeChild as exc:
        receipt.retire()
        receipt.close()
        raise exc.error from None
    except BaseException:
        receipt.close()
        raise
    try:
        _save(receipt.file, f"{child.pid:010d}".encode("ascii"))
        record_legacy(child.pid)
    except Exception as exc:  # noqa: BLE001 - failed registration keeps child ownership but refuses activation
        return child, receipt, exc
    return child, receipt, None


def _present(state: bytes) -> bool:
    if len(state) != 11 or state[:1] != _PENDING or not state[1:].isdigit() or not 1 < (pgid := int(state[1:])) < 2**31:
        raise ValueError("invalid managed shell receipt")
    try:
        os.killpg(pgid, 0)  # This is an absence check, not an identity claim or stop.
    except ProcessLookupError:
        return False
    return True


def _inode(info: os.stat_result) -> tuple[int, int]:
    return info.st_dev, info.st_ino


def _read(fd: int, maximum: int) -> bytes:
    with os.fdopen(fd, "rb", closefd=False) as file:
        return file.read(maximum)


def _local_writer(path: Path, info: os.stat_result, fd: int) -> bool:
    saved = _read_owner(_read(fd, _HEADER.size))
    with _lock:
        receipt = _active.get(path)
        if receipt is None or receipt.file.closed or _inode(os.fstat(receipt.file.fileno())) != _inode(info):
            return False
        return receipt.owner == saved == _owner()


@dataclass(frozen=True)
class RestartProof:
    path: Path
    file: IO[bytes]
    state: bytes
    bound: bytes

    def matches(self) -> bool:
        fd = self.file.fileno()
        if os.pread(fd, _MAX_STATE + 1, 0) != self.state:
            return False
        info = self.path.lstat()
        return _private(info) and _inode(info) == _inode(os.fstat(fd))


def _private(info: os.stat_result) -> bool:
    return S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and info.st_nlink == 1 and not info.st_mode & 0o077


def _pin(path: Path, fd: int, state: bytes, bound: bytes, pins: list[RestartProof]) -> None:
    with ExitStack() as opening:
        pinned = os.dup(fd)
        opening.callback(os.close, pinned)
        pins.append(RestartProof(path, os.fdopen(pinned, "rb"), state, bound))
        opening.pop_all()


@dataclass(frozen=True)
class Retirement:
    """Revocation (``stopped``) forbids new unlinks. An already authorized write (``writing``) can only finish."""

    stopped: Event
    writing: Lock


def retire(retirement: Retirement, proof: RestartProof) -> bool:
    """Unlink the receipt ``proof`` pinned, unless it changed or retiring was revoked."""
    try:
        if not proof.matches():
            return False
        with retirement.writing:
            if retirement.stopped.is_set():
                return False
            proof.path.unlink(missing_ok=True)
    except FileNotFoundError:
        pass  # Another scanner retired this independently confirmed record.
    return True


def _unlocked_receipt(
    path: Path, info: os.stat_result, fd: int, proofs: list[RestartProof], retirements: list[RestartProof] | None
) -> bool:
    state = _read(fd, _MAX_STATE + 1)
    bound = state
    if state.startswith(_VERSION):
        _read_owner(state)
        bound = state[_HEADER.size :]
    # An unbound gate could not start a payload. A bound group needs independent positive absence.
    if bound != _PENDING and _present(bound):
        if len(proofs) < _MAX_RESTART_PROOFS:
            fcntl.flock(fd, fcntl.LOCK_UN)
            _pin(path, fd, state, bound, proofs)
        return True
    try:
        if _inode(path.lstat()) != _inode(info):
            return True
    except FileNotFoundError:
        return False  # A concurrent scanner retired an inode we independently verified.
    if retirements is not None and len(retirements) < _MAX_RESTART_PROOFS:
        _pin(path, fd, state, bound, retirements)
    return False


def _unresolved(path: Path, proofs: list[RestartProof], retirements: list[RestartProof] | None) -> bool:
    try:
        with ExitStack() as cleanup:
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            except FileNotFoundError:
                return True  # Tracked startup cannot infer clearance from disappearance.
            cleanup.callback(os.close, fd)
            info = os.fstat(fd)
            if not _private(info):
                raise ValueError("the managed shell receipt is not a private regular file")
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return not _local_writer(path, info, fd)
            return _unlocked_receipt(path, info, fd, proofs, retirements)
    except (OSError, ValueError) as exc:
        log.warning(
            "managed_shell_restart_observation_uncertain",
            path=str(path),
            denied=isinstance(exc, PermissionError),
            recovery="Verify no related work separately; stop Dot, archive this receipt, then start Dot.",
        )
        return True


def _scan(proofs: list[RestartProof], known: set[Path], retirements: list[RestartProof] | None) -> int | None:
    try:
        paths = (p for p in dot_home().iterdir() if p.name.startswith(_PREFIX) and p not in known)
        return sum(_unresolved(p, proofs, retirements) for p in paths)
    except OSError:
        log.warning("managed_shell_restart_journal_unavailable")
        return None


def capture_restart(proofs: list[RestartProof], retirements: list[RestartProof] | None) -> bool:
    """Track new suspects without retiring files on a subsequent request or dropping any original witness."""
    known = {p.path for p in proofs}
    return _scan(proofs, known, retirements) != len(proofs) - len(known)


def _still_matches(proof: RestartProof) -> bool:
    try:
        if proof.matches():
            return True
    except (OSError, ValueError):
        pass
    log.warning(
        "managed_shell_restart_evidence_lost",
        path=str(proof.path),
        recovery="Verify no related work separately; stop Dot, archive any remaining receipt, then start Dot.",
    )
    return False


def observe_restart(proofs: list[RestartProof]) -> bool | None:
    """Read only: None means the original evidence is lost, not that any group ended."""
    try:
        if not proofs or not all(_still_matches(p) for p in proofs):
            return None
        try:
            clear = not any([_present(p.bound) for p in proofs])
        except OSError:
            clear = False  # A transient liveness failure supplies no clearance; retain the exact witnesses.
        return clear if all(_still_matches(p) for p in proofs) else None
    except (OSError, ValueError):
        return None
