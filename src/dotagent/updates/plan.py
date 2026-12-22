"""What Dot knows of the programs it updates (item 2488), and the choices made from what a check read, with no I/O.

Each program is updated the way it was installed, which its path tells: an npm package under ``<prefix>/lib/
node_modules/`` (``npm install --global --prefix <prefix>``), Claude Code's own installer (its versions under
``~/.local/share/claude/versions/``, ``claude install <version>``), or ``cargo install`` (``<root>/bin/<program>`` with
cargo's record ``<root>/.crates.toml``). Homebrew's formulas and casks, and anything else, are left alone: Dot does not
know how they were put there, and the owner's own tool updates them."""

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from dotagent.claude_code.versions import CLAUDE_VERSIONS, verdict_of
from dotagent.config import UpdatedProgram
from dotagent.core.types import FrozenModel

type Version = tuple[int, int, int]

# Three numbers: searched for in what a program prints, and the whole of a release's name (no pre-release, no snapshot).
_VERSION: re.Pattern[str] = re.compile(r"(\d+)\.(\d+)\.(\d+)")
_HOMEBREW_PARTS: frozenset[str] = frozenset({"Cellar", "Caskroom"})


class Program(FrozenModel):
    """A program Dot updates: its ``registry`` and ``package`` there, the npm dist-tag it follows (``""`` for a crate),
    the file name of its program, ``below``, the first version Dot must not install, with why, and
    the npm lifecycle scripts Dot may run (``scripts_allowed``) and the known hooks it skips
    (``scripts_ignored``, item 2954)."""

    id: UpdatedProgram
    name: str
    registry: Literal["npm", "crates"]
    package: str
    tag: str
    binary: str
    below: Version | None
    below_why: str
    scripts_allowed: tuple[str, ...]
    scripts_ignored: tuple[str, ...]


CLAUDE_CODE: Program = Program(
    id="claude_code",
    name="Claude Code",
    registry="npm",
    package="@anthropic-ai/claude-code",
    # Claude Code's own channel a week behind ``latest``: an update nobody watches takes the one others ran for a week.
    tag="stable",
    binary="claude",
    below=None,
    below_why="",
    # Read from the registry's package.json (2026-12-08): "postinstall": "node install.cjs" puts the native program
    # in place, and without it the command left behind is a placeholder that only says so.
    scripts_allowed=("postinstall",),
    # The published package declares a release guard for its own publishing workflow.
    scripts_ignored=("prepare",),
)
OPENCODE: Program = Program(
    id="opencode",
    name="OpenCode",
    registry="npm",
    package="@opencode/cli",
    tag="latest",
    binary="opencode",
    below=(3, 0, 0),
    below_why="another major version of OpenCode may change the API Dot speaks to its server (item 3824); Dot runs 2",
    # Read from the registry's package.json (2026-12-22): "postinstall": "node ./postinstall.mjs" puts the native
    # program in place, and without it the command left behind only says the script was not run.
    scripts_allowed=("postinstall",),
    scripts_ignored=(),
)
FIRECRAWL_LOCAL: Program = Program(
    id="firecrawl_local",
    name="Firecrawl Local",
    registry="crates",
    package="firecrawl-local",
    tag="",
    binary="firecrawl-local",
    below=None,
    below_why="",
    scripts_allowed=(),
    scripts_ignored=(),
)
PROGRAMS: tuple[Program, ...] = (CLAUDE_CODE, OPENCODE, FIRECRAWL_LOCAL)


class NpmInstall(FrozenModel):
    """An npm package installed globally under ``prefix`` (Homebrew's ``/opt/homebrew`` or a folder of its own)."""

    kind: Literal["npm"]
    prefix: str


class ClaudeInstall(FrozenModel):
    """Claude Code put there by its own installer, which keeps its versions side by side."""

    kind: Literal["claude"]


class CargoInstall(FrozenModel):
    """A crate's program that ``cargo install`` put in ``<root>/bin``."""

    kind: Literal["cargo"]
    root: str


class UnknownInstall(FrozenModel):
    """A program installed in a way Dot does not update, and why."""

    kind: Literal["unknown"]
    why: str


type Install = NpmInstall | ClaudeInstall | CargoInstall | UnknownInstall
type InstallField = Annotated[NpmInstall | ClaudeInstall | CargoInstall | UnknownInstall, Field(discriminator="kind")]

# What a check found for a program: not installed; at the newest version; a newer one Dot may install (``newer``);
# a newer one Dot must not install (``held``: a version Dot does not work with); installed in a way Dot does not update
# (``unmanaged``); left alone by ``[updates] skip`` (``skipped``); the newest is the version that failed its check
# before (``failed_before``); or the check itself could not be made (``check_failed``).
type CheckState = Literal[
    "not_installed", "up_to_date", "newer", "held", "unmanaged", "skipped", "failed_before", "check_failed"
]


