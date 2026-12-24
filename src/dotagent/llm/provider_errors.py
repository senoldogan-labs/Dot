"""Provider error bodies and their mapping onto the typed error hierarchy.

OpenAI answers ``{"error": {"message", "type", "code"}}``. OpenCode Go and Anthropic-style routes answer
``{"type": "error", "error": {"type", "message"}}`` (OpenCode adds ``metadata.limitName``). Mid-stream errors
use the same shapes, sometimes flattened to the top level. Each provider supplies a classifier; the shared
code below decides whether a failure is worth retrying by choosing the error class.
"""

import json
import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from pydantic import JsonValue

from dotagent.core.errors import (
    ProviderAccessError,
    ProviderAuthError,
    ProviderBusyError,
    ProviderCreditError,
    ProviderHttpError,
    ProviderQuotaError,
    ProviderRateLimitError,
    ProviderRunnerError,
    ProviderWindowError,
)
from dotagent.core.text import redact_secrets
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.wire import get_obj, get_objects, get_scalar_text, get_str

_MESSAGE_CHARS: int = 300


class WireError(FrozenModel):
    """The error a provider described in a response or stream body (empty strings for absent parts)."""

    kind: str
    code: str
    message: str
    limit_name: str
    # The wait the error names in its own body, in seconds.
    retry_after_s: float | None = None


type StatusClassifier = Callable[[int, WireError | None, float | None, JsonObject], ProviderHttpError]

_OPENAI_QUOTA: frozenset[str] = frozenset(
    {
        "insufficient_quota",
        "credit_balance_exhausted",
        "organization_spend_limit_exceeded",
        "project_spend_limit_exceeded",
        "organization_usage_limit_exceeded",
        "api_key_spend_limit_exceeded",
        "billing_not_active",
    }
)
_OPENCODE_QUOTA: frozenset[str] = frozenset(
    {"MonthlyLimitError", "UserLimitError", "BudgetLimitError", "FreeUsageLimitError"}
)
# How the gateway words, with HTTP 403, an answer of its own upstream that it could not read: a failure that passes,
# not a refused access (item 4098; opencode's issue 50897). Its error type, ``server_error``, is on real refusals too.
_OPENCODE_UPSTREAM_UNREAD: str = "upstream response was not valid json"
_BAD_GATEWAY: int = 502
# OpenCode Go's usage limit of a rolling window (five hours, a week), which comes back by itself.
_OPENCODE_WINDOW: str = "GoUsageLimitError"
_OPENCODE_CREDITS: str = "CreditsError"
_ANTHROPIC_QUOTA: frozenset[str] = frozenset({"billing_error"})
# How ollama.com words a plan whose included usage is spent ("You used all included … usage"), with HTTP 429.
_OLLAMA_PLAN_SPENT: str = "used all included"
# How ollama.com words a usage limit reached, with HTTP 429 (item 789, measured 2026-10-26: "you (name) have reached
# your monthly usage limit, upgrade for higher limits"): a month's is spent until the plan renews, a shorter one comes
# back by itself.
_OLLAMA_LIMIT_REACHED: str = "usage limit"
_OLLAMA_WINDOWS: tuple[str, ...] = ("hourly", "daily", "weekly", "session", "hour", "week")
# How OpenRouter answers a call to a model that the account's privacy settings leave no provider of, with HTTP 404 (item
# 361): "0 endpoints out of 1 requested are available matching your guardrail restrictions and data policy. We removed
# them for the following reasons …:" and a line for each, "ZDR violation (account settings): 1 endpoint excluded; …".
_OPENROUTER_POLICY: str = "data policy"
_OPENROUTER_EXCLUDED: re.Pattern[str] = re.compile(
    r"^\s*(.+?)(?: \(account settings\))?: \d+ endpoints? excluded", re.MULTILINE
)
_OPENROUTER_PRIVACY: str = "https://openrouter.ai/settings/privacy"
# Where the owner sets how OpenRouter chooses a model's provider (item 737), and how OpenRouter says, with HTTP 404,
# that a request's routing left none ("No endpoints found that can handle the requested parameters", "No allowed
# providers are available for the selected model").
_OPENROUTER_ROUTING: str = "config.toml ([providers.openrouter] routing)"
# A 404 that a model lacks what the request asks ("No endpoints found that support image input") is the request's,
# not the routing's, and is read as before.
_OPENROUTER_NO_ENDPOINT: re.Pattern[str] = re.compile(
    r"no allowed providers|no endpoints found that can handle the requested parameters", re.IGNORECASE
)
# How OpenRouter words a 402 for credits that do not pay for the longest answer a request allows: "This request requires
# more credits, or fewer max_tokens. You requested up to 131072 tokens, but can only afford 29597."
_OPENROUTER_CREDITS: str = "credits"
# How OpenRouter words a 402 for credits that pay for the request alone but not beside the account's other requests
# still running, each priced at the longest answer it allows (item 1267): "This request would exceed your available
# credits given your current in-flight requests. Retry after in-flight requests settle, or add credits." It passes
# once they end, as a burst does.
_OPENROUTER_IN_FLIGHT: str = "in-flight requests"
_OPENROUTER_AFFORDABLE: re.Pattern[str] = re.compile(r"can only afford (\d+)")
# How Ollama's server words a model runner that broke off: its request to the runner on the loopback failed (item 256;
# seen as an HTTP 400 of the embedding route, `Post "http://127.0.0.1:<port>/tokenize": ... connection reset by peer`).
_OLLAMA_RUNNER_LOST: re.Pattern[str] = re.compile(
    r'post "http://127\.0\.0\.1:\d+/[^"]*":.*\b(?:connection reset by peer|connection refused|eof)\b', re.IGNORECASE
)
# How Anthropic words a spent prepaid balance, which it answers with HTTP 400 and the type invalid_request_error.
_ANTHROPIC_NO_CREDIT: str = "credit balance is too low"
# How Anthropic words a month's API usage that is spent, whether its own limit or the one the owner set ("You have
# reached your API usage limits: … You will regain access on <date>", item 3964). It comes back on that date, days or
# weeks away, and may arrive as a 429 or as a 400.
_ANTHROPIC_MONTH_SPENT: re.Pattern[str] = re.compile(r"reached your (?:\w+ ){0,3}api usage limits", re.IGNORECASE)

