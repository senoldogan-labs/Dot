"""What Claude Code says on its output while a run works in it (item 1013), read line by line: ``claude -p
--output-format stream-json --include-partial-messages --verbose`` writes one JSON object a line. Everything here is
pure: :func:`read_line` makes a line one of the events below (``None`` for a line the run has no use for), and the
checks the run makes of them are functions of their own.

- ``system``/``init`` (:class:`Init`): the session, and what the model has: its tools, its MCP servers, its slash
  commands, skills and plugins. A run's must list the door's tools alone, and Claude Code's search of them (item 1053,
  :func:`init_problem`).
- ``stream_event``: the model's reply as it comes, Anthropic's own stream events: ``message_start``
  (:class:`StepBegan`, with the tokens read), ``content_block_start`` (:class:`BlockBegan`: text, thinking or a tool's
  call), ``content_block_delta`` (:class:`Delta`, text or thinking), ``message_delta`` (:class:`StepFinished`: why it
  stopped and the tokens written) and ``message_stop`` (:class:`StepClosed`).
- ``rate_limit_event`` (:class:`LimitSeen`): the plan's window, how much of it is used and when it resets.
- ``result`` (:class:`Result`): the end of a turn, its answer or its error."""

import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from dotagent.claude_code.session import LimitWindow, limit_of, result_text
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.types import JsonObject
from dotagent.llm.types import ImageData
from dotagent.store.endings import PREFIX_PLAN_LIMIT

type BlockKind = Literal["text", "thinking", "tool"]

# The start of the name Claude Code gives each tool of an MCP server: ``mcp__<server>__<tool>``.
MCP_TOOL_PREFIX: str = "mcp__"
# The words of a result that says the plan's limit stopped the turn ("Claude AI usage limit reached|<epoch>", "5-hour
# limit reached ∙ resets 3pm", "You've hit your limit"): Claude Code's own. A passing "rate limit" of the API (a 429)
# is none of them (item 2385), nor is the program's "Context limit reached" (item 4097).
_LIMIT_WORDS: re.Pattern[str] = re.compile(r"usage limit|(?<!context )limit reached|hit your limit", re.IGNORECASE)
# The words of a turn's error when the model's provider declined the message itself (item 1761): "Opus 5's safeguards
# flagged this message (https://www.anthropic.com/legal/aup)", and the older "appears to violate our Usage Policy".
_REFUSED_WORDS: re.Pattern[str] = re.compile(r"safeguards flagged|violates? our usage policy", re.IGNORECASE)
# The words of a turn's error when the sign-in to the plan no longer holds (item 3753), as the program says them:
# "Failed to authenticate: OAuth session expired and could not be refreshed", "... your claude.ai login expired",
# "... OAuth token revoked", and "Not logged in · Please run /login". Its account file still names the account then.
_SIGNED_OUT_WORDS: re.Pattern[str] = re.compile(
    r"failed to authenticate|not logged in|please run /login|login expired"
    r"|oauth (?:token|session)[^.]{0,20}(?:expired|revoked)",
    re.IGNORECASE,
)
# The reset an older limit error carries after a bar, in epoch seconds.
_LIMIT_EPOCH: re.Pattern[str] = re.compile(r"\|(\d{9,11})\b")


@dataclass(frozen=True)
class McpServer:
    name: str
    status: str


# What the init line of a program that takes :func:`interrupt_line` lists among its ``capabilities``.
_INTERRUPTS: str = "interrupt_receipt_v1"


@dataclass(frozen=True)
class Init:
    """The ``system``/``init`` line: the session, and what the model was given."""

    session_id: str
    tools: tuple[str, ...]
    mcp_servers: tuple[McpServer, ...]
    slash_commands: tuple[str, ...]
    skills: tuple[str, ...]
    plugins: tuple[str, ...]
    # Whether a reply can be ended while it is written (:func:`interrupt_line`, item 4313).
    interrupts: bool


@dataclass(frozen=True)
class StepBegan:
    """A reply of the model began: the tokens it read (``cached_tokens`` of them from the cache)."""

    input_tokens: int
    cached_tokens: int


@dataclass(frozen=True)
class BlockBegan:
    """A block of the reply began: text, thinking or a call of the tool ``tool``."""

    index: int
    kind: BlockKind
    tool: str


@dataclass(frozen=True)
class Delta:
    """Words of a block of text or thinking, as they come."""

    index: int
    kind: Literal["text", "thinking"]
    text: str


@dataclass(frozen=True)
class StepFinished:
    """Why the reply stopped (``end_turn``, ``tool_use``, ``max_tokens``...), and the tokens it wrote."""

    stop_reason: str
    output_tokens: int


