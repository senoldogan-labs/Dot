"""The check and the update of the programs Dot runs (item 2488, docs/daemon.md "Programs kept up to date").

:func:`check_all` reads, for each program of :data:`~dotagent.updates.plan.PROGRAMS`, where it is, how it was
installed, its version (``<program> --version``) and the newest published one, and for each package Dot pins (the
npx and uvx packages of its catalogue, the web-research server of its lock) the newest release; it installs nothing.
:func:`install_due` installs each newer version :func:`check_all` found, one program at a time and only while
``idle`` says Dot is: the command of the way it was installed, as the owner's user, then the check (``--version``
must say the new version; Claude Code must list the plan's models and give a run nothing but Dot's tools, no model
called), and when that fails the previous version is put back and the version is not tried again. Each outcome is
logged and told to the owner in one line, a failure with the command and the end of its output."""

import asyncio
import importlib.metadata
import os
import shutil
import tempfile
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Literal

import httpx

from dotagent.claude_code.first_line import first_line_problem
from dotagent.claude_code.models import list_plan_models
from dotagent.config import AppConfig, UpdatedProgram
from dotagent.core.errors import ClaudeCodeError, UpdateError
from dotagent.core.logs import get_logger
from dotagent.core.paths import claude_code_command, opencode_command
from dotagent.core.types import FrozenModel
from dotagent.mcp.builtin import WEB_RESEARCH_PACKAGE
from dotagent.mcp.catalogue import MCP_SERVICES, StartedPackage, package_of
from dotagent.opencode.server import find_program, resolve_program
from dotagent.tools.env_filter import version_env, without_secrets
from dotagent.tools.shell import kill_group
from dotagent.updates.plan import (
    PROGRAMS,
    CargoInstall,
    Install,
    InstallField,
    NpmInstall,
    Program,
    ProgramCheck,
    UnknownInstall,
    Version,
    back_argv,
    cargo_settings_above,
    decide,
    install_of,
    manager_env,
    npm_postinstall_argv,
    parse_release,
    parse_version,
    shown,
    tool_of,
    unexpected_install_scripts,
    update_argv,
)
from dotagent.updates.registries import crate_newest, npm_scripts, npm_tag, pypi_newest
from dotagent.updates.state import PinnedPackage, ProgramRecord, UpdatesState, read_state, state_path

log = get_logger(__name__)

# How long ``--version`` may take, and an update by each way of installing (cargo builds the program from source).
VERSION_TIMEOUT_S: float = 30.0
INSTALL_TIMEOUT_S: dict[str, float] = {"npm": 15 * 60.0, "claude": 15 * 60.0, "cargo": 45 * 60.0}
# The distribution web-research comes in, a dependency of Dot pinned by its lock.
WEB_RESEARCH_DISTRIBUTION: str = "dotagent-web-research"
# How much of a command's output an outcome keeps: its end, where an error is.
_OUTPUT_KEPT: int = 1200
# How much of it the owner is told.
_TOLD_KEPT: int = 400

type UpdateResult = Literal["updated", "failed", "went_back", "back_failed", "held", "check_failed"]


class CommandOutput(FrozenModel):
    """What a command did: its words, whether it started at all, its exit code (``None``: it did not start, or ran
    past its time and was ended) and the end of what it printed, or why it did not run."""

    argv: tuple[str, ...]
    code: int | None
    output: str
    started: bool = True

    def told(self) -> str:
        ended: str = (
            "was not started"
            if not self.started
            else "did not finish"
            if self.code is None
            else f"ended with {self.code}"
        )
        return f"'{' '.join(self.argv)}' {ended}: {self.output[-_TOLD_KEPT:].strip()}"


class UpdateOutcome(FrozenModel):
    """What an update of ``program`` did, in one line for the owner and the log, and the commands it ran with the end
    of their output."""

    program: UpdatedProgram
    result: UpdateResult
    line: str
    detail: str