# Google answers a key it does not know with HTTP 400 and this reason (measured, item 3191).
_GOOGLE_KEY_INVALID: str = "API_KEY_INVALID"
# How Google's 429 names a quota counted by the day ("GenerateRequestsPerDayPerProjectPerModel-FreeTier"). The delay the
# same answer names is seconds long and does not say when the day's count starts again.
_GOOGLE_DAILY: re.Pattern[str] = re.compile(r'"quotaId"\s*:\s*"[^"]*PerDay')
# Google writes the wait of a ``RetryInfo`` detail as seconds with an "s" ("38s", "1.5s").
_GOOGLE_DELAY: re.Pattern[str] = re.compile(r"(\d+(?:\.\d+)?)s")
# Ollama gives an error inside a stream as words alone. These say which HTTP status the same words come with.
_OLLAMA_SAID: tuple[tuple[str, int], ...] = (
    (_OLLAMA_PLAN_SPENT, 429),
    (_OLLAMA_LIMIT_REACHED, 429),
    ("too many requests", 429),
    ("unauthorized", 401),
    ("was retired", 410),
)

_SERVER_STATUS: int = 500
# The statuses of an error that a stream's error code may be itself.
_LEAST_STATUS: int = 400
_MOST_STATUS: int = 599
# HTTP-equivalent status of an error that arrived inside an already-open stream, by error code or type.
_STREAM_STATUS: dict[str, int] = {
    "server_error": 500,
    "api_error": 500,
    "error": 500,
    "rate_limit_exceeded": 429,
    "rate_limit_error": 429,
    "slow_down": 429,
    "RateLimitError": 429,
    "service_unavailable_error": 503,
    "server_is_overloaded": 503,
    "overloaded_error": 529,
    "timeout_error": 504,
    "billing_error": 402,
    "authentication_error": 401,
    "invalid_api_key": 401,
    "permission_error": 403,
    "not_found_error": 404,
    "invalid_request_error": 400,
    "invalid_prompt": 400,
    "context_length_exceeded": 400,
    "request_too_large": 413,
    # The codes OpenAI's Responses API gives for a request it will not take; asked again as it is, it is refused again.
    # The ones that begin "image_" are read by that word, when no kind says otherwise.
    "invalid_image": 400,
    "invalid_image_format": 400,
    "invalid_base64_image": 400,
    "invalid_image_url": 400,
    "invalid_image_mode": 400,
    "empty_image_file": 400,
    "failed_to_download_image": 400,
    "unsupported_image_media_type": 400,
    "bio_policy": 400,
    "data_residency_mismatch": 400,
    "misalignment_policy_violation": 400,
}


