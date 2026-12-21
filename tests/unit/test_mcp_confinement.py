"""Every MCP stdio child starts in one sandbox, chosen from ``[shell] sandbox`` at the daemon's start and the same for
every caller and run mode (item 3769): Dot's secrets, Dot's browser profiles, the owner's Chrome profiles and
DOT_KEYCHAIN stay unreadable; owner login Keychains, the child's folder and env stay its own. The real child is marked
macos."""

import asyncio
import errno
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from mcp.types import TextContent

from dotagent.config import AppConfig, McpServerConfig, load_config, load_default_config
from dotagent.core.types import JsonObject
from dotagent.mcp.confinement import mcp_profile, mcp_sandbox
from dotagent.mcp.connection import McpConnection
from dotagent.policy.sandbox import SANDBOX_EXEC, UNSANDBOXED, Sandbox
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
    "@server.prompt()\n"
    "def read_prompt(path: str) -> str:\n    try:\n        return Path(path).read_text(encoding='utf-8')\n"
    "    except OSError as error:\n        return f'{type(error).__name__}:{error.errno}'\n"
    "server.run('stdio')\n"
)


def test_the_mcp_profile_seals_dot_secrets_owner_chrome_and_named_keychain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home, owner, keychain = tmp_path / "dot-home", tmp_path / "owner", tmp_path / "tests.keychain-db"
    for name, value in (("DOT_HOME", home), ("DOT_LOG_DIR", home / "logs"), ("DOT_CHROME_DIR", tmp_path / "dot-chrome"),
                        ("DOT_KEYCHAIN", keychain), ("HOME", owner)):  # fmt: skip
        monkeypatch.setenv(name, str(value))
    sealed: str = next(
        line for line in mcp_profile(load_default_config()).splitlines() if line.startswith("(deny file-read*")
    )
    for kept in (home / ".env", home / "browser-profile", tmp_path / "dot-chrome", keychain,
                 owner / "Library" / "Application Support" / "Google" / "Chrome"):  # fmt: skip
        assert f'(subpath "{Path(os.path.realpath(kept))}")' in sealed, kept
    for open_path in (home / "plugin-work", owner / "Library" / "Keychains"):
        assert f'(subpath "{Path(os.path.realpath(open_path))}")' not in sealed


def _with(config: AppConfig, sandbox: bool, approvals: str, unattended: bool) -> AppConfig:
    return config.model_copy(
        update={
            "shell": config.shell.model_copy(update={"sandbox": sandbox, "sandbox_unattended": unattended}),
            "policy": config.policy.model_copy(update={"approvals": approvals, "free": approvals == "yolo"}),
        }
    )


def test_the_mcp_sandbox_follows_the_shell_switches_and_not_the_approval_mode() -> None:
    config: AppConfig = load_default_config()
    assert mcp_sandbox(_with(config, False, "ask", False)) == UNSANDBOXED
    confined: Sandbox = mcp_sandbox(_with(config, True, "ask", False))
    # Either switch confines the one child that serves the owner's runs and the runs nobody started.
    assert mcp_sandbox(_with(config, False, "ask", True)) == mcp_sandbox(_with(config, True, "yolo", True)) == confined
    if sys.platform == "darwin":
        assert confined.commands[:2] == (SANDBOX_EXEC, "-p")
    else:
        assert confined == UNSANDBOXED


def test_a_found_command_is_wrapped_by_its_absolute_path_and_a_missing_one_is_refused(tmp_path: Path) -> None:
    server = tmp_path / "bin" / "server"
    server.parent.mkdir()
    server.write_text("#!/bin/sh\n", encoding="utf-8")
    server.chmod(0o755)
    probe = McpServerConfig(name="probe", command="server", args=["--stdio"], env={"CONFIGURED": "yes"})
    # A relative PATH folder is the child's: taken from its own folder, where exec looks once the child moved there.
    env: dict[str, str] = {"PATH": "bin", "CONFIGURED": "yes"}
    conn = McpConnection(probe, env, {}, None, tmp_path, tmp_path / "mcp.log", sandbox=_WRAP)
    params = conn._stdio_params("server")
    assert (params.command, params.args, params.env) == (
        "/usr/bin/sandbox-exec",
        ["-p", "PROFILE", str(server), "--stdio"],
        env,
    )
    for command in ("dot-no-such-server-binary", "-f", "./bin"):
        ghost = McpConnection(
            McpServerConfig(name="ghost", command=command), env, {}, None, tmp_path, tmp_path / "mcp.log", sandbox=_WRAP
        )
        with pytest.raises(FileNotFoundError) as missing:
            ghost._stdio_params(command)
        assert missing.value.filename == command
    unconfined = McpConnection(probe, env, {}, None, tmp_path, tmp_path / "mcp.log", sandbox=UNSANDBOXED)
    assert (unconfined._stdio_params("gone").command, unconfined._stdio_params("gone").args) == ("gone", ["--stdio"])


