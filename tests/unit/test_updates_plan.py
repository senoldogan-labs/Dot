"""The choices of the updates of the programs Dot runs (item 2488): how a program was installed, read from its path;
what a check makes of the versions; the commands that update it and put it back."""

from pathlib import Path

import pytest

from dotagent.updates.plan import (
    CLAUDE_CODE,
    FIRECRAWL_LOCAL,
    OPENCODE,
    CargoInstall,
    ClaudeInstall,
    Install,
    NpmInstall,
    Program,
    UnknownInstall,
    back_argv,
    decide,
    install_of,
    npm_postinstall_argv,
    unexpected_install_scripts,
    update_argv,
)

HOME: Path = Path("/Users/someone")


def test_an_npm_package_under_homebrews_prefix_or_its_own_is_updated_with_npm_there() -> None:
    claude: Path = Path("/opt/homebrew/lib/node_modules/@anthropic-ai/claude-code/bin/claude.exe")
    opencode: Path = HOME / ".local/opt/opencode-2.6.4/lib/node_modules/@opencode/cli/bin/opencode.exe"
    assert install_of(CLAUDE_CODE, claude, HOME, False) == NpmInstall(kind="npm", prefix="/opt/homebrew")
    assert install_of(OPENCODE, opencode, HOME, False) == NpmInstall(
        kind="npm", prefix=str(HOME / ".local/opt/opencode-2.6.4")
    )


def test_claude_codes_own_installer_and_cargo_are_known_by_where_they_keep_the_program() -> None:
    native: Path = HOME / ".local/share/claude/versions/2.1.332"
    assert install_of(CLAUDE_CODE, native, HOME, False) == ClaudeInstall(kind="claude")
    cargo: Path = HOME / ".cargo/bin/firecrawl-local"
    assert install_of(FIRECRAWL_LOCAL, cargo, HOME, True) == CargoInstall(kind="cargo", root=str(HOME / ".cargo"))


@pytest.mark.parametrize(
    ("program", "path", "cargo_record"),
    [
        # Homebrew's formula of OpenCode 2 keeps an npm package in its Cellar: brew updates it, not Dot.
        (
            OPENCODE,
            Path("/opt/homebrew/Cellar/opencode/2.6.4/libexec/lib/node_modules/@opencode/cli/bin/opencode"),
            False,
        ),
        (CLAUDE_CODE, Path("/opt/homebrew/Caskroom/claude-code/2.1.332/claude"), False),
        # OpenCode 1's package is another one than the package Dot updates.
        (OPENCODE, Path("/opt/homebrew/lib/node_modules/opencode-ai/bin/opencode"), False),
        # A program in a bin folder cargo keeps no record beside is a copy by hand.
        (FIRECRAWL_LOCAL, HOME / "bin/firecrawl-local", False),
        (CLAUDE_CODE, Path("/usr/local/bin/claude"), False),
    ],
)
def test_an_install_dot_does_not_know_is_left_alone(program: Program, path: Path, cargo_record: bool) -> None:
    found: Install = install_of(program, path, HOME, cargo_record)
    assert isinstance(found, UnknownInstall)


NPM: NpmInstall = NpmInstall(kind="npm", prefix="/opt/homebrew")


def test_a_newer_release_is_due_and_an_older_or_equal_one_is_not() -> None:
    assert decide(OPENCODE, "/p", NPM, "1.19.5", "1.19.6", False, "").state == "newer"
    assert decide(OPENCODE, "/p", NPM, "1.19.6", "1.19.6", False, "").state == "up_to_date"
    # A version the owner installed by hand past the channel Dot follows is never taken back.
    assert decide(CLAUDE_CODE, "/p", NPM, "2.1.335", "2.1.332", False, "").state == "up_to_date"


def test_the_next_major_version_of_opencode_is_held_back_with_why() -> None:
    check = decide(OPENCODE, "/p", NPM, "2.6.4", "3.0.0", False, "")
    assert check.state == "held"
    assert "another major version of OpenCode may change the API" in check.why


def test_what_keeps_a_newer_version_out_is_said() -> None:
    unknown: UnknownInstall = UnknownInstall(kind="unknown", why="brew updates it")
    assert decide(OPENCODE, "/p", unknown, "1.19.5", "1.19.6", False, "").state == "unmanaged"
    assert decide(OPENCODE, "/p", NPM, "1.19.5", "1.19.6", True, "").state == "skipped"
    assert decide(OPENCODE, "/p", NPM, "1.19.5", "1.19.6", False, "1.19.6").state == "failed_before"
    # A version newer than the one that failed is tried.
    assert decide(OPENCODE, "/p", NPM, "1.19.5", "1.19.7", False, "1.19.6").state == "newer"


