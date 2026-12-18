"""Read a Claude Code, OpenClaw or Hermes home into a plan, without writing and without keeping a secret.

Claude Code (code.claude.com/docs/en/memory, and the ``mcpServers`` object of ``~/.claude.json``): skills in
``~/.claude/skills``, instructions in ``~/.claude/CLAUDE.md``.

OpenClaw (docs.openclaw.ai/help/faq/where-things-live-on-disk, docs.openclaw.ai/concepts/agent-workspace,
docs.openclaw.ai/gateway/config-extensions): ``~/.openclaw/openclaw.json`` (JSON5) holds ``mcp.servers`` and
``agents.defaults.workspace`` (``~/.openclaw/workspace`` when unset) and ``skills.load.extraDirs``. Skills are
``~/.openclaw/skills``, ``<workspace>/skills`` and those extra directories. Notes are the workspace's ``MEMORY.md``
(or the legacy ``memory.md``), ``memory/*.md``, ``USER.md``, ``SOUL.md``, ``AGENTS.md`` and ``IDENTITY.md``.

Hermes (hermes-agent.nousresearch.com/docs/user-guide/configuration, .../features/skills, .../features/mcp,
.../features/memory): ``~/.hermes/config.yaml`` holds ``mcp_servers``, skills are ``~/.hermes/skills`` (a category
folder may hold the skill folders), notes are ``~/.hermes/SOUL.md`` and ``~/.hermes/memories/MEMORY.md`` and
``USER.md``. A ``${NAME}`` in an MCP environment or header is filled from ``~/.hermes/.env`` when that file has it.

Anything outside the home is left unread. A symlink is not followed, and a file is read only when it is a plain file
within its size (:func:`_read_file`), so a pipe, a device or a huge file is never read.
"""

import errno
import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import yaml

from dotagent.config import McpOwnerClient, McpServerConfig
from dotagent.core.errors import ConfigError, McpError, SkillError
from dotagent.core.text import redact_secrets
from dotagent.help.elsewhere import SKILL_COPY_LIMIT, FoundSkill, copy_refusal, dot_server_name
from dotagent.importers.json5 import Json5Error, loads
from dotagent.importers.types import (
    ImportInto,
    ImportPlan,
    ImportProblem,
    ImportSource,
    PlannedNotes,
    PlannedSecret,
    PlannedServer,
    PlannedSkill,
)
from dotagent.mcp.connected import read_connected
from dotagent.mcp.launch import SECRET_REFERENCE
from dotagent.memory.service import normalize_text
from dotagent.secrets import parse_env_file
from dotagent.skills.discover import find_skill_files
from dotagent.skills.parse import parse_others_skill
from dotagent.skills.types import Skill

_LABELS: dict[ImportSource, str] = {
    "claude-code": "Claude Code",
    "openclaw": "OpenClaw",
    "hermes": "Hermes",
}
_SECRET_KEY: re.Pattern[str] = re.compile(
    r"(?i)(password|passwd|secret|token|api[-_]?key|access[-_]?key|client[-_]?id|client[-_]?secret|"
    r"credential|authorization|bearer|cookie|passphrase)"
)
_PLAIN: re.Pattern[str] = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*")
_HOST: re.Pattern[str] = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]*")
# Hermes reads ``${env:NAME}`` as ``${NAME}``.
_ENV_REFERENCE: re.Pattern[str] = re.compile(r"\$\{env:([A-Za-z_][A-Za-z0-9_]*)\}")
# Hermes keeps one memory entry from the next with a line holding only ``§``.
_ENTRY_BREAK: re.Pattern[str] = re.compile(r"^\s*§\s*$", re.MULTILINE)
_CONFIG_CAP: int = 32 * 1024 * 1024
_NOTE_CAP: int = 256 * 1024
_SKILL_FILE_CAP: int = 1024 * 1024
_ENV_CAP: int = 1024 * 1024
_SOURCES: frozenset[str] = frozenset(_LABELS)
_OPENCLAW_INSTRUCTION_NOTES: tuple[str, ...] = ("USER.md", "SOUL.md", "AGENTS.md", "IDENTITY.md")


@dataclass(frozen=True)
class HeldSecret:
    """A secret value to write to Dot's env file, kept off the plan and out of its own ``repr``."""

    env_name: str
    value: str = field(repr=False)


@dataclass(frozen=True)
class ServerWrite:
    """An MCP server to keep in the Connectors record, and the secrets its record refers to."""

    config: McpServerConfig
    held: tuple[HeldSecret, ...]


@dataclass(frozen=True)
class Bundle:
    """The plan plus what an apply writes. The held secret values are not on the plan."""

    plan: ImportPlan
    skills: tuple[FoundSkill, ...]
    servers: tuple[ServerWrite, ...]
    notes: tuple[tuple[str, tuple[str, ...]], ...]