async def run_tool(argv: Sequence[str], env: Mapping[str, str], cwd: Path, timeout_s: float) -> CommandOutput:
    """Run ``argv`` in the folder ``cwd`` with ``env`` but its secrets, in a process group of its own that is ended
    whole when it runs past ``timeout_s`` or the task is cancelled; its standard output and error, together, are
    kept."""
    words: tuple[str, ...] = tuple(argv)
    try:
        process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
            *words,
            cwd=str(cwd),
            env=without_secrets(env),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError as error:
        return CommandOutput(argv=words, code=None, output=str(error), started=False)
    try:
        async with asyncio.timeout(timeout_s):
            out, _ = await process.communicate()
    except TimeoutError:
        return CommandOutput(argv=words, code=None, output=f"it ran past {timeout_s:.0f} s and was ended")
    finally:
        kill_group(process.pid)
        if process.returncode is None:
            await asyncio.shield(process.wait())
    text: str = out.decode("utf-8", errors="replace")
    return CommandOutput(argv=words, code=process.returncode, output=text[-_OUTPUT_KEPT:])


async def version_text(program: Path, env: Mapping[str, str]) -> str:
    """What ``program --version`` printed, ``""`` when it failed (a version that cannot be read is said so by the
    check that reads it)."""
    out: CommandOutput = await run_tool((str(program), "--version"), version_env(env), Path.home(), VERSION_TIMEOUT_S)
    if out.code != 0:
        log.warning("update_version_not_read", program=str(program), code=out.code, output=out.output[-300:])
        return ""
    return out.output


def program_command(program: Program, config: AppConfig) -> str:
    """The command Dot starts ``program`` with: the configured one for Claude Code and OpenCode."""
    match program.id:
        case "claude_code":
            return claude_code_command(config.providers.claude_code.command)
        case "opencode":
            return opencode_command(config.providers.opencode.command)
        case "firecrawl_local":
            return program.binary


async def _newest(client: httpx.AsyncClient, program: Program) -> str:
    if program.registry == "npm":
        return await npm_tag(client, program.package, program.tag)
    return await crate_newest(client, program.package)


class Installed(FrozenModel):
    """``program`` as it is on this Mac now: the path its command finds, how it was installed and the version it says
    (``""`` when it says none)."""

    path: str
    install: InstallField
    installed: str


async def _found(program: Program, config: AppConfig, env: Mapping[str, str]) -> Path | None:
    """The file of ``program`` that Dot uses: for OpenCode the one its server starts (item 3949)."""
    if program.id == "opencode":
        return await resolve_program(config.providers.opencode.command, env, VERSION_TIMEOUT_S)
    return await asyncio.to_thread(find_program, program_command(program, config), env.get("PATH", ""))


async def installed_now(program: Program, config: AppConfig, env: Mapping[str, str]) -> Installed | None:
    """``program`` as it is installed on this Mac now, ``None`` when its command finds nothing; asks no registry."""
    found: Path | None = await _found(program, config, env)
    if found is None:
        return None
    real: Path = Path(await asyncio.to_thread(os.path.realpath, found))
    cargo_record: bool = await asyncio.to_thread((real.parent.parent / ".crates.toml").is_file)
    said: Version | None = parse_version(await version_text(found, env))
    return Installed(
        path=str(found),
        install=install_of(program, real, Path.home(), cargo_record),
        installed="" if said is None else shown(said),
    )


async def _check_npm_scripts(client: httpx.AsyncClient, program: Program, check: ProgramCheck) -> ProgramCheck:
    """Hold an npm release with an unapproved install hook, or report a failed registry check."""
    if check.state != "newer" or not isinstance(check.install, NpmInstall):
        return check
    try:
        scripts: frozenset[str] = await npm_scripts(client, program.package, check.newest)
    except UpdateError as error:
        log.warning("update_scripts_not_read", program=program.id, error=error.message, context=error.context)
        return check.model_copy(update={"state": "check_failed", "why": str(error)})
    unexpected: tuple[str, ...] = unexpected_install_scripts(program, scripts)
    if unexpected:
        why: str = (
            f"{program.name} {check.newest} is held: {program.package} declares unapproved npm lifecycle "
            f"scripts: {', '.join(unexpected)}. Review the package, then update it manually "
            "or update the allowlist in dotagent.updates.plan."
        )
        log.warning(
            "update_held_for_npm_scripts",
            program=program.id,
            package=program.package,
            newest=check.newest,
            scripts=unexpected,
        )
        return check.model_copy(update={"state": "held", "why": why})
    return check