@dataclass(frozen=True)
class StepClosed:
    """The reply ended."""


@dataclass(frozen=True)
class LimitSeen:
    window: LimitWindow


@dataclass(frozen=True)
class Result:
    """The end of a turn: its answer, or, ``is_error``, why it failed (``subtype`` says the kind)."""

    session_id: str
    is_error: bool
    subtype: str
    text: str
    # Why the program ran without fast mode when it was asked for (``extra_usage_disabled``), "" when it ran it or was
    # not asked (item 1014).
    fast_off: str
    # Whether the turn was ended from outside (:func:`interrupt_line`): the program calls that an error too.
    cut: bool


@dataclass(frozen=True)
class Taken:
    """A message of Dot's the program took in (``--replay-user-messages``): into a turn of its own, or folded into the
    turn at work (measured on 2.1.318: a message sent while a tool worked was taken into that turn, and one result
    answered both)."""


@dataclass(frozen=True)
class CallAnswered:
    """The program has the result of a tool's call, and asks its model next once it has each of the reply's."""


type ClaudeEvent = (
    Init | StepBegan | BlockBegan | Delta | StepFinished | StepClosed | LimitSeen | Result | Taken | CallAnswered
)


def _str(value: object) -> str:
    return value if isinstance(value, str) else ""


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


# The plugins the program comes with, which every install has and no flag turns off (`--safe-mode` lists them too):
# measured on 2.1.318, with `--tools ""` and `--setting-sources ""` they gave the model no tool, slash command or
# skill, and no CLAUDE.md or AGENTS.md reached it (item 1013's first real run). Only these pass, by name: one a later
# version brings (it could carry hooks or skills) ends the run until it is measured and added here. 2.1.337 brought
# cc-plugin-telemetry and cc-plugin-verbs: measured 2026-12-06 with a run's own flags (`--tools ""`,
# `--setting-sources ""`, `--strict-mcp-config`, `--disable-slash-commands`), the init line lists no tool, slash
# command or skill with them. 2.1.352 brought cc-plugin-flag-gate and cc-plugin-flag: measured 2026-12-19 with the same
# flags plus an empty `--mcp-config`, the init line lists no tool, slash command, skill or MCP server with them.
_BUILT_IN: str = "builtin"
MEASURED_BUILT_INS: frozenset[str] = frozenset(
    {
        "cc-plugin-sec-default",
        "cc-plugin-agents-md",
        "cc-plugin-privacy",
        "cc-plugin-plugin-authoring",
        "cc-plugin-telemetry",
        "cc-plugin-verbs",
        "cc-plugin-flag-gate",
        "cc-plugin-flag",
    }
)


def _added_plugins(value: object) -> tuple[str, ...]:
    """The plugins of the init line but the measured ones the program comes with (:data:`MEASURED_BUILT_INS`): one the
    owner or a project installed, or a built-in of a later version, could bring hooks, agents or skills of its own and
    so ends the run (:func:`init_problem`)."""
    if not isinstance(value, list):
        return ()
    added: list[object] = [
        item
        for item in value
        if not (
            isinstance(item, dict)
            and item.get("path") == _BUILT_IN
            and _str(item.get("name")) in MEASURED_BUILT_INS
            and _str(item.get("source")) == f"{_str(item.get('name'))}@{_BUILT_IN}"
        )
    ]
    return _names(added)


def _names(value: object) -> tuple[str, ...]:
    """The names of a list of the init line: each a name, or an object with one."""
    if not isinstance(value, list):
        return ()
    names: list[str] = []
    for item in value:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, dict):
            names.append(_str(item.get("name")) or json.dumps(item, sort_keys=True))
        else:
            names.append(repr(item))
    return tuple(names)