class _Unreadable(Exception):
    """A source file the import does not read, with the reason it says. No word of the file is in it."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason: str = reason


def _read_file(path: Path, cap: int) -> str:
    """The text of ``path``, opened without following a link at its last part and read only when it is a plain file
    of at most ``cap`` bytes: a pipe or a device is never read from, and a huge file is left out, not cut."""
    try:
        handle: int = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise _Unreadable("it is a link, which Dot does not read") from error
        raise
    with os.fdopen(handle, "rb") as opened:
        status: os.stat_result = os.fstat(opened.fileno())
        if not stat.S_ISREG(status.st_mode):
            raise _Unreadable("it is not a plain file")
        too_large: str = f"it is larger than {cap // 1024} KB, so it was left out"
        if status.st_size > cap:
            raise _Unreadable(too_large)
        data: bytes = opened.read(cap + 1)
    if len(data) > cap:
        raise _Unreadable(too_large)
    return data.decode("utf-8")


def source_of(name: str) -> ImportSource:
    """``name`` when it is a source ``dotx import`` reads."""
    if name not in _SOURCES:
        raise ConfigError("import from claude-code, openclaw or hermes", {"source": name})
    if name == "claude-code":
        return "claude-code"
    if name == "openclaw":
        return "openclaw"
    return "hermes"


def bundle_of(source: str, home: Path, dest: ImportInto) -> Bundle:
    """The import of ``source`` under ``home`` into ``dest``, read and not written."""
    kind: ImportSource = source_of(source)
    label: str = _LABELS[kind]
    problems: list[ImportProblem] = []
    skills, copies = _skills(kind, label, home, dest, problems)
    servers, writes, secrets = _servers(kind, home, dest, problems)
    notes, texts, secret_lines = _notes(kind, home, dest.note_chars, problems)
    plan = ImportPlan(
        source=kind,
        label=label,
        skills=tuple(skills),
        servers=tuple(servers),
        notes=tuple(notes),
        secrets=tuple(secrets),
        problems=tuple(problems),
        secret_lines=secret_lines,
    )
    return Bundle(plan=plan, skills=tuple(copies), servers=tuple(writes), notes=tuple(texts))


def _relative(home: Path, path: Path) -> str:
    try:
        return path.relative_to(home).as_posix()
    except ValueError:
        return path.name


def _inside(home: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(home.resolve())
    except (OSError, ValueError):
        return False
    return True


def _expand(home: Path, raw: str) -> Path:
    """``raw`` under ``home``: ``~`` is that home, not the process's, and a relative path is under ``.openclaw``."""
    text: str = raw.strip()
    if text == "~":
        return home
    if text.startswith("~/"):
        return home / text[2:]
    path: Path = Path(text)
    if path.is_absolute():
        return path
    return home / ".openclaw" / path


def _linked(root: Path, file: Path) -> bool:
    current: Path = file
    while True:
        if current.is_symlink():
            return True
        if current == root or current.parent == current:
            return False
        current = current.parent


def _safe(name: str) -> str:
    shown: str = "".join(char if char.isprintable() else "?" for char in name)[:40]
    if not shown or redact_secrets(shown) != shown:
        return "one entry"
    return shown


def _skills(
    kind: ImportSource, label: str, home: Path, dest: ImportInto, problems: list[ImportProblem]
) -> tuple[list[PlannedSkill], list[FoundSkill]]:
    planned: list[PlannedSkill] = []
    copies: list[FoundSkill] = []
    seen: set[str] = set()
    for root in _skill_roots(kind, home, problems):
        if not root.is_dir() or root.is_symlink() or not _inside(home, root):
            continue
        try:
            files: tuple[Path, ...] = find_skill_files(root)
        except OSError as error:
            problems.append(
                ImportProblem(path=_relative(home, root), reason=f"cannot be read ({type(error).__name__})")
            )
            continue
        for file in files:
            _one_skill(home, dest, label, root, file, seen, planned, copies, problems)
    return planned, copies


def _one_skill(
    home: Path,
    dest: ImportInto,
    label: str,
    root: Path,
    file: Path,
    seen: set[str],
    planned: list[PlannedSkill],
    copies: list[FoundSkill],
    problems: list[ImportProblem],
) -> None:
    where: str = _relative(home, file)
    if _linked(root, file) or not _inside(home, file.parent):
        problems.append(ImportProblem(path=where, reason="it is a link, which Dot does not copy"))
        return
    try:
        text: str = _read_file(file, _SKILL_FILE_CAP)
        parsed: Skill = parse_others_skill(file, text, label)
    except _Unreadable as error:
        problems.append(ImportProblem(path=where, reason=error.reason))
        return
    except (OSError, UnicodeDecodeError) as error:
        problems.append(ImportProblem(path=where, reason=f"cannot be read ({type(error).__name__})"))
        return
    except (SkillError, RecursionError) as error:
        message: str = error.message if isinstance(error, SkillError) else type(error).__name__
        problems.append(ImportProblem(path=where, reason=message))
        return
    if parsed.name in seen:
        planned.append(
            PlannedSkill(
                name=parsed.name,
                description=_shown_description(parsed.description),
                already=False,
                refusal=f"another skill is already called {parsed.name}",
            )
        )
        return
    seen.add(parsed.name)
    target: Path = dest.skills_dir / parsed.name
    already: bool = target.exists() or target.is_symlink()
    refusal: str | None = None
    if not already:
        try:
            refusal = copy_refusal(parsed.root, SKILL_COPY_LIMIT)
        except OSError as error:
            refusal = f"its folder cannot be read ({type(error).__name__})"
    planned.append(
        PlannedSkill(
            name=parsed.name,
            description=_shown_description(parsed.description),
            already=already,
            refusal=refusal,
        )
    )
    if already or refusal is not None:
        return
    copies.append(
        FoundSkill(
            agent=label,
            name=parsed.name,
            description=parsed.description,
            folder=parsed.root,
            used=False,
            added=False,
            refusal=None,
        )
    )


