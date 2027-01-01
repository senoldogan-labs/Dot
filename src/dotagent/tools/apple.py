"""AppleScript and JavaScript for Automation: drive the applications that can be scripted, far faster than their
windows."""

import asyncio
import functools
import platform
import re
import secrets
from collections.abc import Awaitable, Mapping
from pathlib import Path
from typing import Literal

from pydantic import Field

from dotagent.core.errors import ToolInputError
from dotagent.core.text import truncate_middle
from dotagent.desktop.render import fence_screen
from dotagent.desktop.safety import is_secrets_app
from dotagent.desktop.script import ScriptLanguage, run_osascript
from dotagent.help.apps import APP_ROOTS, app_identities
from dotagent.policy.shell import ShellAssessment, assess_applescript, script_reaches_shell
from dotagent.policy.types import ActionInfo, ActionKind, Flag, Risk
from dotagent.tools.base import ACTING_MODES, RegisteredTool, ToolArgs, ToolResult, make_live_tool, mark_untrusted, ok
from dotagent.tools.context import ToolContext, run_sandbox
from dotagent.tools.desktop_hold import planned_input
from dotagent.tools.mail_calendar import MAC_ACCOUNT, MAIL_READ_TOOL, MAIL_SEARCH_TOOL, reads_mail_app
from dotagent.tools.shell import refuse_long_line

APPLE_SCRIPT_TOOL: str = "apple_script"
_NONCE_BYTES: int = 8
_PREVIEW_CHARS: int = 200
_TIMEOUT_S: float = 120.0
# The longest a run may give its script: below the tool's own timeout, so that the script's own timeout is the one that
# ends it, killed and explained, with time left to look at the windows of its targets.
MAX_SCRIPT_TIMEOUT_S: int = 110
# Every string of a script, in the quotes of AppleScript or JavaScript: an application, a bundle id or a process of
# System Events is named in one.
_STRING: re.Pattern[str] = re.compile(r""""((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'|`((?:[^`\\]|\\.)*)`""")
# One JavaScript string literal whole, with no expression in it: quoted, or a template literal with no ``${``.
_ONE_LITERAL: str = r"""(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|`(?:[^`\\$]|\\.|\$(?!\{))*`)"""
# A target a script computes as it runs (a variable, the frontmost application), not named in quotes. In JavaScript,
# ``Application(``, ``processes.byName(`` and ``processes[`` (``applicationProcesses`` too) whose argument is anything
# but one literal whole (item 2531: ``"1Pass" + "word"``, ``.concat(``, ``.join(``) are computed too.
_COMPUTED_TARGET: re.Pattern[str] = re.compile(
    r"""\btell\s+(?:(?:application\s+)?process|application|app)\s+(?!id\b)(?!process\b)(?=[^"'\s])"""
    r"""|\b(?:application|app|process)\s+id\s+(?=[^"'\s])|\btell\s+\("""
    r"""|\bfrontmost\s+application\b|\bwhose\s+frontmost\b|\bfrontmost\s*:\s*true\b"""
    rf"""|\bApplication\s*\((?!\s*{_ONE_LITERAL}\s*\))"""
    rf"""|\b(?:application)?processes\s*(?:\.byName\s*\((?!\s*{_ONE_LITERAL}\s*\))|\[(?!\s*{_ONE_LITERAL}\s*\]))""",
    re.IGNORECASE,
)
# An escape in a string literal, as JavaScript reads it (AppleScript's own, ``\\"``, ``\\\\``, ``\\n``, read the same):
# ``\\xHH``, ``\\uHHHH``, ``\\u{H...}``, an octal one, a line continuation, or any other character escaped.
_LITERAL_ESCAPE: re.Pattern[str] = re.compile(
    r"\\(?:x([0-9a-fA-F]{2})|u([0-9a-fA-F]{4})|u\{([0-9a-fA-F]{1,6})\}|([0-7]{1,3})|(\r\n|[\s\S]))"
)
# What stands between two strings a script joins into one (item 2531): AppleScript's ``&``, JavaScript's ``+``,
# ``.concat(`` and an array's ``,`` with its ``.join(``, and the brackets and spaces around them.
_JOINS: re.Pattern[str] = re.compile(r"(?:[\s+&,()\[\].]|concat|join)*", re.IGNORECASE)
# The most strings read joined into one name: a name in more parts than this is not read, and a long list of strings
# (a table, a record) costs a bounded number of joins for each string.
_JOINED_MAX: int = 8
_SINGLE_ESCAPES: dict[str, str] = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v"}
# An application a script names as its target: `tell application "Notes"`, `app "Mail"`, a process of System Events
# (`process "Safari"`), or `Application("Numbers")` in JavaScript.
_NAMED_APP: re.Pattern[str] = re.compile(
    r"""\b(?:application|app|process)\s+"((?:[^"\\]|\\.)+)"|\bApplication\s*\(\s*(["'`])((?:(?!\2).)+)\2\s*\)""",
    re.IGNORECASE,
)
# The Mail app as a script's target, by its name or its bundle id, or as a process of System Events.
_MAIL_TARGET: re.Pattern[str] = re.compile(
    r"""\b(?:application|app|process)\s+(?:id\s+)?"(?:Mail|com\.apple\.mail)\""""
    r"""|\bApplication\s*\(\s*(["'`])(?:Mail|com\.apple\.mail)\1\s*\)""",
    re.IGNORECASE,
)
# The macOS that turns away every command a sandboxed process gives an application (measured, item 4462); an early 26
# let them pass.
_TURNS_AWAY_SINCE: tuple[int, ...] = (26, 6, 2)
_MAIL_IS_READ: str = (
    "not run: this run's scripts are in the sandbox, and this macOS turns away whatever one there tells the Mail app, "
    f"also where the script catches the error. {MAIL_SEARCH_TOOL} and {MAIL_READ_TOOL} take {MAC_ACCOUNT} as account "
    "and read the Mail app with every account in it, open or not. They change nothing there: that goes by Mail's window"
)
# The application scripts reach the others through; it is no application a run works in.
_SYSTEM_EVENTS: str = "system events"
# What System Events posts to the Mac's own input: keys and clicks, in AppleScript (`keystroke "v"`, `key code 36`,
# `key down command`, `click at {10, 20}`, `click button 1`) and in JavaScript (`.keystroke(`, `.keyCode(`, `.click(`).
_POSTED_INPUT: re.Pattern[str] = re.compile(
    r"\b(?:keystroke|key\s+code|keycode|key\s+(?:down|up)|keydown|keyup|click)\b", re.IGNORECASE
)


