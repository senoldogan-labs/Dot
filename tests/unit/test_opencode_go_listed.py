"""A model Go lists but Dot's catalog does not know takes its route and traits from Go's own list (item 4145):
the picker shows its levels, the request carries them on the route that can say them, and the catalog still
corrects the list where the two differ. A list that cannot be read leaves a call as it was before the list."""

import json

import pytest

from dotagent.config import GoRoute, OpenCodeGoConfig
from dotagent.core.errors import ProviderError, ProviderTransportError
from dotagent.core.types import JsonObject
from dotagent.llm import opencode_go
from dotagent.llm.opencode_go import OpenCodeGoProvider, listed_go_model
from dotagent.llm.types import ChatRequest, Effort, ModelReply, StreamDelta, empty_usage, user_message


def _entry(**fields: object) -> JsonObject:
    base: JsonObject = {
        "id": "new-model",
        "type": "chat",
        "modalities": {"input": ["text", "image/png"], "output": ["text"]},
        "capabilities": {
            "tools": {"supported": True},
            "reasoning": {"supported": True, "effort": ["low", "high", "max"]},
            "temperature": True,
        },
        "limit": {"context": 200_000, "output": 65_536},
        "cost": {"text": {"input": {"price": 1.0}, "output": {"price": 2.0}}},
        "api": {"chat-completions": {}},
        "recommended_api": "chat-completions",
    }
    return {**base, **fields}  # type: ignore[return-value]


_LIST: JsonObject = {
    "data": [
        _entry(id="new-chat"),
        _entry(
            id="new-messages-switch",
            api={"messages": {}},
            recommended_api="messages",
            capabilities={
                "tools": {"supported": True},
                "reasoning": {"supported": True, "toggle": True},
                "temperature": False,
            },
        ),
        _entry(
            id="new-messages-levels",
            api={"messages": {}},
            recommended_api="messages",
            capabilities={
                "tools": {"supported": True},
                "reasoning": {"supported": True, "toggle": True, "effort": ["low", "high"]},
                "temperature": True,
            },
        ),
        _entry(
            id="new-responses",
            api={"responses": {}},
            recommended_api="responses",
            capabilities={
                "tools": {"supported": True},
                "reasoning": {"supported": True, "effort": ["low", "high"]},
            },
            cost={"text": {"input": {"price": 0}, "output": {"price": 0}}},
        ),
        # The recommended route is one Dot cannot speak, but the list also names routes it can (item 4153).
        _entry(
            id="new-elsewhere-first",
            recommended_api="interactions",
            api={"interactions": {}, "messages": {}, "chat-completions": {}},
        ),
        # A switch the listed route cannot send, kept for an override to a route that can (item 4153).
        _entry(
            id="new-chat-switch",
            capabilities={
                "tools": {"supported": True},
                "reasoning": {"supported": True, "toggle": True},
                "temperature": True,
            },
        ),
        _entry(id="a-decision", type="decision", recommended_api="systemone", api={"systemone": {}}),
        _entry(id="an-embedding", type="embedding", recommended_api="embeddings", api={"embeddings": {}}),
        _entry(id="elsewhere", recommended_api="interactions", api={"interactions": {}, "generate-content": {}}),
        # The catalog corrects the list: this one is listed with labels the catalog deliberately does not offer.
        _entry(id="glm-5.3"),
        _entry(
            id="deepseek-v4-pro",
            capabilities={
                "tools": {"supported": True},
                "reasoning": {"supported": True, "effort": ["high", "max"]},
                "temperature": True,
            },
        ),
    ]
}


def _provider(
    monkeypatch: pytest.MonkeyPatch,
    listing: JsonObject | Exception,
    overrides: dict[str, GoRoute] | None = None,
) -> tuple[OpenCodeGoProvider, list[tuple[str, JsonObject]]]:
    for name in (
        "NO_PROXY",
        "no_proxy",
        "HTTP_PROXY",
        "http_proxy",
        "HTTPS_PROXY",
        "https_proxy",
        "ALL_PROXY",
        "all_proxy",
    ):
        monkeypatch.delenv(name, raising=False)
    reads: list[int] = []

    async def fake_get_json(*_args: object, **_kwargs: object) -> JsonObject:
        reads.append(1)
        if isinstance(listing, Exception):
            raise listing
        return listing

    sent: list[tuple[str, JsonObject]] = []

    async def fake_stream(_client: object, url: str, payload: str, *_args: object, **_kwargs: object) -> ModelReply:
        sent.append((url, json.loads(payload)))
        return ModelReply(
            model="x",
            text="ok",
            thinking="",
            tool_calls=(),
            usage=empty_usage(),
            finish="stop",
            raw_finish="",
            raw=(),
        )

    monkeypatch.setattr(opencode_go, "get_json", fake_get_json)
    monkeypatch.setattr(opencode_go, "stream_model_reply", fake_stream)
    config = OpenCodeGoConfig(
        base_url="https://opencode.ai/zen/go/v1",
        api_key_env="OPENCODE_API_KEY",
        route_overrides=overrides or {},
        models_ttl_s=3600.0,
        connect_timeout_s=5.0,
        read_timeout_s=30.0,
        attempts=1,
        max_concurrent=1,
    )
    provider = OpenCodeGoProvider(config, "test-key")
    provider._test_reads = reads  # type: ignore[attr-defined]
    return provider, sent