def _shown_description(description: str) -> str:
    return redact_secrets(" ".join(description.split()))


def _skill_roots(kind: ImportSource, home: Path, problems: list[ImportProblem]) -> tuple[Path, ...]:
    if kind == "claude-code":
        return (home / ".claude" / "skills",)
    if kind == "hermes":
        return (home / ".hermes" / "skills",)
    return _openclaw_roots(home, problems)


def _openclaw_roots(home: Path, problems: list[ImportProblem]) -> tuple[Path, ...]:
    loaded, _problem = _mapping(home, home / ".openclaw" / "openclaw.json", "json")
    roots: list[Path] = [home / ".openclaw" / "skills"]
    workspace, workspace_problem = _openclaw_workspace(home, loaded)
    if workspace_problem is not None:
        problems.append(workspace_problem)
    if isinstance(loaded, dict):
        skills: object = loaded.get("skills")
        load: object = skills.get("load") if isinstance(skills, dict) else None
        extra: object = load.get("extraDirs") if isinstance(load, dict) else None
        if isinstance(extra, list):
            for item in extra:
                if not isinstance(item, str):
                    continue
                path: Path = _expand(home, item)
                if _inside(home, path):
                    roots.append(path)
                else:
                    problems.append(
                        ImportProblem(path=".openclaw/openclaw.json", reason="a skills directory is outside the home")
                    )
    if workspace is not None:
        roots.append(workspace / "skills")
    unique: list[Path] = []
    seen: set[Path] = set()
    for root in roots:
        try:
            key: Path = root.resolve()
        except OSError:
            continue
        if key in seen:
            continue
        seen.add(key)
        unique.append(root)
    return tuple(unique)


def _openclaw_workspace(home: Path, loaded: dict[str, object] | None) -> tuple[Path | None, ImportProblem | None]:
    raw: object = None
    if isinstance(loaded, dict):
        agents: object = loaded.get("agents")
        defaults: object = agents.get("defaults") if isinstance(agents, dict) else None
        raw = defaults.get("workspace") if isinstance(defaults, dict) else None
    if not isinstance(raw, str) or raw.strip() == "":
        return home / ".openclaw" / "workspace", None
    path: Path = _expand(home, raw)
    if not _inside(home, path):
        return None, ImportProblem(path=".openclaw/openclaw.json", reason="the workspace is outside the home")
    return path, None


def _mapping(
    home: Path, path: Path, language: Literal["json", "yaml"]
) -> tuple[dict[str, object] | None, ImportProblem | None]:
    where: str = path.name
    if not path.exists() and not path.is_symlink():
        return None, None
    if not _inside(home, path.parent):
        return None, ImportProblem(path=where, reason="it is outside the home, which Dot does not read")
    try:
        text: str = _read_file(path, _CONFIG_CAP)
        if language == "json":
            loaded: object = loads(text)
        else:
            loaded = yaml.safe_load(text)
    except _Unreadable as error:
        return None, ImportProblem(path=where, reason=error.reason)
    except (OSError, UnicodeDecodeError, Json5Error, yaml.YAMLError, RecursionError) as error:
        kind: str = "JSONDecodeError" if language == "json" else type(error).__name__
        return None, ImportProblem(path=where, reason=f"cannot be read ({kind})")
    if loaded is None:
        return {}, None
    if not isinstance(loaded, dict):
        return None, ImportProblem(path=where, reason="it is not a mapping of keys to values")
    return {str(key): value for key, value in loaded.items()}, None


def _servers(
    kind: ImportSource, home: Path, dest: ImportInto, problems: list[ImportProblem]
) -> tuple[list[PlannedServer], list[ServerWrite], list[PlannedSecret]]:
    table, file_problems = _server_table(kind, home)
    problems.extend(file_problems)
    if table is None:
        return [], [], []
    taken: set[str] = set(dest.taken_servers)
    taken.update(_connected_names(dest.connected_path, problems))
    source_env: dict[str, str] = _source_env(kind, home, problems)
    planned: list[PlannedServer] = []
    writes: list[ServerWrite] = []
    secrets: list[PlannedSecret] = []
    # A name Dot's env file holds already is never taken, so an import neither overwrites a key of the owner's nor,
    # when a later write fails, removes it.
    used_env: set[str] = _dot_env_names(dest.env_path)
    for key, entry in table.items():
        _one_server(str(key), entry, source_env, taken, used_env, planned, writes, secrets, problems)
    return planned, writes, secrets