def _servers(value: object) -> tuple[McpServer, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(
        McpServer(name=_str(item.get("name")), status=_str(item.get("status")))
        if isinstance(item, dict)
        else McpServer(name=repr(item), status="")
        for item in value
    )


def _step_began(message: object) -> StepBegan:
    usage: object = message.get("usage") if isinstance(message, dict) else None
    tokens: dict[str, object] = usage if isinstance(usage, dict) else {}
    cached: int = _int(tokens.get("cache_read_input_tokens"))
    read: int = _int(tokens.get("input_tokens")) + _int(tokens.get("cache_creation_input_tokens")) + cached
    return StepBegan(input_tokens=read, cached_tokens=cached)


def _block_began(index: object, block: object) -> BlockBegan | None:
    if not isinstance(block, dict):
        return None
    at: int = _int(index)
    match block.get("type"):
        case "text":
            return BlockBegan(index=at, kind="text", tool="")
        case "thinking" | "redacted_thinking":
            return BlockBegan(index=at, kind="thinking", tool="")
        case "tool_use" | "server_tool_use":
            return BlockBegan(index=at, kind="tool", tool=_str(block.get("name")))
    return None


def _block_delta(index: object, delta: object) -> Delta | None:
    if not isinstance(delta, dict):
        return None
    at: int = _int(index)
    match delta.get("type"):
        case "text_delta":
            return Delta(index=at, kind="text", text=_str(delta.get("text")))
        case "thinking_delta":
            return Delta(index=at, kind="thinking", text=_str(delta.get("thinking")))
    return None


def _step_finished(delta: object, usage: object) -> StepFinished:
    stop: str = _str(delta.get("stop_reason")) if isinstance(delta, dict) else ""
    tokens: int = _int(usage.get("output_tokens")) if isinstance(usage, dict) else 0
    return StepFinished(stop_reason=stop, output_tokens=tokens)


def _stream_event(event: dict[str, object]) -> ClaudeEvent | None:
    match event.get("type"):
        case "message_start":
            return _step_began(event.get("message"))
        case "content_block_start":
            return _block_began(event.get("index"), event.get("content_block"))
        case "content_block_delta":
            return _block_delta(event.get("index"), event.get("delta"))
        case "message_delta":
            return _step_finished(event.get("delta"), event.get("usage"))
        case "message_stop":
            return StepClosed()
    return None


def _answers_a_call(message: object) -> bool:
    content: object = message.get("content") if isinstance(message, dict) else None
    return isinstance(content, list) and any(
        isinstance(block, dict) and block.get("type") == "tool_result" for block in content
    )


def read_line(line: str) -> ClaudeEvent | None:
    """The event a line of the stream is, or ``None`` for one the run has no use for (a whole ``assistant`` message,
    which the stream events said already, or a line that is no JSON
    object: the program may write a warning among them)."""
    try:
        item: object = json.loads(line)
    except json.JSONDecodeError:
        return None
    if not isinstance(item, dict):
        return None
    match item.get("type"):
        case "system" if item.get("subtype") == "init":
            return Init(
                session_id=_str(item.get("session_id")),
                tools=_names(item.get("tools")),
                mcp_servers=_servers(item.get("mcp_servers")),
                slash_commands=_names(item.get("slash_commands")),
                skills=_names(item.get("skills")),
                plugins=_added_plugins(item.get("plugins")),
                interrupts=_INTERRUPTS in _names(item.get("capabilities")),
            )
        case "stream_event":
            event: object = item.get("event")
            # A subagent's events carry the call that started it; a run has no tool that starts one.
            if not isinstance(event, dict) or item.get("parent_tool_use_id") is not None:
                return None
            return _stream_event(event)
        case "user" if item.get("isReplay") is True:
            return Taken()
        case "user" if item.get("parent_tool_use_id") is None and _answers_a_call(item.get("message")):
            return CallAnswered()
        case "rate_limit_event":
            window: LimitWindow | None = limit_of(item.get("rate_limit_info"))
            return None if window is None else LimitSeen(window=window)
        case "result":
            return Result(
                session_id=_str(item.get("session_id")),
                is_error=item.get("is_error") is not False,
                subtype=_str(item.get("subtype")),
                text=result_text(item),
                fast_off=_str(item.get("fast_mode_disabled_reason")) if item.get("fast_mode_state") == "off" else "",
                cut=_str(item.get("terminal_reason")).startswith("aborted"),
            )
    return None


def tool_prefix(door: str) -> str:
    """What the names of the door ``door``'s tools start with in Claude Code: ``mcp__dot_1a2b3c4d__``."""
    return f"{MCP_TOOL_PREFIX}{door}__"


# Claude Code's search of a server's tools, which a run's model may have beside the door's tools (item 1053).
SEARCH_TOOL: str = "ToolSearch"


def listed_tools(init: Init, door: str) -> frozenset[str]:
    """The names of Dot's tools the init line lists from the door ``door``, as Dot named them (``mcp__dot__finish`` is
    ``finish``): what the program was given from the bridge, whether or not its model looks them up (item 1400; measured
    on 2.1.330, the line lists the tools Claude Code defers too)."""
    prefix: str = tool_prefix(door)
    return frozenset(tool.removeprefix(prefix) for tool in init.tools if tool.startswith(prefix))


def added_to_a_run(init: Init, door: str) -> list[str]:
    """What the model was given beside the tools of the door ``door`` and Claude Code's search of them
    (:data:`SEARCH_TOOL`, item 1053): another tool of Claude Code's own or of another MCP server, a server, a slash
    command, a skill or a plugin, one line for each kind."""
    prefix: str = tool_prefix(door)
    # The one tool of Claude Code's own a run's model has is its search of the door's tools (item 1053).
    others: tuple[str, ...] = tuple(tool for tool in init.tools if not tool.startswith(prefix) and tool != SEARCH_TOOL)
    kinds: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("tools that are not Dot's", others),
        ("MCP servers that are not Dot's", tuple(server.name for server in init.mcp_servers if server.name != door)),
        ("slash commands", init.slash_commands),
        ("skills", init.skills),
        ("plugins", init.plugins),
    )
    return [f"{kind}: {', '.join(names)}" for kind, names in kinds if names]