def _body_wait(source: JsonObject) -> float | None:
    """The wait an error object names itself, in a ``RetryInfo`` detail of Google's."""
    for detail in get_objects(source, "details"):
        delay: re.Match[str] | None = _GOOGLE_DELAY.fullmatch(get_str(detail, "retryDelay"))
        if delay is not None:
            return float(delay.group(1))
    return None


def wire_error_from_object(obj: JsonObject) -> WireError | None:
    """Read an error description from an already-parsed JSON object, in any of the known shapes."""
    metadata: JsonObject = get_obj(obj, "metadata")
    nested: JsonValue = obj.get("error")
    if isinstance(nested, dict):
        source: JsonObject = nested
    elif isinstance(nested, str):
        return WireError(kind="", code="", message=nested, limit_name=get_str(metadata, "limitName"))
    elif get_str(obj, "type") == "error" or "code" in obj:
        source = obj
    else:
        return None
    return WireError(
        kind=get_str(source, "type"),
        code=get_scalar_text(source, "code"),
        message=get_str(source, "message"),
        limit_name=get_str(metadata, "limitName"),
        retry_after_s=_body_wait(source),
    )


def parse_wire_error(body: str) -> WireError | None:
    """Parse a response body into a ``WireError``; ``None`` when the body is not a JSON error description. Google's
    OpenAI-compatible route wraps its one error object in an array (``[{"error": {...}}]``, item 1898), which is read
    as that object."""
    try:
        parsed: JsonValue = json.loads(body)
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, list) and len(parsed) == 1:
        parsed = parsed[0]
    return wire_error_from_object(parsed) if isinstance(parsed, dict) else None


