"""Claude Code as a session Dot runs (item 919): the ``claude`` program the owner installed and signed in to with their
own plan, run without a terminal (``claude -p``) in a folder Dot gives it, its answer read as it streams. What every
start of the program shares is here: the account, the environment and what a line of its stream says. The Claude Code
provider (:mod:`dotagent.llm.claude_code`) runs on it.

What Anthropic allows is the owner's own sign-in used through the unmodified program, and that is all this module does:
it never reads the sign-in's token, and it takes every API key out of the program's environment, since with
``ANTHROPIC_API_KEY`` set ``claude -p`` bills that key instead of the plan. Which account is signed in is read from
``~/.claude.json`` (its ``oauthAccount``: the address and the organisation, no secret).

The program streams JSON lines (``--output-format stream-json``): ``system``/``init`` names the session;
``rate_limit_event`` says how much of the plan's window is used and when it resets; and ``result`` ends it with the
answer, the turns, the tokens and what it would have cost on the API."""

import asyncio
import json
from collections.abc import Mapping
from pathlib import Path

from dotagent.core.types import FrozenModel
from dotagent.tools.env_filter import without_secrets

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
# What is kept of what the program wrote to its error stream, for a failure's context.
_STDERR_KEPT: int = 4000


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


def result_text(result: Mapping[str, object]) -> str:
    """The words of a ``result`` line: its answer, or, when it has none, the reasons in its ``errors``."""
    said: object = result.get("result")
    if isinstance(said, str) and said:
        return said
    errors: object = result.get("errors")
    if not isinstance(errors, list):
        return ""
    return ", ".join(item if isinstance(item, str) else json.dumps(item, sort_keys=True) for item in errors)


def window_closed(window: LimitWindow) -> bool:
    """Whether the plan's window ``window`` (a ``rate_limit_event``'s) is used up: its status is not *allowed*. Calls
    may still go on the plan's extra usage, which is paid (:func:`window_refused`)."""
    return window.status not in _ALLOWED


def window_refused(window: LimitWindow) -> bool:
    """Whether the plan's window ``window`` refuses calls: it is used up (:func:`window_closed`) and the plan's extra
    usage does not take them (item 2385: a run on extra usage was ended as if the plan's limit stopped it)."""
    return window_closed(window) and not window.overage


async def read_error_tail(stream: asyncio.StreamReader) -> str:
    """Drain through EOF, keeping only the bytes needed for the last 4,000 Unicode characters."""
    # A Unicode character occupies at most four UTF-8 bytes. If the slice starts in a character,
    # its replacement characters precede the last 4,000 and are not returned.
    byte_limit = 4 * _STDERR_KEPT
    tail = b""
    while chunk := await stream.read(byte_limit):
        tail = (tail + chunk)[-byte_limit:]
    return tail.decode("utf-8", errors="replace")[-_STDERR_KEPT:]