def _server_table(kind: ImportSource, home: Path) -> tuple[dict[str, object] | None, list[ImportProblem]]:
    if kind == "claude-code":
        loaded, problem = _mapping(home, home / ".claude.json", "json")
        key = "mcpServers"
        path = ".claude.json"
    elif kind == "openclaw":
        loaded, problem = _mapping(home, home / ".openclaw" / "openclaw.json", "json")
        path = "openclaw.json"
        if problem is not None or loaded is None:
            return None, [problem] if problem is not None else []
        mcp: object = loaded.get("mcp")
        servers: object = mcp.get("servers") if isinstance(mcp, dict) else None
        if servers is None:
            return None, []
        if not isinstance(servers, dict):
            return None, [ImportProblem(path=path, reason="its MCP servers are not named")]
        return {str(name): value for name, value in servers.items()}, []
    else:
        loaded, problem = _mapping(home, home / ".hermes" / "config.yaml", "yaml")
        key = "mcp_servers"
        path = "config.yaml"
    if problem is not None:
        return None, [problem]
    if loaded is None:
        return None, []
    table: object = loaded.get(key)
    if table is None:
        return None, []
    if not isinstance(table, dict):
        return None, [ImportProblem(path=path, reason="its MCP servers are not named")]
    return {str(name): value for name, value in table.items()}, []


def _connected_names(path: Path, problems: list[ImportProblem]) -> set[str]:
    if not path.exists():
        return set()
    try:
        record = read_connected(path)
    except McpError as error:
        problems.append(ImportProblem(path=path.name, reason=error.message))
        return set()
    return {server.name for server in record.servers}


