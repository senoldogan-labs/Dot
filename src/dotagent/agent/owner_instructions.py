"""One optional, owner-written rule. A key from the network never names a file."""

import os
import stat
from pathlib import Path

from dotagent.core.errors import InvalidValueError
from dotagent.core.files import write_whole
from dotagent.core.learned_text import finds_secret
from dotagent.core.logs import get_logger
from dotagent.core.paths import dot_home
from dotagent.secrets import known_secrets, mask_filled
from dotagent.server.phones import _KEY_PATTERN

OWNER_INSTRUCTIONS = "owner_instructions"
MAX_CHARS = 20_000


def _file() -> Path:
    path = dot_home() / "prompt" / f"{OWNER_INSTRUCTIONS}.md"
    if path.parent.is_symlink() or path.is_symlink():
        raise InvalidValueError("Owner instructions cannot be a link.", {})
    return path


def _checked(text: str) -> str:
    if not text.strip() or "\0" in text or len(text) > MAX_CHARS:
        raise InvalidValueError("Use 1 to 20,000 characters, or reset Owner instructions.", {})
    if _KEY_PATTERN.search(text) or finds_secret(text, known_secrets(filled=False)):
        raise InvalidValueError("Do not include secrets in Owner instructions.", {})
    return mask_filled(text)


def read_instructions() -> str:
    path = _file()
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return ""
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 4 * MAX_CHARS:
            raise InvalidValueError("Owner instructions need a regular file of at most 20,000 characters.", {})
        try:
            text = stream.read(4 * MAX_CHARS + 1).decode()
        except UnicodeError:
            raise InvalidValueError("Owner instructions need UTF-8 text.", {}) from None
    return _checked(text)


def run_instructions() -> str:
    try:
        return read_instructions()
    except (OSError, InvalidValueError):
        get_logger(__name__).warning("owner_instructions_ignored", fix="Replace or reset Owner instructions.")
        return ""


def change_instructions(text: str | None) -> bool:
    path = _file()
    if text is None:
        try:
            path.unlink()
        except FileNotFoundError:
            return False
    else:
        checked = _checked(text)
        if run_instructions() == checked:
            return False
        path.parent.mkdir(mode=0o700, exist_ok=True)
        write_whole(path, checked)
    return True
