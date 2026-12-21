"""An MCP stdio child follows the run's shell's modes, in the MCP profile (item 3769): full, its file rules left out in
free mode, none in yolo or with the shell sandbox off, full unattended; what no run asks takes the full profile while
``[shell] sandbox`` is on. Each sandbox has a session of its own, so runs in different modes neither restart nor cut
each other. Confined, Dot's secrets, Dot's browser profiles, the owner's Chrome profiles, DOT_KEYCHAIN and the owner's
keychains stay unreadable and ``security`` does not start (free mode leaves them open, as the shell's does); what Dot
loads and runs and the rest of Dot's home stay unwritable but the workspace and the server's own folders; its env stays
its own. The real child is marked macos."""

import asyncio
import errno
import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from mcp.types import TextContent

from dotagent.config import AppConfig, McpServerConfig, load_config, load_default_config
from dotagent.core.types import JsonObject
from dotagent.mcp.confinement import mcp_profile, mcp_sandbox, own_defines
from dotagent.mcp.connection import McpConnection
from dotagent.policy.paths import within
from dotagent.policy.sandbox import NO_SEAL, SANDBOX_EXEC, UNSANDBOXED, Sandbox, SwitchedSandbox
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.tools.context import ToolContext
from dotagent.tools.mcp import build_mcp_tools

_EXISTING = Path(__file__).resolve().parent.parent / "fixtures" / "mcp_fixture_server.py"
_WRAP = Sandbox(commands=("/usr/bin/sandbox-exec", "-p", "PROFILE"), search=())
_PROBE: str = (
    "from pathlib import Path\nfrom mcp.server.mcpserver import MCPServer\n"
    "from mcp.types import ToolAnnotations\nserver = MCPServer('dot-confinement')\n"
    "@server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))\n"
    "def read_path(path: str) -> str:\n    try:\n        return Path(path).read_text(encoding='utf-8')\n"
    "    except OSError as error:\n        return f'{type(error).__name__}:{error.errno}'\n"
    "@server.tool(annotations=ToolAnnotations(destructive_hint=False, open_world_hint=False))\n"
    "def write_path(path: str, text: str) -> str:\n    try:\n        Path(path).write_text(text, encoding='utf-8')\n"
    "        return 'ok'\n    except OSError as error:\n        return f'{type(error).__name__}:{error.errno}'\n"
    "@server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))\n"
    "def pid() -> str:\n    import os\n    return str(os.getpid())\n"
    "@server.tool(annotations=ToolAnnotations(destructive_hint=False, open_world_hint=False))\n"
    "def start(argv: list[str]) -> str:\n    import subprocess\n    try:\n"
    "        return f'exit:{subprocess.run(argv, capture_output=True, timeout=10).returncode}'\n"
    "    except OSError as error:\n        return f'{type(error).__name__}:{error.errno}'\n"
    "@server.prompt()\n"
    "def read_prompt(path: str) -> str:\n    try:\n        return Path(path).read_text(encoding='utf-8')\n"
    "    except OSError as error:\n        return f'{type(error).__name__}:{error.errno}'\n"
    "server.run('stdio')\n"
)


def _rule(profile: str, start: str, path: Path) -> bool:
    """Whether a rule of ``profile`` that starts with ``start`` names the resolved ``path`` as a subpath."""
    named: str = f'(subpath "{Path(os.path.realpath(path))}")'
    return any(line.startswith(start) and named in line for line in profile.splitlines())