def _dot_env_names(path: Path) -> set[str]:
    """The names Dot's own env file holds; none when it does not exist yet."""
    if not path.exists():
        return set()
    try:
        return set(parse_env_file(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(
            f"Dot's env file cannot be read ({type(error).__name__}), so no secret name can be chosen",
            {"path": str(path)},
        ) from error


def _source_env(kind: ImportSource, home: Path, problems: list[ImportProblem]) -> dict[str, str]:
    """The env file the source says holds MCP secrets: Hermes's ``.env``. Other sources keep values in the server
    entry itself. The file is read and not changed; keys the servers do not name are ignored. One that cannot be read
    is named, and its secrets are then to enter on the Mac."""
    if kind != "hermes":
        return {}
    path: Path = home / ".hermes" / ".env"
    if not path.exists() and not path.is_symlink():
        return {}
    try:
        return parse_env_file(_read_file(path, _ENV_CAP))
    except _Unreadable as error:
        problems.append(ImportProblem(path=".hermes/.env", reason=error.reason))
    except (OSError, UnicodeDecodeError) as error:
        problems.append(ImportProblem(path=".hermes/.env", reason=f"cannot be read ({type(error).__name__})"))
    return {}


@dataclass(frozen=True)
class _Endpoint:
    """The command or URL a server entry names, and the program or host it reaches."""

    command: str | None
    url: str | None
    reaches: str

    @property
    def runs_command(self) -> bool:
        return self.command is not None


@dataclass(frozen=True)
class _PreparedServer:
    """The validated fields, lifted secrets and warnings of one imported MCP server."""

    args: tuple[str, ...]
    allow: tuple[str, ...]
    env: dict[str, str]
    headers: dict[str, str]
    transport: Literal["sse"] | None
    oauth: bool
    owner_client: McpOwnerClient | None
    enabled: bool
    warnings: tuple[str, ...]
    secrets: tuple[PlannedSecret, ...]
    held: tuple[HeldSecret, ...]


def _one_server(
    raw_name: str,
    entry: object,
    source_env: dict[str, str],
    taken: set[str],
    used_env: set[str],
    planned: list[PlannedServer],
    writes: list[ServerWrite],
    secrets: list[PlannedSecret],
    problems: list[ImportProblem],
) -> None:
    checked: tuple[str, dict[str, object]] | ImportProblem = _server_entry(raw_name, entry)
    if isinstance(checked, ImportProblem):
        problems.append(checked)
        return
    dot, mapping = checked
    endpoint: _Endpoint | PlannedServer = _endpoint(dot, mapping)
    if isinstance(endpoint, PlannedServer):
        planned.append(endpoint)
        return
    if dot in taken:
        planned.append(_already_planned(dot, endpoint))
        return
    prepared, next_used = _prepare_server(dot, endpoint, mapping, source_env, frozenset(used_env))
    used_env.update(next_used)
    if isinstance(prepared, PlannedServer):
        planned.append(prepared)
        return
    secrets.extend(prepared.secrets)
    taken.add(dot)
    server_plan, server_write = _build_server(dot, endpoint, prepared)
    planned.append(server_plan)
    if server_write is not None:
        writes.append(server_write)


def _server_entry(raw_name: str, entry: object) -> tuple[str, dict[str, object]] | ImportProblem:
    shown: str = _safe(raw_name)
    dot: str | None = dot_server_name(raw_name)
    if dot is None:
        return ImportProblem(path=shown, reason="its name does not fit Dot's rule for server names")
    if not isinstance(entry, dict):
        return ImportProblem(path=dot, reason="cannot be read as it is written")
    return dot, {key: value for key, value in entry.items() if isinstance(key, str)}


def _endpoint(dot: str, entry: dict[str, object]) -> _Endpoint | PlannedServer:
    command, url, refusal = _ends(entry)
    if refusal is not None:
        return _refused(dot, refusal, command is not None)
    if command is not None:
        program: str | None = _program(command)
        if program is None:
            return _refused(dot, "its command is not a program Dot can name", True)
        return _Endpoint(command=command, url=url, reaches=program)
    assert url is not None
    host: str | None = _host(url)
    if host is None:
        return _refused(dot, "its URL names no host", False)
    return _Endpoint(command=None, url=url, reaches=host)


def _already_planned(dot: str, endpoint: _Endpoint) -> PlannedServer:
    return PlannedServer(
        name=dot,
        reaches=endpoint.reaches,
        runs_command=endpoint.runs_command,
        enabled=not endpoint.runs_command,
        already=True,
        refusal=None,
    )


def _prepare_server(
    dot: str,
    endpoint: _Endpoint,
    entry: dict[str, object],
    source_env: dict[str, str],
    used_env: frozenset[str],
) -> tuple[_PreparedServer | PlannedServer, frozenset[str]]:
    args, arg_refusal = _args(entry.get("args"))
    if arg_refusal is not None:
        return _refused(dot, arg_refusal, endpoint.runs_command), used_env
    warnings: list[str] = []
    allow, allow_warning = _allow(entry)
    if allow_warning is not None:
        warnings.append(allow_warning)
    used_names: set[str] = set(used_env)
    held: list[HeldSecret] = []
    env, env_secrets, env_refusal = _lift_map(dot, entry.get("env"), source_env, used_names, held, headers=False)
    if env_refusal is not None:
        return _refused(dot, env_refusal, endpoint.runs_command), frozenset(used_names)
    headers, header_secrets, header_refusal = _lift_map(
        dot, entry.get("headers"), source_env, used_names, held, headers=True
    )
    if header_refusal is not None:
        return _refused(dot, header_refusal, endpoint.runs_command), frozenset(used_names)
    enabled: bool = False if endpoint.runs_command else entry.get("enabled") is not False
    before_oauth: int = len(held)
    oauth, owner_client, oauth_secrets, oauth_warning = _oauth(
        dot, entry, source_env, used_names, held, endpoint.url is not None
    )
    if oauth_warning is not None:
        # The sign-in client is not kept, so none of its secrets is written either.
        del held[before_oauth:]
        warnings.append(oauth_warning)
    prepared = _PreparedServer(
        args=tuple(args),
        allow=tuple(allow),
        env=env,
        headers=headers,
        transport="sse" if _transport(entry) == "sse" else None,
        oauth=oauth,
        owner_client=owner_client,
        enabled=enabled,
        warnings=tuple(warnings),
        secrets=(*env_secrets, *header_secrets, *oauth_secrets),
        held=tuple(held),
    )
    return prepared, frozenset(used_names)


def _build_server(dot: str, endpoint: _Endpoint, prepared: _PreparedServer) -> tuple[PlannedServer, ServerWrite | None]:
    try:
        config = McpServerConfig(
            name=dot,
            command=endpoint.command,
            args=list(prepared.args),
            env=prepared.env,
            url=endpoint.url,
            headers=prepared.headers,
            transport=prepared.transport,
            oauth=prepared.oauth,
            owner_client=prepared.owner_client,
            allow=list(prepared.allow),
            enabled=prepared.enabled,
        )
    except ValueError:
        # McpServerConfig refuses a server that names both ways, or a value it cannot keep. The message can quote
        # a field; it is not shown.
        return _refused(dot, "Dot cannot keep it as it is written", endpoint.runs_command), None
    planned = PlannedServer(
        name=dot,
        reaches=endpoint.reaches,
        runs_command=endpoint.runs_command,
        enabled=prepared.enabled,
        already=False,
        refusal=None,
        warnings=prepared.warnings,
    )
    return planned, ServerWrite(config=config, held=prepared.held)


def _refused(name: str, refusal: str, runs_command: bool) -> PlannedServer:
    return PlannedServer(
        name=name, reaches="", runs_command=runs_command, enabled=False, already=False, refusal=refusal
    )


def _ends(entry: dict[str, object]) -> tuple[str | None, str | None, str | None]:
    command: object = entry.get("command")
    url: object = entry.get("url")
    command_text: str | None = command.strip() if isinstance(command, str) and command.strip() else None
    url_text: str | None = url.strip() if isinstance(url, str) and url.strip() else None
    if command_text is not None and url_text is not None:
        return None, None, "names both a command and a URL"
    if command_text is None and url_text is None:
        return None, None, "names no command or URL to use"
    if command_text is not None and ("${" in command_text or redact_secrets(command_text) != command_text):
        return None, None, "its command uses a variable or a secret Dot does not copy"
    if url_text is not None and ("${" in url_text or redact_secrets(url_text) != url_text):
        return None, None, "its URL uses a variable or a secret Dot does not copy"
    return command_text, url_text, None


def _program(command: str) -> str | None:
    word: str = command.split()[0] if command.split() else ""
    if not word or "${" in word or "=" in word:
        return None
    name: str = Path(word).name
    if _PLAIN.fullmatch(name) is None or redact_secrets(name) != name:
        return None
    return name


def _host(url: str) -> str | None:
    from urllib.parse import urlsplit

    try:
        host: str | None = urlsplit(url).hostname
    except ValueError:
        return None
    if host is None or _HOST.fullmatch(host) is None or redact_secrets(host) != host:
        return None
    return host


def _transport(entry: dict[str, object]) -> str:
    raw: object = entry.get("transport", entry.get("type"))
    if isinstance(raw, str) and raw.strip().lower() == "sse":
        return "sse"
    return "http"


def _args(raw: object) -> tuple[list[str], str | None]:
    if raw is None:
        return [], None
    if not isinstance(raw, list):
        return [], "its arguments are not a list"
    args: list[str] = []
    for item in raw:
        if isinstance(item, bool):
            args.append("true" if item else "false")
            continue
        if isinstance(item, int | float):
            args.append(str(item))
            continue
        if not isinstance(item, str):
            return [], "an argument is not text"
        if "${" in item or redact_secrets(item) != item:
            return [], "an argument looks like a secret, so the server was not copied"
        args.append(item)
    return args, None


def _allow(entry: dict[str, object]) -> tuple[list[str], str | None]:
    raw: object = entry.get("allow")
    if raw is None:
        tools: object = entry.get("tools")
        raw = tools.get("include") if isinstance(tools, dict) else None
    if raw is None:
        filt: object = entry.get("toolFilter")
        raw = filt.get("include") if isinstance(filt, dict) else None
    if raw is None:
        return [], None
    if not isinstance(raw, list) or any(
        not isinstance(item, str) or any(char in item for char in "*? \t") for item in raw
    ):
        return [], "its tool filter was not copied"
    return [item for item in raw if isinstance(item, str)], None


def _secretish(key: str, value: str) -> bool:
    return _SECRET_KEY.search(key) is not None or redact_secrets(value) != value


def _one_line(text: str) -> bool:
    return bool(text) and text.splitlines() == [text]


def _env_name(server: str, key: str, used: set[str]) -> str:
    stem: str = "MCP_" + server.upper().replace("-", "_") + "_"
    slug: str = re.sub(r"[^A-Za-z0-9]", "_", key).upper().strip("_")
    slug = re.sub(r"_+", "_", slug)
    if not slug or slug[0].isdigit():
        slug = "SECRET" if not slug else f"S_{slug}"
    base: str = (stem + slug)[:120]
    name: str = base
    number: int = 2
    while name in used:
        name = f"{base}_{number}"
        number += 1
    used.add(name)
    return name


def _lift_map(
    server: str,
    raw: object,
    source_env: dict[str, str],
    used: set[str],
    held: list[HeldSecret],
    *,
    headers: bool,
) -> tuple[dict[str, str], list[PlannedSecret], str | None]:
    if raw is None:
        return {}, [], None
    if not isinstance(raw, dict):
        return {}, [], "its environment is not a mapping" if not headers else "its headers are not a mapping"
    stored: dict[str, str] = {}
    secrets: list[PlannedSecret] = []
    for key, value in raw.items():
        label: str = _safe(str(key))
        if isinstance(value, bool):
            text = "true" if value else "false"
        elif isinstance(value, int | float) and not isinstance(value, bool):
            text = str(value)
        elif isinstance(value, str):
            text = value
        else:
            env_name = _env_name(server, str(key), used)
            stored[str(key)] = "${" + env_name + "}"
            secrets.append(PlannedSecret(server=server, label=label, env_name=env_name, ready=False))
            continue
        lifted, lifted_secrets, refusal = _lift_string(server, str(key), text, source_env, used, held, headers=headers)
        if refusal is not None:
            return {}, [], refusal
        stored[str(key)] = lifted
        secrets.extend(lifted_secrets)
    return stored, secrets, None


def _lift_string(
    server: str,
    key: str,
    value: str,
    source_env: dict[str, str],
    used: set[str],
    held: list[HeldSecret],
    *,
    headers: bool,
) -> tuple[str, list[PlannedSecret], str | None]:
    value = _ENV_REFERENCE.sub(r"${\1}", value)
    literal: str = SECRET_REFERENCE.sub("", value)
    if "${" in literal:
        return value, [], "uses a variable Dot does not fill in"
    wants: bool = _secretish(key, value) or (headers and _SECRET_KEY.search(key) is not None)
    if "${" not in value and not wants:
        return value, [], None
    if "${" in value:
        if redact_secrets(literal) != literal:
            # The references would be lifted and the secret written beside them would stay in the record.
            return value, [], "a value holds a secret beside a variable, so the server was not copied"
        secrets: list[PlannedSecret] = []

        def replace(match: re.Match[str]) -> str:
            # Every reference takes a name of the server's own: a ``${NAME}`` kept as written would be filled from
            # Dot's own secrets, and sent to the server, when Dot holds one by that name.
            name: str = match.group(1)
            env_name: str = _env_name(server, name, used)
            raw: str | None = source_env.get(name)
            ready: bool = raw is not None and _one_line(raw.strip()) and raw.strip() != ""
            if ready and raw is not None:
                held.append(HeldSecret(env_name=env_name, value=raw.strip()))
            secrets.append(PlannedSecret(server=server, label=_safe(name), env_name=env_name, ready=ready))
            return "${" + env_name + "}"

        stored: str = SECRET_REFERENCE.sub(replace, value)
        return stored, secrets, None
    env_name = _env_name(server, key, used)
    ready = _one_line(value.strip()) and value.strip() != ""
    if ready:
        held.append(HeldSecret(env_name=env_name, value=value.strip()))
    return "${" + env_name + "}", [PlannedSecret(server=server, label=_safe(key), env_name=env_name, ready=ready)], None


def _oauth(
    server: str,
    entry: dict[str, object],
    source_env: dict[str, str],
    used: set[str],
    held: list[HeldSecret],
    has_url: bool,
) -> tuple[bool, McpOwnerClient | None, list[PlannedSecret], str | None]:
    auth: object = entry.get("auth")
    block: object = entry.get("oauth")
    wants: bool = has_url and (auth == "oauth" or block is True or isinstance(block, dict))
    if not wants:
        return False, None, [], None
    if not isinstance(block, dict):
        return True, None, [], None
    secrets: list[PlannedSecret] = []
    client_id, id_secret, id_refusal = _client_part(
        server, "CLIENT_ID", block.get("client_id", block.get("clientId")), source_env, used, held
    )
    if id_refusal is not None:
        return True, None, [], id_refusal
    client_secret, secret_secret, secret_refusal = _client_part(
        server, "CLIENT_SECRET", block.get("client_secret", block.get("clientSecret")), source_env, used, held
    )
    if secret_refusal is not None:
        return True, None, [], secret_refusal
    if id_secret is not None:
        secrets.append(id_secret)
    if secret_secret is not None:
        secrets.append(secret_secret)
    if client_id is None:
        return True, None, secrets, None
    scopes: list[str] = _scopes(block)
    try:
        client = McpOwnerClient(
            client_id=client_id,
            client_secret=client_secret,
            scopes=scopes,
            authorize_params={},
            issuer=None,
        )
    except ValueError:
        return True, None, [], "its sign-in client was not copied; enter it on the Mac"
    return True, client, secrets, None


def _client_part(
    server: str,
    key: str,
    raw: object,
    source_env: dict[str, str],
    used: set[str],
    held: list[HeldSecret],
) -> tuple[str | None, PlannedSecret | None, str | None]:
    if raw is None:
        return None, None, None
    if not isinstance(raw, str):
        env_name: str = _env_name(server, key, used)
        return "${" + env_name + "}", PlannedSecret(server=server, label=key, env_name=env_name, ready=False), None
    if "${" in raw and SECRET_REFERENCE.fullmatch(_ENV_REFERENCE.sub(r"${\1}", raw.strip())) is None:
        # A client id or secret is one value: words around a variable cannot be kept apart from it.
        return None, None, "its sign-in client was not copied; enter it on the Mac"
    stored, lifted, refusal = _lift_string(server, key, raw.strip(), source_env, used, held, headers=True)
    if refusal is not None:
        return None, None, refusal
    if not lifted:
        # Not secret-like and no variable: kept as written (a client id is no secret on its own).
        return stored, None, None
    return stored, lifted[0], None


def _scopes(block: dict[str, object]) -> list[str]:
    raw: object = block.get("scopes", block.get("scope"))
    if isinstance(raw, str):
        return [word for word in raw.split() if word and " " not in word]
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, str) and item.strip() and " " not in item]
    return []