def test_a_version_that_cannot_be_read_or_a_pre_release_is_no_update() -> None:
    assert decide(OPENCODE, "/p", NPM, "", "1.19.6", False, "").state == "check_failed"
    assert decide(OPENCODE, "/p", NPM, "1.19.5", "1.20.0-beta.1", False, "").state == "check_failed"


def test_each_install_is_updated_and_put_back_with_its_own_command() -> None:
    assert update_argv(CLAUDE_CODE, NPM, "/opt/homebrew/bin/claude", "/opt/homebrew/bin/npm", "2.1.340") == (
        "/opt/homebrew/bin/npm",
        "install",
        "--global",
        "--prefix",
        "/opt/homebrew",
        "--no-audit",
        "--no-fund",
        "--ignore-scripts",
        "@anthropic-ai/claude-code@2.1.340",
    )
    assert back_argv(CLAUDE_CODE, NPM, "/opt/homebrew/bin/claude", "npm", "2.1.332")[-2:] == (
        "@anthropic-ai/claude-code@2.1.332",
        "--prefer-offline",
    )
    native: ClaudeInstall = ClaudeInstall(kind="claude")
    assert update_argv(CLAUDE_CODE, native, "/u/.local/bin/claude", "", "2.1.340") == (
        "/u/.local/bin/claude",
        "install",
        "2.1.340",
    )
    assert back_argv(CLAUDE_CODE, native, "/u/.local/bin/claude", "", "2.1.332") == (
        "/u/.local/bin/claude",
        "install",
        "2.1.332",
    )
    cargo: CargoInstall = CargoInstall(kind="cargo", root="/u/.cargo")
    assert update_argv(FIRECRAWL_LOCAL, cargo, "/u/.cargo/bin/firecrawl-local", "cargo", "0.2.0") == (
        "cargo",
        "install",
        "--locked",
        "--force",
        "--jobs",
        "2",
        "--root",
        "/u/.cargo",
        "--version",
        "0.2.0",
        "firecrawl-local",
    )
    with pytest.raises(ValueError, match="not put back with a command"):
        back_argv(FIRECRAWL_LOCAL, cargo, "/u/.cargo/bin/firecrawl-local", "cargo", "0.1.0")
    with pytest.raises(ValueError, match="not updated by Dot"):
        update_argv(OPENCODE, UnknownInstall(kind="unknown", why="brew"), "/p", "npm", "1.19.6")


@pytest.mark.parametrize("program", [CLAUDE_CODE, OPENCODE])
def test_npm_updates_and_rollbacks_only_run_the_named_postinstall(program: Program) -> None:
    assert program.scripts_allowed == ("postinstall",)
    assert "--ignore-scripts" in update_argv(program, NPM, "/p", "npm", "1.0.0")
    assert "--ignore-scripts" in back_argv(program, NPM, "/p", "npm", "1.0.0")
    assert npm_postinstall_argv(program, NPM, "npm") == (
        "npm",
        "--prefix",
        f"{NPM.prefix}/lib/node_modules/{program.package}",
        "--ignore-scripts",
        "--if-present",
        "--workspaces=false",
        "run",
        "postinstall",
    )
    keys: frozenset[str] = frozenset({"preinstall", "postinstall", "prepare", "test"})
    expected: tuple[str, ...] = ("preinstall",) if program == CLAUDE_CODE else ("preinstall", "prepare")
    assert unexpected_install_scripts(program, keys) == expected


def test_a_package_without_an_allowed_install_script_only_installs() -> None:
    plain: Program = OPENCODE.model_copy(update={"scripts_allowed": (), "package": "plain"})
    assert "--ignore-scripts" in update_argv(plain, NPM, "/p", "npm", "1.0.0")
    assert "--ignore-scripts" in back_argv(plain, NPM, "/p", "npm", "1.0.0")
    assert npm_postinstall_argv(plain, NPM, "npm") == ()
    assert unexpected_install_scripts(plain, frozenset({"test"})) == ()
    assert unexpected_install_scripts(plain, frozenset({"postinstall"})) == ("postinstall",)