class AppleScriptArgs(ToolArgs):
    script: str = Field(min_length=1, description="The script source.")
    language: Literal["AppleScript", "JavaScript"] = Field(
        default="AppleScript", description="AppleScript, or JavaScript for Automation (JXA)."
    )
    timeout_s: int | None = Field(
        default=None,
        ge=1,
        le=MAX_SCRIPT_TIMEOUT_S,
        description=(
            f"Seconds before osascript is killed (at most {MAX_SCRIPT_TIMEOUT_S}; default the configured "
            "[desktop] osascript_timeout_s). Give more to a script that starts an application or opens and changes a "
            "large document."
        ),
    )


def _changed_at(folder: Path) -> int:
    try:
        return folder.stat().st_mtime_ns
    except FileNotFoundError:
        return 0


@functools.lru_cache(maxsize=1)
def _identities_as_of(folders: tuple[tuple[Path, int], ...]) -> Mapping[str, frozenset[str]]:
    """:func:`dotagent.help.apps.app_identities` of ``folders``, each with the time it last changed: read again once
    one changed, as it does when an application is added, removed or renamed in it."""
    return app_identities(tuple(folder for folder, _ in folders))


def installed_identities() -> Mapping[str, frozenset[str]]:
    """The bundle ids of this Mac's applications by the names a script may call them by. The first call reads every
    application's Info.plist (a tenth of a second on a Mac with a few hundred), so it is called off the event loop."""
    return _identities_as_of(tuple((folder, _changed_at(folder)) for folder in APP_ROOTS))


def unescaped(literal: str) -> str:
    """The text of a string literal's inside (``literal``) once its escapes are read, as JavaScript reads them: what
    ``Application("\\u0031Password")`` names (item 2531). A code past Unicode's last is left as written."""

    def letter(found: re.Match[str]) -> str:
        hexadecimal: str | None = found.group(1) or found.group(2) or found.group(3)
        if hexadecimal is not None:
            code: int = int(hexadecimal, 16)
            return chr(code) if code <= 0x10FFFF else found.group(0)
        if found.group(4) is not None:
            return chr(int(found.group(4), 8))
        escaped: str = found.group(5)
        if escaped in ("\n", "\r", "\r\n", "\u2028", "\u2029"):
            return ""
        return _SINGLE_ESCAPES.get(escaped, escaped)

    return _LITERAL_ESCAPE.sub(letter, literal)


