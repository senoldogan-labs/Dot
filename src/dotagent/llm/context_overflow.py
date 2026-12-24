"""Whether a provider refused a request because its input is longer than the model's context window."""

import re

from pydantic import JsonValue

from dotagent.core.errors import ProviderHttpError
from dotagent.llm.provider_errors import WireError, parse_wire_error, wire_error_from_object

_QUOTA_OR_RATE_WORDS: re.Pattern[str] = re.compile(
    r"\b(?:tokens? per minute|requests? per minute|per (?:minute|second|hour|day)|tpm|rpm|rate[- ]?limit|quota)\b",
    re.IGNORECASE,
)
_CONTEXT_CODES: frozenset[str] = frozenset(
    {
        "context_length_exceeded",
        "model_context_window_exceeded",
        "prompt_too_long",
        "input_too_long",
        "request_too_large",
        "too_many_tokens",
    }
)
_CONTEXT_WORDS: re.Pattern[str] = re.compile(
    r"(?:context (?:length|window) exceeded\b|prompt is too long\b|"
    r"(?:this (?:model|endpoint)'s )?maximum context length is \d|"
    r"(?:the )?input (?:is too long\b|length exceeds the context length\b|"
    r"token count \(\d+\) exceeds the maximum number of tokens allowed\b)|"
    r"exceeds (?:the )?(?:model(?:'s)? )?(?:maximum )?context (?:length|window|limit)\b|"
    r"request (?:is )?too large\b.*\btokens?\b|"
    # Ollama's own words and llama.cpp's (item 4098).
    r"longer than the context length|"
    r"exceeds the available context size\b|"
    r"larger than the max context size\b)",
    re.IGNORECASE,
)


def wire_and_message(error: ProviderHttpError) -> tuple[WireError | None, str]:
    """The error the provider described, if any, and its words without Dot's own opening."""
    body: JsonValue = error.context.get("response_body")
    stream: JsonValue = error.context.get("stream_error")
    wire: WireError | None = (
        wire_error_from_object({"error": stream})
        if isinstance(stream, dict)
        else parse_wire_error(body)
        if isinstance(body, str)
        else None
    )
    message: str = wire.message if wire is not None and wire.message else error.message
    if message.startswith("provider answered HTTP "):
        message = message.partition(": ")[2]
    return wire, message.strip()


def is_context_overflow(error: Exception) -> bool:
    """A provider rejected the input length, rather than a rate limit, output cap or unrelated bad request."""
    if not isinstance(error, ProviderHttpError) or error.status not in (400, 413, 422):
        return False
    wire, message = wire_and_message(error)
    if _QUOTA_OR_RATE_WORDS.search(message) is not None:
        return False
    if wire is not None and (wire.code in _CONTEXT_CODES or wire.kind in _CONTEXT_CODES):
        return True
    return _CONTEXT_WORDS.search(message) is not None