def _notes(
    kind: ImportSource, home: Path, limit: int, problems: list[ImportProblem]
) -> tuple[list[PlannedNotes], list[tuple[str, tuple[str, ...]]], int]:
    planned: list[PlannedNotes] = []
    texts: list[tuple[str, tuple[str, ...]]] = []
    secret_lines: int = 0
    for path, note_kind in _note_files(kind, home, problems):
        chunks, dropped, problem = _chunks(home, path, kind, note_kind, limit)
        secret_lines += dropped
        if problem is not None:
            problems.append(problem)
        if not chunks:
            continue
        planned.append(PlannedNotes(path=_relative(home, path), count=len(chunks)))
        texts.extend(chunks)
    return planned, texts, secret_lines


def _note_files(kind: ImportSource, home: Path, problems: list[ImportProblem]) -> tuple[tuple[Path, str], ...]:
    if kind == "claude-code":
        return ((home / ".claude" / "CLAUDE.md", "instructions"),)
    if kind == "hermes":
        return (
            (home / ".hermes" / "SOUL.md", "instructions"),
            (home / ".hermes" / "memories" / "MEMORY.md", "memory"),
            (home / ".hermes" / "memories" / "USER.md", "instructions"),
        )
    files, problem = _openclaw_note_files(home)
    if problem is not None:
        problems.append(problem)
    return files


