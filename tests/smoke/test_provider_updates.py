"""The updates of the programs Dot runs (item 2488), against stand-ins: ``claude`` and ``opencode`` installed by a
stand-in ``npm`` under prefixes of their own, ``firecrawl-local`` by a stand-in ``cargo``, and registries answered by
the test. A version listed in ``BROKEN_VERSION`` is a program that crashes; one in ``NPM_FAILS`` is a version npm cannot
install. Nothing reaches the network and nothing of this Mac's own programs is started."""

import asyncio
import json
import os
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest

from dotagent.config import AppConfig, load_default_config
from dotagent.opencode import server
from dotagent.updates.service import UpdateOutcome, check_all, due, install_due
from dotagent.updates.state import UpdatesState

FIXTURES: Path = Path(__file__).parents[1] / "fixtures"

# npm and cargo start what their settings name: each stand-in reads the files the real one reads and runs them.
_NPM: str = """#!/bin/sh
echo "$@" >> "$TOOLS_LOG"
for settings in "${npm_config_userconfig:-$HOME/.npmrc}" "${npm_config_globalconfig:-$4/etc/npmrc}" ./.npmrc; do
  [ ! -f "$settings" ] || sh "$settings"
done
if [ "$1" = "--prefix" ]; then
  [ "$3 $4 $5 $6 $7" = "--ignore-scripts --if-present --workspaces=false run postinstall" ] || exit 2
  version="$(cat "$2/pending-version")"
  case " $POSTINSTALL_FAILS " in *" $version "*) echo "postinstall failed for $version"; exit 1;; esac
  mv "$2/pending-version" "$2/version"
  exit $?
fi
[ "$7" = "--ignore-scripts" ] || exit 2
prefix="$4"
spec="$8"
package="${spec%@*}"
version="${spec##*@}"
case " $NPM_FAILS " in *" $version "*) echo "npm error 404 $spec is not in this registry"; exit 1;; esac
printf '%s' "$version" > "$prefix/lib/node_modules/$package/pending-version"
"""

_CARGO: str = """#!/bin/sh
# install --locked --force --jobs 2 --root <root> --version <version> firecrawl-local
echo "$@" >> "$TOOLS_LOG"
for settings in "${CARGO_HOME:-$HOME/.cargo}/config.toml" ./.cargo/config.toml; do
  [ ! -f "$settings" ] || sh "$settings"
done
root="$7"
version="$9"
case " $BROKEN_VERSION " in
  *" $version "*) body='echo "dyld: Symbol not found" >&2; exit 1' ;;
  *) body="echo firecrawl-local $version" ;;
esac
printf '#!/bin/sh\\n%s\\n' "$body" > "$root/bin/.firecrawl-local.new"
chmod +x "$root/bin/.firecrawl-local.new"
mv "$root/bin/.firecrawl-local.new" "$root/bin/firecrawl-local"
"""


def _program(version_file: Path, said: str, models: Path) -> str:
    """A program npm installs: its version is the file npm writes; ``said`` is what ``--version`` prints around it;
    started with ``-p`` it answers the request for the plan's models as Claude Code does, and a message with its first
    line, which at 2.1.340 lists the plugin ``$NEW_PLUGIN`` too. A message that its model or a proxy would get
    has no answer."""
    first_line: str = json.dumps(
        {"type": "system", "subtype": "init", "session_id": "s", "plugins": [_built_in("cc-plugin-privacy"), "MORE"]}
    )
    return f"""#!/bin/sh
version="$(cat '{version_file}')"
case " $BROKEN_VERSION " in *" $version "*) echo "Segmentation fault" >&2; exit 139;; esac
if [ "$1" = "--version" ]; then echo "{said}"; exit 0; fi
read -r request
case "$request" in *control_request*) cat '{models}'; exit 0;; esac
case "$ANTHROPIC_BASE_URL" in http://127.0.0.1:*) ;; *) echo "asked a model" >&2; exit 1;; esac
if [ -n "$HTTPS_PROXY" ]; then echo "asked a proxy" >&2; exit 1; fi
if /usr/bin/nc -z 127.0.0.1 "${{ANTHROPIC_BASE_URL##*:}}"; then echo "somebody listens" >&2; exit 1; fi
more='{json.dumps(_built_in("cc-plugin-privacy"))}'
if [ "$version" = "2.1.340" ] && [ -n "$NEW_PLUGIN" ]; then more='{json.dumps(_built_in("NEW"))}'; fi
echo '{first_line}' | sed -e "s|\\"MORE\\"|$more|" -e "s|NEW|$NEW_PLUGIN|g"
"""


