"""How a provider's HTTP answers are told apart (item 254): a 402 is a model the plan does not include, terminal like a
spent quota, on every provider; Ollama's 429 that says the plan's included usage is used up is terminal as well, while
another 429 stays a rate limit to retry; and the pause of a model names which it was. Ollama's answer that its model
runner broke off is retried as a broken connection is (item 256). OpenRouter's 404 for a model the account's privacy
settings leave no provider of is a refused access that says why and where to change it (item 361), and its 402 for
credits that do not pay for the longest answer a request allows says so and how long an answer they do pay for, while
its 402 for credits held by requests still running is a rate limit that is retried (item 1267). What an error says
is kept (item 3755): Google's refused key and daily quota, the wait a server names, and Ollama's words."""

from collections.abc import Callable

import httpx
import pytest

from dotagent.config import GoogleConfig, load_default_config
from dotagent.core.errors import (
    ProviderAccessError,
    ProviderAuthError,
    ProviderCreditError,
    ProviderHttpError,
    ProviderQuotaError,
    ProviderRateLimitError,
    ProviderRunnerError,
    ProviderWindowError,
)
from dotagent.core.retry import RetryPolicy
from dotagent.core.types import JsonObject
from dotagent.llm.connector import post_json
from dotagent.llm.decisions import DecisionsClient, NoulQuestion
from dotagent.llm.google import GoogleProvider
from dotagent.llm.http import is_retryable_provider_error, raise_for_provider_status
from dotagent.llm.ollama import apply_chunk, initial_state
from dotagent.llm.provider_errors import (
    WireError,
    classify_anthropic,
    classify_generic,
    classify_ollama,
    classify_opencode,
    classify_openrouter,
    parse_wire_error,
)
from dotagent.llm.router import unavailable_reason

SPENT: WireError = WireError(kind="", code="", message="You used all included Pro usage", limit_name="")
# ollama.com's words of 2026-10-26 (item 789).
MONTH_LIMIT: WireError = WireError(
    kind="",
    code="",
    message="you (keen_ardinghelli_379) have reached your monthly usage limit, upgrade for higher limits",
    limit_name="",
)
WEEK_LIMIT: WireError = WireError(kind="", code="", message="you have reached your weekly usage limit", limit_name="")
BURST: WireError = WireError(kind="", code="", message="too many requests", limit_name="")
EXCLUDED: WireError = WireError(
    kind="", code="", message="this model is not included in your free usage, add usage credits", limit_name=""
)


def test_a_402_is_a_model_the_plan_does_not_include_which_pauses_the_model() -> None:
    error = classify_generic(402, EXCLUDED, None, {"model": "m"})
    assert isinstance(error, ProviderQuotaError) and error.status == 402
    assert unavailable_reason(error) == "not in the plan"
    assert unavailable_reason(ProviderQuotaError("spent", 429, None, {})) == "quota exhausted"


def test_ollamas_429_of_a_spent_plan_is_terminal_and_another_429_a_rate_limit() -> None:
    spent = classify_ollama(429, SPENT, None, {})
    assert isinstance(spent, ProviderQuotaError)
    burst = classify_ollama(429, BURST, 2.0, {})
    assert isinstance(burst, ProviderRateLimitError) and not isinstance(burst, ProviderQuotaError)
    assert burst.retry_after_s == 2.0
    assert isinstance(classify_ollama(402, EXCLUDED, None, {}), ProviderQuotaError)


RUNNER: WireError = WireError(
    kind="",
    code="",
    message='Post "http://127.0.0.1:60949/tokenize": read tcp 127.0.0.1:49762->127.0.0.1:60949: read: connection reset '
    "by peer",
    limit_name="",
)
INVALID: WireError = WireError(kind="", code="", message="invalid input type", limit_name="")


def test_ollamas_answer_that_its_model_runner_broke_off_is_retried_and_another_400_is_not() -> None:
    lost = classify_ollama(400, RUNNER, None, {})
    assert isinstance(lost, ProviderRunnerError) and lost.status == 400
    assert is_retryable_provider_error(lost)
    assert lost.message.startswith('provider answered HTTP 400: Post "http://127.0.0.1:60949/tokenize"')
    plain = classify_ollama(400, INVALID, None, {})
    # The runner's words count only on a 400 or a 5xx.
    assert not isinstance(classify_ollama(404, RUNNER, None, {}), ProviderRunnerError)
    assert not isinstance(plain, ProviderRunnerError) and not is_retryable_provider_error(plain)
    # Only Ollama reads the runner's words: another provider's 400 stays a plain failure.
    assert not is_retryable_provider_error(classify_generic(400, RUNNER, None, {}))