async def check_program(
    program: Program, config: AppConfig, env: Mapping[str, str], client: httpx.AsyncClient, failed_version: str
) -> ProgramCheck:
    """What :func:`~dotagent.updates.plan.decide` makes of ``program`` as it is installed on this Mac now."""
    now: Installed | None = await installed_now(program, config, env)
    if now is None:
        return ProgramCheck(
            program=program.id,
            path="",
            install=None,
            installed="",
            newest="",
            state="not_installed",
            why=f"'{program_command(program, config)}' is not installed",
        )
    found, install, installed = now.path, now.install, now.installed
    try:
        newest: str = await _newest(client, program)
    except UpdateError as error:
        log.warning("update_newest_not_read", program=program.id, error=error.message, context=error.context)
        return ProgramCheck(
            program=program.id,
            path=found,
            install=install,
            installed=installed,
            newest="",
            state="check_failed",
            why=str(error),
        )
    skipped: bool = program.id in config.updates.skip
    check: ProgramCheck = decide(program, found, install, installed, newest, skipped, failed_version)
    return await _check_npm_scripts(client, program, check)


async def _pinned_packages(client: httpx.AsyncClient) -> list[PinnedPackage]:
    """The packages Dot pins and does not update itself, with the newest release of each: the npx and uvx packages of
    its catalogue (item 695) and the web-research server of its own lock."""
    rows: list[PinnedPackage] = []
    for service in MCP_SERVICES:
        package: StartedPackage | None = package_of(service)
        if package is None or not package.pinned or package.version is None:
            continue
        why: str = "pinned in Dot's catalogue so a new release reaches this Mac only once it was read (item 695)"
        try:
            newest: str = await (
                npm_tag(client, package.name, "latest")
                if package.registry == "npm"
                else pypi_newest(client, package.name)
            )
        except UpdateError as error:
            newest, why = "", f"the newest was not read: {error}"
        rows.append(
            PinnedPackage(name=package.name, used_by=service.name, pinned=package.version, newest=newest, why=why)
        )
    installed: str = importlib.metadata.version(WEB_RESEARCH_DISTRIBUTION)
    why = "pinned by Dot's lock: a Dot update brings a newer one"
    try:
        newest = await pypi_newest(client, WEB_RESEARCH_DISTRIBUTION)
    except UpdateError as error:
        newest, why = "", f"the newest was not read: {error}"
    rows.append(
        PinnedPackage(
            name=WEB_RESEARCH_DISTRIBUTION, used_by=WEB_RESEARCH_PACKAGE, pinned=installed, newest=newest, why=why
        )
    )
    return rows


async def check_all(
    config: AppConfig, env: Mapping[str, str], client: httpx.AsyncClient, before: UpdatesState | None, now: float
) -> UpdatesState:
    """Check every program and every pinned package; what the last updates did is carried over from ``before``."""
    records: list[ProgramRecord] = []
    for program in PROGRAMS:
        kept: ProgramRecord | None = None if before is None else before.record_of(program.id)
        failed_version: str = "" if kept is None else kept.failed_version
        check: ProgramCheck = await check_program(program, config, env, client, failed_version)
        log.info(
            "update_checked",
            program=program.id,
            state=check.state,
            installed=check.installed,
            newest=check.newest,
            why=check.why,
        )
        records.append(
            ProgramRecord(
                check=check,
                failed_version=failed_version,
                last="" if kept is None else kept.last,
                last_at=0.0 if kept is None else kept.last_at,
            )
        )
    return UpdatesState(checked_at=now, programs=records, pinned=await _pinned_packages(client))


async def check_now(config: AppConfig, env: Mapping[str, str], client: httpx.AsyncClient) -> UpdatesState:
    """The fresh check ``dotx updates`` and ``POST /api/updates/check`` make (item 3406): every program and pin
    read now, carrying over what the stored state recorded; nothing is installed and nothing is written."""
    before: UpdatesState | None = await asyncio.to_thread(read_state, state_path())
    return await check_all(config, env, client, before, time.time())


