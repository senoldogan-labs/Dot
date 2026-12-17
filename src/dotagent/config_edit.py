"""Changing one setting of the user's ``config.toml`` in place: a ``[browser]`` one (the mode, or whether Chrome is
raised), the default model, ``[models] main`` (item 199), whether the daemon resumes on its own the runs it cut off,
``[agent] resume`` (item 231), whether the typed judge answers, ``[judge] provider`` (item 255), whether a run's
processes start in the macOS sandbox, ``[shell] sandbox`` (item 262), or the names the
daemon answers to and whether it keeps the Mac awake, ``[server] reach`` and ``keep_awake`` (item 271), or whether the
notes are found by meaning, ``[memory] embed_enabled`` (item 558), whether a messaging app of the owner reaches Dot,
``[channels] imessage`` (item 572) and ``progress`` (item 618), what a reaction on Dot's message does once its run
has ended, ``[reactions]`` (item 586), or whether an MCP server that comes with Dot is started, a switch of
``[builtin_mcp]`` (item 583), so the comments and the other settings stay as written."""

import os
import re
import tempfile
import threading
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import JsonValue

from dotagent.config import CustomProviderConfig, JudgeProvider, ResumeMode
from dotagent.core.errors import ConfigError
from dotagent.core.files import link_target
from dotagent.core.types import JsonObject
from dotagent.store.models import BrowserMode

_TABLE_HEADER: re.Pattern[str] = re.compile(r"^\s*\[")
# A key TOML takes without quotes; any other (a model reference has a colon) is written in double quotes.
_BARE_KEY: re.Pattern[str] = re.compile(r"[A-Za-z0-9_-]+")
_FILE_MODE: int = 0o600
# One edit at a time in this process: each reads the file, edits it and replaces it, so two at once (the browser mode
# and raise_window changed together from the web UI) would keep only the later one.
_EDITING: threading.Lock = threading.Lock()

# The tables this module changes a setting of, the settings of each, and the TOML literal of each value.
type ConfigTable = Literal[
    "agent",
    "assistant",
    "browser",
    "builtin_mcp",
    "channels",
    "desktop_app",
    "judge",
    "memory",
    "models",
    "phone",
    "policy",
    "reactions",
    "recon",
    "server",
    "shell",
    "snapshots",
    "voice",
    "web",
]
type AgentSetting = Literal["resume"]
type AssistantSetting = Literal["name", "owner", "developer_mode"]
type ChannelsSetting = Literal["imessage", "progress"]
type BrowserSetting = Literal[
    "mode",
    "raise_window",
    "remote_input",
    "debug_port",
    "enabled",
    "profile",
    "fit_window",
    "viewport_width",
    "viewport_height",
    "appearance",
    "zoom",
]
type BuiltinMcpSetting = Literal["web_research"]
type DesktopAppSetting = Literal["start_at_login", "language"]
type JudgeSetting = Literal["provider"]
type VoiceSetting = Literal["live"]
type MemorySetting = Literal["embed_enabled"]
type ModelsSetting = Literal["main"]
type PhoneSetting = Literal["take"]
type PolicySetting = Literal["free"]
type ReconSetting = Literal["runs_add_scopes"]
type ReactionsSetting = Literal["follow_ups", "good", "love", "wrong", "again", "explain", "hold"]
type ServerSetting = Literal["reach", "keep_awake"]
type ShellSetting = Literal["sandbox"]
type SnapshotsSetting = Literal["enabled", "app_text", "sound", "animations", "flash", "open_dot", "double_tap"]
type WebSetting = Literal["search_order"]
type SettingKey = (
    AgentSetting
    | AssistantSetting
    | BrowserSetting
    | BuiltinMcpSetting
    | ChannelsSetting
    | DesktopAppSetting
    | JudgeSetting
    | MemorySetting
    | ModelsSetting
    | PhoneSetting
    | PolicySetting
    | ReactionsSetting
    | ReconSetting
    | ServerSetting
    | ShellSetting
    | SnapshotsSetting
    | VoiceSetting
    | WebSetting
)
# A list of names is ``[server] reach`` (item 271), ``[models] standby`` (item 478) or ``[web] search_order``.
type SettingValue = str | bool | int | float | list[str]