# OpenRouter's answer of 2026-10-18 to a call of a model whose one provider keeps and trains on what it is sent.
_POLICY_BODY: str = (
    '{"error": {"message": "0 endpoints out of 1 requested are available matching your guardrail restrictions and data '
    "policy. We removed them for the following reasons (an endpoint may have matched multiple reasons):\\nZDR "
    "violation (account settings): 1 endpoint excluded; configurable at https://openrouter.ai/settings/privacy\\nPaid "
    "model training violation (account settings): 1 endpoint excluded; configurable at "
    'https://openrouter.ai/settings/privacy", "code": 404}}'
)


def test_openrouters_404_for_its_privacy_settings_is_a_refused_access_that_says_why_and_where() -> None:
    error = classify_openrouter(404, parse_wire_error(_POLICY_BODY), None, {"model": "m"})
    assert isinstance(error, ProviderAccessError) and error.status == 404
    assert error.message == (
        "OpenRouter's privacy settings for this account leave no provider of the model (ZDR violation; Paid model "
        "training violation): choose another model, or change them at "
        "https://openrouter.ai/settings/privacy"
    )
    assert unavailable_reason(error) == "access refused"
    # Another 404, such as a model OpenRouter does not have, stays a plain failure.
    unknown = classify_openrouter(
        404, WireError(kind="", code="404", message="Model not found", limit_name=""), None, {}
    )
    assert type(unknown) is ProviderHttpError and unknown.message == "provider answered HTTP 404: Model not found"


# OpenRouter's answer of 2026-10-19 to a summary of a run on a model that may answer with 131072 tokens.
_CREDITS_BODY: str = (
    '{"error": {"message": "This request requires more credits, or fewer max_tokens. You requested up to 131072 '
    "tokens, but can only afford 29597. To increase, visit https://openrouter.ai/settings/credits and upgrade to a "
    'paid account", "code": 402}}'
)


def test_openrouters_402_for_credits_is_out_of_credits_and_names_the_answer_they_pay_for() -> None:
    error = classify_openrouter(402, parse_wire_error(_CREDITS_BODY), None, {"model": "m"})
    assert isinstance(error, ProviderCreditError) and isinstance(error, ProviderQuotaError)
    assert (error.status, error.affordable_tokens) == (402, 29597)
    assert unavailable_reason(error) == "out of credits"
    # Credits without a figure: the same reason, no answer length.
    plain = classify_openrouter(
        402, WireError(kind="", code="402", message="Insufficient credits", limit_name=""), None, {}
    )
    assert isinstance(plain, ProviderCreditError) and plain.affordable_tokens is None
    # A 402 that speaks of no credits stays a model the plan does not include.
    unplanned = classify_openrouter(402, EXCLUDED.model_copy(update={"message": "model not included"}), None, {})
    assert not isinstance(unplanned, ProviderCreditError) and unavailable_reason(unplanned) == "not in the plan"


# OpenRouter's answer, seen ten times in the owner's record (item 1267), to a call made while others were running.
_IN_FLIGHT_BODY: str = (
    '{"error": {"message": "This request would exceed your available credits given your current in-flight requests. '
    'Retry after in-flight requests settle, or add credits.", "code": 402}}'
)


def test_openrouters_402_for_credits_held_by_requests_still_running_is_retried_not_out_of_credits() -> None:
    error = classify_openrouter(402, parse_wire_error(_IN_FLIGHT_BODY), None, {"model": "m"})
    assert isinstance(error, ProviderRateLimitError) and error.status == 402
    assert is_retryable_provider_error(error)
    assert unavailable_reason(error) == "rate limited"
    # The 402 of credits that do not pay for the request alone stays out of credits, and is not retried.
    alone = classify_openrouter(402, parse_wire_error(_CREDITS_BODY), None, {})
    assert isinstance(alone, ProviderCreditError) and not is_retryable_provider_error(alone)


def test_spent_credits_are_told_apart_from_a_spent_usage_window() -> None:
    """Item 713: a run waits for a quota or a rate that comes back by itself, a subscription's window, and never for
    credits, which the owner buys: Anthropic's spent balance and OpenCode's CreditsError are out of credits, OpenCode
    Go's usage limit a quota."""
    no_balance: WireError = WireError(
        kind="invalid_request_error",
        code="",
        message="Your credit balance is too low to access the API.",
        limit_name="",
    )
    credits: WireError = WireError(kind="CreditsError", code="", message="No credits left", limit_name="")
    window: WireError = WireError(kind="GoUsageLimitError", code="", message="Go usage limit exceeded", limit_name="5h")
    assert unavailable_reason(classify_anthropic(400, no_balance, None, {})) == "out of credits"
    assert unavailable_reason(classify_opencode(429, credits, None, {})) == "out of credits"
    assert isinstance(classify_opencode(429, window, None, {}), ProviderWindowError)
    assert unavailable_reason(classify_opencode(429, window, None, {})) == "usage window spent"


