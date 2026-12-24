"""Small typed accessors for provider JSON and helpers shared by the wire-format codecs."""

from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import JsonValue

from dotagent.core.errors import JsonParseError, ProviderProtocolError
from dotagent.core.jsonutil import parse_json_value
from dotagent.core.types import JsonObject
from dotagent.llm.types import ImageData, Message, ToolSpec, invalid_arguments, user_message

# The ``finishReason`` words with which a Gemini route says its safety filters stopped a reply, text or picture.
GEMINI_SAFETY_FINISHES: frozenset[str] = frozenset(
    {
        "SAFETY",
        "RECITATION",
        "BLOCKLIST",
        "PROHIBITED_CONTENT",
        "SPII",
        "IMAGE_SAFETY",
        "IMAGE_RECITATION",
        "IMAGE_PROHIBITED_CONTENT",
    }
)

# What Google documents for a call that carries no thought signature of the model it is sent to: one the client made
# itself, or another model's.
STAND_IN_SIGNATURE: str = "skip_thought_signature_validator"


def checks_thought_signatures(model: str) -> bool:
    """Whether ``model`` is a Gemini that answers HTTP 400 when the first call of a step of the current turn has no
    thought signature: every Gemini from 3 on, the ``-latest`` names included (2.5 and earlier check none)."""
    return model.startswith("gemini-") and not model.startswith(("gemini-1.", "gemini-2."))


@dataclass(frozen=True, slots=True)
class Gathered[T]:
    """What a stream hands over a piece at a time, kept as its pieces and joined when read, so that a piece costs itself
    and not all that came before it (item 3757). A value does not change: those made one from another share one list,
    and each reads only its own first ``count`` entries."""

    held: list[T]
    count: int

    def added(self, *pieces: T) -> "Gathered[T]":
        held: list[T] = self.held if len(self.held) == self.count else self.held[: self.count]
        held.extend(pieces)
        return Gathered(held, self.count + len(pieces))

    def pieces(self) -> list[T]:
        return self.held[: self.count]


def gathered_text(text: str) -> Gathered[str]:
    """``text`` as the first of a text that arrives in pieces; an empty one holds none."""
    return Gathered([text], 1) if text else Gathered([], 0)


def joined(text: Gathered[str]) -> str:
    return "".join(text.pieces())


def get_str(obj: JsonObject, key: str) -> str:
    """The string at ``key``; empty when the key is absent or holds something else."""
    value: JsonValue = obj.get(key)
    return value if isinstance(value, str) else ""


def get_scalar_text(obj: JsonObject, key: str) -> str:
    """Strings and integers rendered as text (error codes are either); empty otherwise."""
    value: JsonValue = obj.get(key)
    if isinstance(value, str):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return ""


def gemini_block_reason(response: JsonObject) -> str:
    """Why a Gemini route blocked the prompt itself, which it answers with no candidate; empty when it did not."""
    return get_str(get_obj(response, "promptFeedback"), "blockReason")


def get_int(obj: JsonObject, key: str) -> int:
    value: JsonValue = obj.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def get_float(obj: JsonObject, key: str) -> float:
    value: JsonValue = obj.get(key)
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else 0.0


def get_obj(obj: JsonObject, key: str) -> JsonObject:
    value: JsonValue = obj.get(key)
    return value if isinstance(value, dict) else {}


def get_list(obj: JsonObject, key: str) -> list[JsonValue]:
    value: JsonValue = obj.get(key)
    return value if isinstance(value, list) else []


def get_objects(obj: JsonObject, key: str) -> list[JsonObject]:
    """The JSON objects inside the list at ``key`` (other entries are skipped)."""
    return [entry for entry in get_list(obj, key) if isinstance(entry, dict)]


def tool_call_id_of(message: Message) -> str:
    """The id of the call a tool message answers; a tool message without one cannot be sent."""
    if message.tool_call_id is None:
        raise ProviderProtocolError("tool message has no call id", {"tool_name": message.tool_name or ""})
    return message.tool_call_id


def data_url(image: ImageData) -> str:
    return f"data:{image.media_type};base64,{image.data_b64}"


def non_blank(text: str, placeholder: str) -> str:
    """``text``, or ``placeholder`` when it is empty (several providers reject empty content)."""
    return text if text.strip() else placeholder


def image_note(sources: list[tuple[str, str | None]]) -> str:
    """The line that introduces screenshots re-attached to a user turn because a tool result cannot hold them: one
    label per image, in the order the images follow, each naming its tool and the call it answers (item 3651), so
    two screenshots from two calls of one tool stay told apart."""
    labels: list[str] = [
        f"{number}. {name} (call {call_id})" if call_id else f"{number}. {name}"
        for number, (name, call_id) in enumerate(sources, start=1)
    ]
    return f"[Images returned by tool calls, in order: {', '.join(labels)}]"


def parse_tool_arguments(raw: str) -> JsonObject:
    """Decode the JSON text of a tool call. Text that is not a JSON object becomes stand-in arguments; ``null``, which
    some models write for a tool that takes none, is no arguments (item 4098).

    The model is told about its malformed JSON by the executor instead of the whole run failing.
    """
    if not raw.strip():
        return {}
    try:
        parsed: JsonValue = parse_json_value(raw, "tool call arguments")
    except JsonParseError:
        return invalid_arguments(raw)
    if parsed is None:
        return {}
    return parsed if isinstance(parsed, dict) else invalid_arguments(raw)


def split_instructions(messages: Sequence[Message]) -> tuple[str, list[Message]]:
    """The leading system messages joined into one instruction text, and the rest of the conversation."""
    leading: int = 0
    while leading < len(messages) and messages[leading].role == "system":
        leading += 1
    text: str = "\n\n".join(message.content for message in messages[:leading] if message.content.strip())
    return text, list(messages[leading:])


def function_tools(tools: Sequence[ToolSpec]) -> list[JsonObject]:
    """Tools in the nested ``{"type": "function", "function": {...}}`` shape of Chat Completions and Ollama."""
    return [
        {
            "type": "function",
            "function": {"name": tool.name, "description": tool.description, "parameters": tool.parameters},
        }
        for tool in tools
    ]


def hoist_tool_images(messages: Sequence[Message]) -> list[Message]:
    """Move screenshots out of tool results into one user message after each run of tool results.

    Chat-style APIs accept images only on user turns, so a tool result keeps its text and its pictures follow it.
    """
    hoisted: list[Message] = []
    sources: list[tuple[str, str | None]] = []
    images: list[ImageData] = []

    def flush() -> None:
        if images:
            hoisted.append(user_message(image_note(sources), tuple(images)))
            sources.clear()
            images.clear()

    for message in messages:
        if message.role != "tool":
            flush()
            hoisted.append(message)
            continue
        if message.images:
            sources.extend((message.tool_name or "tool", message.tool_call_id) for _ in message.images)
            images.extend(message.images)
            hoisted.append(message.model_copy(update={"images": ()}))
        else:
            hoisted.append(message)
    flush()
    return hoisted