def _basic_string(text: str) -> str:
    """``text`` as a TOML basic string: a backslash, a double quote and a control character escaped, so that a name
    the owner typed (``Ada "Al"``, ``Mi\\ro``) reads back as it was written."""
    escaped: list[str] = []
    for char in text:
        if char in ('"', "\\"):
            escaped.append(f"\\{char}")
        elif ord(char) < 0x20 or ord(char) == 0x7F:
            escaped.append(f"\\u{ord(char):04X}")
        else:
            escaped.append(char)
    return '"' + "".join(escaped) + '"'


def _literal(value: SettingValue) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return "[" + ", ".join(_literal(item) for item in value) + "]"
    if isinstance(value, float):
        return repr(value)
    return str(value) if isinstance(value, int) else _basic_string(value)


def _written_key(key: str) -> str:
    """``key`` as this module writes it: bare where TOML takes it so, else in double quotes."""
    return key if _BARE_KEY.fullmatch(key) else f'"{key}"'


def _key_pattern(key: str) -> str:
    """``key`` as a line of the file may write it: bare, or in double or single quotes."""
    quoted: str = f"\"{re.escape(key)}\"|'{re.escape(key)}'"
    return f"(?:{re.escape(key)}|{quoted})" if _BARE_KEY.fullmatch(key) else f"(?:{quoted})"


def _header(table: str) -> re.Pattern[str]:
    """The header of ``table``, a dotted name for a table within a table (``models.kinds``)."""
    name: str = r"\s*\.\s*".join(re.escape(part) for part in table.split("."))
    return re.compile(rf"^\s*\[\s*{name}\s*\]\s*(#.*)?$")


def _key_line(key: str) -> re.Pattern[str]:
    return re.compile(rf"^\s*{_key_pattern(key)}\s*=")


def _key_value(key: str) -> re.Pattern[str]:
    """A ``key = value`` line whose value is a string, a boolean, an integer or a number with decimals or an exponent
    (an array: :func:`_array_end`). A number with decimals is read whole: read as its integer part, the decimals stayed
    behind the value written over it, and an amount changed twice made the file no TOML (item 771)."""
    number: str = r"[+-]?[0-9][0-9_]*(?:\.[0-9][0-9_]*)?(?:[eE][+-]?[0-9][0-9_]*)?"
    return re.compile(rf"""^(\s*{_key_pattern(key)}\s*=\s*)("(?:[^"\\]|\\.)*"|'[^']*'|true|false|{number})(.*)$""")


def _key_opening(key: str) -> re.Pattern[str]:
    """The start of a ``key = ...`` line up to its value (group 1), and the rest of the line (group 2)."""
    return re.compile(rf"^(\s*{_key_pattern(key)}\s*=\s*)(.*)$")


def _string_end(line: str, start: int) -> int:
    """Where the quoted string opening at ``start`` of ``line`` closes: the column after its closing quote, or
    ``len(line)`` when the line ends first. A backslash escapes the next character in double quotes only."""
    quote: str = line[start]
    position: int = start + 1
    while position < len(line):
        char: str = line[position]
        if char == "\\" and quote == '"':
            position += 2
            continue
        if char == quote:
            return position + 1
        position += 1
    return len(line)


def _array_line(line: str, start: int, depth: int) -> tuple[int, int | None]:
    """The bracket depth after reading ``line`` from ``start``, and the column after the ``]`` that brings ``depth``
    back to zero (``None`` when the array stays open on ``line``). A bracket in a string or after ``#`` is skipped."""
    position: int = start
    while position < len(line):
        char: str = line[position]
        if char in ('"', "'"):
            position = _string_end(line, position)
            continue
        if char == "#":
            break
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                return 0, position + 1
        position += 1
    return depth, None


