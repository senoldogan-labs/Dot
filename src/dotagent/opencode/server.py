"""OpenCode's own agent as Dot starts it (item 283): ``opencode serve`` on a free loopback port, behind a password the
server makes and prints to Dot alone, so that its environment holds none for another process to read, and the part of
its HTTP API a run on one of Zen's free models uses. Zen's free models serve OpenCode's own agent only (403
``FreeTierError`` to any other client, measured 2026-10-15), so the agent is what a run drives. Dot speaks the API of
OpenCode 2 (item 3824), from :data:`MIN_VERSION` on.

The server keeps to a home of its own in Dot's (:func:`dotagent.core.paths.opencode_dir`): its config, data, state and
cache folders and the home where it looks for a ``.opencode`` folder are there, and it reads no project's config and
nothing of Claude Code's, so that none of the owner's own OpenCode setup comes in: no key, no plugin, no MCP server,
skill or instruction file of theirs, so that its agent has OpenCode's own tools alone. Its environment is the login
shell's PATH and the few variables a program expects, never the keys of the login environment. Its permission rules
deny every tool and then ask for the ones in :data:`ASKED_ACTIONS`, so a tool that is not named there is not given to
the agent at all, and every one that is asks Dot before it acts (:mod:`dotagent.opencode.run`). OpenCode's shell is not
among them: it asks nothing for a ``cd`` line's redirect (item 3824), so a command is Dot's own ``shell``, which the
run's gate weighs.

Outside yolo the server runs in the sandbox of a run's commands (item 677: :func:`dotagent.policy.sandbox.
confined_server`), so that what its agent reads and writes is held where a command of Dot's own would be, from a home
of its own (``sandboxed``) whose data, state and cache it may write and whose config it may not; and nothing it starts
reaches back to its port. A yolo run's server is the other one, as before, and never runs what the confined one left.

The server starts when a run or the list of free models needs it and stops once it has served nothing for
``[providers.opencode] idle_stop_s``, and with the daemon. It leads a process group of its own, so that what
it started in that group ends with it, and one a crash of the daemon left behind is ended at the next start
(:mod:`dotagent.process_groups`).
"""

import asyncio
import base64
import json
import os
import shutil
import signal
import socket
import stat
import time
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import IO

import httpx
from pydantic import JsonValue

from dotagent.config import OpenCodeConfig
from dotagent.core.errors import (
    JsonParseError,
    OpenCodeError,
    OpenCodeMissing,
    OpenCodeStartTimedOut,
    OpenCodeUnsupported,
)
from dotagent.core.files import write_whole
from dotagent.core.jsonutil import parse_json_object, parse_json_value
from dotagent.core.logs import get_logger
from dotagent.core.paths import log_dir, opencode_command, opencode_dir, opencode_override
from dotagent.core.text import stream_lines
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.types import Effort
from dotagent.llm.wire import get_list, get_obj, get_objects, get_str
from dotagent.policy.sandbox import confined_server
from dotagent.process_groups import end_group_left, record_group
from dotagent.tools.shell import kill_group
from dotagent.updates.plan import Version, parse_version, shown

log = get_logger(__name__)
# How much of an event line that cannot be read its error keeps.
_EVENT_LINE_CHARS: int = 300

