"""Owner prompt text on disk: preferences and replaced rule sections. Only server-known keys can name files."""

import os
import stat
from pathlib import Path
from threading import Lock

from dotagent.agent.prompt import OWNER_PROMPT_KEYS, SAFETY_PROMPT_KEYS
from dotagent.core.errors import InvalidValueError
from dotagent.core.files import write_whole
from dotagent.core.learned_text import finds_secret
from dotagent.core.logs import get_logger
from dotagent.core.paths import dot_home
from dotagent.core.secret_forms import PHONE_KEY_PATTERN
from dotagent.secrets import known_secrets, mask_filled

MAX_CHARS = 20_000
MAX_TOTAL_CHARS = 40_000
# Share the same snapshot boundary across daemon workers, not across direct filesystem edits.
_LOCK = Lock()


def _file(key: str) -> Path:
    if key not in OWNER_PROMPT_KEYS:
        raise InvalidValueError("Not an editable prompt section.", {})
    path = dot_home() / "prompt" / f"{key}.md"
    if path.parent.is_symlink() or path.is_symlink():
        raise InvalidValueError("Owner instructions cannot be a link.", {})
    return path


def _checked(text: str, *, blank_ok: bool = False) -> str:
    # A rule section may be saved empty, which empties it until reset; a preference may not.
    if "\0" in text or len(text) > MAX_CHARS or (not text.strip() and not blank_ok):
        raise InvalidValueError("Use 1 to 20,000 characters, or reset Owner instructions.", {})
    if not text.strip():
        return ""
    if PHONE_KEY_PATTERN.search(text) or finds_secret(text, known_secrets(filled=False)):
        raise InvalidValueError("Do not include secrets in Owner instructions.", {})
    return mask_filled(text)


def _read(key: str) -> str | None:
    path = _file(key)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 4 * MAX_CHARS:
            raise InvalidValueError("Owner instructions need a regular file of at most 20,000 characters.", {})
        try:
            text = stream.read(4 * MAX_CHARS + 1).decode()
        except UnicodeError:
            raise InvalidValueError("Owner instructions need UTF-8 text.", {}) from None
    return _checked(text, blank_ok=key in SAFETY_PROMPT_KEYS)


def _read_for_snapshot(key: str, *, strict: bool) -> str | None:
    try:
        return _read(key)
    except (OSError, InvalidValueError):
        if strict:
            raise InvalidValueError("Replace or reset the unreadable owner preference.", {"key": key}) from None
        get_logger(__name__).warning("owner_instructions_ignored", key=key, fix="Replace or reset the preference.")
        return None


def _snapshot(*, strict: bool) -> tuple[tuple[str, str], ...]:
    with _LOCK:
        result: list[tuple[str, str]] = []
        total = 0
        for key in OWNER_PROMPT_KEYS:
            text = _read_for_snapshot(key, strict=strict)
            if text is None:
                continue
            if total + len(text) > MAX_TOTAL_CHARS:
                if strict:
                    raise InvalidValueError(
                        "Owner preferences may contain at most 40,000 characters together.", {"key": key}
                    )
                get_logger(__name__).warning(
                    "owner_instructions_ignored",
                    key=key,
                    fix=(
                        f"The saved {key} section is over the 40,000-character total with the rest, "
                        "so the built-in text is used instead. Shorten the saved preferences."
                        if key in SAFETY_PROMPT_KEYS
                        else "Shorten the saved preferences."
                    ),
                )
            else:
                result.append((key, text))
                total += len(text)
        return tuple(result)


def read_instructions() -> tuple[tuple[str, str], ...]:
    return _snapshot(strict=True)


def run_instructions() -> tuple[tuple[str, str], ...]:
    return _snapshot(strict=False)


def change_instructions(key: str, text: str | None) -> bool:
    with _LOCK:
        return _change(key, text)


def _change(key: str, text: str | None) -> bool:
    path = _file(key)
    if text is None:
        try:
            path.unlink()
        except FileNotFoundError:
            return False
    else:
        checked = _checked(text, blank_ok=key in SAFETY_PROMPT_KEYS)
        saved = {name: _read_for_snapshot(name, strict=False) for name in OWNER_PROMPT_KEYS}
        before = saved.pop(key)
        if sum(len(value or "") for value in saved.values()) + len(checked) > MAX_TOTAL_CHARS:
            raise InvalidValueError("Owner preferences may contain at most 40,000 characters together.", {})
        if before == checked:
            return False
        path.parent.mkdir(mode=0o700, exist_ok=True)
        write_whole(path, checked)
    return True