def _array_end(lines: list[str], index: int, column: int) -> tuple[int, int] | None:
    """Where the array opening at ``column`` of ``lines[index]`` closes, on that line or on a later one (an owner
    writes a list over several lines): the index of the line with its ``]`` and the column after it, or ``None`` when it
    never closes. A bracket in a string or after a ``#`` is not counted (item 558)."""
    depth: int = 0
    for number in range(index, len(lines)):
        depth, end_column = _array_line(lines[number], column if number == index else 0, depth)
        if end_column is not None:
            return number, end_column
    return None


def _replaced_lines(lines: list[str], index: int, key: str, setting: str) -> tuple[str, int]:
    """The line that replaces the ``key = ...`` assignment starting at ``lines[index]`` with ``setting``, a trailing
    comment kept, and the index of the line after the assignment: an array that runs over several lines is replaced as
    a whole."""
    opening: re.Match[str] | None = _key_opening(key).match(lines[index])
    if opening is not None and opening.group(2).startswith("["):
        closed: tuple[int, int] | None = _array_end(lines, index, opening.end(1))
        if closed is not None:
            last, column = closed
            return f"{opening.group(1)}{setting}{lines[last][column:]}", last + 1
    match: re.Match[str] | None = _key_value(key).match(lines[index])
    if match is None:
        return f"{_written_key(key)} = {setting}", index + 1
    return f"{match.group(1)}{setting}{match.group(3)}", index + 1


def _table_lines(lines: list[str], table: str) -> tuple[int, int] | None:
    """The index of the header of ``table`` among ``lines`` and of the line after its last, or ``None`` without one."""
    header: re.Pattern[str] = _header(table)
    start: int | None = next((index for index, line in enumerate(lines) if header.match(line)), None)
    if start is None:
        return None
    end: int = next((index for index in range(start + 1, len(lines)) if _TABLE_HEADER.match(lines[index])), len(lines))
    return start, end


def _key_index(lines: list[str], bounds: tuple[int, int], key: str) -> int | None:
    key_line: re.Pattern[str] = _key_line(key)
    return next((index for index in range(bounds[0] + 1, bounds[1]) if key_line.match(lines[index])), None)


def _with_value(text: str, table: str, key: str, setting: str) -> str:
    """``text`` with ``[table] key`` set to the TOML literal ``setting``; nothing else changes."""
    lines: list[str] = text.splitlines()
    bounds: tuple[int, int] | None = _table_lines(lines, table)
    line: str = f"{_written_key(key)} = {setting}"
    if bounds is None:
        separator: list[str] = [""] if lines and lines[-1].strip() else []
        return "\n".join([*lines, *separator, f"[{table}]", line]) + "\n"
    existing: int | None = _key_index(lines, bounds, key)
    if existing is None:
        return "\n".join([*lines[: bounds[0] + 1], line, *lines[bounds[0] + 1 :]]) + "\n"
    replaced, following = _replaced_lines(lines, existing, key, setting)
    return "\n".join([*lines[:existing], replaced, *lines[following:]]) + "\n"


def _without_value(text: str, table: str, key: str) -> str:
    """``text`` without the line of ``[table] key``, the table's header kept; ``text`` itself when it has none."""
    lines: list[str] = text.splitlines()
    bounds: tuple[int, int] | None = _table_lines(lines, table)
    existing: int | None = None if bounds is None else _key_index(lines, bounds, key)
    if existing is None:
        return text
    return "\n".join([*lines[:existing], *lines[existing + 1 :]]) + "\n"


def with_setting(text: str, table: ConfigTable, key: SettingKey, value: SettingValue) -> str:
    """``text`` (the contents of a config.toml) with ``[table] key`` set to ``value``; nothing else changes."""
    return _with_value(text, table, key, _literal(value))