# The oldest OpenCode Dot works with (item 3824): the one its API was read from and measured on. Older versions speak
# another API.
MIN_VERSION: Version = (2, 6, 4)
# The first version it does not: another major one may speak another API, or ask for less (the updater stops there too).
BELOW_VERSION: Version = (3, 0, 0)
# The npm package of OpenCode 2; OpenCode 1's was ``opencode-ai``, whose ``opencode`` command it takes over.
_UPDATE_HINT: str = (
    "update it with `npm install -g @opencode/cli` (an OpenCode 1 from npm goes first: `npm uninstall -g opencode-ai`),"
    " or see opencode.ai"
)
# The provider of OpenCode's own catalog that serves Zen's models, free ones among them.
ZEN_PROVIDER: str = "opencode"
_USER: str = "opencode"
# The name of the program itself, looked for when the configured command names one Dot cannot work with.
_PROGRAM: str = "opencode"
# What a server that was given no password prints once it listens: the line with the one it made.
_PASSWORD_LINE: bytes = b"server password "
_OUTPUT_CHUNK: int = 65536
_HOST: str = "127.0.0.1"
# Where OpenCode is found besides the login shell's PATH: Homebrew on Apple silicon and on Intel, and OpenCode's own
# installer.
_PLACES: tuple[str, ...] = ("/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".opencode" / "bin"))
# The variables of the login environment OpenCode's agent gets: what a program and its commands expect, no key.
_PASSED: tuple[str, ...] = ("HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TERM")
_POLL_S: float = 0.25
# How often a server is looked at for having nothing left to do: it stays up to this much longer than `idle_stop_s`.
_IDLE_CHECK_S: float = 10.0
_STOP_GRACE_S: float = 10.0
_REQUEST_TIMEOUT_S: float = 60.0
# How long one look at a starting server's health may take: a server that took the connection and has not answered yet
# is looked at again, so that the start's own deadline holds (item 1092).
_HEALTH_TIMEOUT_S: float = 5.0
# How many times a server that did not answer in time is started afresh (item 1092): one start on 2026-11-09 stopped
# writing after it read its config and answered nothing for the 60 s, while the Mac was loaded far past its cores, and
# the start twelve minutes later answered in half a second; a server started again is a new process.
_START_ATTEMPTS: int = 2
# How much of a server's own output the error of a start that timed out keeps.
_LOG_TAIL_CHARS: int = 2000
_CONNECT_TIMEOUT_S: float = 10.0
# The free models whose providers may use what is sent to them to improve or train their models, by the start of their
# ids (opencode.ai/docs/zen, read 2026-10-15: Big Pickle, Exo and MiMo "collected data may be used to improve the
# model", Muse Spark Contributor for training; read again 2026-12-24: Tidepool, Iceman and Flint say the same, and
# NVIDIA logs what Nemotron is sent to improve its products); docs/models.md names them.
LEARNING_MODELS: tuple[str, ...] = (
    "big-pickle",
    "exo-",
    "mimo-",
    "muse-spark-",
    "tidepool-",
    "iceman-",
    "flint-",
    "nemotron-",
)
# The actions of OpenCode's tools the agent may use, each only after Dot agreed: a subagent among them, which Dot
# refuses (its session would not be the run's). Questions to the owner stay off, as does OpenCode's ``execute``, whose
# code would reach tools that act without asking. Zen's free tier answered with this set (measured 2026-12-22, OpenCode
# 2.6.4).
ASKED_ACTIONS: tuple[str, ...] = (
    "read",
    "edit",
    "glob",
    "grep",
    "webfetch",
    "websearch",
    "external_directory",
    "skill",
    "subagent",
)
# The folders of the home of the server that runs in the sandbox of a run's commands (item 677) that it may write; its
# config, and the home where OpenCode looks for a ``.opencode`` folder of settings, are written by Dot alone.
_CONFINED_HOME: str = "sandboxed"
_WRITTEN: tuple[str, ...] = ("data", "state", "cache")
_EFFORTS: tuple[Effort, ...] = ("minimal", "low", "medium", "high", "xhigh", "max")
# The keys of the instruction entries Dot writes into a session (:meth:`OpenCodeServer.instruct`).
INSTRUCTION_PREFIX: str = "dot-"

NOT_INSTALLED: str = (
    "OpenCode is not installed: Zen's free models run as OpenCode's own agent, so install it (npm install -g"
    " @opencode/cli, or see opencode.ai) and try again"
)


class FreeModel(FrozenModel):
    """One of Zen's free models as OpenCode describes it: whether it takes pictures, calls tools and thinks, and
    its reasoning levels (OpenCode's variants that are Dot's levels too), lowest first."""

    id: str
    name: str
    vision: bool
    tools: bool
    thinking: bool
    efforts: tuple[Effort, ...]


class _ModelList(FrozenModel):
    fetched_at: float
    models: tuple[FreeModel, ...]


class PromptFile(FrozenModel):
    """A file that goes with a prompt: OpenCode reads it from ``path`` and gives it to the model as its kind allows."""

    path: Path
    name: str


@dataclass
class _Live:
    process: asyncio.subprocess.Process
    client: httpx.AsyncClient
    log: IO[bytes]
    # Copies what the server prints into the log for as long as it runs (:func:`_copy_output`).
    copying: asyncio.Task[None]


async def _copy_output(output: asyncio.StreamReader, written: IO[bytes], password: asyncio.Future[str]) -> None:
    """Copy what a server prints into ``written`` for as long as it runs, but the password it made: that goes into
    ``password`` and is written nowhere, also when a later line repeats it. A log that takes no more (a full disk) ends
    the writing, not the reading: the server would wait on a pipe nobody reads."""
    held: bytes = b""
    secrets: tuple[bytes, ...] = ()
    writing: bool = True
    while chunk := await output.read(_OUTPUT_CHUNK):
        lines: list[bytes] = (held + chunk).split(b"\n")
        # A line longer than a chunk is taken as it is, so that one without an end is not kept whole.
        held = lines.pop() if len(lines[-1]) <= _OUTPUT_CHUNK else b""
        for line in lines:
            if line.startswith(_PASSWORD_LINE) and not password.done():
                made: str = line.removeprefix(_PASSWORD_LINE).decode(errors="replace").strip()
                secrets = (made.encode(), base64.b64encode(f"{_USER}:{made}".encode())) if made else ()
                password.set_result(made)
        writing = writing and _logged(written, b"".join(_without(line, secrets) + b"\n" for line in lines))
    if writing:
        _logged(written, _without(held, secrets))


def _without(line: bytes, secrets: tuple[bytes, ...]) -> bytes:
    """``line`` as the log may hold it: no line that tells the password, and none of ``secrets`` in another."""
    if _PASSWORD_LINE in line:
        return b"[the line with the password]"
    for secret in secrets:
        line = line.replace(secret, b"[password]")
    return line


def _logged(written: IO[bytes], output: bytes) -> bool:
    """Whether the log took ``output``."""
    try:
        written.write(output)
    except OSError as error:
        log.warning("opencode_log_not_written", error=str(error))
        return False
    return True


def _folders(login_path: str) -> tuple[str, ...]:
    """Where a program is looked for by its name: the folders of the login shell's PATH, then the usual places. A
    relative or empty one is left out: it would be read against the daemon's own folder."""
    return tuple(filter(os.path.isabs, (*login_path.split(os.pathsep), *_PLACES)))


def find_program(command: str, login_path: str) -> Path | None:
    """The ``opencode`` program ``command`` names: a path, or a name in a folder of :func:`_folders`; ``None`` when
    OpenCode is not installed."""
    if os.sep in command:
        candidate: Path = Path(command).expanduser()
        return candidate if os.access(candidate, os.X_OK) else None
    found: str | None = shutil.which(command, path=os.pathsep.join(_folders(login_path)))
    return None if found is None else Path(found)


def refusal(program: Path, said: str) -> str | None:
    """Why Dot cannot work with the OpenCode at ``program``, which answered ``said`` to ``--version``; ``None`` when it
    can."""
    version: Version | None = parse_version(said)
    if version is None:
        return f"OpenCode at {program} printed no version ({said.strip()[-200:]!r}); {_UPDATE_HINT}"
    if version >= BELOW_VERSION:
        return (
            f"OpenCode {shown(version)} at {program} is newer than Dot knows: it works with {shown(MIN_VERSION)} or"
            f" newer, below {shown(BELOW_VERSION)} (npm install -g @opencode/cli@{BELOW_VERSION[0] - 1})"
        )
    if version >= MIN_VERSION:
        return None
    return (
        f"OpenCode {shown(version)} at {program} is too old: Dot needs OpenCode {shown(MIN_VERSION)} or newer;"
        f" {_UPDATE_HINT}"
    )


def _costs_nothing(model: JsonObject) -> bool:
    """Whether every price of a model is zero for what it reads and what it writes; a price that is missing is not
    zero."""
    costs: list[JsonObject] = get_objects(model, "cost")
    prices: list[JsonValue] = [cost.get(side) for cost in costs for side in ("input", "output")]
    return bool(costs) and all(
        isinstance(price, int | float) and not isinstance(price, bool) and price == 0 for price in prices
    )


def _free_model(model: JsonObject) -> FreeModel | None:
    """A model of Zen's as Dot offers it, or ``None`` when it is another provider's, costs something, is deprecated or
    is switched off."""
    model_id: str = get_str(model, "id")
    if (
        get_str(model, "providerID") != ZEN_PROVIDER
        or model_id == ""
        or not _costs_nothing(model)
        or get_str(model, "status") == "deprecated"
        or model.get("enabled") is False
    ):
        return None
    capabilities: JsonObject = get_obj(model, "capabilities")
    variants: set[str] = {get_str(variant, "id") for variant in get_objects(model, "variants")}
    return FreeModel(
        id=model_id,
        name=get_str(model, "name") or model_id,
        vision="image" in get_list(capabilities, "input"),
        tools=capabilities.get("tools") is True,
        # OpenCode names no flag for it: a model thinks when it has levels of it or a field its thinking comes in.
        thinking=bool(variants) or get_str(get_obj(model, "compatibility"), "reasoningField") != "",
        efforts=tuple(effort for effort in _EFFORTS if effort in variants),
    )


def free_models(listed: list[JsonObject]) -> tuple[FreeModel, ...]:
    """The free models of Zen among ``listed``, the ``data`` of OpenCode's ``GET /api/model``: those that cost nothing
    and are not deprecated, by id."""
    models: list[FreeModel | None] = [_free_model(model) for model in listed]
    return tuple(sorted((model for model in models if model is not None), key=lambda model: model.id))


def learns_from_data(model: str) -> bool:
    """Whether the provider of the free model ``model`` may learn from what is sent to it."""
    return model.startswith(LEARNING_MODELS)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind((_HOST, 0))
        port: int = sock.getsockname()[1]
    return port


def permission_rules() -> list[JsonValue]:
    """The permission rules of the server's agents (the last rule that matches a tool decides): nothing, then each of
    :data:`ASKED_ACTIONS` after Dot agrees."""
    rules: list[JsonValue] = [{"action": "*", "resource": "*", "effect": "deny"}]
    rules.extend({"action": action, "resource": "*", "effect": "ask"} for action in ASKED_ACTIONS)
    return rules


def managed_config() -> JsonObject:
    """The config of the server Dot starts, over every other: its permission rules, no update, no sharing, no
    automations, and no saved approvals, neither kept nor read (measured 2026-12-22: a saved rule in its data is
    ignored under the policy)."""
    return {
        "permissions": permission_rules(),
        "policies": [{"action": "experimental.permission.save", "resource": "*", "effect": "deny"}],
        "update": "disable",
        "share": "disabled",
        "automations": False,
    }


def _folder_made(path: Path) -> None:
    """Make the folder ``path`` and those above it. One of the confined server's own folders that its agent replaced
    by a link or a file (the security review of item 677) is removed, the link itself, never what it names, and made
    again, so that the server still starts; the folders above it are Dot's, which its agent cannot write. Blocking."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # ``O_SEARCH`` is macOS's; a version is read where the tests run on Linux too.
    folder: int = os.open(path.parent, getattr(os, "O_SEARCH", 0) | os.O_DIRECTORY)
    try:
        _folder_made_in(folder, path.name)
    finally:
        os.close(folder)


def _folder_made_in(folder: int, name: str) -> None:
    """Make the folder ``name`` in the open ``folder``, removing first what stands in its place that is not a folder (a
    link, never followed, or a file). Blocking."""
    try:
        status: os.stat_result = os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        os.mkdir(name, 0o700, dir_fd=folder)
        return
    if not stat.S_ISDIR(status.st_mode):
        os.unlink(name, dir_fd=folder)
        os.mkdir(name, 0o700, dir_fd=folder)


async def _prepared_home(home: Path) -> Path:
    """The server's home ``home`` in Dot's (:func:`dotagent.core.paths.opencode_dir`), its folders made (OpenCode's own
    in the config folder too, which a confined server may not make)."""
    for name in ("config", "config/opencode", "home", *_WRITTEN):
        await asyncio.to_thread(_folder_made, home / name)
    return home


async def _process_state(pid: int) -> str:
    """``ps``'s line of the process ``pid``: its state (R running, S sleeping, U waiting on the disk), CPU share, memory
    in KB and the CPU time it took."""
    ps: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
        "/bin/ps",
        "-o",
        "stat=,%cpu=,rss=,time=",
        "-p",
        str(pid),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await ps.communicate()
    if ps.returncode != 0:
        return f"ps exit {ps.returncode}: {err.decode(errors='replace').strip()}"
    return " ".join(out.decode(errors="replace").split())


def server_environment(login_env: Mapping[str, str], home: Path) -> dict[str, str]:
    """The environment of the server Dot starts, without its password: the login shell's PATH and the variables a
    program expects, and OpenCode's folders and switches that keep the owner's own setup out (module docstring)."""
    env: dict[str, str] = {name: login_env[name] for name in _PASSED if name in login_env}
    env.update(
        {
            "PATH": os.pathsep.join([login_env.get("PATH", "/usr/bin:/bin"), *_PLACES]),
            "XDG_CONFIG_HOME": str(home / "config"),
            "XDG_DATA_HOME": str(home / "data"),
            "XDG_STATE_HOME": str(home / "state"),
            "XDG_CACHE_HOME": str(home / "cache"),
            # Where OpenCode looks for the home's ``.opencode`` folder; the one variable that moves it, HOME staying.
            "OPENCODE_TEST_HOME": str(home / "home"),
            "OPENCODE_CONFIG_CONTENT": json.dumps(managed_config()),
            "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
            "OPENCODE_DISABLE_CLAUDE_CODE": "1",
            "OPENCODE_DISABLE_AUTOUPDATE": "1",
        }
    )
    return env


async def program_version(program: Path, login_env: Mapping[str, str], timeout_s: float) -> str:
    """What ``program --version`` prints, run in the home of Dot's own server, so that it writes nothing into the
    owner's OpenCode folders."""
    try:
        home: Path = await _prepared_home(opencode_dir())
        process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
            str(program),
            "--version",
            cwd=str(home),
            env=server_environment(login_env, home),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as error:
        raise OpenCodeError(
            f"OpenCode could not be started to tell its version: {error.strerror}",
            {"program": str(program), "error": str(error)},
        ) from error
    try:
        out, err = await asyncio.wait_for(process.communicate(), timeout=timeout_s)
    except TimeoutError:
        process.kill()
        await process.wait()
        raise OpenCodeError(
            "OpenCode did not tell its version in time", {"program": str(program), "timeout_s": timeout_s}
        ) from None
    if process.returncode != 0:
        raise OpenCodeError(
            "OpenCode did not tell its version",
            {"program": str(program), "exit": process.returncode, "stderr": err.decode(errors="replace")[-2000:]},
        )
    return out.decode("utf-8", errors="replace")


def _other_programs(login_path: str) -> tuple[Path, ...]:
    """Every ``opencode`` in the folders of :func:`_folders`, in that order."""
    found: tuple[str | None, ...] = tuple(shutil.which(_PROGRAM, path=folder) for folder in _folders(login_path))
    return tuple(dict.fromkeys(Path(one) for one in found if one is not None))


async def _cannot_use(program: Path, login_env: Mapping[str, str], timeout_s: float) -> str | None:
    """Why Dot cannot work with the OpenCode at ``program``, ``None`` when it can."""
    try:
        said: str = await program_version(program, login_env, timeout_s)
    except OpenCodeError as error:
        return error.message
    return refusal(program, said)


@cache
def _tell_instead(configured: str, program: str, why: str) -> None:
    """Said once for each pair of programs: the server, the updater and the pages all ask."""
    log.warning("opencode_program_replaced", configured=configured, program=program, why=why)


async def resolve_program(configured: str, login_env: Mapping[str, str], timeout_s: float) -> Path | None:
    """The ``opencode`` program Dot uses, the one answer for the server, the updater, the doctor and the about page
    (item 3949). It is the one ``configured`` names whenever Dot can work with that one. When it cannot (missing, too
    old or new, no version) and a supported one is installed elsewhere, that one is used: a configured path to an old
    copy left behind stopped every run although a good copy stood beside it. With no supported copy it is the named one
    again, so that the refusal says what is wrong with what was configured. ``DOT_OPENCODE`` is kept as it is."""
    login_path: str = login_env.get("PATH", "")
    command: str = opencode_command(configured)
    named: Path | None = await asyncio.to_thread(find_program, command, login_path)
    if opencode_override() is not None:
        return named
    why: str | None = "it is not installed" if named is None else await _cannot_use(named, login_env, timeout_s)
    if why is None:
        return named
    for other in await asyncio.to_thread(_other_programs, login_path):
        if other != named and await _cannot_use(other, login_env, timeout_s) is None:
            _tell_instead(command, str(other), why)
            return other
    return named


def _stamp(program: Path | None) -> tuple[str, int] | None:
    """A program file as it stands, ``None`` without one: a changed file is asked for its version again."""
    if program is None:
        return None
    try:
        return str(program), os.stat(program).st_mtime_ns
    except FileNotFoundError:
        return None


@dataclass(frozen=True)
class _Checked:
    """The program whose version was found good, and how it and the configured one stood then."""

    program: Path
    stamps: tuple[tuple[str, int] | None, tuple[str, int] | None]


def _located(directory: Path) -> dict[str, str]:
    return {"location[directory]": str(directory)}


class OpenCodeServer:
    """The OpenCode server Dot starts, started on first need and stopped when idle; a connector to the program."""

    def __init__(self, config: OpenCodeConfig, login_env: Mapping[str, str], confinement: tuple[str, ...] = ()) -> None:
        self._config: OpenCodeConfig = config
        self._login_env: dict[str, str] = dict(login_env)
        # The words a command of a run starts with in its sandbox (item 677), none for the server of a yolo run; and the
        # confined servers of this one, by those words.
        self._confinement: tuple[str, ...] = confinement
        self._confined: dict[tuple[str, ...], OpenCodeServer] = {}
        self._lock: asyncio.Lock = asyncio.Lock()
        self._live: _Live | None = None
        self._holds: int = 0
        self._last_used: float = time.monotonic()
        self._watch: asyncio.Task[None] | None = None
        self._checked: _Checked | None = None

    def confined(self, sandbox: tuple[str, ...]) -> "OpenCodeServer":
        """The server of a run whose commands start with ``sandbox`` (:attr:`dotagent.policy.sandbox.Sandbox.commands`):
        one that runs in that sandbox, from a home of its own (item 677), or this one for a run that has none (yolo, or
        the sandbox switched off)."""
        if not sandbox:
            return self
        server: OpenCodeServer | None = self._confined.get(sandbox)
        if server is None:
            server = OpenCodeServer(self._config, self._login_env, sandbox)
            self._confined[sandbox] = server
        return server

    def _home(self) -> Path:
        return opencode_dir() / _CONFINED_HOME if self._confinement else opencode_dir()

    async def _usable_program(self) -> Path:
        """The installed program, once Dot can work with it: :class:`OpenCodeMissing` without one,
        :class:`OpenCodeUnsupported` for one that is too old (item 3824). Which one it is comes from
        :func:`resolve_program`, asked again when the configured file or the chosen one changed."""
        command: str = opencode_command(self._config.command)
        named: Path | None = await asyncio.to_thread(find_program, command, self._login_env.get("PATH", ""))
        kept: _Checked | None = self._checked
        if kept is not None and kept.stamps == (_stamp(named), _stamp(kept.program)):
            return kept.program
        timeout_s: float = self._config.start_timeout_s
        program: Path | None = await resolve_program(self._config.command, self._login_env, timeout_s)
        if program is None:
            raise OpenCodeMissing(NOT_INSTALLED, {"command": command})
        said: str = await program_version(program, self._login_env, timeout_s)
        refused: str | None = refusal(program, said)
        if refused is not None:
            raise OpenCodeUnsupported(refused, {"program": str(program), "needed": shown(MIN_VERSION)})
        self._checked = _Checked(program, (_stamp(named), _stamp(program)))
        return program

    async def _start(self) -> _Live:
        """The server started, started afresh when one did not answer in time (``_START_ATTEMPTS``, item 1092): each
        start that timed out is told as a warning, and the last one's error is raised."""
        program: Path = await self._usable_program()
        failed: OpenCodeStartTimedOut | None = None
        for attempt in range(1, _START_ATTEMPTS + 1):
            try:
                return await self._start_once(program)
            except OpenCodeStartTimedOut as error:
                log.warning("opencode_server_start_timed_out", attempt=attempt, **error.context)
                failed = error
        assert failed is not None
        raise failed

    async def _start_once(self, program: Path) -> _Live:
        home: Path = await _prepared_home(self._home())
        port: int = _free_port()
        started_at: float = time.monotonic()
        env: dict[str, str] = server_environment(self._login_env, home)
        words: tuple[str, ...] = ()
        if self._confinement:
            resolved: Path = Path(await asyncio.to_thread(os.path.realpath, home))
            words = confined_server(self._confinement, tuple(resolved / name for name in _WRITTEN), port)
        log_path: Path = log_dir() / ("opencode-sandboxed.log" if self._confinement else "opencode.log")
        output: IO[bytes] = await asyncio.to_thread(log_path.open, "wb", 0)
        process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
            *words,
            str(program),
            "serve",
            "--hostname",
            _HOST,
            "--port",
            str(port),
            cwd=str(home),
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            # A group of its own, so that what the server starts ends with it (:meth:`_release`).
            start_new_session=True,
        )
        # Written down until then: a daemon that dies with the server at work leaves it to the next start. It serves
        # runs, and is none's own.
        record_group(process.pid, "", "opencode", "OpenCode's server")
        assert process.stdout is not None
        password: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        # No proxy of the environment: the password would go to it in the clear.
        client: httpx.AsyncClient = httpx.AsyncClient(
            base_url=f"http://{_HOST}:{port}", timeout=_REQUEST_TIMEOUT_S, trust_env=False
        )
        live: _Live = _Live(
            process=process,
            client=client,
            log=output,
            copying=asyncio.create_task(_copy_output(process.stdout, output, password), name="opencode-output"),
        )
        deadline: float = time.monotonic() + self._config.start_timeout_s
        while True:
            if process.returncode is not None:
                await self._release(live)
                raise OpenCodeError(
                    "OpenCode's server stopped while starting; its log says why",
                    {"program": str(program), "exit": process.returncode, "log": str(log_path)},
                )
            if password.done():
                client.auth = (_USER, password.result())
                with suppress(httpx.TransportError):
                    if (await client.get("/api/info", timeout=_HEALTH_TIMEOUT_S)).status_code == 200:
                        break
            if time.monotonic() > deadline:
                # What the process was doing (running or waiting, its CPU and memory) and what it wrote, read before it
                # is stopped: they tell a server slowed by a loaded Mac from one that waits on something.
                state: str = await _process_state(process.pid)
                await self._release(live)
                written: str = await asyncio.to_thread(log_path.read_text, encoding="utf-8", errors="replace")
                raise OpenCodeStartTimedOut(
                    "OpenCode's server did not start in time",
                    {
                        "program": str(program),
                        "start_timeout_s": self._config.start_timeout_s,
                        "process": state,
                        "load": " ".join(f"{value:.1f}" for value in os.getloadavg()),
                        "output": written[-_LOG_TAIL_CHARS:],
                        "log": str(log_path),
                    },
                )
            await asyncio.sleep(_POLL_S)
        log.info(
            "opencode_server_started",
            program=str(program),
            pid=process.pid,
            seconds=round(time.monotonic() - started_at, 2),
        )
        return live

    async def _release(self, live: _Live) -> None:
        """End the server and everything it started that is still there: SIGTERM to its group, then, once it ended or
        after :data:`_STOP_GRACE_S`, SIGKILL. A server that ended by itself may have left some behind too."""
        if live.process.returncode is None:
            with suppress(ProcessLookupError, PermissionError):
                os.killpg(live.process.pid, signal.SIGTERM)
            try:
                async with asyncio.timeout(_STOP_GRACE_S):
                    await live.process.wait()
            except TimeoutError:
                kill_group(live.process.pid)
                await live.process.wait()
        await asyncio.to_thread(end_group_left, live.process.pid)
        await live.client.aclose()
        # A process the server left behind may hold its output open: the copy is then given up, not waited for.
        try:
            with suppress(TimeoutError):
                await asyncio.wait_for(live.copying, timeout=_STOP_GRACE_S)
        finally:
            await asyncio.to_thread(live.log.close)

    async def _client(self) -> httpx.AsyncClient:
        async with self._lock:
            self._last_used = time.monotonic()
            current: _Live | None = self._live
            if current is not None and current.process.returncode is None:
                return current.client
            if current is not None:
                log.warning("opencode_server_died", exit=current.process.returncode)
                await self._release(current)
                self._live = None
            started: _Live = await self._start()
            self._live = started
            self._watch = asyncio.create_task(self._end_with(started), name="opencode-watch")
            return started.client

    async def _end_with(self, live: _Live) -> None:
        """Release the server ``live`` once it has ended by itself, a run at work or not, so that nothing it started
        outlives it, or once no run has used it for ``idle_stop_s``."""
        while True:
            with suppress(TimeoutError):
                await asyncio.wait_for(live.process.wait(), timeout=_IDLE_CHECK_S)
            async with self._lock:
                if self._live is not live:
                    return
                idle_s: float = time.monotonic() - self._last_used
                if live.process.returncode is not None:
                    log.warning("opencode_server_died", exit=live.process.returncode)
                elif self._holds == 0 and idle_s > self._config.idle_stop_s:
                    log.info("opencode_server_idle_stop", idle_s=round(idle_s))
                else:
                    continue
                await self._release(live)
                self._live = None
                return

    @asynccontextmanager
    async def hold(self) -> AsyncIterator[None]:
        """Keep the server up while a run uses it."""
        self._holds += 1
        try:
            yield
        finally:
            self._holds -= 1
            self._last_used = time.monotonic()

    async def _request(
        self, method: str, path: str, params: Mapping[str, str], body: JsonObject | None
    ) -> httpx.Response:
        client: httpx.AsyncClient = await self._client()
        try:
            return await client.request(method, path, params=dict(params), json=body)
        except httpx.HTTPError as error:
            raise OpenCodeError(
                "OpenCode's server could not be reached",
                {"method": method, "path": path, "error": f"{type(error).__name__}: {error}"},
            ) from error

    async def _send(self, method: str, path: str, params: Mapping[str, str], body: JsonObject | None) -> httpx.Response:
        response: httpx.Response = await self._request(method, path, params, body)
        if response.status_code >= 400:
            raise OpenCodeError(
                "OpenCode's server refused the request",
                {"method": method, "path": path, "status": response.status_code, "body": response.text[:2000]},
            )
        return response

    async def _read(self, path: str, params: Mapping[str, str]) -> JsonObject:
        """The JSON object ``GET path`` answers."""
        response: httpx.Response = await self._send("GET", path, params, None)
        return parse_json_object(response.text, f"opencode {path}")

    async def _zen_models(self, directory: Path) -> list[JsonObject]:
        """The models OpenCode lists for ``directory`` once Zen's are among them: a server that has just started lists
        none until its plugins have settled."""
        deadline: float = time.monotonic() + self._config.start_timeout_s
        while True:
            listed: list[JsonObject] = get_objects(await self._read("/api/model", _located(directory)), "data")
            if any(get_str(model, "providerID") == ZEN_PROVIDER for model in listed):
                return listed
            if time.monotonic() > deadline:
                raise OpenCodeError("OpenCode listed none of Zen's models", {"waited_s": self._config.start_timeout_s})
            await asyncio.sleep(_POLL_S)

    async def list_free_models(self) -> tuple[FreeModel, ...]:
        """Zen's free models, from the list kept in Dot's home while it is younger than ``models_ttl_s``, else as the
        server lists them. None is offered while the installed OpenCode is missing or too old."""
        await self._usable_program()
        path: Path = opencode_dir() / "models.json"
        kept: _ModelList | None = await asyncio.to_thread(_read_models, path)
        if kept is not None and time.time() - kept.fetched_at < self._config.models_ttl_s:
            return kept.models
        home: Path = await _prepared_home(opencode_dir())
        models: tuple[FreeModel, ...] = free_models(await self._zen_models(home))
        await asyncio.to_thread(_write_models, path, _ModelList(fetched_at=time.time(), models=models))
        return models

    async def _lists(self, directory: Path, model: str) -> bool:
        return any(listed.id == model for listed in free_models(await self._zen_models(directory)))

    async def await_model(self, directory: Path, model: str) -> None:
        """Wait until the server knows the free model ``model``. A server that serves this run alone and does not is
        started again, as it may have read its catalog before Zen added the model."""
        if await self._lists(directory, model):
            return
        async with self._lock:
            if self._live is not None and self._holds <= 1:
                log.info("opencode_server_stopped_for_model", pid=self._live.process.pid, model=model)
                await self._release(self._live)
                self._live = None
        if not await self._lists(directory, model):
            raise OpenCodeError(f"OpenCode does not list the free model {model}", {"model": model})

    async def tool_ids(self, directory: Path, model: str) -> tuple[str, ...]:
        """The names of the tools OpenCode gives an agent of a session in ``directory`` on ``model``: its own that the
        permission rules leave, and any that another source added. Asked of a session made for it and removed."""
        # A folder the server has not opened yet has no tools until its plugins have settled, as the model list tells.
        await self.await_model(directory, model)
        session_id: str = await self.create_session(directory, "tools")
        try:
            await self.use_model(session_id, model, None)
            context: JsonObject = get_obj(
                await self._read(f"/api/experimental/session/{session_id}/context/raw", {"includePrompt": "true"}),
                "data",
            )
        finally:
            await self._send("DELETE", f"/api/session/{session_id}", {}, None)
        texts: list[str] = [
            get_str(part, "text") for part in get_objects(context, "parts") if get_str(part, "slot") == "tools"
        ]
        definitions: list[JsonValue] = []
        for text in texts:
            parsed: JsonValue = parse_json_value(text, "opencode tool definitions")
            definitions.extend(parsed if isinstance(parsed, list) else [])
        return tuple(get_str(tool, "name") for tool in definitions if isinstance(tool, dict))

    async def create_session(self, directory: Path, title: str) -> str:
        response: httpx.Response = await self._send(
            "POST", "/api/session", {}, {"title": title, "location": {"directory": str(directory)}}
        )
        session_id: str = get_str(get_obj(parse_json_object(response.text, "opencode /api/session"), "data"), "id")
        if session_id == "":
            raise OpenCodeError("OpenCode did not open a session", {"directory": str(directory), "body": response.text})
        return session_id

    async def has_session(self, session_id: str, directory: Path) -> bool:
        """Whether OpenCode keeps the session, one that works in ``directory``."""
        response: httpx.Response = await self._request("GET", f"/api/session/{session_id}", {}, None)
        if response.status_code == 404:
            return False
        if response.status_code >= 400:
            raise OpenCodeError(
                "OpenCode's server refused the request",
                {"path": f"/api/session/{session_id}", "status": response.status_code, "body": response.text[:2000]},
            )
        data: JsonObject = get_obj(parse_json_object(response.text, "opencode /api/session/{id}"), "data")
        location: str = get_str(get_obj(data, "location"), "directory")
        return await asyncio.to_thread(os.path.realpath, location) == await asyncio.to_thread(
            os.path.realpath, directory
        )

    async def use_model(self, session_id: str, model: str, variant: str | None) -> None:
        """Have the session's next steps run on Zen's ``model``, at its reasoning level ``variant``."""
        chosen: JsonObject = {"providerID": ZEN_PROVIDER, "id": model}
        if variant is not None:
            chosen["variant"] = variant
        await self._send("POST", f"/api/session/{session_id}/model", {}, {"model": chosen})

    async def instruct(self, session_id: str, entries: Mapping[str, str]) -> None:
        """Make the session's instructions of Dot's the ``entries`` (keys starting with :data:`INSTRUCTION_PREFIX`),
        which OpenCode adds to its own system prompt in the order of their keys. Only what changed is written: the agent
        is told a changed entry again as a message."""
        base: str = f"/api/experimental/session/{session_id}/instructions/entries"
        current: dict[str, JsonValue] = {
            get_str(entry, "key"): entry.get("value") for entry in get_objects(await self._read(base, {}), "data")
        }
        for key in current:
            if key.startswith(INSTRUCTION_PREFIX) and key not in entries:
                await self._send("DELETE", f"{base}/{key}", {}, None)
        for key, value in entries.items():
            if current.get(key) != value:
                await self._send("PUT", f"{base}/{key}", {}, {"value": value})

    async def prompt(self, session_id: str, text: str, files: tuple[PromptFile, ...]) -> str:
        """Hand ``text`` and ``files`` to the agent of the session, and return the id OpenCode gave them; it works on
        while the call returns. A prompt sent while the agent works is read once its step ends."""
        body: JsonObject = {"text": text, "delivery": "steer"}
        if files:
            body["files"] = [{"uri": file.path.as_uri(), "name": file.name} for file in files]
        response: httpx.Response = await self._send("POST", f"/api/session/{session_id}/prompt", {}, body)
        answered: JsonObject = parse_json_object(response.text, "opencode /api/session/{id}/prompt")
        inbox_id: str = get_str(get_obj(answered, "data"), "id")
        if inbox_id == "":
            raise OpenCodeError(
                "OpenCode did not take the prompt", {"session": session_id, "body": response.text[:2000]}
            )
        return inbox_id

    async def interrupt(self, session_id: str) -> None:
        await self._send("POST", f"/api/session/{session_id}/interrupt", {}, None)

    async def allow(self, session_id: str, request_id: str) -> None:
        """Let the step OpenCode's agent asked permission for run, this once."""
        await self._send("POST", f"/api/session/{session_id}/permission/{request_id}/reply", {}, {"decision": "once"})

    async def refuse(self, session_id: str, request_id: str, message: str) -> None:
        """Refuse the step OpenCode's agent asked permission for; ``message`` tells it why, and it goes on with that
        (a refusal without one stops its work)."""
        await self._send(
            "POST",
            f"/api/session/{session_id}/permission/{request_id}/reply",
            {},
            {"decision": "reject", "message": message},
        )

    async def add_mcp(self, directory: Path, name: str, config: JsonObject) -> None:
        """Give the agents of ``directory`` the tools of the MCP server ``config`` describes, under ``name``, once
        OpenCode has connected to it. OpenCode keeps it in memory only, so a server started later has none of these."""
        await self._send("PUT", f"/api/experimental/mcp/{name}", _located(directory), {"config": config})
        deadline: float = time.monotonic() + self._config.start_timeout_s
        while True:
            listed: list[JsonObject] = get_objects(await self._read("/api/mcp", _located(directory)), "data")
            found: JsonObject = next((get_obj(one, "status") for one in listed if get_str(one, "name") == name), {})
            status: str = get_str(found, "status")
            if status == "connected":
                return
            if status not in ("", "pending") or time.monotonic() > deadline:
                raise OpenCodeError(
                    "OpenCode did not connect to Dot's tools",
                    {"name": name, "status": status, "error": get_str(found, "error")},
                )
            await asyncio.sleep(_POLL_S)

    async def drop_mcp(self, directory: Path, name: str) -> None:
        """Let the MCP server ``name`` go: OpenCode disconnects from it and its tools leave every session."""
        await self._send("DELETE", f"/api/experimental/mcp/{name}", _located(directory), None)

    async def keep_to(self, session_id: str, rules: list[JsonValue]) -> None:
        """Set the permission rules of the session, over its agent's (the last rule that matches a tool decides)."""
        await self._send("PATCH", f"/api/session/{session_id}", {}, {"permissions": rules})

    @asynccontextmanager
    async def events(self) -> AsyncIterator[AsyncIterator[JsonObject]]:
        """OpenCode's event stream, open and listening from entering on (open it before the prompt, so that no event
        of the prompt is missed); each item is one event as OpenCode sends it, of every session. The stream ends when
        the server stops; a stream that breaks raises :class:`OpenCodeError` where it is read."""
        client: httpx.AsyncClient = await self._client()
        try:
            async with client.stream(
                "GET", "/api/event", timeout=httpx.Timeout(None, connect=_CONNECT_TIMEOUT_S)
            ) as response:
                if response.status_code != 200:
                    raise OpenCodeError("OpenCode's event stream did not open", {"status": response.status_code})
                events: AsyncIterator[JsonObject] = _events(response)
                # The server's first event says it has subscribed this stream.
                if await anext(events, None) is None:
                    raise OpenCodeError("OpenCode's event stream ended as it opened", {})
                yield events
        except httpx.TransportError as error:
            raise OpenCodeError(
                "OpenCode's event stream could not be opened", {"error": f"{type(error).__name__}: {error}"}
            ) from error

    async def aclose(self) -> None:
        for server in self._confined.values():
            await server.aclose()
        if self._watch is not None:
            self._watch.cancel()
            with suppress(asyncio.CancelledError):
                await self._watch
        async with self._lock:
            if self._live is not None:
                await self._release(self._live)
                self._live = None


async def _events(response: httpx.Response) -> AsyncIterator[JsonObject]:
    """The events of OpenCode's stream. Whatever ends it early is an ``OpenCodeError``, a line that is not a JSON object
    too (item 351: that one ended the reader of the stream without a word, and the run waited for it for good)."""
    try:
        async for line in stream_lines(response.aiter_text()):
            if line.startswith("data:"):
                data: str = line.removeprefix("data:").strip()
                try:
                    yield parse_json_object(data, "opencode event")
                except JsonParseError as error:
                    raise OpenCodeError(
                        "OpenCode's event stream sent a line that is not a JSON object",
                        {"line": data[:_EVENT_LINE_CHARS], "error": error.message},
                    ) from error
    except httpx.HTTPError as error:
        raise OpenCodeError("OpenCode's event stream broke", {"error": f"{type(error).__name__}: {error}"}) from error


def _read_models(path: Path) -> _ModelList | None:
    if not path.exists():
        return None
    try:
        return _ModelList.model_validate_json(path.read_bytes())
    except ValueError:
        log.warning("opencode_models_unreadable", path=str(path))
        return None


def _write_models(path: Path, models: _ModelList) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    write_whole(path, models.model_dump_json(indent=2) + "\n")
