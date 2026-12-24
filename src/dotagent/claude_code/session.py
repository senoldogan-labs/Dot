"""Claude Code as a session Dot runs (item 919): the ``claude`` program the owner installed and signed in to with their
own plan, run without a terminal (``claude -p``) in a folder Dot gives it, its answer read as it streams. The pull
request reviewer (:mod:`dotagent.pr_review`) and the Claude Code provider (:mod:`dotagent.llm.claude_code`) run on it.

What Anthropic allows is the owner's own sign-in used through the unmodified program, and that is all this module does:
it never reads the sign-in's token, and it takes every API key out of the program's environment, since with
``ANTHROPIC_API_KEY`` set ``claude -p`` bills that key instead of the plan. Which account is signed in is read from
``~/.claude.json`` (its ``oauthAccount``: the address and the organisation, no secret).

The program streams JSON lines (``--output-format stream-json``): ``system``/``init`` names the session;
``rate_limit_event`` says how much of the plan's window is used and when it resets; and ``result`` ends it with the
answer, the turns, the tokens and what it would have cost on the API."""

import asyncio
import contextlib
import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from dotagent.core.errors import RepairError
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel
from dotagent.tools.env_filter import without_secrets
from dotagent.tools.shell import kill_group

log = get_logger(__name__)

# The names of the environment a session never gets: each makes ``claude`` bill an API or a cloud instead of the plan.
_BILLING_NAMES: frozenset[str] = frozenset(
    {
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_BASE_URL",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_VERTEX",
        "CLAUDE_CODE_USE_FOUNDRY",
        "CLAUDE_CODE_USE_ANTHROPIC_AWS",
        "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD",
        "CLAUDE_CODE_USE_MANTLE",
        # A named profile ranks above the plan's own sign-in.
        "ANTHROPIC_PROFILE",
    }
)
# What keeps a session from GitHub by default (the review of item 921): ``gh`` reads its sign-in from an empty folder,
# git's credential helpers (the Keychain's among them) are reset to none and it may not ask for a password, and ssh is
# no way out. Checked on the owner's Mac (2026-11-02): ``git push`` stops at "could not read Username", ``gh`` says it
# is not signed in. A command of the session's own can set these back: this is a default, not a boundary.
_NO_GITHUB: dict[str, str] = {
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "credential.helper",
    "GIT_CONFIG_VALUE_0": "",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_ASKPASS": "/usr/bin/false",
    "SSH_ASKPASS": "/usr/bin/false",
    "GIT_SSH_COMMAND": "/usr/bin/false",
}
_DROPPED_NAMES: frozenset[str] = frozenset({"SSH_AUTH_SOCK", "GH_HOST", "GH_ENTERPRISE_TOKEN"})
# The folders of Dot's own state, each pointed somewhere new for a session, so that no test it runs touches the
# owner's Dot (CLAUDE.md: point DOT_HOME, DOT_LOG_DIR and DOT_CHROME_DIR at throwaway folders).
SCRATCH_NAMES: tuple[str, ...] = ("DOT_HOME", "DOT_LOG_DIR", "DOT_CHROME_DIR")
# A line of the stream may be long (a turn that read a big file): the reader takes lines up to this size.
_LINE_LIMIT: int = 32 * 1024 * 1024
# How long the stream is read after the program exited and its group was ended.
_STREAM_END_S: float = 30.0
# What is kept of what the program wrote to its error stream, for a failure's context.
_STDERR_KEPT: int = 4000
# The kinds of line an outcome is read from; the turns in between are the session's own.
_KEPT_TYPES: frozenset[str] = frozenset({"system", "rate_limit_event", "result"})


# The MCP servers a session gets: those Dot gives it, never the owner's own (``--strict-mcp-config``). Without it a
# session took every server of the owner's Claude Code (measured 2026-11-02: their Chrome DevTools server, Claude Docs
# and the claude.ai connectors, Gmail and Drive among them, waiting only for a sign-in).
NO_MCP: str = '{"mcpServers":{}}'


class ClaudeAccount(FrozenModel):
    """The account ``claude`` is signed in with: its address and its organisation (``oauthAccount`` of its state)."""

    email: str
    organization: str


# The statuses of a plan's window, and of its extra usage, that allow a call ("" when the event said none).
_ALLOWED: tuple[str, ...] = ("", "allowed", "allowed_warning")
# An overage status that says the extra usage is in use; "" is no status, not a yes (item 2385).
_OVERAGE_ON: tuple[str, ...] = ("allowed", "allowed_warning")


class LimitWindow(FrozenModel):
    """The plan's window as the last ``rate_limit_event`` of a session told it: its kind (``five_hour``), whether a
    call is allowed, how much of it is used (0 to 1, when said), when it resets (epoch seconds, when said), and
    whether the plan's extra usage takes the calls past it (``overage``: ``isUsingOverage``, or an ``overageStatus``
    that allows; item 2385)."""

    kind: str
    status: str
    utilization: float | None
    resets_at: float | None
    # False for a window an older event recorded, which said nothing of extra usage.
    overage: bool = False