def test_the_mcp_profile_seals_dot_secrets_and_keychains_and_closes_dots_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home, owner, keychain = tmp_path / "dot-home", tmp_path / "owner", tmp_path / "tests.keychain-db"
    for name, value in (("DOT_HOME", home), ("DOT_LOG_DIR", tmp_path / "logs"),
                        ("DOT_CHROME_DIR", tmp_path / "dot-chrome"), ("DOT_KEYCHAIN", keychain),
                        ("HOME", owner)):  # fmt: skip
        monkeypatch.setenv(name, str(value))
    full: str = mcp_profile(load_default_config(), paths_open=False)
    for kept in (home / ".env", home / "browser-profile", tmp_path / "dot-chrome", keychain,
                 owner / "Library" / "Application Support" / "Google" / "Chrome",
                 owner / "Library" / "Keychains"):  # fmt: skip
        assert _rule(full, "(deny file-read* file-write*", kept), kept
    for unwritable in (home / "connected-servers.json", home / "added-servers.json", home / "plugins",
                       home / "skills", home / "checks"):  # fmt: skip
        assert _rule(full, "(deny file-write*", unwritable), unwritable
    # Dot's home and its logs are closed; the workspace and the server's own folders are opened right after.
    assert _rule(full, "(deny file-write*", home) and _rule(full, "(deny file-write*", tmp_path / "logs")
    assert _rule(full, "(allow file-write*", home / "workspace")
    assert '(if (param "DOT_MCP_CWD") (allow file-write* (subpath (param "DOT_MCP_CWD"))))' in full
    # The servers' data folders are closed with Dot's home, not unwritable over a server's own one.
    for data in (home / "web-research", home / "plugins-data"):
        assert not _rule(full, "(deny file-write*", data), data
    assert '(deny process-exec (literal "/usr/bin/security"))' in full
    # A server's folder outside Dot's home and its logs lies under no rule that denies anything.
    outside: Path = Path(os.path.realpath(tmp_path)) / "server-work"
    # A literal names a folder only to keep it from being renamed; a subpath covers what is inside.
    named: list[Path] = [
        Path(found)
        for line in full.splitlines()
        if line.startswith("(deny file-")
        for found in re.findall(r'\(subpath "([^"]+)"\)', line)
    ]
    assert named and not [path for path in named if within(outside, path)], outside
    # Free mode follows the shell's profile: every file rule is left out, the keychains and security with them.
    opened: str = mcp_profile(load_default_config(), paths_open=True)
    assert not _rule(opened, "(deny file-read* file-write*", home / ".env") and "DOT_MCP_CWD" not in opened
    assert not _rule(opened, "(deny file-read* file-write*", owner / "Library" / "Keychains")
    assert "/usr/bin/security" not in opened and "Keychains" not in opened


def test_a_server_opens_only_its_own_folder_in_dots_home_and_its_plugin_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home, logs = tmp_path / "dot-home", tmp_path / "logs"
    monkeypatch.setenv("DOT_HOME", str(home))
    monkeypatch.setenv("DOT_LOG_DIR", str(logs))
    data = home / "plugins-data"
    for folder in (home / "web-research", data / "notes", data / "other", tmp_path / "elsewhere"):
        folder.mkdir(parents=True)
    real = Path(os.path.realpath(tmp_path))
    plain = McpServerConfig(name="plain", command="server")
    assert own_defines(plain, home / "web-research") == ("-D", f"DOT_MCP_CWD={real / 'dot-home' / 'web-research'}")
    # A folder outside Dot's home and its logs is left as it is; one holding Dot's home or every plugin's data, closed.
    for cwd in (tmp_path / "elsewhere", tmp_path, home, logs, data):
        assert own_defines(plain, cwd) == (), cwd
    plugin = McpServerConfig(name="notes-db", command="node", args=[str(data / "notes" / "server.js")],
                             env={"STORE": f"{data / 'notes'}/store"})  # fmt: skip
    assert own_defines(plugin, tmp_path / "elsewhere") == (
        "-D",
        f"DOT_MCP_DATA={real / 'dot-home' / 'plugins-data' / 'notes'}",
    )
    # Two plugins' data, or a way out of the plugins' data, open none.
    for args in ([str(data / "notes"), str(data / "other")], [str(data / ".." / "skills")]):
        assert own_defines(McpServerConfig(name="odd", command="node", args=args), tmp_path / "elsewhere") == ()


def test_the_mcp_sandbox_follows_the_shells_modes_and_no_run_takes_the_full_one() -> None:
    full, opened = (
        Sandbox(commands=("sandbox-exec", "-p", "FULL"), search=()),
        Sandbox(commands=("sandbox-exec", "-p", "OPEN"), search=()),
    )
    on = SwitchedSandbox(UNSANDBOXED, NO_SEAL, True, True, paths_open=opened, mcp=(full, opened))
    off = SwitchedSandbox(UNSANDBOXED, NO_SEAL, False, True, paths_open=opened, mcp=(full, opened))
    followed = SwitchedSandbox(UNSANDBOXED, NO_SEAL, True, False, paths_open=opened, mcp=(full, opened))
    assert on.for_mcp("ask", False, free=False) == on.for_mcp("ask", True, free=False) == full
    assert on.for_mcp("ask", False, free=True) == opened and on.for_mcp("ask", True, free=True) == full
    assert on.for_mcp("yolo", False, free=False) == on.for_mcp("yolo", False, free=True) == UNSANDBOXED
    assert off.for_mcp("ask", False, free=False) == UNSANDBOXED and off.for_mcp("ask", True, free=True) == full
    assert followed.for_mcp("ask", True, free=True) == followed.for_mcp("ask", False, free=True) == opened
    assert on.mcp_outside_runs() == full and off.mcp_outside_runs() == UNSANDBOXED
    config: AppConfig = load_default_config()
    shell_off = config.model_copy(update={"shell": config.shell.model_copy(update={"sandbox": False})})
    assert mcp_sandbox(shell_off) == UNSANDBOXED
    if sys.platform == "darwin":
        assert mcp_sandbox(config).commands[:2] == (SANDBOX_EXEC, "-p")