async def _sound(program: Program, path: Path, env: Mapping[str, str], version: str) -> str:
    """Why ``program`` at ``path`` fails its check after an update to ``version``, ``""`` when it passes: its
    ``--version`` says ``version``, and Claude Code lists the plan's models and gives a run nothing but Dot's tools
    (no model called)."""
    said: CommandOutput = await run_tool((str(path), "--version"), version_env(env), Path.home(), VERSION_TIMEOUT_S)
    if said.code != 0:
        return said.told()
    if parse_version(said.output) != parse_version(version):
        return f"'{path} --version' printed {said.output.strip()[-200:]!r}, not {version}"
    if program.id == "claude_code":
        try:
            await list_plan_models(path, env)
        except ClaudeCodeError as error:
            return f"Claude Code {version} did not list the plan's models: {error}"
        try:
            problem: str | None = await first_line_problem(path, env)
        except ClaudeCodeError as error:
            return f"Claude Code {version} did not begin a run: {error}"
        if problem is not None:
            return f"Claude Code {version} would end every run: it gives the model more than Dot's tools ({problem})"
    return ""


def _kept_path(kept_dir: Path, program: Program) -> Path:
    return kept_dir / program.id / program.binary


def _copy_over(source: Path, target: Path) -> None:
    """Copy ``source`` over ``target`` whole or not at all: a file beside ``target``, renamed over it."""
    beside: Path = target.with_name(f".{target.name}.dot-update")
    shutil.copy2(source, beside)
    os.replace(beside, target)


def _empty_folder() -> Path:
    """A new folder only the owner reads, by its real path."""
    return Path(tempfile.mkdtemp(prefix="dot-update-")).resolve()


def _remove_folder(own: Path) -> None:
    """Remove the folder of an update. What stays is logged, as the install is over and its outcome stands."""
    try:
        shutil.rmtree(own)
    except OSError as error:
        log.warning("update_folder_not_removed", folder=str(own), error=str(error))


async def _run_install(
    program: Program, install: Install, argv: tuple[str, ...], env: Mapping[str, str]
) -> CommandOutput:
    """Run ``argv``: Claude Code's own installer in the owner's home folder, npm and cargo in an empty folder made for
    it, the only one they read settings from (:func:`~dotagent.updates.plan.manager_env`), and removed at the end."""
    if tool_of(install) is None:
        return await run_tool(argv, env, Path.home(), INSTALL_TIMEOUT_S[install.kind])
    own: Path = await asyncio.to_thread(_empty_folder)
    try:
        return await _install_in(own, program, install, argv, env)
    finally:
        await asyncio.to_thread(_remove_folder, own)


async def _install_in(
    own: Path, program: Program, install: Install, argv: tuple[str, ...], env: Mapping[str, str]
) -> CommandOutput:
    """Install with the package manager, then run only a specifically allowed npm postinstall, both from ``own``."""
    timeout_s: float = INSTALL_TIMEOUT_S[install.kind]
    settled: dict[str, str] = manager_env(install, env, own)
    above: list[Path] = await asyncio.to_thread(cargo_settings_above, own)
    if above and isinstance(install, CargoInstall):
        return CommandOutput(argv=argv, code=None, output=f"it would also read {above[0]}", started=False)
    installed: CommandOutput = await run_tool(argv, settled, own, timeout_s)
    if installed.code != 0 or not isinstance(install, NpmInstall):
        return installed
    postinstall: tuple[str, ...] = npm_postinstall_argv(program, install, argv[0])
    if not postinstall:
        return installed
    return await run_tool(postinstall, settled, own, timeout_s)