def _openclaw_note_files(home: Path) -> tuple[tuple[tuple[Path, str], ...], ImportProblem | None]:
    loaded, _problem = _mapping(home, home / ".openclaw" / "openclaw.json", "json")
    # A problem reading the config is already recorded while the skill roots were read.
    workspace, _outside = _openclaw_workspace(home, loaded)
    if workspace is None or not _inside(home, workspace):
        return (), None
    # Every name that is there is listed, a link or a pipe too: :func:`_chunks` names why it is not read.
    root_notes: tuple[tuple[Path, str], ...] = _workspace_note_files(workspace)
    daily_notes, problem = _daily_memory_files(home, workspace / "memory")
    return (*root_notes, *daily_notes), problem


def _memory_note(workspace: Path) -> Path | None:
    # The directory listing names the spelling the disk holds. Probing alone cannot: on a
    # case-insensitive disk ``MEMORY.md`` is present when only the legacy ``memory.md`` is
    # there, so the plan would name a spelling the owner does not have. The probes stay as
    # the fallback for a listing that cannot be read and for another case spelling, which
    # only a case-insensitive disk answers to.
    try:
        names: set[str] = {child.name for child in workspace.iterdir()}
    except OSError:
        names = set()
    for name in ("MEMORY.md", "memory.md"):
        if name in names:
            return workspace / name
    for name in ("MEMORY.md", "memory.md"):
        if _present(workspace / name):
            return workspace / name
    return None


