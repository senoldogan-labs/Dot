"""Context management: token estimates, trimming of stale output and repair of broken tool pairing."""

from bisect import bisect_left
from collections.abc import Sequence

from dotagent.core.jsonutil import dumps_compact
from dotagent.core.text import CHARS_PER_TOKEN, redact_secrets, truncate_middle
from dotagent.core.types import JsonObject
from dotagent.llm.call_markup import message_without_call_markup
from dotagent.llm.images import recent_image_drops, with_omitted_note
from dotagent.llm.types import Message, ToolCall, ToolSpec, own_call_id
from dotagent.llm.wire import get_str

# Characters per token in the estimate; the loop calibrates the estimate against the provider's own counts.
_TOKENS_PER_IMAGE: int = 1400
_OLD_RESULT_CHARS: int = 700
_TRANSCRIPT_RESULT_CHARS: int = 1500
_MISSING_RESULT: str = "[no result was recorded: the run was interrupted before this tool finished]"
# A line of :func:`render_recent_steps`: a call's arguments, the start of a result and of what the model wrote.
_STEP_CALL_CHARS: int = 300
_STEP_RESULT_CHARS: int = 400
_STEP_TEXT_CHARS: int = 600
# The fields of a replayed block that hold what the provider reads back and Dot does not show (Responses' encrypted
# reasoning, a thinking block's signature, a redacted one's data). A block's words, calls and names stand in the
# message's own fields, which are counted there.
_OPAQUE_FIELDS: tuple[str, ...] = ("encrypted_content", "signature", "data")


def _replayed_chars(message: Message, origin: str) -> int:
    """The characters ``message`` carries back to the model ``origin`` beside its text, thinking and calls (item 3654):
    the opaque state of its raw blocks and of its calls, which goes back only to the model that sent it."""
    blocks: int = (
        sum(len(get_str(block, field)) for block in message.raw for field in _OPAQUE_FIELDS)
        if message.raw_origin == origin
        else 0
    )
    calls: int = sum(
        len(dumps_compact(call.extra)) for call in message.tool_calls if call.extra and call.extra_origin == origin
    )
    return blocks + calls


def message_chars(message: Message, origin: str) -> int:
    """The characters of ``message`` as the model ``origin`` (``provider:model``) is sent it, its images left out."""
    return (
        len(message.content)
        + (len(message.thinking or "") if message.thinking_origin == origin else 0)
        + sum(len(call.name) + len(dumps_compact(call.arguments)) for call in message.tool_calls)
        + _replayed_chars(message, origin)
    )


def estimate_tokens(messages: Sequence[Message], tools: Sequence[ToolSpec], origin: str) -> int:
    """A cheap overestimate of the prompt size on the model ``origin`` (``provider:model``); calibrated against
    provider usage by the caller."""
    characters: int = sum(len(dumps_compact(tool.model_dump(mode="json"))) for tool in tools)
    images: int = 0
    for message in messages:
        characters += message_chars(message, origin)
        images += len(message.images)
    return round(characters / CHARS_PER_TOKEN) + images * _TOKENS_PER_IMAGE


def drop_old_images(messages: Sequence[Message], keep_recent: int) -> list[Message]:
    """Keep only the newest ``keep_recent`` images, counted as images (item 3651): a message past the limit keeps
    the suffix of its images that is still among them, and what went becomes a counted note in its text, merged
    into any note an earlier trim left there."""
    drops: list[int] = recent_image_drops([len(message.images) for message in messages], keep_recent)
    return [
        message.model_copy(
            update={"images": message.images[dropped:], "content": with_omitted_note(message.content, dropped)}
        )
        if dropped
        else message
        for message, dropped in zip(messages, drops, strict=True)
    ]


