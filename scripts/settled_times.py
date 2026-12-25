"""Gives the files of a fresh checkout times that say what they hold, so that a build kept from another run goes on.

Xcode, Swift's compiler driver and SwiftPM ask a source's modification time whether it changed since the build they
kept. A checkout gives every file the time it was written, so on a runner everything looks changed. Here a file's time
is made of its bytes: the same file has the same time on every runner, and a changed one has another. A folder's time is
made of the names in it, for what reads a folder whole (an asset catalogue).

Run it over the sources before the kept build is put back, whose own times must stay as they were saved, and before the
build. The times lie between 2001 and 2018, never ahead of a clock. Stdlib only: a Mac's job runs it with the runner's
Python, before anything is installed.

Usage: python3 scripts/settled_times.py <folder>...
"""

import hashlib
import os
import sys
from pathlib import Path

_FIRST: int = 1_000_000_000
_SPAN: int = 1 << 29


def settled_time(content: bytes) -> int:
    """The time, in seconds, of a file that holds ``content``."""
    return _FIRST + int.from_bytes(hashlib.sha256(content).digest()[:8], "big") % _SPAN


def settle(root: Path) -> int:
    """Sets the times of everything under ``root``, itself included, and says how many files it read. A link keeps its
    own: what it names is settled where it lies."""
    files: int = 0
    # From the bottom up, as setting a file's time leaves its folder's alone but a folder is named in the one above it.
    for folder, _, names in os.walk(root, topdown=False):
        for name in names:
            path: Path = Path(folder, name)
            if path.is_symlink():
                continue
            when: int = settled_time(path.read_bytes())
            os.utime(path, (when, when))
            files += 1
        listed: int = settled_time("\n".join(sorted(os.listdir(folder))).encode())
        os.utime(folder, (listed, listed))
    return files


def main(arguments: list[str]) -> None:
    if not arguments:
        raise SystemExit("usage: settled_times.py <folder>...")
    for argument in arguments:
        root: Path = Path(argument)
        if not root.is_dir():
            raise SystemExit(f"settled_times.py: {argument} is not a folder here ({Path.cwd()})")
        print(f"{argument}: {settle(root)} files")


if __name__ == "__main__":
    main(sys.argv[1:])