def with_browser_setting(text: str, key: BrowserSetting, value: SettingValue) -> str:
    """``text`` with ``[browser] key`` set to ``value``; nothing else changes."""
    return with_setting(text, "browser", key, value)


def with_browser_mode(text: str, mode: BrowserMode) -> str:
    """``text`` with ``[browser] mode`` set to ``mode``; nothing else changes."""
    return with_setting(text, "browser", "mode", mode)


def with_memory_setting(text: str, key: MemorySetting, value: bool) -> str:
    """``text`` with ``[memory] key`` set to ``value``; nothing else changes."""
    if not isinstance(value, bool):
        raise ConfigError("memory setting must be a boolean", {"key": key})
    return with_setting(text, "memory", key, value)


def _without(settings: JsonObject, keys: tuple[str, ...]) -> JsonObject:
    """``settings`` with the one value at ``keys`` (its tables, then its key) left out, and each of its tables that this
    leaves empty too (a file without the table and a file with an empty one are the same settings), to compare a file
    before and after."""
    first, *rest = keys
    if not rest:
        return {key: value for key, value in settings.items() if key != first}
    values: object = settings.get(first)
    if not isinstance(values, dict):
        return settings
    others: JsonObject = {key: value for key, value in settings.items() if key != first}
    remaining: JsonObject = _without(values, tuple(rest))
    return {**others, first: remaining} if remaining else others


def _value_at(settings: JsonObject, keys: tuple[str, ...]) -> object:
    """The value at ``keys`` in ``settings``, ``None`` where there is none."""
    value: object = settings
    for key in keys:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _parse(text: str, path: Path) -> JsonObject:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ConfigError("config file is not valid TOML", {"path": str(path), "error": str(error)}) from error


def _by_hand(by_hand: str, path: Path, reason: str) -> ConfigError:
    return ConfigError(
        f"the config file could not be changed automatically; {by_hand} by hand", {"path": str(path), "reason": reason}
    )


def set_browser_mode(path: Path, mode: BrowserMode) -> None:
    """Write ``[browser] mode`` into the config file at ``path`` (see :func:`set_setting`)."""
    set_setting(path, "browser", "mode", mode)


def set_browser_setting(path: Path, key: BrowserSetting, value: SettingValue) -> None:
    """Write ``[browser] key = value`` into the config file at ``path`` (see :func:`set_setting`)."""
    set_setting(path, "browser", key, value)


def set_default_model(path: Path, model: str) -> None:
    """Write ``[models] main``, the model a run that names none starts on, into the config file at ``path`` (see
    :func:`set_setting`)."""
    set_setting(path, "models", "main", model)


def set_search_order(path: Path, order: list[str]) -> None:
    """Write ``[web] search_order``, the engines web_search asks in turn (item 655), into the config file at ``path``
    (see :func:`set_setting`); an empty list leaves the ladder to ``search_backend``."""
    set_setting(path, "web", "search_order", order)


def set_memory_setting(path: Path, key: MemorySetting, value: bool) -> None:
    """Write ``[memory] key = value`` into the config file at ``path`` (see :func:`set_setting`)."""
    if not isinstance(value, bool):
        raise ConfigError("memory setting must be a boolean", {"path": str(path), "key": key})
    set_setting(path, "memory", key, value)


def set_embeddings(path: Path, on: bool) -> None:
    """Write ``[memory] embed_enabled``, whether the notes are found by meaning as well as by their words (item 558),
    into the config file at ``path`` (see :func:`set_setting`)."""
    set_memory_setting(path, "embed_enabled", on)


def set_resume(path: Path, mode: ResumeMode) -> None:
    """Write ``[agent] resume``, whether the daemon resumes on its own, when it starts, the runs it cut off, into the
    config file at ``path`` (see :func:`set_setting`)."""
    set_setting(path, "agent", "resume", mode)