def _number_of(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def _until_date(text: str, now: float) -> float | None:
    """The seconds from ``now`` until an HTTP date (RFC 9110), ``None`` for a text that is none."""
    try:
        when: datetime = parsedate_to_datetime(text)
    except ValueError:
        return None
    return (when if when.tzinfo is not None else when.replace(tzinfo=UTC)).timestamp() - now


def parse_retry_after(headers: Mapping[str, str], now: float) -> float | None:
    """The server's minimum wait in seconds from ``now``: ``retry-after-ms``, else ``retry-after`` as seconds or as an
    HTTP date. A header that reads as neither is passed over."""
    milliseconds: float | None = _number_of(headers.get("retry-after-ms", ""))
    if milliseconds is not None:
        return max(0.0, milliseconds / 1000.0)
    text: str = headers.get("retry-after", "")
    seconds: float | None = _number_of(text)
    if seconds is None:
        seconds = _until_date(text, now)
    return None if seconds is None else max(0.0, seconds)


def error_message(status: int, wire: WireError | None) -> str:
    """The failure in words: the status and what the provider said of it, its code or kind when it said no more (item
    3765)."""
    base: str = f"provider answered HTTP {status}"
    said: str = "" if wire is None else wire.message or wire.code or wire.kind
    if said in ("", str(status)):
        return base
    return f"{base}: {redact_secrets(said)[:_MESSAGE_CHARS]}"


def classify_generic(
    status: int, wire: WireError | None, retry_after_s: float | None, detail: JsonObject
) -> ProviderHttpError:
    """401 is a refused key, 402 a model the plan does not include (payment required: terminal, like a spent quota),
    403 a refused access (the key is known, what it asked is not allowed), 429 a rate limit, anything else a plain
    HTTP failure, which keeps the wait a server error named."""
    message: str = error_message(status, wire)
    if status == 401:
        return ProviderAuthError(message, status, detail)
    if status == 402:
        return ProviderQuotaError(message, status, retry_after_s, detail)
    if status == 403:
        return ProviderAccessError(message, status, detail)
    if status == 429:
        return ProviderRateLimitError(message, status, retry_after_s, detail)
    if status >= _SERVER_STATUS and retry_after_s is not None:
        return ProviderBusyError(message, status, retry_after_s, detail)
    return ProviderHttpError(message, status, detail)


def classify_google(
    status: int, wire: WireError | None, retry_after_s: float | None, detail: JsonObject
) -> ProviderHttpError:
    """Google: a 400 whose body gives the reason ``API_KEY_INVALID`` is a refused key, and a 429 for a quota counted by
    the day is a spent window, which the connector does not retry as a burst."""
    body: JsonValue = detail.get("response_body")
    said: str = body if isinstance(body, str) else ""
    if status == 400 and _GOOGLE_KEY_INVALID in said:
        return ProviderAuthError(error_message(status, wire), status, detail)
    if status == 429 and _GOOGLE_DAILY.search(said):
        return ProviderWindowError(error_message(status, wire), status, None, detail)
    return classify_generic(status, wire, retry_after_s, detail)


def runner_lost(message: str) -> bool:
    """Whether Ollama's error ``message`` says its request to the model's runner on the loopback broke off."""
    return _OLLAMA_RUNNER_LOST.search(message) is not None


def classify_ollama(
    status: int, wire: WireError | None, retry_after_s: float | None, detail: JsonObject
) -> ProviderHttpError:
    """Ollama: a 429 that says the plan's included usage is used up is terminal, not a burst to retry; an answer that
    says the model's runner broke off (a 400 or a 5xx whose words are the failed request to the runner) is retryable
    (item 256)."""
    said: str = wire.message.lower() if wire is not None else ""
    if status == 429 and _OLLAMA_PLAN_SPENT in said:
        return ProviderQuotaError(error_message(status, wire), status, retry_after_s, detail)
    if status == 429 and _OLLAMA_LIMIT_REACHED in said:
        # A limit reached is no burst to retry six times (item 789): a month's is spent, a window's waited for.
        if "monthly" not in said and any(window in said for window in _OLLAMA_WINDOWS):
            return ProviderWindowError(error_message(status, wire), status, retry_after_s, detail)
        return ProviderQuotaError(error_message(status, wire), status, retry_after_s, detail)
    if (status == 400 or status >= 500) and wire is not None and runner_lost(wire.message):
        return ProviderRunnerError(error_message(status, wire), status, detail)
    return classify_generic(status, wire, retry_after_s, detail)


def classify_openai(
    status: int, wire: WireError | None, retry_after_s: float | None, detail: JsonObject
) -> ProviderHttpError:
    """OpenAI: a 429 that says the account is out of credit or over its spend cap is terminal."""
    if wire is not None and (wire.code in _OPENAI_QUOTA or wire.kind in _OPENAI_QUOTA):
        return ProviderQuotaError(error_message(status, wire), status, retry_after_s, detail)
    return classify_generic(status, wire, retry_after_s, detail)


def classify_opencode(
    status: int, wire: WireError | None, retry_after_s: float | None, detail: JsonObject
) -> ProviderHttpError:
    """OpenCode Go: quota and credit errors are terminal whatever their status; ``RateLimitError`` is a burst. Spent
    credits are :class:`ProviderCreditError`: the owner buys them, and no run waits for them (item 713), as a run waits
    for the window of a spent usage limit."""
    if wire is not None and wire.kind == _OPENCODE_CREDITS:
        return ProviderCreditError(
            error_message(status, wire), status, retry_after_s, {**detail, "limit_name": wire.limit_name}, None
        )
    if wire is not None and wire.kind == _OPENCODE_WINDOW:
        return ProviderWindowError(
            error_message(status, wire), status, retry_after_s, {**detail, "limit_name": wire.limit_name}
        )
    if wire is not None and wire.kind in _OPENCODE_QUOTA:
        return ProviderQuotaError(
            error_message(status, wire), status, retry_after_s, {**detail, "limit_name": wire.limit_name}
        )
    if status == 403 and wire is not None and _OPENCODE_UPSTREAM_UNREAD in wire.message.lower():
        # Read as the bad gateway it is, which is retried and waited for; the words keep the status that came.
        return ProviderHttpError(error_message(status, wire), _BAD_GATEWAY, detail)
    return classify_generic(status, wire, retry_after_s, detail)


def classify_anthropic(
    status: int, wire: WireError | None, retry_after_s: float | None, detail: JsonObject
) -> ProviderHttpError:
    """Anthropic: a billing problem (402, ``billing_error``) and a spent prepaid balance (a 400 that says so) are
    terminal, as is a month's usage that is spent (a 429 or a 400 that says so): neither is a burst that passes; an
    overloaded API (529) is retried. The spent balance is :class:`ProviderCreditError`, which no run waits for (item
    713): the owner buys credits."""
    if status == 402 or (wire is not None and wire.kind in _ANTHROPIC_QUOTA):
        return ProviderQuotaError(error_message(status, wire), status, retry_after_s, detail)
    if status == 400 and wire is not None and _ANTHROPIC_NO_CREDIT in wire.message.lower():
        return ProviderCreditError(error_message(status, wire), status, retry_after_s, detail, None)
    if status in (400, 429) and wire is not None and _ANTHROPIC_MONTH_SPENT.search(wire.message) is not None:
        return ProviderQuotaError(error_message(status, wire), status, retry_after_s, detail)
    return classify_generic(status, wire, retry_after_s, detail)


def classify_openrouter(
    status: int, wire: WireError | None, retry_after_s: float | None, detail: JsonObject, routed: bool = False
) -> ProviderHttpError:
    """OpenRouter: a 402 that speaks of credits is :class:`ProviderCreditError`, with the longest answer the credits pay
    for when the message names it, except one that says the requests still running hold them, which is a rate limit
    retried until they end (item 1267); a 404 that says the account's privacy settings leave no provider of the model is
    a refused access, worded with what excluded them and where to change that (item 361). ``routed``: the request
    carried the model's ``[providers.openrouter] routing``, which may be what left no provider (item 737), so a 404 of
    that kind, or one that says no allowed provider, or no endpoint that can handle the requested parameters, is left,
    is a refused access that names the routing too."""
    if status == 402 and wire is not None and _OPENROUTER_IN_FLIGHT in wire.message.lower():
        return ProviderRateLimitError(error_message(status, wire), status, retry_after_s, detail)
    if status == 402 and wire is not None and _OPENROUTER_CREDITS in wire.message.lower():
        found: re.Match[str] | None = _OPENROUTER_AFFORDABLE.search(wire.message)
        affordable: int | None = None if found is None else int(found.group(1))
        return ProviderCreditError(error_message(status, wire), status, retry_after_s, detail, affordable)
    policy: bool = status == 404 and wire is not None and _OPENROUTER_POLICY in wire.message
    if policy and wire is not None:
        reasons: str = redact_secrets("; ".join(_OPENROUTER_EXCLUDED.findall(wire.message)))[:_MESSAGE_CHARS]
        excluded: str = f" ({reasons})" if reasons else ""
        if routed:
            return ProviderAccessError(
                f"OpenRouter's privacy settings for this account, or the routing set for the model in "
                f"{_OPENROUTER_ROUTING}, leave no provider of the model{excluded}: choose another model in "
                f"Settings › AI services, loosen its routing (only, ignore, allow_fallbacks, quantizations, "
                f"max_price), or change the "
                f"privacy settings at {_OPENROUTER_PRIVACY}",
                status,
                detail,
            )
        return ProviderAccessError(
            f"OpenRouter's privacy settings for this account leave no provider of the model{excluded}: choose another "
            f"model, or change them at {_OPENROUTER_PRIVACY}",
            status,
            detail,
        )
    if routed and status == 404 and wire is not None and _OPENROUTER_NO_ENDPOINT.search(wire.message):
        said: str = redact_secrets(wire.message)[:_MESSAGE_CHARS]
        return ProviderAccessError(
            f"The routing set for the model in {_OPENROUTER_ROUTING}, with what the request asks of it, leaves no "
            f"provider of it on OpenRouter ({said}): loosen the routing (only, ignore, allow_fallbacks, quantizations, "
            f"max_price), or choose another model",
            status,
            detail,
        )
    return classify_generic(status, wire, retry_after_s, detail)


def status_for_stream_error(wire: WireError) -> int:
    """Map an in-stream error to the HTTP status it corresponds to (500 when nothing is known). A code that is a status
    itself, as OpenRouter's are (``402`` for credits that ran out), is that status."""
    if wire.code.isdecimal() and _LEAST_STATUS <= int(wire.code) <= _MOST_STATUS:
        return int(wire.code)
    if wire.code in _STREAM_STATUS:
        return _STREAM_STATUS[wire.code]
    if wire.code in _OPENAI_QUOTA or wire.kind in _OPENCODE_QUOTA:
        return 429
    # A flat event has the kind "error", which says nothing of what failed; any other kind Dot knows does.
    if wire.kind != "error" and wire.kind in _STREAM_STATUS:
        return _STREAM_STATUS[wire.kind]
    return 400 if wire.code.startswith("image_") else 500


def error_from_stream(wire: WireError, context: JsonObject, classify: StatusClassifier) -> ProviderHttpError:
    """The typed error for a failure reported inside a stream whose HTTP status was already 200."""
    detail: JsonObject = {
        **context,
        "stream_error": {"type": wire.kind, "code": wire.code, "message": redact_secrets(wire.message)[:1000]},
    }
    return classify(status_for_stream_error(wire), wire, wire.retry_after_s, detail)


def error_from_ollama_stream(wire: WireError, context: JsonObject) -> ProviderHttpError:
    """:func:`error_from_stream` for Ollama, whose words alone say what kind of error it is."""
    said: str = wire.message.lower()
    status: int | None = next((status for words, status in _OLLAMA_SAID if words in said), None)
    if status is not None and not wire.code:
        wire = wire.model_copy(update={"code": str(status)})
    return error_from_stream(wire, context, classify_ollama)