def kept_as(message: Message, original: Message) -> bool:
    """Whether ``message`` is ``original`` as :func:`drop_old_images` may have left it: the same, or with a prefix
    of its images dropped into the counted note (item 3651)."""
    if message == original:
        return True
    dropped: int = len(original.images) - len(message.images)
    return (
        dropped > 0
        and message.images == original.images[dropped:]
        and message
        == original.model_copy(
            update={"images": message.images, "content": with_omitted_note(original.content, dropped)}
        )
    )


def shrink_old_tool_results(messages: Sequence[Message], keep_recent: int) -> list[Message]:
    """Truncate tool output that is older than the newest ``keep_recent`` tool messages."""
    results: list[int] = [index for index, message in enumerate(messages) if message.role == "tool"]
    stale: set[int] = set(results[: max(0, len(results) - keep_recent)])
    return [
        message.model_copy(update={"content": truncate_middle(message.content, _OLD_RESULT_CHARS)})
        if index in stale and len(message.content) > _OLD_RESULT_CHARS
        else message
        for index, message in enumerate(messages)
    ]


def last_settled(messages: Sequence[Message], keep_recent_results: int, keep_recent_images: int) -> int | None:
    """The index of the last of ``messages`` that trimming leaves as it is in the steps to come (item 237): the one
    before the oldest of the newest ``keep_recent_results`` tool messages and the oldest message still holding one
    of the newest ``keep_recent_images`` images (item 3651), which a later step may shorten or strip. ``None``
    when nothing comes before them."""
    results: list[int] = [index for index, message in enumerate(messages) if message.role == "tool"]
    counts: list[int] = [len(message.images) for message in messages]
    drops: list[int] = recent_image_drops(counts, keep_recent_images)
    holders: list[int] = [index for index, count in enumerate(counts) if count > drops[index]]
    open_ones: list[int] = [*results[max(0, len(results) - keep_recent_results) :], *holders]
    first_open: int = min(open_ones, default=len(messages))
    return first_open - 1 if first_open > 0 else None


def before_shortening(messages: Sequence[Message], keep_recent_results: int) -> int | None:
    """The index of the message before the oldest tool result that a step past the elision point will still shorten:
    one older than the newest ``keep_recent_results`` tool messages and longer than :func:`shrink_old_tool_results`
    leaves one (item 2636). Old output is shortened only once a run passes the elision point, all of it at once, so
    such a result can stand old and whole for many steps before it is cut, further back than Anthropic looks from the
    step's other marks. ``None`` when there is none, or nothing before it."""
    results: list[int] = [index for index, message in enumerate(messages) if message.role == "tool"]
    stale: list[int] = results[: max(0, len(results) - keep_recent_results)]
    first: int | None = next((index for index in stale if len(messages[index].content) > _OLD_RESULT_CHARS), None)
    return None if first is None or first == 0 else first - 1


def _with_own_call_ids(message: Message) -> tuple[Message, list[tuple[str, ToolCall]]]:
    """An assistant turn with every call's id its own within the turn (item 3652), and its calls paired with the id
    each was stored under, in order: a turn stored before ids were made unique at parse time can repeat one, and its
    results still name the repeated id, so they are re-paired in order by :func:`repair_history`. A minted id is
    written into the turn's raw replay blocks too, at the call's own place among them, so the replayed turn and the
    result keep one id."""
    used: set[str] = set()
    paired: list[tuple[str, ToolCall]] = [
        (call.id, call.model_copy(update={"id": own_call_id(call.id, used)})) for call in message.tool_calls
    ]
    if all(stored == call.id for stored, call in paired):
        return message, paired
    raw: list[JsonObject] = []
    ordinal: int = 0
    for block in message.raw:
        kind: object = block.get("type")
        key: str = "id" if kind == "tool_use" else "call_id" if kind == "function_call" else ""
        if key and ordinal < len(paired) and block.get(key) == paired[ordinal][0]:
            raw.append({**block, key: paired[ordinal][1].id})
            ordinal += 1
        else:
            raw.append(block)
    calls: tuple[ToolCall, ...] = tuple(call for _, call in paired)
    return message.model_copy(update={"tool_calls": calls, "raw": tuple(raw)}), paired


