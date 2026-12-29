"""The secrets the owner gave a chat on a run's card (item 857): a key, a token or a password a run asked for with
``ask_secret``. Each is held for :data:`HOLD_S` in a file of the chat's own under Dot's home, readable by the owner
alone, and joins the environment of that chat's commands under the name the run asked for. Its value is never written
anywhere else: not an event, an approval, the chat's history, a prompt or a log line. From when it is saved, and again
when a daemon reads the file after a restart, it is among the secrets Dot masks (:func:`dotagent.secrets.hold_filled`),
so a command that prints it shows it masked. A run reads the names a chat holds, never their values.

A sign-in typed on a card (item 4378, :mod:`dotagent.agent.sign_ins`) is held in the same file for the same time, under
a name no environment variable can have: no command is handed it, and Dot alone types it, on the website it was asked
for. Its password is masked as a card's value is; its username is no secret, as a saved login's is not, and only the
browser results of a chat it was typed in mask it. A command that may read any file (a yolo or free run's) can read
both here, as it can every value of the file.

A secret the owner adds to a message (item 4421) is held first under the id of its attachment (``att_...``), for the
same time, which no command is handed; the chat holds it too once a run of the chat reads the message
(:func:`hold_for_chat`). So the message, its queue and the phone carry the name alone, a new chat's first one too."""

import json
import os
import re
import tempfile
import threading
import time
from collections.abc import Callable, Collection, Sequence
from pathlib import Path
from typing import Literal

from pydantic import Field

from dotagent.core.errors import InvalidValueError
from dotagent.core.paths import dot_home
from dotagent.core.text import HELD_SECRET_MIN_CHARS
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.secrets import hold_filled

# The severity of the card that asks for one among the approvals: answered through its own route, which takes the value
# alone, and never in the terminal.
SECRET_SEVERITY: str = "secret"
# How long a secret given on a card holds for its chat's commands: a day, as the card says.
HOLD_S: float = 24 * 3600.0
# The longest secret a card takes: a token, a key, a password, a service account's file in one line.
MOST_VALUE_CHARS: int = 8192
# The longest file a card's field takes (item 2040): a private key in PEM (.p8, .pem, .key), as text.
MOST_FILE_CHARS: int = 16384
# How a card's field is typed (item 2040): `secret` in a box that shows no letter, `text` in one that shows them (an
# id the owner copies), `file` picked from the phone or the computer. Every kind is held and masked the same.
SecretKind = Literal["secret", "text", "file"]
# A line of a key file that is no secret: a PEM's first and last, which every key of the kind shares.
_PEM_EDGE: re.Pattern[str] = re.compile(r"-----(?:BEGIN|END) [A-Z0-9 ]{1,60}-----")
# A line of a PEM key's body: base64 alone, `=` only as the padding at its end (a `NAME=value` line is no key's).
_PEM_BODY_LINE: re.Pattern[str] = re.compile(r"[A-Za-z0-9+/]+={0,2}")
# The shortest line of a key's text masked on its own: so a key's short last line is masked too (the security review of
# item 2040).
_FILE_LINE_MIN_CHARS: int = 8
_NAME: re.Pattern[str] = re.compile(r"[A-Z][A-Z0-9_]{1,63}")
_THREAD: re.Pattern[str] = re.compile(r"[A-Za-z0-9_-]{1,80}")
# The names the shell, the loader or a language reads to decide how a command runs: a secret given under one would
# change what the chat's commands do, not only what they can reach.
_RESERVED: frozenset[str] = frozenset(
    {
        "PATH",
        "HOME",
        "SHELL",
        "USER",
        "LOGNAME",
        "PWD",
        "OLDPWD",
        "TMPDIR",
        "TERM",
        "LANG",
        "IFS",
        "ENV",
        "BASH_ENV",
        "ZDOTDIR",
        "PS1",
        "PS4",
        "PROMPT_COMMAND",
        "CDPATH",
        "FPATH",
        "MANPATH",
        "EDITOR",
        "VISUAL",
        "PAGER",
        "BROWSER",
        "PYTHONPATH",
        "PYTHONHOME",
        "PYTHONSTARTUP",
        "PERL5LIB",
        "PERL5OPT",
        "RUBYLIB",
        "RUBYOPT",
        "NODE_OPTIONS",
        "NODE_PATH",
        "JAVA_TOOL_OPTIONS",
        "CLASSPATH",
        "HISTFILE",
        "INPUTRC",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "SHELLOPTS",
        "BASHOPTS",
        "LESSOPEN",
        "LESSCLOSE",
        "PYTHONWARNINGS",
        "PYTHONINSPECT",
        "PYTHONUSERBASE",
        "JDK_JAVA_OPTIONS",
        # Where a command's connections go and whom they trust: a secret given under one would send them elsewhere,
        # or write their keys to a file (``SSLKEYLOGFILE``).
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "SSLKEYLOGFILE",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "REQUESTS_CA_BUNDLE",
        "CURL_CA_BUNDLE",
        "CURL_HOME",
        "NODE_EXTRA_CA_CERTS",
        "NODE_TLS_REJECT_UNAUTHORIZED",
        "OPENSSL_CONF",
    }
)
_RESERVED_PREFIXES: tuple[str, ...] = (
    "DYLD_",
    "LD_",
    "GIT_",
    "SSH_",
    "DOT_",
    "LC_",
    "BASH_FUNC_",
    "PIP_",
    "NPM_CONFIG_",
)
_FILE_MODE: int = 0o600
# What the entry of a sign-in typed on a card begins with (item 4378), before its website: no environment variable may
# be called so (:func:`checked_name`), so :func:`held_values` hands it to no command.
_SIGN_IN_PREFIX: str = "signin:"
# The longest account name a sign-in takes, as the vault keeps one.
MOST_USERNAME_CHARS: int = 320
# What the id of a message's secret begins with, as every attachment's does (``agent.attachments``): no chat's does.
_ATTACHMENT_PREFIX: str = "att_"
_lock: threading.Lock = threading.Lock()


