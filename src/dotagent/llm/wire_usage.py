"""Cumulative token counters from partial wire usage objects."""

from pydantic import JsonValue

from dotagent.core.types import JsonObject
from dotagent.llm.types import Usage
from dotagent.llm.wire import get_obj


def reported(*values: JsonValue) -> int | None:
    """The first reported count, including zero. Missing and null are not counts."""
    return next((v for v in values if isinstance(v, int) and not isinstance(v, bool) and v >= 0), None)


def count(previous: int, *values: JsonValue) -> int:
    value: int | None = reported(*values)
    return previous if value is None else value


def inclusive_usage(previous: Usage, raw: JsonObject, input_key: str, output_key: str) -> Usage:
    details: JsonObject = get_obj(raw, input_key + "_details")
    return Usage(
        input_tokens=count(previous.input_tokens, raw.get(input_key)),
        output_tokens=count(previous.output_tokens, raw.get(output_key)),
        cached_tokens=count(
            previous.cached_tokens,
            details.get("cached_tokens"),
            raw.get("cached_tokens"),
            raw.get("prompt_cache_hit_tokens"),
        ),
        cache_write_tokens=count(
            previous.cache_write_tokens,
            details.get("cache_write_tokens"),
            details.get("cache_creation_input_tokens"),
            raw.get("cache_write_tokens"),
            raw.get("cache_creation_input_tokens"),
        ),
    )


def bounded_usage(usage: Usage) -> Usage:
    # A details chunk can arrive before the total, so allocate the input only when the stream is finished.
    cached: int = min(usage.cached_tokens, usage.input_tokens)
    written: int = min(usage.cache_write_tokens, usage.input_tokens - cached)
    return usage.model_copy(update={"cached_tokens": cached, "cache_write_tokens": written})