class ProgramCheck(FrozenModel):
    """What the check of ``program`` found: where it is, how it was installed, the installed and newest versions
    (``""`` when not read), its state and why."""

    program: UpdatedProgram
    path: str
    install: InstallField | None
    installed: str
    newest: str
    state: CheckState
    why: str


def parse_version(text: str) -> Version | None:
    """The first ``x.y.z`` in what a program printed (``2.1.332 (Claude Code)``, ``opencode v1.19.5``), ``None`` when
    none is there."""
    found: re.Match[str] | None = _VERSION.search(text)
    return None if found is None else (int(found.group(1)), int(found.group(2)), int(found.group(3)))


def parse_release(text: str) -> Version | None:
    """``text`` as a release (``1.19.6``), ``None`` for anything else, a pre-release (``1.20.0-beta.1``) included."""
    found: re.Match[str] | None = _VERSION.fullmatch(text.strip())
    return None if found is None else (int(found.group(1)), int(found.group(2)), int(found.group(3)))


def shown(version: Version) -> str:
    return ".".join(str(part) for part in version)


def _npm_package(parts: tuple[str, ...], at: int) -> str:
    """The package whose folder follows ``node_modules`` at ``parts[at]``: ``@scope/name`` or ``name``."""
    first: str = parts[at + 1] if at + 1 < len(parts) else ""
    if first.startswith("@") and at + 2 < len(parts):
        return f"{first}/{parts[at + 2]}"
    return first


def install_of(program: Program, real: Path, home: Path, cargo_record: bool) -> Install:
    """How ``program`` was installed, from ``real``, the file its command resolves to (links followed): ``home`` is the
    owner's home folder (Claude Code's installer keeps its versions under it), ``cargo_record`` whether cargo's record
    of what it installed sits beside the program's ``bin`` folder."""
    parts: tuple[str, ...] = real.parts
    if _HOMEBREW_PARTS.intersection(parts):
        return UnknownInstall(kind="unknown", why=f"{real} is Homebrew's: 'brew upgrade' updates it")
    if program.registry == "npm" and "node_modules" in parts:
        at: int = parts.index("node_modules")
        if at >= 2 and parts[at - 1] == "lib" and _npm_package(parts, at) == program.package:
            return NpmInstall(kind="npm", prefix=str(Path(*parts[: at - 1])))
        return UnknownInstall(kind="unknown", why=f"{real} is not the npm package {program.package}")
    if program.id == "claude_code" and real.is_relative_to(home / ".local" / "share" / "claude" / "versions"):
        return ClaudeInstall(kind="claude")
    if program.registry == "crates" and real.parent.name == "bin" and real.name == program.binary and cargo_record:
        return CargoInstall(kind="cargo", root=str(real.parent.parent))
    return UnknownInstall(kind="unknown", why=f"Dot does not know how {real} was installed, so it leaves it alone")


def decide(
    program: Program,
    path: str,
    install: Install,
    installed: str,
    newest: str,
    skipped: bool,
    failed_version: str,
) -> ProgramCheck:
    """What to do with ``program``, installed at ``path`` in ``install`` at ``installed``, now that ``newest`` is out:
    install it (``newer``), or why not. ``skipped`` is the owner's ``[updates] skip``; ``failed_version`` the version
    that failed its check after an earlier update (``""``: none), which is not tried again."""

    def found(state: CheckState, why: str) -> ProgramCheck:
        return ProgramCheck(
            program=program.id, path=path, install=install, installed=installed, newest=newest, state=state, why=why
        )

    have: Version | None = parse_version(installed)
    latest: Version | None = parse_release(newest)
    if have is None:
        return found("check_failed", f"{path} --version printed no version")
    if latest is None:
        return found("check_failed", f"the newest version published is no release: {newest!r}")
    if latest <= have:
        return found("up_to_date", "")
    if program.below is not None and latest >= program.below:
        return found("held", f"{newest} is out, but {program.below_why}")
    if program.id == "claude_code" and (verdict := verdict_of(latest, CLAUDE_VERSIONS)).support == "broken":
        return found("held", f"{newest} is out, but it is known not to work with Dot: {verdict.why}")
    if isinstance(install, UnknownInstall):
        return found("unmanaged", f"{newest} is out; {install.why}")
    if skipped:
        return found("skipped", f"{newest} is out; [updates] skip leaves {program.id} alone")
    if newest == failed_version:
        return found("failed_before", f"{newest} failed its check after an update before; a newer version is awaited")
    return found("newer", f"{newest} is out")