class ClaudeOutcome(FrozenModel):
    """What a session came to. ``ok`` is a result that is no error from a program that exited with 0; ``text`` is the
    result's words, or why there are none."""

    session_id: str | None
    ok: bool
    text: str
    cost_usd: float
    input_tokens: int
    output_tokens: int
    turns: int
    denials: int
    limit: LimitWindow | None
    exit_code: int | None
    timed_out: bool


def account_of(state_text: str) -> ClaudeAccount | None:
    """The account the state file of ``claude`` (``~/.claude.json``, as text) says is signed in, or ``None`` when none
    is (or the file is no JSON object)."""
    try:
        state: object = json.loads(state_text)
    except json.JSONDecodeError:
        return None
    if not isinstance(state, dict):
        return None
    account: object = state.get("oauthAccount")
    if not isinstance(account, dict):
        return None
    email: object = account.get("emailAddress")
    organization: object = account.get("organizationName")
    if not isinstance(email, str) or not email:
        return None
    return ClaudeAccount(email=email, organization=organization if isinstance(organization, str) else "")


def claude_state(env: Mapping[str, str]) -> Path:
    """Where ``claude`` keeps its state: ``$CLAUDE_CONFIG_DIR/.claude.json``, or ``~/.claude.json``."""
    folder: str | None = env.get("CLAUDE_CONFIG_DIR")
    return Path(folder).expanduser() / ".claude.json" if folder else Path.home() / ".claude.json"