def _request(model: str, effort: Effort, temperature: float | None = 0.5) -> ChatRequest:
    return ChatRequest(
        model=model,
        messages=(user_message("Merhaba", ()),),
        tools=(),
        temperature=temperature,
        max_output_tokens=None,
        effort=effort,
        speed="standard",
        session_key="",
        cache_mark=None,
        prompt_reuse="single",
    )


async def _discard(_delta: StreamDelta) -> None:
    return None


def test_a_listed_entry_reads_as_the_list_says() -> None:
    model = listed_go_model(_entry())
    assert model is not None
    assert model.route == "chat"
    assert model.traits.vision is True
    assert model.traits.max_output_tokens == 65_536
    assert model.traits.efforts == ("low", "high", "max")
    assert model.traits.temperature is True
    assert model.free is False
    # One label is no choice, and a route Dot cannot speak is left out whole.
    one = listed_go_model(
        _entry(
            capabilities={
                "tools": {"supported": True},
                "reasoning": {"supported": True, "effort": ["max"]},
                "temperature": True,
            }
        )
    )
    assert one is not None and one.traits.efforts == ()
    assert listed_go_model(_entry(recommended_api="interactions", api={"interactions": {}})) is None
    assert listed_go_model(_entry(recommended_api="interactions", api={})) is None, "its one route is not Dot's"
    assert listed_go_model(_entry(type="decision")) is None


async def test_a_new_chat_model_shows_and_sends_its_listed_levels(monkeypatch: pytest.MonkeyPatch) -> None:
    provider, sent = _provider(monkeypatch, _LIST)
    try:
        infos = {info.id: info for info in await provider.list_models()}
        assert infos["new-chat"].efforts == ("low", "high", "max")
        assert infos["new-chat"].vision is True
        assert "a-decision" not in infos and "an-embedding" not in infos and "elsewhere" not in infos
        await provider.complete(_request("new-chat", "high"), _discard)
    finally:
        await provider.aclose()
    url, body = sent[0]
    assert url.endswith("/chat/completions")
    assert body["reasoning_effort"] == "high"


async def test_a_new_messages_model_sends_its_switch_and_its_levels(monkeypatch: pytest.MonkeyPatch) -> None:
    provider, sent = _provider(monkeypatch, _LIST)
    try:
        infos = {info.id: info for info in await provider.list_models()}
        assert infos["new-messages-switch"].efforts == ("off", "on")
        assert infos["new-messages-levels"].efforts == ("off", "low", "high")
        await provider.complete(_request("new-messages-switch", "off"), _discard)
        await provider.complete(_request("new-messages-switch", "on"), _discard)
        await provider.complete(_request("new-messages-levels", "high"), _discard)
        await provider.complete(_request("new-messages-levels", "off"), _discard)
    finally:
        await provider.aclose()
    bodies = [body for _url, body in sent]
    assert all(url.endswith("/messages") for url, _body in sent)
    assert bodies[0]["thinking"] == {"type": "disabled"} and "output_config" not in bodies[0]
    assert bodies[1]["thinking"] == {"type": "adaptive"} and "output_config" not in bodies[1]
    assert bodies[2]["thinking"] == {"type": "adaptive"}
    assert bodies[2]["output_config"] == {"effort": "high"}
    assert bodies[3]["thinking"] == {"type": "disabled"} and "output_config" not in bodies[3]
    # The switch model takes no temperature, so none is sent even though the request names one.
    assert "temperature" not in bodies[0]