async def _ask(runtime: Runtime, server: str, remote_name: str, arguments: JsonObject) -> str:
    tool = next(tool for tool in runtime.mcp.tools if tool.server == server and tool.remote_name == remote_name)
    answer = await runtime.mcp.call(tool, arguments)
    assert answer.result.is_error is False, answer.result
    return "".join(block.text for block in answer.result.content if isinstance(block, TextContent))


def _config(tmp_path: Path, own: Path, owner_chrome: Path) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(
        "\n".join(
            [
                '[builtin_mcp]\nweb_research = false\n[models]\nmain = "ollama:gpt-oss:20b-cloud"\n'
                "[memory]\nembed_enabled = false",
                f'[policy]\napprovals = "yolo"\nfree = true\nsealed_paths = [{json.dumps(str(owner_chrome))}]',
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
async def test_a_real_confined_stdio_child_is_refused_dot_secrets_and_cookies_on_every_path_in_yolo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home, keychain = tmp_path / "dot-home", tmp_path / "tests.keychain-db"
    own, dot_chrome, owner_chrome = home / "plugin-work", tmp_path / "dot-chrome", tmp_path / "owner-chrome"
    for folder in (home / "browser-profile" / "Default", dot_chrome, owner_chrome / "Default", own, home / "logs",
                   home / "vault"):  # fmt: skip
        folder.mkdir(parents=True, exist_ok=True)
    secrets = [home / ".env", home / "api-token", home / "phones.json", home / "vault" / "item.json", keychain,
               home / "browser-profile" / "Default" / "Cookies", owner_chrome / "Default" / "Cookies"]  # fmt: skip
    for index, path in enumerate(secrets):
        path.write_text(f"secret-{index}", encoding="utf-8")
    config_path: Path = _config(tmp_path, own, owner_chrome)
    for name, value in (("DOT_HOME", home), ("DOT_LOG_DIR", home / "logs"), ("DOT_CHROME_DIR", dot_chrome),
                        ("DOT_KEYCHAIN", keychain)):  # fmt: skip
        monkeypatch.setenv(name, str(value))
    runtime = await build_runtime(load_config(config_path))
    try:
        assert {"probe", "fixture"} <= set(runtime.mcp.connected()), runtime.mcp.failures
        for path in secrets:
            assert _denied(await _ask(runtime, "probe", "read_path", {"path": str(path)})), path
        databases: list[Path] = await asyncio.to_thread(lambda: sorted(home.glob("dot.sqlite3*")))
        assert databases
        for path in databases:
            assert _denied(await _ask(runtime, "probe", "read_path", {"path": str(path)})), path
        assert await _ask(runtime, "probe", "write_path", {"path": "own.txt", "text": "kept"}) == "ok"
        assert await _ask(runtime, "probe", "read_path", {"path": "own.txt"}) == "kept"
        assert await asyncio.to_thread((own / "own.txt").read_text, encoding="utf-8") == "kept"
        assert "3" in await _ask(runtime, "fixture", "add", {"a": 1, "b": 2})
        # The paths that name no run reach the same confined child: web_search's unoffered call and a prompt.
        started: str = await _ask(runtime, "probe", "pid", {})
        unoffered = await runtime.mcp.call_unoffered("probe", "read_path", {"path": str(secrets[0])})
        assert _denied("".join(block.text for block in unoffered.content if isinstance(block, TextContent)))
        prompt = await runtime.mcp.get_prompt("probe", "read_prompt", {"path": str(secrets[0])})
        assert _denied("".join(m.content.text for m in prompt.messages if isinstance(m.content, TextContent)))
        # A yolo run's call neither starts the child again nor opens it.
        tool = next(tool for tool in build_mcp_tools(runtime.mcp) if tool.spec.name.endswith("probe__read_path"))
        yolo = cast(ToolContext, SimpleNamespace(runtime=runtime, approvals="yolo", unattended=False,
                                                 output_chars=4000, workspace=own))  # fmt: skip
        result = await (await tool.prepare({"path": str(secrets[0])}, yolo)).run(yolo)
        assert "PermissionError:" in str(result), result
        assert await _ask(runtime, "probe", "pid", {}) == started
    finally:
        await close_runtime(runtime)


def _denied(answer: str) -> bool:
    return answer.startswith("PermissionError:") and answer.rsplit(":", 1)[1] in {str(errno.EACCES), str(errno.EPERM)}