def set_judge_provider(path: Path, provider: JudgeProvider) -> None:
    """Write ``[judge] provider``, whether the typed judge answers through Gemini or answers nothing, into the config
    file at ``path`` (see :func:`set_setting`)."""
    set_setting(path, "judge", "provider", provider)


def set_builtin_server(path: Path, switch: BuiltinMcpSetting, on: bool) -> None:
    """Write a switch of ``[builtin_mcp]``, whether an MCP server that comes with Dot is started (item 583), into the
    config file at ``path`` (see :func:`set_setting`)."""
    set_setting(path, "builtin_mcp", switch, on)


def set_free_mode(path: Path, on: bool) -> None:
    """Write ``[policy] free``, the owner's free mode, in which no run asks anything (item 922), into the config file at
    ``path`` (see :func:`set_setting`)."""
    set_setting(path, "policy", "free", on)


def set_shell_sandbox(path: Path, on: bool) -> None:
    """Write ``[shell] sandbox``, whether the processes of a run outside yolo start in the macOS sandbox, into the
    config file at ``path`` (see :func:`set_setting`)."""
    set_setting(path, "shell", "sandbox", on)


def set_runs_add_scopes(path: Path, on: bool) -> None:
    """Write ``[recon] runs_add_scopes``, whether runs are offered ``scope_add`` (item 2219), into the config file at
    ``path`` (see :func:`set_setting`)."""
    set_setting(path, "recon", "runs_add_scopes", on)


def set_voice_live(path: Path, on: bool) -> None:
    """Write ``[voice] live``, the owner's switch of Talk to Dot (item 2652), into the config file at ``path`` (see
    :func:`set_setting`)."""
    set_setting(path, "voice", "live", on)


def set_setting(path: Path, table: ConfigTable, key: SettingKey, value: SettingValue) -> None:
    """Write ``[table] key = value`` into the config file at ``path`` (created when missing). The result is parsed again
    before it replaces the file: it must hold the new value and every other setting unchanged, or nothing is
    written."""
    _edit(
        path,
        (table, key),
        value,
        lambda text: with_setting(text, table, key, value),
        f"add {key} = {_literal(value)} under [{table}]",
    )


def _edit(
    path: Path, keys: tuple[str, ...], value: SettingValue | None, change: Callable[[str], str], by_hand: str
) -> None:
    """Replace the config file at ``path`` with ``change`` of its text, once the result, parsed again, holds
    ``value`` at ``keys`` (nothing there for ``None``) and every other setting unchanged; else nothing is written and
    the error says to do ``by_hand`` by hand."""
    _edit_all(path, ((keys, value),), change, by_hand)


def set_browser_settings(path: Path, settings: tuple[tuple[BrowserSetting, SettingValue], ...]) -> None:
    """Write each ``[browser] key = value`` of ``settings`` into the config file at ``path`` in one edit (item 942):
    all of them are written, or, when one cannot be, none."""
    _edit_all(
        path,
        tuple((("browser", key), value) for key, value in settings),
        lambda text: _with_all(text, settings),
        "set " + ", ".join(f"{key} = {_literal(value)}" for key, value in settings) + " under [browser]",
    )


def _with_all(text: str, settings: tuple[tuple[BrowserSetting, SettingValue], ...]) -> str:
    for key, value in settings:
        text = with_browser_setting(text, key, value)
    return text