async def test_a_new_responses_model_sends_its_level_and_no_unlisted_temperature(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider, sent = _provider(monkeypatch, _LIST)
    try:
        info = await provider.model_info("new-responses")
        assert info.efforts == ("low", "high")
        assert info.free is True  # both listed prices are zero, though the id has no free ending
        await provider.complete(_request("new-responses", "low"), _discard)
    finally:
        await provider.aclose()
    url, body = sent[0]
    assert url.endswith("/responses")
    assert body["reasoning"]["effort"] == "low"
    assert "temperature" not in body  # the list does not say it takes one


async def test_the_catalog_corrects_the_list_and_an_override_corrects_both(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider, sent = _provider(monkeypatch, _LIST, overrides={"new-chat": "responses"})
    try:
        infos = {info.id: info for info in await provider.list_models()}
        assert infos["glm-5.3"].efforts == ()
        assert infos["deepseek-v4-pro"].efforts == ()
        await provider.complete(_request("glm-5.3", "high"), _discard)
        await provider.complete(_request("new-chat", "high"), _discard)
    finally:
        await provider.aclose()
    assert "reasoning_effort" not in sent[0][1]
    assert sent[1][0].endswith("/responses")
    assert sent[1][1]["reasoning"]["effort"] == "high"


async def test_a_model_recommended_elsewhere_takes_the_first_route_dot_speaks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider, sent = _provider(monkeypatch, _LIST)
    try:
        infos = {info.id: info for info in await provider.list_models()}
        assert "new-elsewhere-first" in infos
        await provider.complete(_request("new-elsewhere-first", "high"), _discard)
    finally:
        await provider.aclose()
    # `messages` is the first route in the list's `api` that Dot speaks, before `chat-completions`.
    assert sent[0][0].endswith("/messages")


async def test_an_override_moves_the_thinking_switch_with_the_route(monkeypatch: pytest.MonkeyPatch) -> None:
    # A Messages switch overridden to Chat is not sent there, and is not offered there either; the levels
    # beside a switch stay, without the `off` the Messages route added below them.
    provider, sent = _provider(
        monkeypatch, _LIST, overrides={"new-messages-switch": "chat", "new-messages-levels": "chat"}
    )
    try:
        infos = {info.id: info for info in await provider.list_models()}
        assert infos["new-messages-switch"].efforts == ()
        assert infos["new-messages-levels"].efforts == ("low", "high")
        await provider.complete(_request("new-messages-switch", "off"), _discard)
        await provider.complete(_request("new-messages-levels", "off"), _discard)
    finally:
        await provider.aclose()
    assert all(url.endswith("/chat/completions") for url, _body in sent)
    assert "thinking" not in sent[0][1] and "reasoning_effort" not in sent[0][1]
    assert sent[1][1]["reasoning_effort"] == "low"
    # The other way: a switch the listed Chat route could not send is offered and sent once the owner
    # overrides the model to Messages.
    provider, sent = _provider(monkeypatch, _LIST, overrides={"new-chat-switch": "messages"})
    try:
        info = await provider.model_info("new-chat-switch")
        assert info.efforts == ("off", "on")
        await provider.complete(_request("new-chat-switch", "off"), _discard)
        await provider.complete(_request("new-chat-switch", "on"), _discard)
    finally:
        await provider.aclose()
    assert all(url.endswith("/messages") for url, _body in sent)
    assert sent[0][1]["thinking"] == {"type": "disabled"}
    assert sent[1][1]["thinking"] == {"type": "adaptive"}


async def test_a_model_of_the_catalog_waits_for_no_list(monkeypatch: pytest.MonkeyPatch) -> None:
    provider, sent = _provider(monkeypatch, _LIST)
    try:
        await provider.model_info("glm-5.3")
        await provider.complete(_request("glm-5.3", "off"), _discard)
        assert provider._test_reads == []  # type: ignore[attr-defined]
    finally:
        await provider.aclose()
    assert len(sent) == 1


async def test_an_unreadable_list_leaves_a_call_as_it_was(monkeypatch: pytest.MonkeyPatch) -> None:
    failure = ProviderTransportError("the list did not come", {"url": "x"})
    provider, sent = _provider(monkeypatch, failure)
    try:
        with pytest.raises(ProviderError):
            await provider.list_models()
        info = await provider.model_info("some-new-model")
        assert info.efforts == () and info.vision is False
        await provider.complete(_request("some-new-model", "high"), _discard)
        # The failed read is not retried at once for the next call.
        assert len(provider._test_reads) == 1  # type: ignore[attr-defined]
    finally:
        await provider.aclose()
    url, body = sent[0]
    assert url.endswith("/chat/completions")
    assert "reasoning_effort" not in body
    assert body["temperature"] == 0.5


@pytest.mark.parametrize("output", [0, -5])
def test_an_output_limit_that_is_not_positive_is_none_given(output: int) -> None:
    """Item 4219: ``limit.output`` -5 went to the model as ``max_tokens``."""
    model = listed_go_model(_entry(limit={"output": output}))
    assert model is not None and model.traits.max_output_tokens == 32_768


async def test_a_list_with_nothing_dot_can_use_does_not_take_a_good_ones_place(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Item 4219: a list of embedding models alone emptied the picker of every listed model until the next read."""
    answers: list[JsonObject] = [_LIST, {"data": [_entry(type="embedding")]}]
    provider, _sent = _provider(monkeypatch, _LIST)

    async def one_after_another(*_args: object, **_kwargs: object) -> JsonObject:
        return answers.pop(0)

    monkeypatch.setattr(opencode_go, "get_json", one_after_another)
    try:
        good = await provider.list_models()
        assert await provider._read_list() == provider._listed
        assert not answers and await provider.list_models() == good
    finally:
        await provider.aclose()