def unfinished_result(call: ToolCall) -> Message:
    """What stands as the result of a ``call`` of which none was recorded."""
    return Message(
        role="tool",
        content=_MISSING_RESULT,
        images=(),
        tool_calls=(),
        tool_call_id=call.id,
        tool_name=call.name,
        thinking=None,
        raw=(),
        raw_origin=None,
    )


def repair_history(messages: Sequence[Message]) -> list[Message]:
    """Make tool calls and tool results pair up again, as providers require.

    A tool result whose call is missing is dropped; a call without a result gets a placeholder result
    directly after its assistant message. Calls of one turn that repeat an id are given ids of their own and their
    results re-paired in order (item 3652), so no result is dropped for sharing an id; the same id in a later turn
    pairs with that turn's own result as before. A turn of the model's stored before its replies were cut of call
    markup is cut here (item 4042).
    """
    repaired: list[Message] = []
    # The calls of the newest assistant turn still awaiting a result, each under the id it was stored with.
    open_calls: list[tuple[str, ToolCall]] = []

    def flush_pending() -> None:
        repaired.extend(unfinished_result(call) for _, call in open_calls)
        open_calls.clear()

    for message in messages:
        if message.role == "tool":
            match: int | None = next(
                (index for index, (stored, _) in enumerate(open_calls) if stored == message.tool_call_id), None
            )
            if match is not None:
                _, call = open_calls.pop(match)
                repaired.append(
                    message if message.tool_call_id == call.id else message.model_copy(update={"tool_call_id": call.id})
                )
            continue
        if open_calls:
            flush_pending()
        kept: Message = message_without_call_markup(message) if message.role == "assistant" else message
        if kept.role == "assistant" and kept.tool_calls:
            kept, open_calls = _with_own_call_ids(kept)
        repaired.append(kept)
    if open_calls:
        flush_pending()
    return repaired


def pending_calls(messages: Sequence[Message]) -> tuple[ToolCall, ...]:
    """The calls of the newest assistant message that have no result, when only tool results follow that message: the
    calls a run was making when it was cut off. A run stores the results of a step once the whole step is over, and
    when a stop cuts the step those of the calls that had ended (item 159), so a stop leaves here the calls that had not
    ended, and a crash all of the step's calls, also those that finished. Empty when a message of another role follows,
    since the conversation went on from there."""
    start: int = len(messages)
    while start > 0 and messages[start - 1].role == "tool":
        start -= 1
    if start == 0 or messages[start - 1].role != "assistant":
        return ()
    # Counted, not a set: two calls that repeat an id (item 3652) need two results between them.
    answered: dict[str | None, int] = {}
    for message in messages[start:]:
        answered[message.tool_call_id] = answered.get(message.tool_call_id, 0) + 1
    pending: list[ToolCall] = []
    for call in messages[start - 1].tool_calls:
        if answered.get(call.id, 0):
            answered[call.id] -= 1
        else:
            pending.append(call)
    return tuple(pending)


def split_for_summary(
    messages: Sequence[Message], max_tail_tokens: int, origin: str
) -> tuple[list[Message], list[Message]]:
    """Split into (older part to summarise, recent part to keep) at a point that never separates a tool exchange.

    The recent part is the newest messages that come to at most ``max_tail_tokens`` tokens estimated for the model
    ``origin``, however many
    they are (item 155), but never less than the newest exchange: the newest assistant message and what follows it. A
    history without one has nothing to summarise.
    """
    newest: int = max((index for index, message in enumerate(messages) if message.role == "assistant"), default=0)
    # The earliest cut whose tail fits: a later cut keeps fewer messages, so the estimate only falls as the cut moves
    # on.
    cut: int = bisect_left(
        range(len(messages) + 1),
        True,
        key=lambda start: estimate_tokens(messages[start:], (), origin) <= max_tail_tokens,
    )
    while cut < newest and messages[cut].role == "tool":
        cut += 1
    cut = min(cut, newest)
    return list(messages[:cut]), list(messages[cut:])


