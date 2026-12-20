"""Private managed-shell receipts: observe existing groups after restart, never adopt them."""

import fcntl
import os
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from stat import S_ISREG
from subprocess import Popen
from tempfile import mkstemp
from typing import IO
from uuid import uuid4

from dotagent.core.files import _sync_directory
from dotagent.core.logs import get_logger
from dotagent.core.paths import dot_home

log = get_logger(__name__)
_PREFIX = ".managed-shell-v1-"
_PENDING = b"P"
GATE = """
import json, os, signal, sys
if sys.stdin.buffer.read(1) != b"\\x01": sys.exit(125)
with os.fdopen(int(sys.argv[1]), "rb") as packet: argv, cwd, env = json.load(packet)
with open(os.devnull, "rb") as empty: os.dup2(empty.fileno(), 0)
os.chdir(cwd)
for number in (signal.SIGPIPE, signal.SIGXFSZ): signal.signal(number, signal.SIG_DFL)
os.execvpe(argv[0], argv, env)
"""


@dataclass(frozen=True)
class Receipt:
    path: Path
    file: IO[bytes]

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
    home = dot_home()
    fd, temp = mkstemp(dir=home, prefix=".opening-shell-")
    receipt = Receipt(home / f"{_PREFIX}{uuid4().hex}", os.fdopen(fd, "w+b"))
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        _save(receipt.file, _PENDING)
        os.replace(temp, receipt.path)  # Publish the already locked inode, not an unlocked placeholder.
        _sync_directory(home)
    except OSError:
        receipt.file.close()
        Path(temp).unlink(missing_ok=True)
        raise
    return receipt


def start_gated(
    start: Callable[[], Popen[bytes]], record_legacy: Callable[[int], None]
) -> tuple[Popen[bytes], Receipt, Exception | None]:
    receipt = prepare()
    try:
        child = start()
    except BaseException:
        receipt.file.close()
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


def _unresolved(path: Path) -> bool:
    try:
        with ExitStack() as cleanup:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            cleanup.callback(os.close, fd)
            if not S_ISREG(os.fstat(fd).st_mode):
                return True
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return False  # A cooperating live writer owns this inode; other startups only use shared locks.
            state = cleanup.enter_context(os.fdopen(fd, "rb", closefd=False)).read(12)
            if state != _PENDING and _present(state):
                return True
            path.unlink(missing_ok=True)
    except FileNotFoundError:
        pass  # The unique receipt could have been retired by its watcher or another startup.
    except (OSError, ValueError) as exc:
        log.warning("managed_shell_restart_observation_uncertain", denied=isinstance(exc, PermissionError))
        return True
    return False


def unresolved() -> bool:
    try:
        return sum(_unresolved(p) for p in dot_home().iterdir() if p.name.startswith(_PREFIX)) > 0
    except OSError:
        log.warning("managed_shell_restart_journal_unavailable")
        return True