def _names(script: str) -> list[str]:
    """Every name ``script`` spells in its strings (item 2531): each string as written and as its escapes make it, and
    the strings it joins into one (``"1Pass" + "word"``, ``"1Pass" & "word"``, ``"1Pass".concat("word")``,
    ``["1Pass", "word"].join("")``), joined as their escapes make them: every run of up to :data:`_JOINED_MAX` of
    them. Strings with anything else between them (a property, a call) are not joined."""
    names: list[str] = []
    run: list[str] = []
    end: int | None = None
    for match in _STRING.finditer(script):
        written: str = next(group for group in match.groups() if group is not None)
        names.extend(dict.fromkeys((written, unescaped(written))))
        if end is not None and _JOINS.fullmatch(script, end, match.start()) is None:
            run = []
        run = [*run[-(_JOINED_MAX - 1) :], unescaped(written)]
        # Every join that ends at this string, from each string before it in the run: a name may follow another
        # string the script joins it to (``{"Finder", "Pass" & "words"}``).
        names.extend("".join(run[start:]) for start in range(len(run) - 1))
        end = match.end()
    return names


def secrets_reason(script: str, identities: Mapping[str, frozenset[str]]) -> str | None:
    """Why ``script`` may drive an application that holds passwords or keys, or None: one named in any of its strings
    or in strings it joins (:func:`_names`), as an application of this Mac known by its bundle id (``identities``,
    :func:`installed_identities`, so a password manager under another name is one too), as a bundle id, or as a
    process of System Events or by the name of a password manager, however the script spells its target; or a target
    it computes, which could be one (the code review's Y10). A name the script builds from anything but its strings (a
    variable a ``whose`` filter compares, character codes) is not read."""
    for text in _names(script):
        known: frozenset[str] = identities.get(text.strip().casefold(), frozenset())
        if is_secrets_app(text, text) or any(is_secrets_app(text, bundle) for bundle in known):
            return f"it names {truncate_middle(text, _PREVIEW_CHARS)!r}, which holds passwords or keys"
    if _COMPUTED_TARGET.search(script) is not None:
        return (
            "it computes the application it drives, which could hold passwords or keys; name the application in quotes"
        )
    return None


def script_apps(script: str) -> tuple[str, ...]:
    """The applications ``script`` names as its targets, each once in the order it names them, System Events left out
    (item 305: the applications a run drives with a script are held as those it drives with its clicks)."""
    kept: dict[str, str] = {}
    for match in _NAMED_APP.finditer(script):
        name: str = (match.group(1) or match.group(3)).strip()
        if name and name.casefold() != _SYSTEM_EVENTS:
            kept.setdefault(name.casefold(), name)
    return tuple(kept.values())


def posts_input(script: str) -> bool:
    """Whether ``script`` may post keys or clicks to the Mac: it speaks to System Events and asks it for a
    ``keystroke``, a ``key code``, a ``key down`` or ``key up``, or a ``click``, which go through the same clock of the
    last input as the owner's own (item 2221). A script that only reads through System Events posts nothing: its span,
    taken as Dot's own, would hide the owner's touch meanwhile. The words inside a string (`display dialog "click OK"`)
    are no command."""
    return _SYSTEM_EVENTS in script.casefold() and _POSTED_INPUT.search(_STRING.sub('""', script)) is not None


def script_timeout_s(asked: int | None, configured: float) -> float:
    """The seconds a script runs before it is killed: those the run ``asked`` for, or the ``configured`` ones, never
    past :data:`MAX_SCRIPT_TIMEOUT_S` (item 1180: Word, started, opening a document and updating its table of
    contents, took longer than the 30 s every script had)."""
    return min(float(asked) if asked is not None else configured, float(MAX_SCRIPT_TIMEOUT_S))


def _macos() -> tuple[int, ...]:
    """This Mac's version of macOS, as numbers; empty elsewhere."""
    return tuple(int(part) for part in platform.mac_ver()[0].split(".") if part.isdigit())


def _reads_mail_itself(ctx: ToolContext) -> bool:
    """Whether the run has the tool that reads the Mail app from Dot's own process (item 4462)."""
    offered: bool = ctx.run_tools is None or MAIL_SEARCH_TOOL in ctx.run_tools
    return offered and reads_mail_app(ctx.runtime.config)