def _edit_all(
    path: Path,
    values: tuple[tuple[tuple[str, ...], SettingValue | None], ...],
    change: Callable[[str], str],
    by_hand: str,
) -> None:
    """Replace the config file at ``path`` with ``change`` of its text, once the result, parsed again, holds each value
    of ``values`` at its keys (nothing there for ``None``) and every other setting unchanged; else nothing is written
    and the error says to do ``by_hand`` by hand."""
    with _EDITING:
        try:
            before: str = path.read_text(encoding="utf-8") if path.exists() else ""
        except UnicodeDecodeError as error:
            raise _by_hand(by_hand, path, f"the file is not UTF-8 text: {error}") from error
        old_settings: JsonObject = _parse(before, path)
        after: str = change(before)
        try:
            new_settings: JsonObject = tomllib.loads(after)
        except tomllib.TOMLDecodeError as error:
            raise _by_hand(by_hand, path, f"the edited file is not valid TOML: {error}") from error
        new_rest: JsonObject = new_settings
        old_rest: JsonObject = old_settings
        for keys, value in values:
            held: object = _value_at(new_settings, keys)
            # A type of its own as well: TOML's true is not an integer 1, nor a string "true".
            if held != value or (value is not None and type(held) is not type(value)):
                raise _by_hand(by_hand, path, "the edited file does not hold the new value")
            new_rest = _without(new_rest, keys)
            old_rest = _without(old_rest, keys)
        if new_rest != old_rest:
            raise _by_hand(by_hand, path, "the edit changed another setting")
        _replace(path, after)


def _replace(path: Path, text: str) -> None:
    """Write ``text`` as the config file at ``path`` at once (a file beside it, moved in its place). A config.toml that
    is a link (to a dotfiles repository) is written where it leads, and stays a link."""
    target: Path = link_target(path)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(temporary, target.stat().st_mode & 0o777 if target.exists() else _FILE_MODE)
        os.replace(temporary, target)
    except OSError:
        Path(temporary).unlink(missing_ok=True)
        raise


def browser_values(
    path: Path, keys: tuple[BrowserSetting, ...]
) -> tuple[tuple[BrowserSetting, SettingValue | None], ...]:
    """What the config file at ``path`` holds for ``keys`` of ``[browser]`` now, ``None`` for one it does not hold: to
    put them back as they were (:func:`restore_browser_values`)."""
    with _EDITING:
        try:
            text: str = path.read_text(encoding="utf-8") if path.exists() else ""
        except UnicodeDecodeError as error:
            # As ``config.py``'s ``_read_toml`` says it, not a bare traceback (the pre-push review of item 1238).
            raise ConfigError(
                "config file is not UTF-8 text", {"path": str(path), "byte": error.start, "error": error.reason}
            ) from error
        settings: JsonObject = _parse(text, path) if text else {}
    table: object = settings.get("browser")
    held: dict[str, object] = table if isinstance(table, dict) else {}
    values: list[tuple[BrowserSetting, SettingValue | None]] = []
    for key in keys:
        value: object = held.get(key)
        values.append((key, value if isinstance(value, str | bool | int | float | list) else None))
    return tuple(values)


def restore_browser_values(path: Path, values: tuple[tuple[BrowserSetting, SettingValue | None], ...]) -> None:
    """Put ``[browser]``'s keys of ``values`` back in the config file at ``path`` (one it did not hold is taken out),
    leaving every other setting as it stands now (item 942): a change the daemon could not take is taken back, and a
    setting another route kept meanwhile stays."""

    def change(text: str) -> str:
        for key, value in values:
            text = _without_value(text, "browser", key) if value is None else with_browser_setting(text, key, value)
        return text

    _edit_all(
        path,
        tuple((("browser", key), value) for key, value in values),
        change,
        "put back " + ", ".join(key for key, _ in values) + " under [browser]",
    )


# A TOML value as a custom provider's table holds one (item 1949): a string, a switch, a number, a list or an
# inline table of them.
type TomlValue = str | bool | int | float | list[TomlValue] | dict[str, TomlValue]


def _toml(value: TomlValue) -> str:
    """``value`` as a TOML literal, a table inline."""
    if isinstance(value, dict):
        if not value:
            return "{}"
        return "{ " + ", ".join(f"{_written_key(key)} = {_toml(item)}" for key, item in value.items()) + " }"
    if isinstance(value, list):
        return "[" + ", ".join(_toml(item) for item in value) + "]"
    return _literal(value)