def test_ollamas_usage_limit_reached_is_no_burst_a_months_is_spent_and_a_weeks_waited_for() -> None:
    """Item 789: "you have reached your monthly usage limit" was a plain rate limit, retried six times on every call and
    waited for up to six hours."""
    assert type(classify_ollama(429, MONTH_LIMIT, None, {})) is ProviderQuotaError
    assert isinstance(classify_ollama(429, WEEK_LIMIT, None, {}), ProviderWindowError)


def test_anthropics_spent_month_is_no_burst_and_its_rate_limit_still_is() -> None:
    """Item 3964: a month's usage that comes back weeks later was a plain rate limit, so a scheduled run waited six
    hours for it and failed. Each way Anthropic words it: its own limit (429), and the one
    the owner set for the account or for a workspace (400)."""
    own: WireError = WireError(
        kind="rate_limit_error",
        code="",
        message="You have reached your API usage limits: your organization has crossed its monthly API usage "
        "threshold. You will regain access on 2027-01-01 at 00:00 UTC.",
        limit_name="",
    )
    set_by_owner: list[WireError] = [
        WireError(
            kind="invalid_request_error",
            code="",
            message=f"You have reached your {which} usage limits. You will regain access on 2027-01-01 at 00:00 UTC.",
            limit_name="",
        )
        for which in ("specified API", "specified workspace API")
    ]
    burst: WireError = WireError(
        kind="rate_limit_error",
        code="",
        message="This request would exceed your organization's rate limit of 50 requests per minute",
        limit_name="",
    )
    assert type(classify_anthropic(429, own, None, {})) is ProviderQuotaError
    assert [type(classify_anthropic(400, said, None, {})) for said in set_by_owner] == [ProviderQuotaError] * 2
    assert unavailable_reason(classify_anthropic(429, burst, None, {})) == "rate limited"


# Google's OpenAI-compatible route of 2026-11-24 answers a model it does not have with a JSON array round the error.
_GOOGLE_NOT_FOUND: str = (
    '[{\n  "error": {\n    "code": 404,\n    "message": "models/gemini-does-not-exist-1 is not found for API version '
    'v1main, or is not supported for generateContent.",\n    "status": "NOT_FOUND"\n  }\n}\n]'
)


def test_googles_error_in_an_array_is_read_so_a_404_names_the_missing_model() -> None:
    """Item 1898: Google wraps its error in an array, which was not read, so a run with a model Google does not have
    failed as a bare "provider answered HTTP 404"."""
    error = classify_generic(404, parse_wire_error(_GOOGLE_NOT_FOUND), None, {})
    assert str(error).startswith("provider answered HTTP 404: models/gemini-does-not-exist-1 is not found")
    assert parse_wire_error("[]") is None
    assert parse_wire_error('[{"error": "a"}, {"error": "b"}]') is None