async def _put_back(
    program: Program, check: ProgramCheck, install: Install, tool: str, env: Mapping[str, str], kept_dir: Path
) -> str:
    """Put ``check.installed`` back; returns why that failed, ``""`` once ``--version`` says it again."""
    path: Path = Path(check.path)
    if isinstance(install, CargoInstall):
        real: Path = Path(await asyncio.to_thread(os.path.realpath, path))
        try:
            await asyncio.to_thread(_copy_over, _kept_path(kept_dir, program), real)
        except OSError as error:
            return f"the kept program could not be copied back to {real}: {error}"
    else:
        back: CommandOutput = await _run_install(
            program, install, back_argv(program, install, check.path, tool, check.installed), env
        )
        if back.code != 0:
            return back.told()
    said: str = await version_text(path, env)
    if parse_version(said) != parse_version(check.installed):
        return f"'{path} --version' printed {said.strip()[-200:]!r} after it was put back, not {check.installed}"
    return ""


async def update_program(
    program: Program, check: ProgramCheck, env: Mapping[str, str], kept_dir: Path
) -> UpdateOutcome:
    """Install ``check.newest`` of ``program`` the way it was installed, check it, and put ``check.installed`` back
    when the update or its check fails."""
    install: Install | None = check.install
    if install is None or isinstance(install, UnknownInstall):
        raise ValueError(f"{program.name} is not updated by Dot: {check.why}")
    old, new = check.installed, check.newest

    def outcome(result: UpdateResult, line: str, detail: str) -> UpdateOutcome:
        return UpdateOutcome(program=program.id, result=result, line=line, detail=detail)

    manager: str | None = tool_of(install)
    tool: str = ""
    if manager is not None:
        found: str | None = await asyncio.to_thread(shutil.which, manager, path=env.get("PATH", ""))
        if found is None:
            return outcome(
                "failed", f"{program.name} was not updated to {new}: '{manager}' is not on the login shell's PATH", ""
            )
        tool = found
    if isinstance(install, CargoInstall):
        real: Path = Path(await asyncio.to_thread(os.path.realpath, check.path))
        kept: Path = _kept_path(kept_dir, program)
        await asyncio.to_thread(kept.parent.mkdir, mode=0o700, parents=True, exist_ok=True)
        await asyncio.to_thread(shutil.copy2, real, kept)
    argv: tuple[str, ...] = update_argv(program, install, check.path, tool, new)
    ran: CommandOutput = await _run_install(program, install, argv, env)
    why: str = ran.told() if ran.code != 0 else await _sound(program, Path(check.path), env, new)
    if why == "":
        return outcome("updated", f"{program.name} was updated from {old} to {new}.", ran.told())
    still: str = await version_text(Path(check.path), env)
    if ran.code != 0 and ran.argv == argv and parse_version(still) == parse_version(old):
        # A command that never started is recorded as a failed version all the same, so the line says that removing
        # what was in the way does not bring this version back (item 3988).
        again: str = "" if ran.started else f" {new} is not tried again until a newer version is out."
        return outcome("failed", f"{program.name} could not be updated to {new}; {old} still runs.{again}", why)
    went_back: str = await _put_back(program, check, install, tool, env, kept_dir)
    if went_back == "":
        return outcome("went_back", f"{program.name} {new} failed its check, so Dot put {old} back.", why)
    return outcome(
        "back_failed",
        f"{program.name} {new} failed its check and putting {old} back failed too: reinstall it by hand.",
        f"{why}\n{went_back}",
    )


async def _update_or_fail(
    program: Program, check: ProgramCheck, env: Mapping[str, str], kept_dir: Path
) -> UpdateOutcome:
    """:func:`update_program`, with an error it raises (the copy to ``kept_dir`` on a full disk, say) made a ``failed``
    outcome that carries it, so that the version is recorded as failed and the owner told as for any other failure,
    rather than the state staying at ``newer`` and each idle tick starting the same install again."""
    try:
        return await update_program(program, check, env, kept_dir)
    except Exception as error:
        # Any error, so that no failure leaves the version to be tried again; the traceback goes to the log.
        log.exception("update_crashed", program=program.id, installed=check.installed, newest=check.newest)
        return UpdateOutcome(
            program=program.id,
            result="failed",
            line=f"{program.name} was not updated to {check.newest}: the update stopped on an error.",
            detail=f"{type(error).__name__}: {error}",
        )