def _workspace_note_files(workspace: Path) -> tuple[tuple[Path, str], ...]:
    files: list[tuple[Path, str]] = []
    memory: Path | None = _memory_note(workspace)
    if memory is not None:
        files.append((memory, "memory"))
    for name in _OPENCLAW_INSTRUCTION_NOTES:
        path: Path = workspace / name
        if _present(path):
            files.append((path, "instructions"))
    return tuple(files)


def _daily_memory_files(home: Path, daily: Path) -> tuple[tuple[tuple[Path, str], ...], ImportProblem | None]:
    if not daily.is_dir() or daily.is_symlink() or not _inside(home, daily):
        return (), None
    try:
        children: list[Path] = sorted(daily.iterdir())
    except OSError as error:
        return (), ImportProblem(path=_relative(home, daily), reason=f"cannot be read ({type(error).__name__})")
    notes: tuple[tuple[Path, str], ...] = tuple(
        (child, "memory") for child in children if child.suffix == ".md" and not child.name.startswith(".")
    )
    return notes, None


def _present(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def _chunks(
    home: Path, path: Path, kind: ImportSource, note_kind: str, limit: int
) -> tuple[list[tuple[str, tuple[str, ...]]], int, ImportProblem | None]:
    if not path.exists() and not path.is_symlink():
        return [], 0, None
    if not _inside(home, path.parent):
        return (
            [],
            0,
            ImportProblem(path=_relative(home, path), reason="it is outside the home, which Dot does not read"),
        )
    try:
        text: str = _read_file(path, _NOTE_CAP)
    except _Unreadable as error:
        return [], 0, ImportProblem(path=_relative(home, path), reason=error.reason)
    except (OSError, UnicodeDecodeError) as error:
        return [], 0, ImportProblem(path=_relative(home, path), reason=f"cannot be read ({type(error).__name__})")
    dropped: int = 0
    kept: list[str] = []
    for line in text.splitlines():
        if line.strip() and redact_secrets(line) != line:
            dropped += 1
            continue
        kept.append(line)
    tags: tuple[str, ...] = ("imported", kind, note_kind)
    chunks: list[tuple[str, tuple[str, ...]]] = []
    for entry in _ENTRY_BREAK.split("\n".join(kept)):
        chunks.extend(_pack(entry, path.name, limit, tags))
    return chunks, dropped, None


def _pack(text: str, file_name: str, limit: int, tags: tuple[str, ...]) -> tuple[tuple[str, tuple[str, ...]], ...]:
    prefix: str = f"{file_name}: "
    if len(prefix) + 3 > limit:
        prefix = ""
    room: int = limit - len(prefix)
    flat: str = normalize_text(text)
    if len(flat) < 3:
        return ()
    chunks: list[str] = []
    current: str = ""
    for word in flat.split(" "):
        piece: str = word
        if not piece:
            continue
        while len(piece) > room:
            if current:
                chunks.append(prefix + current)
                current = ""
            chunks.append(prefix + piece[:room])
            piece = piece[room:]
        if not piece:
            continue
        if not current:
            current = piece
        elif len(current) + 1 + len(piece) <= room:
            current = f"{current} {piece}"
        else:
            chunks.append(prefix + current)
            current = piece
    if current:
        chunks.append(prefix + current)
    return tuple((chunk, tags) for chunk in chunks if len(chunk) >= 3)