def update_argv(program: Program, install: Install, program_path: str, tool: str, version: str) -> tuple[str, ...]:
    """The command that installs ``version`` of ``program`` the way it was installed: ``tool`` is npm or cargo as found
    on the PATH (unused for Claude Code's installer, which is ``program_path`` itself). Raises ``ValueError`` for an
    install Dot does not update."""
    match install:
        case NpmInstall(prefix=prefix):
            return (
                tool,
                "install",
                "--global",
                "--prefix",
                prefix,
                "--no-audit",
                "--no-fund",
                "--ignore-scripts",
                f"{program.package}@{version}",
            )
        case ClaudeInstall():
            return (program_path, "install", version)
        case CargoInstall(root=root):
            return (
                tool,
                "install",
                "--locked",
                "--force",
                "--jobs",
                "2",
                "--root",
                root,
                "--version",
                version,
                program.package,
            )
        case UnknownInstall(why=why):
            raise ValueError(f"{program.name} is not updated by Dot: {why}")


def back_argv(program: Program, install: Install, program_path: str, tool: str, version: str) -> tuple[str, ...]:
    """The command that puts ``version`` back after a failed update: npm installs it again, Claude
    Code's installer from the versions it keeps. Raises ``ValueError`` for cargo, whose program is copied back
    (:func:`dotagent.updates.service.update_program`), and for an install Dot does not update."""
    match install:
        case NpmInstall() | ClaudeInstall():
            return update_argv(program, install, program_path, tool, version)
        case CargoInstall() | UnknownInstall():
            raise ValueError(f"{program.name} is not put back with a command: {install.kind}")


_CARGO_SETTINGS: tuple[str, ...] = (
    ".cargo/config.toml",
    ".cargo/config",
    "rust-toolchain.toml",
    "rust-toolchain",
)
_NPM_INSTALL_LIFECYCLE: frozenset[str] = frozenset(
    {
        "dependencies",
        "preinstall",
        "install",
        "postinstall",
        "prepublish",
        "preprepare",
        "prepare",
        "postprepare",
    }
)


def unexpected_install_scripts(program: Program, scripts: frozenset[str]) -> tuple[str, ...]:
    """The published install lifecycle hooks that have not been approved for this program."""
    hooks: set[str] = set(_NPM_INSTALL_LIFECYCLE)
    for script in program.scripts_allowed:
        hooks.update((f"pre{script}", f"post{script}"))
    return tuple(sorted(hooks.intersection(scripts).difference(program.scripts_allowed, program.scripts_ignored)))


def npm_postinstall_argv(program: Program, install: NpmInstall, tool: str) -> tuple[str, ...]:
    """Run the vetted hook in this package alone, with npm's surrounding hooks disabled."""
    if "postinstall" not in program.scripts_allowed:
        return ()
    package: Path = Path(install.prefix) / "lib" / "node_modules" / program.package
    return (
        tool,
        "--prefix",
        str(package),
        "--ignore-scripts",
        "--if-present",
        "--workspaces=false",
        "run",
        "postinstall",
    )


def manager_env(install: Install, env: Mapping[str, str], own: Path) -> dict[str, str]:
    """``env`` for the package manager of ``install``, with its settings and its cache in ``own``, an empty folder made
    for this update. The owner's own (``~/.npmrc``, ``~/.cargo/config.toml``, the caches beside them) can be written by
    a task, and can name a program npm or cargo then starts, or another registry than the one the version was read
    from. ``env`` as it is for Claude Code's own installer."""
    match install:
        case NpmInstall():
            # npm reads these names in either case, and a setting of the environment stands above a file's.
            kept: dict[str, str] = {name: env[name] for name in env if not name.lower().startswith("npm_config_")}
            return {
                **kept,
                "npm_config_userconfig": str(own / "npmrc"),
                "npm_config_globalconfig": str(own / "npmrc-global"),
                "npm_config_cache": str(own / "npm-cache"),
            }
        case CargoInstall():
            return {**env, "CARGO_HOME": str(own)}
        case ClaudeInstall() | UnknownInstall():
            return dict(env)


def cargo_settings_above(own: Path) -> list[Path]:
    """The settings in the folders above ``own`` that would be read besides its own: cargo looks for its configuration
    from ``CARGO_HOME`` up, and rustup for a toolchain's file from the working folder up."""
    return [found for folder in own.parents for name in _CARGO_SETTINGS if (found := folder / name).exists()]


def tool_of(install: Install) -> str | None:
    """The package manager an update of ``install`` runs (``npm``, ``cargo``), ``None`` when the program installs
    itself."""
    match install:
        case NpmInstall():
            return "npm"
        case CargoInstall():
            return "cargo"
        case ClaudeInstall() | UnknownInstall():
            return None