def _after(record: ProgramRecord, outcome: UpdateOutcome, now: float) -> ProgramRecord:
    """The record of a program once ``outcome`` happened: an update leaves it at the newest, a failure keeps the version
    that failed so that it is not tried again."""
    check: ProgramCheck = record.check
    if outcome.result in ("held", "check_failed"):
        checked: ProgramCheck = check.model_copy(update={"state": outcome.result, "why": outcome.line})
        return record.model_copy(update={"check": checked, "last": outcome.line, "last_at": now})
    if outcome.result == "updated":
        updated: ProgramCheck = check.model_copy(update={"installed": check.newest, "state": "up_to_date", "why": ""})
        return ProgramRecord(check=updated, failed_version="", last=outcome.line, last_at=now)
    failed: ProgramCheck = check.model_copy(update={"state": "failed_before", "why": outcome.line})
    return ProgramRecord(check=failed, failed_version=check.newest, last=outcome.line, last_at=now)


def _changed(record: ProgramRecord, now: Installed | None) -> str:
    """Why ``record``'s update must not go on, ``""`` when it may: the program is no longer where the check found it,
    installed the same way at the same version, or the version it would install is no release."""
    check: ProgramCheck = record.check
    newest: Version | None = parse_release(check.newest)
    if newest is None or shown(newest) != check.newest:
        return f"{check.newest!r} is no release"
    if now is None or (now.path, now.install, now.installed) != (check.path, check.install, check.installed):
        return "the program changed since the check; the next check reads it again"
    return ""


async def _preflight_update(
    program: Program, check: ProgramCheck, client: httpx.AsyncClient, env: Mapping[str, str], kept_dir: Path
) -> UpdateOutcome:
    checked: ProgramCheck = await _check_npm_scripts(client, program, check)
    if checked.state in ("held", "check_failed"):
        return UpdateOutcome(program=program.id, result=checked.state, line=checked.why, detail="")
    return await _update_or_fail(program, checked, env, kept_dir)


async def install_due(
    state: UpdatesState,
    config: AppConfig,
    client: httpx.AsyncClient,
    env: Mapping[str, str],
    kept_dir: Path,
    idle: Callable[[], Awaitable[bool]],
    tell: Callable[[UpdateOutcome], Awaitable[None]],
    save: Callable[[UpdatesState], Awaitable[None]],
) -> UpdatesState:
    """Update each program ``state`` found a newer version of, one at a time, while ``idle`` says Dot is; each outcome
    is logged, told and saved before the next program. A program left because Dot is busy stays due. What the check
    recorded is read again from this Mac first (where the program is, how it was installed, its version), so that a
    program changed since, or a state file someone else wrote, installs nothing."""
    current: UpdatesState = state
    for program in PROGRAMS:
        record: ProgramRecord | None = current.record_of(program.id)
        if record is None or record.check.state != "newer":
            continue
        if not await idle():
            log.info("update_waits_for_idle", program=program.id, newest=record.check.newest)
            break
        changed: str = _changed(record, await installed_now(program, config, env))
        if changed != "":
            log.warning("update_not_started", program=program.id, why=changed)
            check: ProgramCheck = record.check.model_copy(update={"state": "check_failed", "why": changed})
            current = current.model_copy(
                update={
                    "programs": [
                        record.model_copy(update={"check": check}) if kept.check.program == program.id else kept
                        for kept in current.programs
                    ]
                }
            )
            await save(current)
            continue
        log.info("update_started", program=program.id, installed=record.check.installed, newest=record.check.newest)
        outcome: UpdateOutcome = await _preflight_update(program, record.check, client, env, kept_dir)
        if outcome.result == "updated":
            log.info("update_done", program=program.id, line=outcome.line)
        else:
            log.error(
                "update_failed", program=program.id, result=outcome.result, line=outcome.line, detail=outcome.detail
            )
        now: float = time.time()
        current = current.model_copy(
            update={
                "programs": [
                    _after(kept, outcome, now) if kept.check.program == program.id else kept
                    for kept in current.programs
                ]
            }
        )
        await save(current)
        await tell(outcome)
    return current


def due(state: UpdatesState) -> bool:
    """Whether ``state`` holds a newer version to install."""
    return any(record.check.state == "newer" for record in state.programs)