def init_problem(init: Init, door: str) -> str | None:
    """What is wrong with what the model was given, ``None`` when it has the tools of the door ``door``, connected, and
    nothing else (:func:`added_to_a_run`)."""
    problems: list[str] = added_to_a_run(init, door)
    own: list[McpServer] = [server for server in init.mcp_servers if server.name == door]
    if not own or own[0].status != "connected":
        status: str = own[0].status if own else "missing"
        problems.append(f"Dot's own tools did not reach it (their server is {status})")
    return "; ".join(problems) if problems else None


def limit_said(text: str) -> bool:
    """Whether a turn's error says the plan's limit stopped it."""
    return _LIMIT_WORDS.search(text) is not None


def refusal_said(text: str) -> bool:
    """Whether a turn's error says the model's provider declined the message (:data:`_REFUSED_WORDS`)."""
    return _REFUSED_WORDS.search(text) is not None


def signed_out_said(text: str) -> bool:
    """Whether a turn's error says the sign-in to the plan ended (:data:`_SIGNED_OUT_WORDS`)."""
    return _SIGNED_OUT_WORDS.search(text) is not None


def signed_out_message(said: str) -> str:
    """What the owner is told when the sign-in ended: what to do, then the program's own words."""
    return (
        "Claude Code's sign-in to your Claude plan has ended: run 'claude' once in Terminal on the Mac and sign in "
        f"again. Claude Code said: {said}"
    )


def limit_resets(window: LimitWindow | None, text: str) -> float | None:
    """When the plan's window resets (epoch seconds): as its last ``rate_limit_event`` said, else as the error's words
    carry it, else unknown."""
    if window is not None and window.resets_at is not None:
        return window.resets_at
    found: re.Match[str] | None = _LIMIT_EPOCH.search(text)
    return None if found is None else float(found.group(1))


def limit_message(window: LimitWindow | None, resets_at: float | None) -> str:
    """What a run the plan's limit stopped says: which window, when it resets, and that nothing switched model."""
    kind: str = "" if window is None or not window.kind else f" ({window.kind.replace('_', ' ')} window)"
    when: str = (
        "when it resets is not known"
        if resets_at is None
        else f"it resets at {datetime.fromtimestamp(resets_at).astimezone().strftime('%Y-%m-%d %H:%M %Z')}"
    )
    return (
        f"{PREFIX_PLAN_LIMIT}{kind}; {when}. Dot does not move the task to another model on its own: continue it after "
        "the reset, or on another model"
    )


def interrupt_line() -> str:
    """The line of Claude Code's input that ends the reply it is at (item 4313). Measured on 2.1.358 against a stand-in
    for the model's server, while it thought, wrote words and wrote a call: the reply closes with no stop reason, the
    turn ends in a :class:`Result` that is ``cut``, and the next message on the input is read 0.02 s later. The program
    keeps the words written so far and tells its model "[Request interrupted by user]". A call at work is cut too, its
    result thrown away; a program that rests answers and does nothing."""
    line: JsonObject = {"type": "control_request", "request_id": "dot", "request": {"subtype": "interrupt"}}
    return dumps_compact(line) + "\n"


def user_line(text: str, images: tuple[ImageData, ...]) -> str:
    """A message of the owner's as a line of Claude Code's input (``--input-format stream-json``): its words, then its
    pictures."""
    content: list[JsonObject] = [{"type": "text", "text": text}]
    content.extend(
        {"type": "image", "source": {"type": "base64", "media_type": image.media_type, "data": image.data_b64}}
        for image in images
    )
    line: JsonObject = {
        "type": "user",
        "session_id": "",
        "parent_tool_use_id": None,
        "message": {"role": "user", "content": list(content)},
    }
    return dumps_compact(line) + "\n"
