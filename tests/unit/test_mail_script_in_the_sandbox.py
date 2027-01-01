"""A script for the Mail app is not started in a run whose processes are in the sandbox (item 4481): macOS turns each of
its commands away since 26.6.2, and a script that catches that ends as one that worked. The run is told of the tool that
reads Mail. No script runs here: ``osascript`` has a stand-in."""

from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import ToolInputError
from dotagent.desktop.remote_hold import RemoteHold
from dotagent.policy.sandbox import UNSANDBOXED, Sandbox
from dotagent.tools import apple
from dotagent.tools.apple import APPLE_SCRIPT_TOOL, build_apple_tool
from dotagent.tools.context import ToolContext
from dotagent.tools.mail_calendar import MAIL_SEARCH_TOOL

_SANDBOXED: Sandbox = Sandbox(commands=("/usr/bin/sandbox-exec",), search=())
_BOTH: frozenset[str] = frozenset({APPLE_SCRIPT_TOOL, MAIL_SEARCH_TOOL})
# As the owner's schedule asked Mail: the script catches the error, so Dot's words for it never come.
_CAUGHT: str = 'try\n tell application "Mail" to get name of every account\non error\n return "no answer"\nend try'


def _ctx(sandbox: Sandbox, tools: frozenset[str], read_mail: bool) -> ToolContext:
    default: AppConfig = load_default_config()
    config: AppConfig = default.model_copy(
        update={"desktop": default.desktop.model_copy(update={"read_mail": read_mail})}
    )
    return cast(
        ToolContext,
        SimpleNamespace(
            runtime=SimpleNamespace(
                desktop=SimpleNamespace(remote_hold=RemoteHold(lambda *_: False)),
                config=config,
                shell_env={},
                protected=(),
                dot_paths=(),
                sandbox=SimpleNamespace(for_run=lambda *_, **__: sandbox),
                approvals=SimpleNamespace(free=False),
            ),
            counted=None,
            run_tools=tools,
            workspace=Path("/nonexistent-workspace"),
            approvals="yolo",
            unattended=True,
        ),
    )


@pytest.mark.parametrize(
    ("script", "sandbox", "tools", "read_mail", "macos", "started"),
    [
        (_CAUGHT, _SANDBOXED, _BOTH, True, "26.6.2", False),
        ('tell application id "com.apple.mail" to get inbox', _SANDBOXED, _BOTH, True, "26.6.2", False),
        (
            'tell application "System Events" to tell process "Mail" to get windows',
            _SANDBOXED,
            _BOTH,
            True,
            "26.6.2",
            False,
        ),
        ('Application("Mail").inbox()', _SANDBOXED, _BOTH, True, "26.6.2", False),
        # Outside the sandbox macOS lets a script command Mail, and a run without the tool is sent to none.
        (_CAUGHT, UNSANDBOXED, _BOTH, True, "26.6.2", True),
        # An early macOS 26 let a sandboxed script command an application, and one after this has not been seen to.
        (_CAUGHT, _SANDBOXED, _BOTH, True, "26.1", True),
        (_CAUGHT, _SANDBOXED, _BOTH, True, "27.0", False),
        (_CAUGHT, _SANDBOXED, frozenset({APPLE_SCRIPT_TOOL}), True, "26.6.2", True),
        (_CAUGHT, _SANDBOXED, _BOTH, False, "26.6.2", True),
        # Mail as a word of a script for another application.
        ('tell application "Finder" to open folder "Mail" of home', _SANDBOXED, _BOTH, True, "26.6.2", True),
    ],
)
async def test_a_script_for_mail_is_not_started_where_macos_turns_it_away(
    monkeypatch: pytest.MonkeyPatch,
    script: str,
    sandbox: Sandbox,
    tools: frozenset[str],
    read_mail: bool,
    macos: str,
    started: bool,
) -> None:
    ran: list[str] = []

    async def osascript(_language: str, source: str, *_: object, **__: object) -> str:
        ran.append(source)
        return "done"

    monkeypatch.setattr(apple, "run_osascript", osascript)
    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setattr("platform.mac_ver", lambda: (macos, ("", "", ""), "arm64"))
    ctx: ToolContext = _ctx(sandbox, tools, read_mail)
    language: str = "JavaScript" if script.startswith("Application") else "AppleScript"
    prepared = await build_apple_tool().prepare({"script": script, "language": language}, ctx)
    if started:
        await prepared.run(ctx)
    else:
        with pytest.raises(ToolInputError, match="mail_search and mail_read take mac as account"):
            await prepared.run(ctx)
    assert ran == ([script] if started else [])
