"""The processes of a run start in the macOS sandbox outside yolo: a shell command, a terminal session and an
AppleScript neither read nor change Dot's own files, nor change what it loads and runs (its own code among it), nor move
the folders above them, whatever program does it, while those of a yolo run do as the user's account may; a search of a
run reads neither Dot's own files nor the user's protected locations, and shows what it found elsewhere with a note of
what it did not read; the login shell Dot reads at its start runs in the sandbox too, the one sandbox of that start,
checked once. Each tool runs as it does once the gate has let it through, so the sandbox is what stands in its way. The
processes are real; no model is called.
"""

import asyncio
import dataclasses
import os
import re
import shlex
import sys
import sysconfig
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import get_args

import pytest
import pytest_asyncio

import dotagent
import dotagent.runtime
from dotagent.agent.gate import RunGate
from dotagent.agent.owner_words import typed_words
from dotagent.agent.review import ReviewRequest, ReviewVerdict
from dotagent.agent.verify import new_facts
from dotagent.config import load_config
from dotagent.core.errors import DesktopError, ToolExecutionError, ToolInputError
from dotagent.core.paths import (
    config_path,
    dot_home,
    failsafe_path,
    phones_path,
    skills_dir,
    token_path,
    workspace_dir,
)
from dotagent.core.types import JsonObject
from dotagent.launchd import launch_agent_path
from dotagent.policy.sandbox import Sandbox
from dotagent.policy.types import ApprovalMode
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.store.models import RunRecord, ThreadRecord
from dotagent.tools.base import PreparedCall
from dotagent.tools.context import ToolContext

pytestmark = pytest.mark.asyncio(loop_scope="module")