class HeldSecret(FrozenModel):
    """One secret a chat holds: the name its commands read it as, the words of the card it was asked on (``label``),
    and until when it holds. Its value is not a field: :func:`held_values` alone reads it."""

    name: str
    label: str
    until: float
    # What :func:`save_secret` replaced, for :func:`forget_secret` to put back: never shown, dumped or listed.
    replaced: dict[str, object] | None = Field(default=None, exclude=True, repr=False)


def checked_name(name: str) -> str:
    """``name`` as a secret's environment variable may be: upper case letters, digits and underscores, starting with a
    letter, 2 to 64 long, and none the shell, the loader or a language reads (:data:`_RESERVED`); else refused."""
    if _NAME.fullmatch(name) is None:
        raise InvalidValueError(
            "a secret's name is an environment variable's: capitals, digits and underscores, starting with a capital",
            {"name": name[:80]},
        )
    if name in _RESERVED or name.startswith(_RESERVED_PREFIXES):
        raise InvalidValueError("a secret cannot take a name the shell or a program reads to run", {"name": name})
    return name


def _usable_name(name: str) -> bool:
    try:
        checked_name(name)
    except InvalidValueError:
        return False
    return True


def held_dir() -> Path:
    """The folder of the chats' files: no run reads or changes it (the guard and the sandbox, ``_guarded_files``), so a
    chat's command reads its own secrets from its environment alone, and another chat's not at all."""
    return dot_home() / "held-secrets"


def _path(thread_id: str) -> Path:
    if _THREAD.fullmatch(thread_id) is None:
        raise InvalidValueError("not a chat's id", {"thread_id": thread_id[:80]})
    return held_dir() / f"{thread_id}.json"


def _held_path(thread_id: str) -> Path | None:
    """The file of the chat ``thread_id``, or None for an id that names no file of the folder: such a chat holds
    nothing (a run's own names, a test's)."""
    return None if _THREAD.fullmatch(thread_id) is None else held_dir() / f"{thread_id}.json"


type _HeldStatSig = tuple[int, int, int, int, int, int]