def _images_line(message: Message) -> list[str]:
    """The line that says a message showed images, which a text transcript cannot carry; none without images."""
    count: int = len(message.images)
    if count == 0:
        return []
    return [f"[{count} {'image' if count == 1 else 'images'} came with the message above, not shown in this text]"]


def render_transcript(messages: Sequence[Message]) -> str:
    """A plain-text rendering of messages for the summariser; tool output is shortened, and a line of its own says
    where images were, so that a reader knows a screenshot was taken (item 3768). A model's thinking is left out: it
    belongs to the model that wrote it, and what it led to stands in the lines that follow."""
    lines: list[str] = []
    for message in messages:
        if message.role == "assistant":
            if message.content:
                lines.append(f"ASSISTANT: {message.content}")
            for call in message.tool_calls:
                lines.append(f"ASSISTANT CALLS {call.name}: {truncate_middle(dumps_compact(call.arguments), 500)}")
        elif message.role == "tool":
            lines.append(
                f"TOOL RESULT ({message.tool_name}): {truncate_middle(message.content, _TRANSCRIPT_RESULT_CHARS)}"
            )
        else:
            lines.append(f"{message.role.upper()}: {message.content}")
        lines.extend(_images_line(message))
    return "\n".join(lines)


def _step_entries(message: Message) -> list[str]:
    """What :func:`render_recent_steps` keeps or leaves out of one message: its lines, each masked before it is
    shortened, so that a cut never leaves a part of a secret too short to be recognised. The line that says where
    images were is of one piece with the line it speaks of (item 3919)."""
    said: list[str] = _said_lines(message)
    return ["\n".join((*said[:1], *_images_line(message))), *said[1:]] if said else _images_line(message)


def _said_lines(message: Message) -> list[str]:
    if message.role == "assistant":
        text: list[str] = [f"ASSISTANT: {message.content}"] if message.content else []
        calls: list[str] = [
            truncate_middle(
                redact_secrets(f"ASSISTANT CALLS {call.name}: {dumps_compact(call.arguments)}"), _STEP_CALL_CHARS
            )
            for call in message.tool_calls
        ]
        return [truncate_middle(redact_secrets(line), _STEP_TEXT_CHARS) for line in text] + calls
    if message.role == "tool":
        return [
            truncate_middle(redact_secrets(f"TOOL RESULT ({message.tool_name}): {message.content}"), _STEP_RESULT_CHARS)
        ]
    return [truncate_middle(redact_secrets(f"{message.role.upper()}: {message.content}"), _STEP_TEXT_CHARS)]


def _left_out_note(count: int) -> str:
    return f"[the {count} oldest lines of this run are left out here; the plan says what was done before]"


def render_recent_steps(messages: Sequence[Message], max_chars: int) -> str:
    """The newest steps of a run that fit ``max_chars``, for the judge of a checkpoint (item 1132): every call with its
    arguments, the start of each result and of what the model wrote, one shortened line each, secrets masked. Whole
    lines are left out, the oldest first, and a first line says how many: a run's progress is in its steps, and the
    transcript cut in the middle at 30,000 characters had taken out the steps where the work was done (the judge said
    no call had applied a branch protection five minutes after the run applied it, and that no mail had been deleted
    after ten were moved to the trash)."""
    lines: list[str] = [entry for message in messages for entry in _step_entries(message)]
    whole: str = "\n".join(lines)
    if len(whole) <= max_chars:
        return whole
    # Room for the note at its longest and its line break, so the text with it stays within ``max_chars``.
    room: int = max_chars - len(_left_out_note(len(lines))) - 1
    kept: list[str] = []
    size: int = 0
    for line in reversed(lines):
        size += len(line) + 1
        if size > room:
            break
        kept.append(line)
    return "\n".join([_left_out_note(len(lines) - len(kept)), *reversed(kept)])