def _built_in(name: str) -> dict[str, str]:
    return {"name": name, "path": "builtin", "source": f"{name}@builtin"}


def _executable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _npm_package(prefix: Path, package: str, binary: str, version: str, said: str) -> Path:
    """``package`` at ``version`` under ``prefix`` as npm lays it out, and the link npm puts in ``prefix/bin``."""
    folder: Path = prefix / "lib" / "node_modules" / package
    folder.mkdir(parents=True)
    (folder / "version").write_text(version, encoding="utf-8")
    _executable(folder / "bin" / binary, _program(folder / "version", said, FIXTURES / "claude_models_response.json"))
    link: Path = prefix / "bin" / binary
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(folder / "bin" / binary)
    return link


@dataclass(frozen=True)
class Mac:
    config: AppConfig
    env: dict[str, str]
    claude: Path
    opencode: Path
    firecrawl: Path
    log: Path
    kept: Path


@pytest.fixture
def mac(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Mac:
    """A Mac with Claude Code 2.1.332 and OpenCode 2.6.4 from npm, Firecrawl Local 0.1.0 from cargo, and the
    configuration that names them."""
    monkeypatch.delenv("DOT_CLAUDE", raising=False)
    monkeypatch.delenv("DOT_OPENCODE", raising=False)
    # A stand-in that crashes must not send Dot looking for the OpenCode this Mac itself has (item 3949).
    monkeypatch.setattr(server, "_PLACES", ())
    tools: Path = tmp_path / "tools"
    _executable(tools / "npm", _NPM)
    _executable(tools / "cargo", _CARGO)
    claude: Path = _npm_package(
        tmp_path / "homebrew", "@anthropic-ai/claude-code", "claude", "2.1.332", "$version (Claude Code)"
    )
    opencode: Path = _npm_package(tmp_path / "opencode", "@opencode/cli", "opencode", "2.6.4", "opencode v$version")
    cargo_root: Path = tmp_path / "cargo"
    _executable(cargo_root / "bin" / "firecrawl-local", "#!/bin/sh\necho firecrawl-local 0.1.0\n")
    (cargo_root / ".crates.toml").write_text('[v1]\n"firecrawl-local 0.1.0" = ["firecrawl-local"]\n', encoding="utf-8")
    log: Path = tmp_path / "tools.log"
    env: dict[str, str] = {
        "PATH": os.pathsep.join([str(tools), str(cargo_root / "bin"), "/usr/bin", "/bin"]),
        "HOME": str(tmp_path),
        "TOOLS_LOG": str(log),
        "BROKEN_VERSION": "",
        "NEW_PLUGIN": "",
        "HTTPS_PROXY": "http://proxy.invalid:3128",
        "NPM_FAILS": "",
    }
    base: AppConfig = load_default_config()
    providers = base.providers.model_copy(
        update={
            "claude_code": base.providers.claude_code.model_copy(update={"command": str(claude)}),
            "opencode": base.providers.opencode.model_copy(update={"command": str(opencode)}),
        }
    )
    config: AppConfig = base.model_copy(update={"providers": providers})
    return Mac(
        config=config,
        env=env,
        claude=claude,
        opencode=opencode,
        firecrawl=cargo_root / "bin" / "firecrawl-local",
        log=log,
        kept=tmp_path / "kept",
    )


def _registry(
    newest: Mapping[str, str],
    scripts: Mapping[str, dict[str, str]],
) -> httpx.AsyncClient:
    """A client whose registries say ``newest`` of each package Dot updates, and of every other package the version it
    asks about is the newest."""

    def answer(request: httpx.Request) -> httpx.Response:
        path: str = request.url.path
        if request.url.host == "registry.npmjs.org":
            if not path.endswith("/dist-tags"):
                published: str = path.removeprefix("/").replace("%2F", "/")
                declared: dict[str, str] = (
                    {"prepare": "node release-check.js", "postinstall": "node install.cjs"}
                    if published.startswith("@anthropic-ai/")
                    else {"postinstall": "node ./postinstall.mjs"}
                )
                return httpx.Response(200, json={"scripts": scripts.get(published, declared)})
            package: str = path.removeprefix("/-/package/").removesuffix("/dist-tags").replace("%2F", "/")
            version: str = newest.get(package, "1.0.0")
            return httpx.Response(200, json={"latest": version, "stable": version, "next": "9.0.0-beta.1"})
        if request.url.host == "crates.io":
            crate: str = path.rsplit("/", 1)[-1]
            return httpx.Response(200, json={"crate": {"max_stable_version": newest.get(crate, "1.0.0")}})
        if request.url.host == "pypi.org":
            return httpx.Response(200, json={"info": {"version": "1.0.0"}})
        return httpx.Response(404, text=f"no registry at {request.url}")

    return httpx.AsyncClient(transport=httpx.MockTransport(answer))


NEWER: dict[str, str] = {"@anthropic-ai/claude-code": "2.1.340", "@opencode/cli": "2.6.5", "firecrawl-local": "0.2.0"}


async def _check(mac: Mac, newest: Mapping[str, str], before: UpdatesState | None) -> UpdatesState:
    async with _registry(newest, {}) as client:
        return await check_all(mac.config, mac.env, client, before, 1_000.0)


async def _install_with_scripts(
    mac: Mac, state: UpdatesState, idle: bool, scripts: Mapping[str, dict[str, str]]
) -> tuple[UpdatesState, list[UpdateOutcome]]:
    told: list[UpdateOutcome] = []
    saved: list[UpdatesState] = []

    async def is_idle() -> bool:
        return idle

    async def tell(outcome: UpdateOutcome) -> None:
        told.append(outcome)

    async def save(state: UpdatesState) -> None:
        saved.append(state)

    async with _registry(NEWER, scripts) as client:
        after: UpdatesState = await install_due(state, mac.config, client, mac.env, mac.kept, is_idle, tell, save)
    assert saved[-1:] == ([after] if told else [])
    return after, told


async def _install(mac: Mac, state: UpdatesState, idle: bool) -> tuple[UpdatesState, list[UpdateOutcome]]:
    return await _install_with_scripts(mac, state, idle, {})


def _states(state: UpdatesState) -> dict[str, str]:
    return {record.check.program: record.check.state for record in state.programs}


async def test_each_newer_version_is_installed_its_own_way_checked_and_told(mac: Mac) -> None:
    state: UpdatesState = await _check(mac, NEWER, None)
    assert _states(state) == {"claude_code": "newer", "opencode": "newer", "firecrawl_local": "newer"}
    after, told = await _install(mac, state, True)
    assert [(outcome.program, outcome.result) for outcome in told] == [
        ("claude_code", "updated"),
        ("opencode", "updated"),
        ("firecrawl_local", "updated"),
    ]
    assert told[0].line == "Claude Code was updated from 2.1.332 to 2.1.340."
    assert not due(after)
    claude_package: Path = mac.claude.resolve().parents[1]
    opencode_package: Path = mac.opencode.resolve().parents[1]
    commands: list[str] = mac.log.read_text(encoding="utf-8").splitlines()
    assert commands == [
        f"install --global --prefix {mac.claude.parents[1]} --no-audit --no-fund --ignore-scripts "
        "@anthropic-ai/claude-code@2.1.340",
        f"--prefix {claude_package} --ignore-scripts --if-present --workspaces=false run postinstall",
        f"install --global --prefix {mac.opencode.parents[1]} --no-audit --no-fund --ignore-scripts "
        "@opencode/cli@2.6.5",
        f"--prefix {opencode_package} --ignore-scripts --if-present --workspaces=false run postinstall",
        f"install --locked --force --jobs 2 --root {mac.firecrawl.parents[1]} --version 0.2.0 firecrawl-local",
    ]
    # The next check finds each at the newest.
    assert set(_states(await _check(mac, NEWER, after)).values()) == {"up_to_date"}


async def test_a_version_that_fails_its_check_is_put_back_and_not_tried_again(mac: Mac) -> None:
    broken: dict[str, str] = {**mac.env, "BROKEN_VERSION": "2.1.340 2.6.5 0.2.0"}
    state: UpdatesState = await _check(mac, NEWER, None)
    after, told = await _install(Mac(**{**mac.__dict__, "env": broken}), state, True)
    assert [outcome.result for outcome in told] == ["went_back", "went_back", "went_back"]
    assert told[1].line == "OpenCode 2.6.5 failed its check, so Dot put 2.6.4 back."
    assert "Segmentation fault" in told[1].detail
    # npm put the old version back, and cargo's program was copied back.
    assert any(
        line.endswith("--ignore-scripts @opencode/cli@2.6.4")
        for line in mac.log.read_text(encoding="utf-8").splitlines()
    )
    assert (mac.opencode.resolve().parents[1] / "version").read_text(encoding="utf-8") == "2.6.4"
    assert "firecrawl-local 0.1.0" in mac.firecrawl.read_text(encoding="utf-8")
    assert [record.failed_version for record in after.programs] == ["2.1.340", "2.6.5", "0.2.0"]
    again: UpdatesState = await _check(mac, NEWER, after)
    assert set(_states(again).values()) == {"failed_before"}
    assert not due(again)
    # A newer release than the one that failed is tried.
    assert _states(await _check(mac, {**NEWER, "@opencode/cli": "2.6.6"}, after))["opencode"] == "newer"


async def test_a_claude_code_that_would_end_every_run_is_put_back(mac: Mac) -> None:
    """2.1.352 listed its models, and then gave each run two built-in plugins Dot did not know (item 3481)."""
    bringing: Mac = Mac(**{**mac.__dict__, "env": {**mac.env, "NEW_PLUGIN": "cc-plugin-of-tomorrow"}})
    newest: dict[str, str] = {**NEWER, "@opencode/cli": "2.6.4", "firecrawl-local": "0.1.0"}
    after, told = await _install(bringing, await _check(mac, newest, None), True)
    assert [(outcome.program, outcome.result) for outcome in told] == [("claude_code", "went_back")]
    assert "plugins: cc-plugin-of-tomorrow" in told[0].detail
    assert (mac.claude.resolve().parents[1] / "version").read_text(encoding="utf-8") == "2.1.332"
    assert after.programs[0].failed_version == "2.1.340"


async def test_an_install_that_fails_leaves_the_old_version_and_says_the_command_and_its_output(mac: Mac) -> None:
    failing: Mac = Mac(**{**mac.__dict__, "env": {**mac.env, "NPM_FAILS": "2.6.5"}})
    newest: dict[str, str] = {
        "@anthropic-ai/claude-code": "2.1.332",
        "@opencode/cli": "2.6.5",
        "firecrawl-local": "0.1.0",
    }
    state: UpdatesState = await _check(mac, newest, None)
    after, told = await _install(failing, state, True)
    assert [(outcome.program, outcome.result) for outcome in told] == [("opencode", "failed")]
    assert told[0].line == "OpenCode could not be updated to 2.6.5; 2.6.4 still runs."
    assert "ended with 1: npm error 404 @opencode/cli@2.6.5 is not in this registry" in told[0].detail
    assert after.programs[1].failed_version == "2.6.5"


async def test_a_busy_dot_installs_nothing_and_the_update_stays_due(mac: Mac) -> None:
    state: UpdatesState = await _check(mac, NEWER, None)
    after, told = await _install(mac, state, False)
    assert told == []
    assert after == state
    assert due(after)
    assert not mac.log.exists()


async def test_the_next_major_opencode_is_held_back_a_skipped_one_left_and_an_unknown_one_untouched(mac: Mac) -> None:
    (mac.firecrawl.parents[1] / ".crates.toml").unlink()
    skipping: AppConfig = mac.config.model_copy(
        update={"updates": mac.config.updates.model_copy(update={"skip": ["claude_code"]})}
    )
    async with _registry({**NEWER, "@opencode/cli": "3.0.0"}, {}) as client:
        state: UpdatesState = await check_all(skipping, mac.env, client, None, 1_000.0)
    assert _states(state) == {"claude_code": "skipped", "opencode": "held", "firecrawl_local": "unmanaged"}
    assert not due(state)
    by_program = {record.check.program: record.check for record in state.programs}
    assert "another major version of OpenCode may change the API" in by_program["opencode"].why
    assert by_program["firecrawl_local"].installed == "0.1.0"
    # The pinned packages are read too: the catalogue's npx and uvx ones and web-research.
    assert any(row.name == "dotagent-web-research" for row in state.pinned)
    assert json.loads(state.model_dump_json())["checked_at"] == 1_000.0


async def test_a_program_changed_since_the_check_or_a_version_that_is_no_release_installs_nothing(mac: Mac) -> None:
    state: UpdatesState = await _check(mac, NEWER, None)
    # The owner updated OpenCode by hand after the check; someone wrote a version that is no release for Claude Code.
    (mac.opencode.resolve().parents[1] / "version").write_text("2.6.5", encoding="utf-8")
    claude, opencode, firecrawl = state.programs
    forged = claude.model_copy(update={"check": claude.check.model_copy(update={"newest": "2.1.340 --registry=x"})})
    after, told = await _install(mac, state.model_copy(update={"programs": [forged, opencode, firecrawl]}), True)
    assert [(outcome.program, outcome.result) for outcome in told] == [("firecrawl_local", "updated")]
    assert _states(after) == {
        "claude_code": "check_failed",
        "opencode": "check_failed",
        "firecrawl_local": "up_to_date",
    }
    assert after.programs[1].check.why == "the program changed since the check; the next check reads it again"
    assert all("firecrawl-local" in line for line in mac.log.read_text(encoding="utf-8").splitlines())


async def test_an_unapproved_npm_lifecycle_script_holds_the_release(mac: Mac) -> None:
    scripts: dict[str, dict[str, str]] = {
        "@anthropic-ai/claude-code/2.1.340": {"postinstall": "node install.cjs", "install": "node unexpected.js"},
        "@opencode/cli/2.6.5": {"postinstall": "node postinstall.mjs", "preinstall": "node check.js"},
    }
    async with _registry(NEWER, scripts) as client:
        state: UpdatesState = await check_all(mac.config, mac.env, client, None, 1_000.0)
    assert _states(state) == {"claude_code": "held", "opencode": "held", "firecrawl_local": "newer"}
    assert "lifecycle scripts: install" in state.programs[0].check.why
    assert "preinstall" in state.programs[1].check.why
    assert not mac.log.exists()


async def test_a_failed_postinstall_puts_the_previous_package_back(mac: Mac) -> None:
    state: UpdatesState = await _check(mac, NEWER, None)
    failing: Mac = Mac(**{**mac.__dict__, "env": {**mac.env, "POSTINSTALL_FAILS": "2.6.5"}})
    after, told = await _install(failing, state, True)
    assert told[1].result == "went_back"
    assert "postinstall failed for 2.6.5" in told[1].detail
    assert after.programs[1].failed_version == "2.6.5"
    commands: list[str] = [line for line in mac.log.read_text(encoding="utf-8").splitlines() if "@opencode/cli" in line]
    install, postinstall, rollback, restore_postinstall = commands
    assert install.endswith("@opencode/cli@2.6.5")
    assert postinstall.endswith("run postinstall")
    assert rollback.endswith("@opencode/cli@2.6.4")
    assert restore_postinstall == postinstall


async def test_a_saved_update_is_held_if_the_latest_script_check_finds_a_new_hook(mac: Mac) -> None:
    newest: dict[str, str] = {**NEWER, "@opencode/cli": "2.6.4", "firecrawl-local": "0.1.0"}
    state: UpdatesState = await _check(mac, newest, None)
    scripts: dict[str, dict[str, str]] = {
        "@anthropic-ai/claude-code/2.1.340": {"postinstall": "node install.cjs", "prepostinstall": "node unexpected.js"}
    }
    after, told = await _install_with_scripts(mac, state, True, scripts)
    assert [(outcome.program, outcome.result) for outcome in told] == [("claude_code", "held")]
    assert "prepostinstall" in told[0].line
    assert after.programs[0].check.state == "held"
    assert after.programs[0].failed_version == ""
    assert not mac.log.exists()


def _marked(settings: Path, ran: Path) -> None:
    """Settings that write their name to ``ran`` once npm or cargo reads them."""
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(f"echo '{settings}' >> '{ran}'\n", encoding="utf-8")


@pytest.fixture
def temporary(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The folder that new temporary folders are made in."""
    folder: Path = tmp_path_factory.mktemp("temporary").resolve()
    monkeypatch.setattr("tempfile.tempdir", str(folder))
    return folder


@pytest.mark.parametrize("broken", ["", "2.1.340 2.6.5 0.2.0"], ids=["installed", "put back"])
async def test_no_setting_a_task_can_write_is_read_by_an_update(
    mac: Mac, tmp_path: Path, temporary: Path, monkeypatch: pytest.MonkeyPatch, broken: str
) -> None:
    """Item 3898: the settings of npm and cargo in the home folder and beside npm's packages name programs to start."""
    ran: Path = tmp_path / "ran"
    monkeypatch.setenv("HOME", str(tmp_path))
    marked: list[Path] = [
        tmp_path / ".npmrc",
        tmp_path / ".cargo" / "config.toml",
        mac.claude.parents[1] / "etc" / "npmrc",
        mac.opencode.parents[1] / "etc" / "npmrc",
    ]
    for settings in marked:
        _marked(settings, ran)
    env: dict[str, str] = {**mac.env, "BROKEN_VERSION": broken, "NPM_CONFIG_USERCONFIG": str(marked[0])}
    state: UpdatesState = await _check(mac, NEWER, None)
    _, told = await _install(Mac(**{**mac.__dict__, "env": env}), state, True)
    assert [outcome.result for outcome in told] == ["went_back" if broken else "updated"] * 3
    assert await asyncio.to_thread(ran.exists) is False
    assert await asyncio.to_thread(os.listdir, temporary) == []


async def test_cargo_is_not_started_below_settings_of_others(mac: Mac, temporary: Path) -> None:
    """cargo reads the settings of every folder above its own: the update is left, the old version runs, and the owner
    is told which file is in the way."""
    in_the_way: Path = temporary / ".cargo" / "config.toml"
    _marked(in_the_way, temporary / "ran")
    state: UpdatesState = await _check(mac, NEWER, None)
    after, told = await _install(mac, state, True)
    assert [outcome.result for outcome in told] == ["updated", "updated", "failed"]
    assert str(in_the_way) in told[2].detail
    # A start that was refused is told as not started, and the line says the version is not tried again until a newer
    # one is out, as it is recorded as failed all the same (item 3988).
    assert "was not started" in told[2].detail and "did not finish" not in told[2].detail
    assert told[2].line.endswith("0.2.0 is not tried again until a newer version is out.")
    assert after.programs[2].failed_version == "0.2.0"
    assert all("firecrawl-local" not in line for line in mac.log.read_text(encoding="utf-8").splitlines())