def _held_stat_sig(stat: os.stat_result) -> _HeldStatSig:
    return (stat.st_dev, stat.st_ino, stat.st_mode, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def _read_with_stat(path: Path) -> tuple[_HeldStatSig, dict[str, dict[str, object]]] | None:
    """Open ``path`` once, read its fstat signature and parse JSON; returns ``None`` on any I/O or JSON error so
    callers never cache a transient failure."""
    try:
        with path.open("r", encoding="utf-8") as handle:
            sig: _HeldStatSig = _held_stat_sig(os.fstat(handle.fileno()))
            raw: object = json.loads(handle.read())
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    entries: dict[str, dict[str, object]] = {str(name): entry for name, entry in raw.items() if isinstance(entry, dict)}
    return sig, entries


def _read(path: Path) -> dict[str, dict[str, object]]:
    loaded = _read_with_stat(path)
    # A file that cannot be read holds nothing: the run is asked again.
    return {} if loaded is None else loaded[1]


def _write(path: Path, entries: dict[str, dict[str, object]]) -> None:
    """Write the chat's file whole or not at all, readable by the owner alone from its first byte (mkstemp's 0600, then
    moved over it); a chat that holds nothing has no file."""
    if not entries:
        path.unlink(missing_ok=True)
        _held_file_cache.pop(str(path), None)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(entries, handle)
        os.chmod(temporary, _FILE_MODE)
        os.replace(temporary, path)
        _held_file_cache.pop(str(path), None)
    except OSError:
        Path(temporary).unlink(missing_ok=True)
        raise


class SecretAnswer(FrozenModel):
    """One field of a card as the owner answered it (item 2040): the name the chat's commands read it as, the words of
    the card, its kind and its value."""

    name: str
    label: str
    kind: SecretKind
    value: str = Field(repr=False)
    # The saved key the value was read from (item 4079), whose deletion ends the hold; None for a value the owner typed.
    key_id: str | None = None


def card_answers(args: JsonObject, value: str | None, answers: dict[str, str] | None) -> list[SecretAnswer]:
    """The fields of a card (an approval's ``args``) with what the owner gave for each: ``value`` answers a card of one
    field, ``answers`` (by name) every field of a card once. A card of several answered with one ``value`` (an older
    phone or page), a field left out, one the card did not ask for, or both forms at once are refused before anything
    is held (item 2040). Pure."""
    fields: list[SecretAnswer] = _card_fields(args)
    if (value is None) == (answers is None):
        raise InvalidValueError("answer a card with its value or with its fields' answers", {"fields": len(fields)})
    if value is not None:
        if len(fields) != 1:
            raise InvalidValueError(
                "this card asks for several secrets: update the app or reload the page to answer it",
                {"fields": len(fields)},
            )
        return [fields[0].model_copy(update={"value": value})]
    given: dict[str, str] = answers or {}
    asked: list[str] = [field.name for field in fields]
    if set(given) != set(asked):
        raise InvalidValueError(
            "answer every field of the card, and only those",
            {"asked": ", ".join(asked), "given": ", ".join(sorted(given))},
        )
    return [field.model_copy(update={"value": given[field.name]}) for field in fields]


def _card_fields(args: JsonObject) -> list[SecretAnswer]:
    """The fields a card asks for, from its ``args``: its ``fields`` (item 2040), else the one ``name`` and ``label``
    of a card asked before; values empty. A card that names no field is refused."""
    raw: object = args.get("fields")
    if isinstance(raw, list) and raw:
        fields: list[SecretAnswer] = []
        for entry in raw:
            if not isinstance(entry, dict):
                raise InvalidValueError("the card names no secret", {})
            name, label, kind = entry.get("name"), entry.get("label"), entry.get("kind")
            if not isinstance(name, str) or not isinstance(label, str) or kind not in ("secret", "text", "file"):
                raise InvalidValueError("the card names no secret", {})
            fields.append(SecretAnswer(name=name, label=label, kind=kind, value=""))
        return fields
    name, label = args.get("name"), args.get("label")
    if not isinstance(name, str) or not isinstance(label, str):
        raise InvalidValueError("the card names no secret", {})
    return [SecretAnswer(name=name, label=label, kind="secret", value="")]


def card_names(args: JsonObject) -> list[str]:
    """The names a card (an approval's ``args``) asks for, which the chat's commands read its secrets as. Pure."""
    return [field.name for field in _card_fields(args)]


def masked_parts(value: str, kind: str) -> tuple[str, ...]:
    """What of a held value is masked where a command prints it: the value itself, and for a file's text each line long
    enough to be part of a key (a PEM's base64 lines), as a command may print one line alone. A PEM's first and last
    line are no secret and stay unmasked. Pure."""
    if kind != "file":
        return (value,)
    lines: list[str] = [line.strip() for line in value.splitlines()]
    parts: list[str] = [
        value,
        *(line for line in lines if len(line) >= _FILE_LINE_MIN_CHARS and not _PEM_EDGE.fullmatch(line)),
    ]
    return tuple(dict.fromkeys(parts))


def is_pem_block(value: str) -> bool:
    """Whether ``value`` is one key in PEM: a BEGIN line, base64 lines, an END line, blank lines and edge spaces aside.

    Read line by line, not by one pattern over the whole text: a long odd text costs one pass, no backtracking. Pure.
    """
    lines: list[str] = [line.strip() for line in value.strip().splitlines() if line.strip()]
    return (
        len(lines) >= 3
        and lines[0].startswith("-----BEGIN ")
        and _PEM_EDGE.fullmatch(lines[0]) is not None
        and lines[-1].startswith("-----END ")
        and _PEM_EDGE.fullmatch(lines[-1]) is not None
        and all(_PEM_BODY_LINE.fullmatch(line) is not None for line in lines[1:-1])
    )


def _checked_value(answer: SecretAnswer) -> str:
    """The value as it is held: without the spaces and line ends around it (a file keeps its inner lines), at least as
    long as the masks reach, at most :data:`MOST_VALUE_CHARS` (a file's text :data:`MOST_FILE_CHARS`); else refused."""
    value: str = answer.value.strip()
    if not value:
        raise InvalidValueError("a secret cannot be empty", {"name": answer.name, "reason": "empty"})
    if len(value) < HELD_SECRET_MIN_CHARS:
        raise InvalidValueError(
            f"a secret must be at least {HELD_SECRET_MIN_CHARS} characters",
            {"name": answer.name, "reason": "too_short"},
        )
    most: int = MOST_FILE_CHARS if answer.kind == "file" else MOST_VALUE_CHARS
    if len(value) > most:
        raise InvalidValueError(f"a secret is at most {most} characters", {"name": answer.name, "reason": "too_long"})
    if "\x00" in value or (answer.kind != "file" and ("\n" in value or "\r" in value)):
        raise InvalidValueError(
            "a secret is one line of text (a file's field takes a file's lines)",
            {"name": answer.name, "reason": "not_one_line"},
        )
    # A file's field takes a key in PEM alone: its body is base64 lines, each masked on its own. A JSON or an .env holds
    # its secret in a form a command decodes (an escaped key, a short value after `=`) that no mask of its lines reaches
    # (the security review of item 2040).
    if answer.kind == "file" and not is_pem_block(value):
        raise InvalidValueError(
            "a file's field takes a key in PEM (.p8, .pem, .key)", {"name": answer.name, "reason": "not_pem"}
        )
    return value


def _live(entries: dict[str, dict[str, object]], now: float) -> dict[str, dict[str, object]]:
    return {
        name: entry
        for name, entry in entries.items()
        if isinstance(entry.get("value"), str)
        and isinstance(entry.get("until"), int | float)
        and float(entry["until"]) > now  # type: ignore[arg-type]
    }


def save_secret(thread_id: str, name: str, label: str, value: str, now: float | None = None) -> HeldSecret:
    """Hold ``value`` for the chat ``thread_id`` under ``name``: a card's one field, as cards were before item 2040
    (:func:`save_secrets`)."""
    answer: SecretAnswer = SecretAnswer(name=name, label=label, kind="secret", value=value)
    return save_secrets(thread_id, [answer], now)[0]


def save_secrets(thread_id: str, answers: Sequence[SecretAnswer], now: float | None = None) -> list[HeldSecret]:
    """Hold every field of a card for the chat ``thread_id`` for :data:`HOLD_S` from ``now``, each under its name,
    replacing a secret of that name, and mask them from now on (item 2040). All or none: every value is checked
    (:func:`_checked_value`) and the names are distinct before anything is written, and the chat's file is written
    once."""
    if not answers:
        raise InvalidValueError("a card holds at least one secret", {"thread_id": thread_id[:80]})
    names: list[str] = [checked_name(answer.name) for answer in answers]
    if len(set(names)) != len(names):
        raise InvalidValueError("a card names each secret once", {"names": ", ".join(names)})
    values: list[str] = [_checked_value(answer) for answer in answers]
    at: float = time.time() if now is None else now
    until: float = at + HOLD_S
    path: Path = _path(thread_id)
    saved: list[HeldSecret] = []
    with _lock:
        entries: dict[str, dict[str, object]] = _live(_read(path), at)
        for answer, value in zip(answers, values, strict=True):
            replaced: dict[str, object] | None = entries.get(answer.name)
            entry: dict[str, object] = {
                "value": value,
                "label": answer.label[:200],
                "kind": answer.kind,
                "until": until,
            }
            if answer.key_id is not None:
                entry["key"] = answer.key_id
            entries[answer.name] = entry
            saved.append(HeldSecret(name=answer.name, label=answer.label[:200], until=until, replaced=replaced))
        _write(path, entries)
    hold_filled(
        *(part for answer, value in zip(answers, values, strict=True) for part in masked_parts(value, answer.kind))
    )
    return saved


def forget_secret(saved: HeldSecret, thread_id: str, value: str, now: float | None = None) -> None:
    """Take back what :func:`save_secret` held as ``saved`` (:func:`forget_secrets`)."""
    forget_secrets([saved], thread_id, {saved.name: value}, now)


def forget_secrets(
    saved: Sequence[HeldSecret], thread_id: str, values: dict[str, str], now: float | None = None
) -> None:
    """Take back what :func:`save_secrets` held as ``saved`` for the chat ``thread_id``, when the card was answered
    otherwise meanwhile (two tabs, its deadline): each secret it replaced is put back while it holds, and a value saved
    since (the other tab's) is left as it is; the file is written once. The masks stay, as a value once given stands
    nowhere."""
    at: float = time.time() if now is None else now
    path: Path | None = _held_path(thread_id)
    if path is None:
        return
    with _lock:
        entries: dict[str, dict[str, object]] = _live(_read(path), at)
        changed: bool = False
        for one in saved:
            current: dict[str, object] | None = entries.get(one.name)
            if current is None or current.get("value") != values.get(one.name, "").strip():
                continue
            before: dict[str, dict[str, object]] = _live({one.name: one.replaced}, at) if one.replaced else {}
            if before:
                entries[one.name] = before[one.name]
            else:
                del entries[one.name]
            changed = True
        if changed:
            _write(path, entries)


def mark_held(thread_id: str, name: str, value: str, key_id: str) -> None:
    """Mark the chat's hold of ``value`` under ``name`` as the saved key ``key_id`` (item 4079), when it still holds
    it: a value given since is the owner's own and stays unmarked."""
    path: Path = _path(thread_id)
    with _lock:
        entries: dict[str, dict[str, object]] = _live(_read(path), time.time())
        entry: dict[str, object] | None = entries.get(name)
        if entry is None or entry["value"] != value:
            return
        entries[name] = {**entry, "key": key_id}
        _write(path, entries)


def forget_key_holds(key_id: str) -> None:
    """Drop, in every chat, each hold that came from the saved key ``key_id`` (item 4079), and no other: a value of the
    same name that the owner typed stays."""
    folder: Path = held_dir()
    if not folder.is_dir():
        return
    now: float = time.time()
    with _lock:
        for path in folder.glob("*.json"):
            entries: dict[str, dict[str, object]] = _live(_read(path), now)
            left: dict[str, dict[str, object]] = {
                name: entry for name, entry in entries.items() if entry.get("key") != key_id
            }
            if len(left) != len(entries):
                _write(path, left)


class HeldSignIn(FrozenModel):
    """A sign-in a chat holds, without its values: the website it was asked for, the vault login it was kept as
    (``None`` when the owner did not keep it), and what the owner's answer to the card still allows without asking
    again: the runs it reached, and the parts (``username``, ``password``) not typed yet."""

    website: str
    item_id: str | None
    runs: tuple[str, ...]
    unasked: tuple[str, ...]


def sign_in_key(website: str) -> str:
    """The name the sign-in of ``website`` is held under, which is also the id ``browser_fill_login`` takes. Pure."""
    return f"{_SIGN_IN_PREFIX}{website}"


def save_sign_in(
    thread_id: str,
    website: str,
    username: str,
    password: str,
    most: int,
    run_id: str,
    asked_at: float,
    now: float,
) -> HeldSecret:
    """Hold the sign-in of ``website`` for the chat ``thread_id`` for :data:`HOLD_S` from ``now``, replacing the one it
    held for that website, and mask the password from now on. The card was asked by the run ``run_id`` at ``asked_at``:
    that run may type each value once unasked, and a card asked before the one whose values are held changes nothing.
    A value that cannot be held, or a password over ``most`` characters, is refused before anything is written.
    :func:`forget_secrets` takes it back."""
    key: str = sign_in_key(website)
    checked: str = _checked_value(SecretAnswer(name="PASSWORD", label=key, kind="secret", value=password))
    if len(checked) > most:
        raise InvalidValueError(f"a password is at most {most} characters", {"name": "PASSWORD", "reason": "too_long"})
    account: str = username.strip()
    if not account or len(account) > MOST_USERNAME_CHARS or any(char in account for char in "\r\n\x00"):
        reason: str = "empty" if not account else "not_one_line"
        raise InvalidValueError(
            f"a username is one line of at most {MOST_USERNAME_CHARS} characters",
            {"name": "USERNAME", "reason": reason},
        )
    until: float = now + HOLD_S
    path: Path = _path(thread_id)
    with _lock:
        entries: dict[str, dict[str, object]] = _live(_read(path), now)
        replaced: dict[str, object] | None = entries.get(key)
        if replaced is not None and float(replaced["asked"]) > asked_at:  # type: ignore[arg-type]
            raise InvalidValueError(
                "a newer sign-in was given for this site after this card was asked: this one changes nothing",
                {"name": "PASSWORD", "reason": "replaced"},
            )
        entries[key] = {
            "value": checked,
            "username": account,
            "label": key,
            "kind": "sign_in",
            "until": until,
            "asked": asked_at,
            "runs": [run_id],
            "unasked": ["username", "password"],
        }
        _write(path, entries)
    hold_filled(checked)
    return HeldSecret(name=key, label=key, until=until, replaced=replaced)


def _change_sign_in(thread_id: str, website: str, change: Callable[[dict[str, object]], dict[str, object]]) -> None:
    """Write the chat's held sign-in of ``website`` as ``change`` gives it; nothing when the chat holds none."""
    path: Path = _path(thread_id)
    key: str = sign_in_key(website)
    with _lock:
        entries: dict[str, dict[str, object]] = _live(_read(path), time.time())
        entry: dict[str, object] | None = entries.get(key)
        if entry is None:
            return
        entries[key] = change(entry)
        _write(path, entries)


def grant_sign_in(thread_id: str, website: str, run_id: str) -> None:
    """Let the run ``run_id``, which goes on from the one that asked, make the card's unasked fills too, of what is not
    typed yet."""

    def add(entry: dict[str, object]) -> dict[str, object]:
        runs: object = entry.get("runs")
        return {**entry, "runs": [*runs, run_id]} if isinstance(runs, list) else entry

    _change_sign_in(thread_id, website, add)


def spend_sign_in(thread_id: str, website: str, typed: Collection[str]) -> None:
    """The parts ``typed`` of the card's login were typed: the next fill of one of them is asked about as any fill of a
    saved login is."""

    def spend(entry: dict[str, object]) -> dict[str, object]:
        unasked: object = entry.get("unasked")
        left: list[object] = [part for part in unasked if part not in typed] if isinstance(unasked, list) else []
        return {**entry, "unasked": left}

    _change_sign_in(thread_id, website, spend)


def held_sign_ins(thread_id: str, now: float) -> list[HeldSignIn]:
    """The sign-ins the chat ``thread_id`` holds now, by website, never their values."""
    path: Path | None = _held_path(thread_id)
    entries = {} if path is None else _live(_read(path), now)
    return [
        HeldSignIn(
            website=name.removeprefix(_SIGN_IN_PREFIX),
            item_id=str(entry["key"]) if "key" in entry else None,
            runs=tuple(str(run) for run in entry.get("runs", [])),  # type: ignore[attr-defined]
            unasked=tuple(str(part) for part in entry.get("unasked", [])),  # type: ignore[attr-defined]
        )
        for name, entry in sorted(entries.items())
        if name.startswith(_SIGN_IN_PREFIX)
    ]


def held_sign_in(thread_id: str, website: str, now: float) -> tuple[str, str] | None:
    """The username and password of the sign-in the chat ``thread_id`` holds for ``website``, or ``None`` when it holds
    none. For the fill of that website's page alone; nothing else may read them."""
    path: Path | None = _held_path(thread_id)
    entries = {} if path is None else _live(_read(path), now)
    entry: dict[str, object] | None = entries.get(sign_in_key(website))
    return None if entry is None else (str(entry["username"]), str(entry["value"]))


def held_secrets(thread_id: str, now: float | None = None) -> list[HeldSecret]:
    """The secrets the chat ``thread_id`` holds now, by name: their names and labels, never their values."""
    at: float = time.time() if now is None else now
    path: Path | None = _held_path(thread_id)
    entries = {} if path is None else _live(_read(path), at)
    return [
        HeldSecret(name=name, label=str(entry.get("label", "")), until=float(entry["until"]))  # type: ignore[arg-type]
        for name, entry in sorted(entries.items())
        if not name.startswith(_SIGN_IN_PREFIX)
    ]


def held_values(thread_id: str, now: float | None = None) -> dict[str, str]:
    """The environment the chat ``thread_id``'s commands get of its secrets: each name with its value, while it holds.
    For the command's environment alone; nothing else may read the values."""
    at: float = time.time() if now is None else now
    path: Path | None = _held_path(thread_id)
    entries = {} if path is None else _live(_read(path), at)
    # A name the file holds is checked again: a file written by other means than :func:`save_secret` (a yolo run, which
    # may write any file) must not set what the shell or the loader reads.
    return {name: str(entry["value"]) for name, entry in entries.items() if _usable_name(name)}


# Stat-keyed cache for ``all_held_values`` (item 2926), guarded by ``_lock``: avoids re-opening and JSON-parsing every
# ``*.json`` file in ``held_dir()`` on every tool call while respecting expiry (``_live``) and cross-process writes.
_held_file_cache: dict[str, tuple[_HeldStatSig, dict[str, dict[str, object]]]] = {}


def _read_cached_held_file(entry: os.DirEntry[str]) -> dict[str, dict[str, object]]:
    """Read one held-secret JSON file under ``_lock``, reusing the parsed entries when stat metadata matches.
    Transient read or parse failures are never cached so a later recovery still masks the file's secrets."""
    try:
        stat = entry.stat()
    except OSError:
        _held_file_cache.pop(entry.path, None)
        return {}
    sig: _HeldStatSig = _held_stat_sig(stat)
    cached = _held_file_cache.get(entry.path)
    if cached is not None and cached[0] == sig:
        return cached[1]
    loaded = _read_with_stat(Path(entry.path))
    if loaded is None:
        _held_file_cache.pop(entry.path, None)
        return {}
    fstat_sig, parsed = loaded
    _held_file_cache[entry.path] = (fstat_sig, parsed)
    return parsed


def _prune_held_cache(folder: Path, seen_paths: set[str]) -> None:
    prefix: str = f"{folder}{os.sep}"
    for stale in [key for key in _held_file_cache if key.startswith(prefix) and key not in seen_paths]:
        del _held_file_cache[stale]


def all_held_values(now: float | None = None) -> tuple[str, ...]:
    """The values every chat holds now, to mask in what a tool returns: a process reads them from the files, as one
    given on the daemon's page after it started is in the daemon's masks alone (a `dotx run` is a process of its own).
    It removes nothing."""
    at: float = time.time() if now is None else now
    folder: Path = held_dir()
    with _lock:
        try:
            with os.scandir(folder) as scan:
                entries: list[os.DirEntry[str]] = [entry for entry in scan if entry.name.endswith(".json")]
        except FileNotFoundError:
            _prune_held_cache(folder, set())
            return ()
        _prune_held_cache(folder, {entry.path for entry in entries})
        if not entries:
            return ()
        return tuple(
            part
            for entry in entries
            for item in _live(_read_cached_held_file(entry), at).values()
            for part in masked_parts(str(item["value"]), str(item.get("kind", "secret")))
        )


def held_threads() -> set[str]:
    """The ids of the chats that have a file of held values; a message's own secret is no chat's (item 4421)."""
    folder: Path = held_dir()
    if not folder.is_dir():
        return set()
    return {path.stem for path in folder.glob("*.json") if not path.stem.startswith(_ATTACHMENT_PREFIX)}


def hold_for_chat(attachment_id: str, thread_id: str) -> bool:
    """Hold what the message's secret ``attachment_id`` holds for the chat ``thread_id``, whose run reads the message
    now (item 4421), a day from now; ``False`` when it holds no more. The secret's own hold stays to its end: the same
    message may begin another chat (an edit, a retry)."""
    given: list[SecretAnswer] = [
        SecretAnswer(name=held.name, label=held.label, kind="secret", value=value)
        for held in held_secrets(attachment_id)
        if (value := held_values(attachment_id).get(held.name)) is not None
    ]
    if not given:
        return False
    save_secrets(thread_id, given)
    return True


def forget_thread_secrets(thread_id: str) -> None:
    """Remove all that the chat ``thread_id`` holds, as the chat is deleted (item 4378). The masks stay."""
    path: Path | None = _held_path(thread_id)
    if path is None:
        return
    with _lock:
        _write(path, {})


def purge_held(now: float) -> None:
    """Remove from the chats' files what no longer holds at ``now``, and the files that hold nothing, so that no value
    stays on disk past its time until a daemon starts again."""
    folder: Path = held_dir()
    if not folder.is_dir():
        return
    with _lock:
        for path in folder.glob("*.json"):
            loaded = _read_with_stat(path)
            # A file that cannot be read now is left: it may hold what is still good.
            if loaded is None:
                continue
            live: dict[str, dict[str, object]] = _live(loaded[1], now)
            if not live or len(live) != len(loaded[1]):
                _write(path, live)


def mask_all_held(now: float | None = None) -> int:
    """Mask the values every chat holds, as a daemon starts (the masks are in memory, :func:`hold_filled`), and remove
    the files that hold nothing live any more. Returns how many values are masked."""
    at: float = time.time() if now is None else now
    folder: Path = held_dir()
    if not folder.is_dir():
        return 0
    values: list[str] = []
    with _lock:
        for path in folder.glob("*.json"):
            live = _live(_read(path), at)
            if not live:
                path.unlink(missing_ok=True)
                continue
            values.extend(
                part
                for entry in live.values()
                for part in masked_parts(str(entry["value"]), str(entry.get("kind", "secret")))
            )
    kept: list[str] = [value for value in values if len(value) >= HELD_SECRET_MIN_CHARS]
    if kept:
        hold_filled(*kept)
    return len(kept)