def read_account(state_file: Path) -> ClaudeAccount | None:
    """The account signed in, from ``state_file``; ``None`` when there is no such file."""
    try:
        return account_of(state_file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def worker_env(env: Mapping[str, str], scratch: Path) -> dict[str, str]:
    """The environment of a session: ``env`` without what would bill another than the plan and without the secrets a
    command of a run is not given either (:func:`~dotagent.tools.env_filter.without_secrets`: a proxy's address stays;
    a sign-in given as ``CLAUDE_CODE_OAUTH_TOKEN`` goes, the program's own in ``HOME`` is the one it uses); kept from
    GitHub (:data:`_NO_GITHUB`), and with the folders of Dot's own state in ``scratch``. Any process of the owner's may
    read it for as long as the program runs (item 3833)."""
    kept: dict[str, str] = {
        name: value
        for name, value in without_secrets(env).items()
        if name not in _BILLING_NAMES
        and name not in SCRATCH_NAMES
        and name not in _DROPPED_NAMES
        and not name.startswith("GIT_CONFIG_")
    }
    for name in SCRATCH_NAMES:
        kept[name] = str(scratch / name.removeprefix("DOT_").lower())
    kept["GH_CONFIG_DIR"] = str(scratch / "gh")
    kept.update(_NO_GITHUB)
    return kept


def limit_of(info: object) -> LimitWindow | None:
    """The window a ``rate_limit_event``'s ``rate_limit_info`` tells, or ``None`` when it tells none."""
    if not isinstance(info, dict):
        return None
    kind: object = info.get("rateLimitType")
    status: object = info.get("status")
    resets: object = info.get("resetsAt")
    used: object = None
    windows: object = info.get("unifiedWindows")
    if isinstance(windows, dict) and isinstance(kind, str):
        window: object = windows.get(kind)
        if isinstance(window, dict):
            used = window.get("utilization")
    return LimitWindow(
        kind=kind if isinstance(kind, str) else "",
        status=status if isinstance(status, str) else "",
        utilization=float(used) if isinstance(used, int | float) and not isinstance(used, bool) else None,
        resets_at=float(resets) if isinstance(resets, int | float) and not isinstance(resets, bool) else None,
        overage=info.get("isUsingOverage") is True or info.get("overageStatus") in _OVERAGE_ON,
    )


def _number(value: object) -> float:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else 0.0


def result_text(result: Mapping[str, object]) -> str:
    """The words of a ``result`` line: its answer, or, when it has none, the reasons in its ``errors``."""
    said: object = result.get("result")
    if isinstance(said, str) and said:
        return said
    errors: object = result.get("errors")
    if not isinstance(errors, list):
        return ""
    return ", ".join(item if isinstance(item, str) else json.dumps(item, sort_keys=True) for item in errors)


def outcome_of(lines: Iterable[str], exit_code: int | None, timed_out: bool, stderr: str) -> ClaudeOutcome:
    """What the stream's ``lines`` say a session came to, with how the program ended. A line that is no JSON object is
    passed over: the program may write a warning among them."""
    session_id: str | None = None
    limit: LimitWindow | None = None
    result: dict[str, object] | None = None
    for line in lines:
        try:
            item: object = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(item, dict):
            continue
        kind: object = item.get("type")
        named: object = item.get("session_id")
        if isinstance(named, str) and named:
            session_id = named
        if kind == "rate_limit_event":
            limit = limit_of(item.get("rate_limit_info")) or limit
        elif kind == "result":
            result = item
    if result is None:
        why: str = "the session ran out of time" if timed_out else (stderr.strip() or "the session gave no result")
        return ClaudeOutcome(
            session_id=session_id,
            ok=False,
            text=why[-_STDERR_KEPT:],
            cost_usd=0.0,
            input_tokens=0,
            output_tokens=0,
            turns=0,
            denials=0,
            limit=limit,
            exit_code=exit_code,
            timed_out=timed_out,
        )
    usage: object = result.get("usage")
    tokens: dict[str, object] = usage if isinstance(usage, dict) else {}
    denied: object = result.get("permission_denials")
    return ClaudeOutcome(
        session_id=session_id,
        ok=result.get("is_error") is False and exit_code == 0 and not timed_out,
        text=result_text(result),
        cost_usd=_number(result.get("total_cost_usd")),
        input_tokens=int(
            _number(tokens.get("input_tokens"))
            + _number(tokens.get("cache_creation_input_tokens"))
            + _number(tokens.get("cache_read_input_tokens"))
        ),
        output_tokens=int(_number(tokens.get("output_tokens"))),
        turns=int(_number(result.get("num_turns"))),
        denials=len(denied) if isinstance(denied, list) else 0,
        limit=limit,
        exit_code=exit_code,
        timed_out=timed_out,
    )


def window_closed(window: LimitWindow) -> bool:
    """Whether the plan's window ``window`` (a ``rate_limit_event``'s) is used up: its status is not *allowed*. Calls
    may still go on the plan's extra usage, which is paid (:func:`window_refused`)."""
    return window.status not in _ALLOWED


def window_refused(window: LimitWindow) -> bool:
    """Whether the plan's window ``window`` refuses calls: it is used up (:func:`window_closed`) and the plan's extra
    usage does not take them (item 2385: a run on extra usage was ended as if the plan's limit stopped it)."""
    return window_closed(window) and not window.overage


def limited(outcome: ClaudeOutcome) -> bool:
    """Whether the plan's window refused the session (its last ``rate_limit_event`` was not *allowed*)."""
    return outcome.limit is not None and window_refused(outcome.limit)


async def _read_stream(stream: asyncio.StreamReader, kept: list[str]) -> None:
    """Keep the lines of ``stream`` an outcome is read from (:data:`_KEPT_TYPES`) until it ends."""
    while True:
        raw: bytes = await stream.readline()
        if not raw:
            return
        line: str = raw.decode("utf-8", errors="replace")
        try:
            item: object = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(item, dict):
            continue
        if item.get("type") in _KEPT_TYPES:
            kept.append(line)


async def read_error_tail(stream: asyncio.StreamReader) -> str:
    """Drain through EOF, keeping only the bytes needed for the last 4,000 Unicode characters."""
    # A Unicode character occupies at most four UTF-8 bytes. If the slice starts in a character,
    # its replacement characters precede the last 4,000 and are not returned.
    byte_limit = 4 * _STDERR_KEPT
    tail = b""
    while chunk := await stream.read(byte_limit):
        tail = (tail + chunk)[-byte_limit:]
    return tail.decode("utf-8", errors="replace")[-_STDERR_KEPT:]


async def run_claude(argv: Sequence[str], cwd: Path, env: Mapping[str, str], timeout_s: float) -> ClaudeOutcome:
    """Run one session, the command ``argv``, in ``cwd`` with ``env``, at most ``timeout_s`` (then it is ended, with
    everything it started). Raises :class:`RepairError` when the program cannot be started."""
    binary: str = argv[0]
    try:
        process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(cwd),
            env=dict(env),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
            limit=_LINE_LIMIT,
        )
    except OSError as error:
        raise RepairError(
            "Claude Code could not be started: is it installed?",
            {"binary": binary, "cwd": str(cwd), "error": str(error)},
        ) from error
    assert process.stdout is not None and process.stderr is not None
    kept: list[str] = []
    timed_out: bool = False
    reading: asyncio.Task[None] = asyncio.create_task(_read_stream(process.stdout, kept))
    tail: asyncio.Task[str] = asyncio.create_task(read_error_tail(process.stderr))
    try:
        async with asyncio.timeout(timeout_s):
            await process.wait()
        # What the session left behind in its group (a server, a test worker) may hold the stream open: it ends here,
        # so that the answer already given is read rather than waited past (the ninth review).
        kill_group(process.pid)
        async with asyncio.timeout(_STREAM_END_S):
            await reading
    except TimeoutError:
        timed_out = process.returncode is None
        kill_group(process.pid)
        await process.wait()
    finally:
        # What the session started and left behind (a server, a watcher) ends with it, whatever ended the session.
        kill_group(process.pid)
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                await process.wait()
        reading.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await reading
    stderr: str = await tail
    outcome: ClaudeOutcome = outcome_of(kept, process.returncode, timed_out, stderr)
    log.info(
        "repair_claude_session",
        session_id=outcome.session_id,
        ok=outcome.ok,
        turns=outcome.turns,
        cost_usd=round(outcome.cost_usd, 4),
        timed_out=timed_out,
        exit_code=process.returncode,
    )
    return outcome