def _client(answer: Callable[[], httpx.Response], asked: list[str]) -> httpx.AsyncClient:
    def handle(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        return answer()

    return httpx.AsyncClient(transport=httpx.MockTransport(handle))


def _google_refusal(status: int, *details: JsonObject) -> httpx.Response:
    error: JsonObject = {"code": status, "message": "refused", "details": list(details)}
    return httpx.Response(status, json=[{"error": error}])


def _quota(quota_id: str) -> tuple[JsonObject, JsonObject]:
    return {"violations": [{"quotaId": quota_id}]}, {"retryDelay": "38s"}


@pytest.mark.parametrize(
    ("answer", "kind", "wait_s"),
    [
        (_google_refusal(400, {"reason": "API_KEY_INVALID"}), ProviderAuthError, None),
        (_google_refusal(429, *_quota("GenerateRequestsPerDayPerProjectPerModel-FreeTier")), ProviderWindowError, None),
        (_google_refusal(429, *_quota("GenerateRequestsPerMinutePerProjectPerModel")), ProviderRateLimitError, 38.0),
    ],
    ids=["bad-key", "daily-quota", "per-minute"],
)
async def test_googles_refusals_are_told_apart(
    answer: httpx.Response, kind: type[ProviderHttpError], wait_s: float | None
) -> None:
    config: GoogleConfig = load_default_config().providers.google.model_copy(update={"attempts": 2})
    provider: GoogleProvider = GoogleProvider(config, "key")
    await provider.aclose()
    asked: list[str] = []
    provider._client = _client(lambda: answer, asked)
    try:
        with pytest.raises(ProviderHttpError) as refused:
            await provider.list_models()
    finally:
        await provider.aclose()
    assert type(refused.value) is kind and len(asked) == 1
    assert getattr(refused.value, "retry_after_s", None) == wait_s


@pytest.mark.parametrize(
    ("headers", "wait_s"),
    [
        ({"retry-after": "Fri, 01 Jan 2100 00:00:00 GMT"}, 1_000_000.0),
        ({"retry-after-ms": "soon", "retry-after": "7"}, 7.0),
        ({"retry-after-ms": "1500", "retry-after": "7"}, 1.5),
    ],
    ids=["date", "bad-ms", "both"],
)
async def test_a_retry_after_is_read_as_a_date_and_past_a_bad_milliseconds_one(
    headers: dict[str, str], wait_s: float
) -> None:
    with pytest.raises(ProviderRateLimitError) as limited:
        await raise_for_provider_status(httpx.Response(429, headers=headers), {}, classify_generic)
    named: float | None = limited.value.retry_after_s
    # A date is far off; the others are the header's own number.
    assert named is not None and (named > wait_s if "GMT" in headers["retry-after"] else named == wait_s)


async def test_an_overloaded_server_that_names_a_long_wait_is_not_asked_again_at_once() -> None:
    asked: list[str] = []
    client: httpx.AsyncClient = _client(lambda: httpx.Response(529, headers={"retry-after": "600"}), asked)
    policy: RetryPolicy = RetryPolicy(attempts=3, base_delay_s=0.0, max_delay_s=30.0)
    async with client:
        with pytest.raises(ProviderHttpError) as busy:
            await post_json(client, "https://model.test/chat", {}, {}, classify_generic, policy, "t")
    assert len(asked) == 1 and getattr(busy.value, "retry_after_s", None) == 600.0
    assert is_retryable_provider_error(busy.value), "the run still waits for it"


async def test_a_judged_click_does_not_retry_before_the_wait_the_service_names() -> None:
    asked: list[str] = []
    client: DecisionsClient = DecisionsClient(load_default_config().judge, "key")
    await client.aclose()
    client._client = _client(lambda: httpx.Response(429, headers={"retry-after": "20"}), asked)
    try:
        with pytest.raises(ProviderRateLimitError):
            await client.nouls("state", (NoulQuestion(id="q", instructions="Is it?"),))
    finally:
        await client.aclose()
    assert len(asked) == 1


@pytest.mark.parametrize(
    ("words", "kind", "status"),
    [
        ("You used all included Pro usage", ProviderQuotaError, 429),
        ("you have reached your weekly usage limit", ProviderWindowError, 429),
        ("unauthorized", ProviderAuthError, 401),
        ("minimax-m2.7 was retired on November 9", ProviderHttpError, 410),
    ],
    ids=["spent", "window", "unauthorized", "retired"],
)
def test_ollamas_words_inside_a_stream_say_what_failed(words: str, kind: type[ProviderHttpError], status: int) -> None:
    with pytest.raises(ProviderHttpError) as failed:
        apply_chunk(initial_state("m"), {"error": words}, {})
    assert type(failed.value) is kind and failed.value.status == status


@pytest.mark.parametrize(
    ("body", "words"),
    [
        ({"error": {"type": "invalid_request_error", "code": "model_not_found", "message": ""}}, ": model_not_found"),
        ({"error": {"type": "invalid_request_error"}}, ": invalid_request_error"),
        ({"error": {"code": 400}}, ""),
        ({"error": {"code": "model_not_found", "message": "no such model"}}, ": no such model"),
    ],
)
async def test_an_error_that_says_only_its_code_is_told_by_it(body: JsonObject, words: str) -> None:
    """Item 3765: the owner read "provider answered HTTP 400" while the answer named what was wrong."""
    with pytest.raises(ProviderHttpError) as refused:
        await raise_for_provider_status(httpx.Response(400, json=body), {}, classify_generic)
    assert refused.value.message == f"provider answered HTTP 400{words}"


async def test_a_redirect_is_not_followed_and_its_address_is_told_without_what_may_hold_a_key() -> None:
    asked: list[str] = []

    def move(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.host)
        return httpx.Response(307, headers={"location": "https://user:pw@new.example/v1/models/?key=sk-1#top"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(move)) as client:
        response: httpx.Response = await client.get("https://old.example/v1/models")
        with pytest.raises(ProviderHttpError) as moved:
            await raise_for_provider_status(response, {}, classify_generic)
    assert "HTTP 307: it sends the call on to https://new.example/v1/models/, " in moved.value.message
    assert "sk-1" not in str(moved.value) and "pw" not in str(moved.value)
    assert asked == ["old.example"]