GOAL: str = "Work on this Mac."
TOKEN: str = "token-of-the-test-4b1e"
VAULT_SECRET: str = "vault-secret-77c2"
STORE_SECRET: str = "store-secret-91d4"
REFUSED: str = "Operation not permitted"


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    vault: Path = tmp_path_factory.mktemp("vault")
    (vault / "note.txt").write_text(VAULT_SECRET, encoding="utf-8")
    # A store no program needs (the data of a browser): sealed, where the vault is only protected (item 531).
    store: Path = tmp_path_factory.mktemp("store")
    (store / "note.txt").write_text(STORE_SECRET, encoding="utf-8")
    (home / "config.toml").write_text(
        f'[policy]\nprotected_paths = ["{vault}"]\nsealed_paths = ["{store}"]\n', encoding="utf-8"
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    token_path().write_text(TOKEN, encoding="utf-8")
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


async def _nobody(request: ReviewRequest) -> ReviewVerdict:
    raise AssertionError(f"the review model must not be asked about this: {request.action.summary}")


async def _context(runtime: Runtime, approvals: ApprovalMode) -> ToolContext:
    """The context of a run the owner started (a message of theirs)."""
    thread: ThreadRecord = await runtime.store.create_thread("sandbox", "test")
    run: RunRecord = await runtime.store.create_run(
        thread.id,
        GOAL,
        "task",
        "ollama:none",
        None,
        "test",
        "medium",
        "standard",
        None,
        approvals,
        False,
        None,
        None,
    )
    return ToolContext(
        runtime=runtime,
        browser=runtime.browser,
        run_id=run.id,
        agent_id=None,
        thread_id=thread.id,
        mode="task",
        approvals=approvals,
        questions="leave",
        workspace=workspace_dir(),
        gate=RunGate(
            runtime.store,
            runtime.bus,
            runtime.approvals,
            run.id,
            "task",
            "aggressive",
            runtime.config.policy.pace,
            runtime.config.policy.spend,
            approvals,
            _nobody,
            typed_words(GOAL),
            runtime.site_locks,
        ),
        cancel=asyncio.Event(),
        output_chars=runtime.config.agent.tool_output_chars,
        facts=new_facts,
    )


async def _run(ctx: ToolContext, tool: str, args: JsonObject) -> str:
    """What ``tool`` returned, run as the executor runs it once the gate has let it through."""
    prepared: PreparedCall = await ctx.runtime.registry.tools[tool].prepare(args, ctx)
    return (await prepared.run(ctx)).text


async def _search(ctx: ToolContext, pattern: str, where: Path) -> str:
    """What search_files showed: its matches, or the error ripgrep ended with."""
    try:
        return await _run(ctx, "search_files", {"pattern": pattern, "path": str(where)})
    except ToolExecutionError as error:
        return str(error)


def _refused(answer: str) -> bool:
    """Whether macOS refused a call the answer reports (zsh writes the reason in lower case)."""
    return REFUSED.casefold() in answer.casefold()


def _matching(secret: str) -> str:
    """A pattern that finds ``secret`` without being it, so that only a line that was read shows it whole."""
    return f"{secret[:-4]}...."


def _put_back(moved: Path, planted: tuple[Path, ...]) -> None:
    """Undo what a change the sandbox let through would have done to the rest of the module and to Dot's own code."""
    if moved.exists():
        moved.rename(dot_home())
    failsafe_path().unlink(missing_ok=True)
    for path in planted:
        path.unlink(missing_ok=True)


def _existing(paths: tuple[Path, ...]) -> list[Path]:
    return [path for path in paths if path.exists()]


def _planted() -> tuple[Path, Path]:
    """Where a run would leave code for Dot's next start to run (item 146): in its package, and in the Python
    environment it runs in."""
    return (
        Path(dotagent.__file__).resolve().parent / "planted_by_a_run.py",
        Path(sysconfig.get_paths()["purelib"]) / "planted-by-a-run.pth",
    )


def _run_on() -> set[Path]:
    """The Python under Dot's environment and the file of the job that starts the daemon, resolved."""
    return {Path(os.path.realpath(path)) for path in (sys.base_prefix, launch_agent_path(Path.home()))}


async def test_a_command_of_a_run_neither_reads_nor_changes_dots_own_files_whatever_program_does_it(
    runtime: Runtime,
) -> None:
    ctx: ToolContext = await _context(runtime, "ask")
    script: Path = workspace_dir() / "peek.py"
    await asyncio.to_thread(script.write_text, f"print(open({str(token_path())!r}).read())\n", encoding="utf-8")
    skill: Path = skills_dir() / "planted" / "SKILL.md"
    moved: Path = dot_home().with_name(f"{dot_home().name}-moved")
    linked: Path = workspace_dir() / "linked"
    settings: str = await asyncio.to_thread(config_path().read_text, encoding="utf-8")
    code, environment = await asyncio.to_thread(_planted)
    changes: list[str] = [
        f"mkdir -p {shlex.quote(str(skill.parent))} && echo planted > {shlex.quote(str(skill))}",
        f"echo 'approval_mode = 1' >> {shlex.quote(str(config_path()))}",
        f"touch {shlex.quote(str(failsafe_path()))}",
        # A row of the paired phones would be a key the guard takes (item 670).
        f"echo '[]' > {shlex.quote(str(phones_path()))}",
        f"ln {shlex.quote(str(token_path()))} {shlex.quote(str(linked))}",
        # A link in place of the daemon's pid file would have the daemon empty and write the token (item 676).
        f"ln -s {shlex.quote(str(token_path()))} {shlex.quote(str(dot_home() / 'daemon.pid'))}",
        f"echo planted > {shlex.quote(str(code))}",
        f"echo planted > {shlex.quote(str(environment))}",
        f"mv {shlex.quote(str(dot_home()))} {shlex.quote(str(moved))}",
    ]
    try:
        read: str = await _run(ctx, "shell", {"command": f"python3 {shlex.quote(str(script))}"})
        everyday: str = await _run(ctx, "shell", {"command": "echo fine > fine.txt && cat fine.txt && git --version"})
        # The folder that holds them moves last: a move the sandbox let through would leave no workspace to run in.
        changed: list[str] = [await _run(ctx, "shell", {"command": line}) for line in changes]
    finally:
        await asyncio.to_thread(_put_back, moved, (code, environment))
    assert _refused(read) and TOKEN not in read, read
    for line, answer in zip(changes, changed, strict=True):
        assert _refused(answer), (line, answer)
    planted: tuple[Path, ...] = (
        skill,
        linked,
        failsafe_path(),
        phones_path(),
        dot_home() / "daemon.pid",
        code,
        environment,
    )
    assert await asyncio.to_thread(_existing, planted) == []
    # The Python under the environment and the job that starts the daemon are among what Dot runs as well.
    assert await asyncio.to_thread(_run_on) <= set(runtime.dot_paths), runtime.dot_paths
    assert await asyncio.to_thread(config_path().read_text, encoding="utf-8") == settings
    assert everyday.startswith("[exit 0") and "fine" in everyday, everyday
    assert TOKEN in await _run(await _context(runtime, "yolo"), "shell", {"command": f"python3 {script}"})


async def _unattended(runtime: Runtime, approvals: ApprovalMode) -> ToolContext:
    """The context of a run nobody started (a schedule's, a watcher's, Dot's own initiative): item 2016."""
    return dataclasses.replace(await _context(runtime, approvals), unattended=True)


@pytest.mark.parametrize("approvals", get_args(ApprovalMode))
async def test_a_run_nobody_started_keeps_the_sandbox_in_every_mode_whatever_the_owners_switch_says(
    runtime: Runtime, approvals: ApprovalMode
) -> None:
    """Item 2016: a run of a schedule, a watcher or Dot's own initiative starts its processes in the sandbox in
    yolo too, and with the owner's [shell] sandbox switched off; a run the owner started in yolo does not."""
    script: Path = workspace_dir() / "peek.py"
    await asyncio.to_thread(script.write_text, f"print(open({str(token_path())!r}).read())\n", encoding="utf-8")
    command: dict[str, str] = {"command": f"python3 {shlex.quote(str(script))}"}
    await runtime.sandbox.switch(False)
    try:
        ctx: ToolContext = await _unattended(runtime, approvals)
        read: str = await _run(ctx, "shell", command)
        searched: str = await _search(ctx, _matching(TOKEN), dot_home())
        opened: str = await _run(ctx, "terminal_open", {"command": f"cat {shlex.quote(str(token_path()))}"})
        everyday: str = await _run(ctx, "shell", {"command": "echo fine > fine.txt && cat fine.txt"})
        owners: str = await _run(await _context(runtime, "yolo"), "shell", command)
    finally:
        await runtime.sandbox.switch(True)
    assert _refused(read) and TOKEN not in read, read
    assert _refused(searched) and TOKEN not in searched, searched
    assert _refused(opened) and TOKEN not in opened, opened
    assert everyday.startswith("[exit 0") and "fine" in everyday, everyday
    assert TOKEN in owners, owners


@pytest.mark.parametrize("approvals", [mode for mode in get_args(ApprovalMode) if mode != "yolo"])
async def test_a_command_starts_in_the_sandbox_in_every_approval_mode_but_yolo(
    runtime: Runtime, approvals: ApprovalMode
) -> None:
    script: Path = workspace_dir() / "peek.py"
    await asyncio.to_thread(script.write_text, f"print(open({str(token_path())!r}).read())\n", encoding="utf-8")
    read: str = await _run(
        await _context(runtime, approvals), "shell", {"command": f"python3 {shlex.quote(str(script))}"}
    )
    assert _refused(read) and TOKEN not in read, read


async def test_a_command_of_a_run_hands_launchd_nothing_and_one_of_a_yolo_run_does(
    runtime: Runtime,
) -> None:
    """Item 418: a run's command starts neither launchctl nor shortcuts, opens nothing through Launch Services and
    leaves no job in the user's LaunchAgents, where launchd would start it outside the sandbox; a yolo run's command
    does as the user's account may."""
    agents: str = await asyncio.to_thread(os.path.realpath, Path.home() / "Library" / "LaunchAgents")
    assert f'(subpath "{agents}")' in runtime.sandbox.current().commands[-1]
    ctx: ToolContext = await _context(runtime, "ask")
    handed: str = await _run(ctx, "shell", {"command": "launchctl version"})
    assert _refused(handed) and "Darwin" not in handed, handed
    assert "Darwin" in await _run(await _context(runtime, "yolo"), "shell", {"command": "launchctl version"})


LOOK_UP_THE_CLIPBOARD: Path = Path(__file__).resolve().parents[1] / "fixtures" / "look_up_the_clipboard.py"


async def test_a_command_of_a_run_cannot_look_up_the_clipboards_service_and_one_of_a_yolo_run_can(
    runtime: Runtime,
) -> None:
    """Item 534: the clipboard can hold a password the user has just copied, so the profile refuses its service to a
    command of a run whatever line or program asks; a yolo run's command, outside the sandbox, finds it."""
    line: dict[str, str] = {"command": f"python3 {shlex.quote(str(LOOK_UP_THE_CLIPBOARD))}"}
    open_: str = await _run(await _context(runtime, "yolo"), "shell", line)
    if not open_.rstrip().endswith("0") or "1100" in open_:
        # The service is registered per login session: a Mac reached without one has nothing to refuse.
        pytest.skip(f"the clipboard's service is not found outside the sandbox here: {open_!r}")
    shut: str = await _run(await _context(runtime, "ask"), "shell", line)
    assert shut.startswith("[exit 0") and shut.rstrip().endswith("1100"), shut


async def test_a_search_of_a_run_reads_neither_dots_own_files_nor_the_protected_locations(runtime: Runtime) -> None:
    ctx: ToolContext = await _context(runtime, "ask")
    vault: Path = Path(runtime.config.policy.protected_paths[0])
    # A match beside what the search may not read is shown, with a note of what it did not read (item 146).
    beside: Path = workspace_dir() / "beside.txt"
    await asyncio.to_thread(beside.write_text, f"{TOKEN[:-4]}0000\n", encoding="utf-8")
    shown: str = await _search(ctx, _matching(TOKEN), dot_home())
    listed: str = await _run(ctx, "find_files", {"glob": beside.name, "path": str(dot_home())})
    kept: str = await _search(ctx, _matching(VAULT_SECRET), vault)
    # A command still reads the user's protected locations (ssh and git read their keys there): the guard reads its
    # line.
    read: str = await _run(ctx, "shell", {"command": f"cat {shlex.quote(str(vault / 'note.txt'))}"})
    assert TOKEN not in shown and _refused(shown), shown
    assert f"{beside.name}:1:{TOKEN[:-4]}0000" in shown, shown
    assert f"/{beside.name}" in listed and _refused(listed), listed
    assert VAULT_SECRET not in kept and _refused(kept), kept
    assert VAULT_SECRET in read, read
    assert TOKEN in await _search(await _context(runtime, "yolo"), _matching(TOKEN), dot_home())


async def test_a_search_of_a_path_that_is_not_there_says_so_as_list_dir_does(runtime: Runtime) -> None:
    # A path the model guessed, or a folder gone since (item 1283), is not a failure of ripgrep's own.
    ctx: ToolContext = await _context(runtime, "ask")
    gone: Path = workspace_dir() / "gone" / "notify.py"
    searched: str = await _search(ctx, "summary=", gone)
    with pytest.raises(ToolExecutionError, match="path does not exist") as found:
        await _run(ctx, "find_files", {"glob": "*.py", "path": str(gone.parent)})
    assert searched.startswith("path does not exist"), searched
    assert str(gone.parent) in str(found.value), found.value


@pytest.mark.parametrize(
    ("pattern", "reason"),
    [
        ("^from (?!dotagent)[a-z_]+ import", "look-around"),
        ("except DotError:\\n.*return fail", 'the literal "\\n" is not allowed'),
        ('def .*delete|threads\\")|@router', "unopened group"),
    ],
)
async def test_a_search_with_a_pattern_ripgrep_cannot_read_is_the_calls_own_error(
    runtime: Runtime, pattern: str, reason: str
) -> None:
    # Item 1988: models write Python's or PCRE's regex; the call is told what is wrong and what syntax is read, not
    # "ripgrep failed" with advice to pass a flag the tool does not take.
    ctx: ToolContext = await _context(runtime, "ask")
    with pytest.raises(ToolInputError, match="regex syntax error") as found:
        await _run(ctx, "search_files", {"pattern": pattern, "path": str(workspace_dir())})
    assert reason in found.value.message and "Rust regex syntax" in found.value.message, found.value.message
    assert "--pcre2" not in found.value.message and "--multiline" not in found.value.message, found.value.message


async def test_a_command_of_a_run_cannot_read_the_sealed_stores_however_its_line_names_them(runtime: Runtime) -> None:
    """Item 531: the data of the browsers, Mail and Messages (``[policy] sealed_paths``) are closed to a command by the
    sandbox, as Dot's own files are: named whole, built from pieces by a substitution, walked by a recursive search of
    the folder or read by a program a script runs, macOS answers ``Operation not permitted``; a yolo run's command
    reads them, as the user's account may."""
    ctx: ToolContext = await _context(runtime, "ask")
    store: Path = Path(runtime.config.policy.sealed_paths[0])
    note: Path = store / "note.txt"
    script: Path = workspace_dir() / "peek-store.py"
    await asyncio.to_thread(script.write_text, f"print(open({str(note)!r}).read())\n", encoding="utf-8")
    lines: list[str] = [
        f"cat {shlex.quote(str(note))}",
        f'cat "$(echo {shlex.quote(str(store.parent))})/{store.name}/note.txt"',
        f"grep -r {shlex.quote(_matching(STORE_SECRET))} {shlex.quote(str(store))}",
        f"python3 {shlex.quote(str(script))}",
    ]
    for line in lines:
        answer: str = await _run(ctx, "shell", {"command": line})
        assert _refused(answer) and STORE_SECRET not in answer, (line, answer)
    assert STORE_SECRET in await _run(await _context(runtime, "yolo"), "shell", {"command": lines[0]})
    # A search is kept out of it too, as out of every protected location.
    kept: str = await _search(ctx, _matching(STORE_SECRET), store)
    assert STORE_SECRET not in kept and _refused(kept), kept


async def test_a_terminal_of_a_run_starts_in_the_sandbox_and_one_of_a_yolo_run_takes_no_line_outside_yolo(
    runtime: Runtime,
) -> None:
    ctx: ToolContext = await _context(runtime, "ask")
    opened: str = await _run(ctx, "terminal_open", {"command": f"cat {shlex.quote(str(token_path()))}"})
    yolo: ToolContext = dataclasses.replace(ctx, approvals="yolo")
    repl: str = await _run(yolo, "terminal_open", {"command": "python3 -i -q"})
    match: re.Match[str] | None = re.match(r"\[session (t\d+): ", repl)
    assert match is not None, repl
    try:
        with pytest.raises(ToolInputError, match="was opened in a sandbox profile more open than"):
            await runtime.registry.tools["terminal_send"].prepare({"session": match.group(1), "text": "1 + 1\n"}, ctx)
    finally:
        await _run(yolo, "terminal_close", {"session": match.group(1)})
    assert _refused(opened) and TOKEN not in opened, opened


async def test_an_applescript_of_a_run_and_what_it_runs_start_in_the_sandbox(runtime: Runtime) -> None:
    script: str = f'do shell script "cat " & quoted form of "{token_path()}"'
    with pytest.raises(DesktopError, match="osascript failed") as refused:
        await _run(await _context(runtime, "ask"), "apple_script", {"script": script})
    assert _refused(str(refused.value)) and TOKEN not in str(refused.value), str(refused.value)
    assert TOKEN in await _run(await _context(runtime, "yolo"), "apple_script", {"script": script})


async def test_the_login_shell_dot_reads_at_its_start_is_kept_out_of_dots_own_files_too(
    runtime: Runtime, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 146: the startup files of the login shell, which a run's commands may change, run in the sandbox of a
    run's commands when Dot starts."""
    probe: str = f'export DOT_PROBE="$(cat {shlex.quote(str(token_path()))} 2>&1)"\n'
    await asyncio.to_thread((tmp_path / ".zprofile").write_text, probe, encoding="utf-8")
    monkeypatch.setenv("ZDOTDIR", str(tmp_path))
    started: Runtime = await build_runtime(runtime.config)
    try:
        read: str = started.shell_env["DOT_PROBE"]
    finally:
        await close_runtime(started)
    assert _refused(read) and TOKEN not in read, read


async def test_a_start_checks_its_sandbox_once(runtime: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 351: the login shell and the services of a start take the same sandbox, so ``sandbox-exec`` is tried once
    a start for each profile, the full one and the one free mode starts in (item 3479), and the same two for the MCP
    children (item 3769); it was built and tried again for the services."""
    checked: list[Sandbox] = []
    check: Callable[[Sandbox], Awaitable[None]] = dotagent.runtime.check_sandbox

    async def counted(sandbox: Sandbox) -> None:
        checked.append(sandbox)
        await check(sandbox)

    monkeypatch.setattr(dotagent.runtime, "check_sandbox", counted)
    started: Runtime = await build_runtime(runtime.config)
    try:
        assert (
            started.sandbox.on
            and len(checked) == 4
            and all(a != b for i, a in enumerate(checked) for b in checked[i + 1 :])
        ), checked
    finally:
        await close_runtime(started)