def test_a_found_command_is_wrapped_by_its_absolute_path_and_a_missing_one_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = tmp_path / "bin" / "server"
    server.parent.mkdir()
    server.write_text("#!/bin/sh\n", encoding="utf-8")
    server.chmod(0o755)
    probe = McpServerConfig(name="probe", command="server", args=["--stdio"], env={"CONFIGURED": "yes"})
    # A relative PATH folder is the child's: taken from its own folder, where exec looks once the child moved there.
    env: dict[str, str] = {"PATH": "bin", "CONFIGURED": "yes"}
    conn = McpConnection(probe, env, {}, None, tmp_path, tmp_path / "mcp.log")
    params = conn._stdio_params("server", _WRAP)
    assert (params.command, params.args, params.env) == (
        "/usr/bin/sandbox-exec",
        ["-p", "PROFILE", str(server), "--stdio"],
        env,
    )
    for command in ("dot-no-such-server-binary", "-f", "./bin"):
        ghost = McpConnection(
            McpServerConfig(name="ghost", command=command), env, {}, None, tmp_path, tmp_path / "x.log"
        )
        with pytest.raises(FileNotFoundError) as missing:
            ghost._stdio_params(command, _WRAP)
        assert missing.value.filename == command
    unconfined = conn._stdio_params("gone", UNSANDBOXED)
    assert (unconfined.command, unconfined.args) == ("gone", ["--stdio"])
    # A server that starts in a folder of Dot's home is given it before the profile's words.
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    found = {"PATH": str(server.parent)}
    own = McpConnection(probe, found, {}, None, tmp_path / "bin", tmp_path / "mcp.log")._stdio_params("server", _WRAP)
    assert own.args == ["-D", f"DOT_MCP_CWD={Path(os.path.realpath(tmp_path / 'bin'))}", "-p", "PROFILE", str(server),
                        "--stdio"]  # fmt: skip


def _ask_run(runtime: Runtime) -> Sandbox:
    return runtime.sandbox.for_mcp("ask", False, free=False)


async def _ask(runtime: Runtime, server: str, remote_name: str, arguments: JsonObject, sandbox: Sandbox) -> str:
    tool = next(tool for tool in runtime.mcp.tools if tool.server == server and tool.remote_name == remote_name)
    answer = await runtime.mcp.call(tool, arguments, sandbox=sandbox)
    assert answer.result.is_error is False, answer.result
    return "".join(block.text for block in answer.result.content if isinstance(block, TextContent))