def _classify(args: AppleScriptArgs, ctx: ToolContext, identities: Mapping[str, frozenset[str]]) -> ActionInfo:
    # The shell guard reads the script's shell lines: outside yolo and free mode one longer than it reads in time is
    # refused unread, as a command line is (item 2648).
    refuse_long_line(args.script, ctx)
    assessment: ShellAssessment = assess_applescript(
        args.script, args.language, ctx.workspace, ctx.workspace, ctx.runtime.protected, ctx.runtime.dot_paths
    )
    risk: Risk = assessment.risk
    flags: tuple[Flag, ...] = assessment.flags
    reasons: tuple[str, ...] = assessment.reasons
    secrets: str | None = secrets_reason(args.script, identities)
    if secrets is not None:
        risk = "high"
        flags = tuple(dict.fromkeys((*flags, "secret_access")))
        reasons = (*reasons, secrets)
    kind: ActionKind = "shell" if script_reaches_shell(args.script) else "app_control"
    preview: str = truncate_middle(" ".join(args.script.split()), _PREVIEW_CHARS)
    return ActionInfo(
        tool=APPLE_SCRIPT_TOOL,
        kind=kind,
        risk=risk,
        summary=f"Run {args.language}: {preview} ({'; '.join(reasons)})",
        target=args.script,
        flags=flags,
        changes=assessment.changes,
        carried=assessment.carried,
    )


def build_apple_tool() -> RegisteredTool:
    async def classify(args: AppleScriptArgs, ctx: ToolContext) -> ActionInfo:
        identities: Mapping[str, frozenset[str]] = await asyncio.to_thread(installed_identities)
        # Beside the loop, as a command line is judged (item 4211): a script's shell lines can take as long to read.
        return await asyncio.to_thread(_classify, args, ctx, identities)

    async def run(args: AppleScriptArgs, ctx: ToolContext) -> ToolResult:
        language: ScriptLanguage = args.language
        confinement: tuple[str, ...] = run_sandbox(ctx).commands
        turned_away: bool = bool(confinement) and _macos() >= _TURNS_AWAY_SINCE
        if turned_away and _MAIL_TARGET.search(args.script) is not None and _reads_mail_itself(ctx):
            raise ToolInputError(_MAIL_IS_READ, {})
        timeout_s: float = script_timeout_s(args.timeout_s, ctx.runtime.config.desktop.osascript_timeout_s)
        # The environment a run's commands have, without the variables that look like secrets: what the script starts
        # (`do shell script`) would otherwise print the owner's exported keys (items 555 and 1293).
        running: Awaitable[str] = run_osascript(
            language,
            args.script,
            (),
            confinement,
            timeout_s,
            ctx.runtime.shell_env,
            script_apps(args.script),
            owner_hold=ctx.runtime.desktop.remote_hold,
        )
        # Keys or clicks the script sends are Dot's, not the owner's return to the Mac (item 2221): a desktop step
        # after it would otherwise wait for the owner to step away from input that was Dot's own.
        result: str = await (ctx.runtime.desktop.own_input(running) if posts_input(args.script) else running)
        header: str = f"Script result · {len(result)} characters"
        body: str = result if result else "(the script returned nothing)"
        return mark_untrusted(
            ok("\n".join((header, fence_screen("script result", body, secrets.token_hex(_NONCE_BYTES)))))
        )

    tool = make_live_tool(
        name=APPLE_SCRIPT_TOOL,
        description=(
            "Run AppleScript or JXA via osascript and return its text. More reliable than UI automation for scriptable "
            "apps (Finder, Mail, Calendar, Notes, Messages, System Events, Office); find_help or `sdef <app>` "
            "shows dictionaries. JavaScript sent into a browser's page is refused in every mode: the tools for pages "
            "work there, or desktop_act. First use may ask macOS for Automation permission; pass timeout_s (max "
            f"{MAX_SCRIPT_TIMEOUT_S}) for slow scripts. A timed-out script may still run in its app; check before "
            "resending. Outside yolo the sandbox seals the script's files, not the app's own powers. Prefer "
            "desktop_act for UI controls."
        ),
        args_model=AppleScriptArgs,
        modes=ACTING_MODES,
        parallel_safe=False,
        timeout_s=_TIMEOUT_S,
        classify=classify,
        run=run,
    )
    return planned_input(tool)