def _toml_value(value: JsonValue) -> TomlValue:
    """A JSON value of a dumped configuration as TOML holds it; TOML has no null."""
    if value is None:
        raise ConfigError("a custom provider's setting has no value", {})
    if isinstance(value, dict):
        return {key: _toml_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_toml_value(item) for item in value]
    return value


def _custom_header(name: str) -> re.Pattern[str]:
    """The header of the custom provider ``name``'s table, or of a table or an array of tables within it."""
    return re.compile(
        rf"""^\s*\[\[?\s*providers\s*\.\s*custom\s*\.\s*(?:{re.escape(name)}|"{re.escape(name)}"|'{re.escape(name)}')"""
        r"\s*(?:\]|\.)"
    )


def without_custom_provider(text: str, name: str) -> str:
    """``text`` without the table of the custom provider ``name`` and the tables within it; nothing else changes."""
    lines: list[str] = text.splitlines()
    header: re.Pattern[str] = _custom_header(name)
    kept: list[str] = []
    inside: bool = False
    for line in lines:
        if _TABLE_HEADER.match(line):
            inside = header.match(line) is not None
        if not inside:
            kept.append(line)
    while kept and not kept[-1].strip():
        kept.pop()
    return "\n".join(kept) + "\n" if kept else ""


def with_custom_provider(text: str, name: str, settings: dict[str, TomlValue]) -> str:
    """``text`` with the custom provider ``name``'s table written as ``settings``, in place of the one it had (at the
    end of the file): its scalars as keys, its lists of models and its headers inline."""
    rest: str = without_custom_provider(text, name)
    lines: list[str] = [f"[providers.custom.{name}]"]
    for key, value in settings.items():
        if isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
            lines.append(f"{_written_key(key)} = [")
            lines.extend(f"  {_toml(item)}," for item in value)
            lines.append("]")
        else:
            lines.append(f"{_written_key(key)} = {_toml(value)}")
    separator: str = "\n" if rest.strip() else ""
    return f"{rest}{separator}" + "\n".join(lines) + "\n"


def set_custom_provider(path: Path, name: str, config: CustomProviderConfig | None) -> None:
    """Write the custom provider ``name`` into the config file at ``path`` (created when missing) as ``config``, or
    take its table out for ``None``. The result is parsed again before it replaces the file: it must hold the provider
    as given (or none) and every other setting unchanged, or nothing is written."""
    keys: tuple[str, ...] = ("providers", "custom", name)
    wanted: JsonObject | None = None if config is None else config.model_dump(mode="json")
    settings: dict[str, TomlValue] = {} if wanted is None else {key: _toml_value(item) for key, item in wanted.items()}
    by_hand: str = (
        f"remove the [providers.custom.{name}] table"
        if config is None
        else f"write the [providers.custom.{name}] table"
    )
    with _EDITING:
        try:
            before: str = path.read_text(encoding="utf-8") if path.exists() else ""
        except UnicodeDecodeError as error:
            raise _by_hand(by_hand, path, f"the file is not UTF-8 text: {error}") from error
        old_settings: JsonObject = _parse(before, path)
        after: str = (
            without_custom_provider(before, name) if config is None else with_custom_provider(before, name, settings)
        )
        try:
            new_settings: JsonObject = tomllib.loads(after)
        except tomllib.TOMLDecodeError as error:
            raise _by_hand(by_hand, path, f"the edited file is not valid TOML: {error}") from error
        if _value_at(new_settings, keys) != wanted:
            raise _by_hand(by_hand, path, "the edited file does not hold the provider as given")
        if _without(new_settings, keys) != _without(old_settings, keys):
            raise _by_hand(by_hand, path, "the edit changed another setting")
        _replace(path, after)