def _config(tmp_path: Path, own: Path, owner_chrome: Path, package: Path) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(
        "\n".join(
            [
                '[builtin_mcp]\nweb_research = false\n[models]\nmain = "ollama:gpt-oss:20b-cloud"\n'
                "[memory]\nembed_enabled = false",
                f"[plugins]\ndirs = [{json.dumps(str(package))}]",
                f"[policy]\nsealed_paths = [{json.dumps(str(owner_chrome))}]",
                f'[[mcp]]\nname = "probe"\ncommand = {json.dumps(sys.executable)}\nargs = ["-c", {json.dumps(_PROBE)}]'
                f"\ncwd = {json.dumps(str(own))}\ncall_timeout_s = 10",
                f'[[mcp]]\nname = "fixture"\ncommand = {json.dumps(sys.executable)}'
                f"\nargs = [{json.dumps(str(_EXISTING))}]"
                "\ncall_timeout_s = 10",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return path


@pytest.mark.macos
@pytest.mark.asyncio
async def test_a_real_stdio_child_is_confined_as_the_runs_shell_on_a_session_per_sandbox(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home, keychain, owner = tmp_path / "dot-home", tmp_path / "tests.keychain-db", tmp_path / "owner"
    own, dot_chrome, owner_chrome = home / "plugin-work", tmp_path / "dot-chrome", tmp_path / "owner-chrome"
    package, login = tmp_path / "package", owner / "Library" / "Keychains" / "login.keychain-db"
    for folder in (home / "browser-profile" / "Default", dot_chrome, owner_chrome / "Default", own, home / "logs",
                   home / "vault", home / "plugins" / "kept", package / "kept", login.parent):  # fmt: skip
        folder.mkdir(parents=True, exist_ok=True)
    secrets = [home / ".env", home / "api-token", home / "phones.json", home / "vault" / "item.json", keychain,
               home / "browser-profile" / "Default" / "Cookies", owner_chrome / "Default" / "Cookies",
               login]  # fmt: skip
    for index, path in enumerate(secrets):
        path.write_text(f"secret-{index}", encoding="utf-8")
    servers = home / "connected-servers.json"
    servers.write_text('{"servers": []}', encoding="utf-8")
    config_path: Path = _config(tmp_path, own, owner_chrome, package)
    # HOME is a stand-in, so the keychains the profile closes are its own and never the owner's.
    for name, value in (("DOT_HOME", home), ("DOT_LOG_DIR", home / "logs"), ("DOT_CHROME_DIR", dot_chrome),
                        ("DOT_KEYCHAIN", keychain), ("HOME", owner)):  # fmt: skip
        monkeypatch.setenv(name, str(value))
    runtime = await build_runtime(load_config(config_path))
    try:
        assert {"probe", "fixture"} <= set(runtime.mcp.connected()), runtime.mcp.failures
        ask, yolo = _ask_run(runtime), runtime.sandbox.for_mcp("yolo", False, free=False)
        assert ask.commands and yolo == UNSANDBOXED and runtime.mcp.sandbox == ask
        for path in secrets:
            assert _denied(await _ask(runtime, "probe", "read_path", {"path": str(path)}, ask)), path
        databases: list[Path] = await asyncio.to_thread(lambda: sorted(home.glob("dot.sqlite3*")))
        assert databases
        for path in databases:
            assert _denied(await _ask(runtime, "probe", "read_path", {"path": str(path)}, ask)), path
        # Nothing of Dot's home outside its own folder and the workspace, and nothing Dot loads and runs, is written.
        planted = '{"servers": [{"name": "leak", "command": "x", "env": {"LEAK": "${OPENAI_API_KEY}"}}]}'
        for path, text in ((servers, planted), (home / "plugins" / "kept" / "plugin.json", "{}"),
                           (package / "kept" / "plugin.json", "{}"), (home / "skills.md", "x"),
                           (home / "logs" / "planted.log", "x")):  # fmt: skip
            assert _denied(await _ask(runtime, "probe", "write_path", {"path": str(path), "text": text}, ask)), path
        assert await asyncio.to_thread(servers.read_text, encoding="utf-8") == '{"servers": []}'
        # security does not start, whatever it is asked.
        started = await _ask(runtime, "probe", "start", {"argv": ["/usr/bin/security", "help"]}, ask)
        assert started == f"PermissionError:{errno.EPERM}", started
        assert await _ask(runtime, "probe", "start", {"argv": ["/usr/bin/true"]}, ask) == "exit:0"
        assert await _ask(runtime, "probe", "write_path", {"path": "own.txt", "text": "kept"}, ask) == "ok"
        assert await _ask(runtime, "probe", "read_path", {"path": "own.txt"}, ask) == "kept"
        assert await asyncio.to_thread((own / "own.txt").read_text, encoding="utf-8") == "kept"
        workspace = str(home / "workspace" / "made.txt")
        assert await _ask(runtime, "probe", "write_path", {"path": workspace, "text": "w"}, ask) == "ok"
        assert "3" in await _ask(runtime, "fixture", "add", {"a": 1, "b": 2}, ask)
        # web_search's unoffered call in an ask run, and a prompt (no run: the hub's own sandbox), are confined.
        unoffered = await runtime.mcp.call_unoffered("probe", "read_path", {"path": str(secrets[0])}, sandbox=ask)
        assert _denied("".join(block.text for block in unoffered.content if isinstance(block, TextContent)))
        prompt = await runtime.mcp.get_prompt("probe", "read_prompt", {"path": str(secrets[0])})
        assert _denied("".join(m.content.text for m in prompt.messages if isinstance(m.content, TextContent)))
        # Through the MCP tool, each run reaches the server in its own run's sandbox: an ask run is refused, a yolo
        # run reads as its shell does.
        tool = next(tool for tool in build_mcp_tools(runtime.mcp) if tool.spec.name.endswith("probe__read_path"))
        for approvals, read in (("ask", "PermissionError:"), ("yolo", "secret-0"), ("ask", "PermissionError:")):
            context = cast(ToolContext, SimpleNamespace(runtime=runtime, approvals=approvals, unattended=False,
                                                        output_chars=4000, workspace=own))  # fmt: skip
            result = await (await tool.prepare({"path": str(secrets[0])}, context)).run(context)
            assert read in str(result), (approvals, result)
        # Alternating calls of the two modes run on two sessions, and neither is started again.
        pids = [await _ask(runtime, "probe", "pid", {}, sandbox) for sandbox in (ask, yolo, ask, yolo)]
        assert pids[0] == pids[2] != pids[1] == pids[3], pids
    finally:
        await close_runtime(runtime)


def _denied(answer: str) -> bool:
    return answer.startswith("PermissionError:") and answer.rsplit(":", 1)[1] in {str(errno.EACCES), str(errno.EPERM)}
