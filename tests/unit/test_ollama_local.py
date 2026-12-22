"""The Ollama on this Mac in every model list (item 2203): only its models that can chat are listed, the models the
configuration names that it lacks are said, and a pull the owner starts runs in the daemon against a stand-in Ollama
server on this Mac (a real HTTP server on 127.0.0.1, no network beyond it)."""

import asyncio
import json
from collections.abc import AsyncIterator, Iterator

import httpx
import pytest
from ollama_stand_in import EMBEDDER, REFUSAL, REFUSED, OllamaState, ollama_stand_in

from dotagent.config import AppConfig, OllamaConfig, load_default_config
from dotagent.core.errors import ProviderHttpError
from dotagent.llm.ollama import OllamaProvider, RetiredModels, is_cloud_model, num_ctx_for, parse_model_details
from dotagent.llm.ollama_local import (
    PullState,
    apply_pull_line,
    failed_pull,
    is_pull_name,
    missing_models,
    named_ollama_models,
    started_pull,
    unfinished_pull,
)
from dotagent.server.ollama_pulls import OllamaPulls
from dotagent.server.routes_system import _provider_models
from dotagent.server.views import ProviderModels

_CHAT: str = "gemma4:cloud"


# ------------------------------------------------------------------ pure parts


def test_an_embedding_model_cannot_chat_and_every_other_model_can() -> None:
    def chats(capabilities: list[str] | None) -> bool:
        shown: dict[str, list[str]] = {} if capabilities is None else {"capabilities": capabilities}
        return parse_model_details("m", shown).chat  # type: ignore[arg-type]  # a list of str is JSON

    assert not chats(["embedding"])
    assert chats(["completion", "tools"])
    assert chats(["completion", "embedding"])
    assert chats(["tools"]), "a model that names no embedding is taken to chat"
    assert chats(None), "a server too old to list capabilities says nothing, and its models chat as before"


def test_a_cloud_model_of_ollama_is_told_by_its_tag_in_either_form() -> None:
    """Item 221: a model on Ollama's servers is tagged ``cloud`` or ``-cloud`` and is asked for ``num_ctx_cloud``."""
    ollama: OllamaConfig = load_default_config().providers.ollama
    for model in ("kimi-k3:cloud", "gpt-oss:120b-cloud", "mistral-large-3:675b-cloud"):
        assert is_cloud_model(model) and num_ctx_for(model, ollama) == ollama.num_ctx_cloud, model
    for model in ("gpt-oss:20b", "qwen3:latest", "cloud:8b", "cloud", ":cloud"):
        assert not is_cloud_model(model) and num_ctx_for(model, ollama) == ollama.num_ctx, model


def test_the_configured_ollama_models_are_named_once_in_the_order_they_come() -> None:
    base: AppConfig = load_default_config()
    models = base.models.model_copy(
        update={
            "main": "ollama:bonsai-2:9b",
            "helpers": ["ollama:deepseek-v4.1-flash:1017-cloud"],
            "standby": ["ollama:gemma4:cloud", "google:gemini-3.8-flash"],
        }
    )
    review = base.code_review.model_copy(
        update={"model": "claude_code:opus", "fallback": ["ollama:gemma4:cloud"], "small_model": ""}
    )
    assert named_ollama_models(models, review) == (
        "bonsai-2:9b",
        "deepseek-v4.1-flash:1017-cloud",
        "gemma4:cloud",
    )


def test_a_model_is_missing_unless_the_server_lists_it_and_a_name_without_a_tag_is_latest() -> None:
    named: tuple[str, ...] = ("bonsai-2:9b", "bge-m3", "gemma4:cloud")
    assert missing_models(named, ("bge-m3:latest",)) == ("bonsai-2:9b", "gemma4:cloud")
    assert missing_models(named, ("bonsai-2:9b", "bge-m3:latest", "gemma4:cloud")) == ()
    # The colon of a registry's port is no tag's (item 3759).
    of_a_registry: tuple[str, ...] = ("localhost:5000/m", "hf.co/user/repo")
    assert missing_models(of_a_registry, ("localhost:5000/m:latest", "hf.co/user/repo:latest")) == ()
    assert missing_models(("localhost:5000/m:8b",), ("localhost:5000/m:latest",)) == ("localhost:5000/m:8b",)


def test_only_a_name_ollama_takes_is_pulled() -> None:
    for name in ("qwen3:8b", "gemma4:cloud", "jaahas/qwen3.5-uncensored:9b", "hf.co/user/repo:Q4_K_M", "llama3"):
        assert is_pull_name(name), name
    for name in ("", " qwen3", "qwen3 8b", "a;rm", "$(x)", "-flag", "a:b:c", "x" * 201):
        assert not is_pull_name(name), name


def test_the_progress_lines_move_the_pull_and_its_last_line_ends_it() -> None:
    state: PullState = started_pull("qwen3:8b", 1.0)
    state = apply_pull_line(state, {"status": "pulling manifest"}, 2.0)
    assert (state.status, state.completed, state.total, state.done) == ("pulling manifest", 0, 0, False)
    state = apply_pull_line(state, {"status": "pulling a1", "digest": "a1", "total": 1000, "completed": 400}, 3.0)
    assert (state.completed, state.total) == (400, 1000)
    assert apply_pull_line(state, {"digest": "a1"}, 3.5) == state, "a line with no status changes nothing"
    done: PullState = apply_pull_line(state, {"status": "success"}, 4.0)
    assert done.done and done.error is None and done.ended_at == 4.0
    failed: PullState = apply_pull_line(state, {"error": REFUSAL}, 4.0)
    assert failed.done and failed.error == REFUSAL
    cut: PullState = unfinished_pull(state, 5.0)
    assert cut.done and cut.error is not None, "a stream that ended before success is a failure"
    assert unfinished_pull(done, 5.0) == done
    # A pull that ended stays as it ended, whatever comes after (item 3759).
    assert apply_pull_line(done, {"error": REFUSAL}, 5.0) == done == failed_pull(done, "the connection broke", 5.0)
    assert apply_pull_line(failed, {"status": "success"}, 5.0) == failed


# ------------------------------------------------------------------ a stand-in Ollama on this Mac


@pytest.fixture
def ollama() -> Iterator[tuple[OllamaState, str]]:
    with ollama_stand_in() as served:
        yield served


def _provider(base_url: str) -> OllamaProvider:
    config: OllamaConfig = load_default_config().providers.ollama.model_copy(update={"base_url": base_url})
    return OllamaProvider(config, None, RetiredModels())


class _Router:
    def __init__(self, provider: OllamaProvider) -> None:
        self._provider: OllamaProvider = provider

    async def provider(self, name: str) -> OllamaProvider:
        return self._provider


async def _listed(provider: OllamaProvider, main: str) -> ProviderModels:
    config: AppConfig = load_default_config()
    models = config.models.model_copy(update={"main": main, "helpers": [], "standby": []})
    return await _provider_models(
        _Router(provider),  # type: ignore[arg-type]  # the one method the listing calls
        "ollama",
        config.models.effort,
        models,
        config.code_review.model_copy(update={"model": "claude_code:opus", "fallback": [], "small_model": ""}),
    )


async def _settled(pulls: OllamaPulls, model: str) -> PullState:
    for _ in range(200):
        found: list[PullState] = [state for state in pulls.all() if state.model == model]
        if found and found[0].done:
            return found[0]
        await asyncio.sleep(0.02)
    raise AssertionError(f"the pull of {model} did not end")


async def test_an_ollama_with_only_an_embedding_model_is_listed_empty_with_its_pull_and_what_it_lacks(
    ollama: tuple[OllamaState, str],
) -> None:
    _, base_url = ollama
    provider: OllamaProvider = _provider(base_url)
    try:
        view: ProviderModels = await _listed(provider, f"ollama:{_CHAT}")
    finally:
        await provider.aclose()
    assert view.error is None and view.models == [], "the embedding model is no chat model"
    assert view.pull and view.missing == [_CHAT]


async def test_a_pull_the_owner_starts_runs_to_its_end_and_the_model_is_listed_after(
    ollama: tuple[OllamaState, str],
) -> None:
    server, base_url = ollama
    provider: OllamaProvider = _provider(base_url)

    async def local() -> OllamaProvider:
        return provider

    pulls: OllamaPulls = OllamaPulls(local)
    try:
        first: PullState = pulls.start(_CHAT)
        again: PullState = pulls.start(_CHAT)
        assert first.model == again.model == _CHAT and not first.done
        done: PullState = await _settled(pulls, _CHAT)
        assert done.error is None and done.status == "success"
        assert server.pulled == [_CHAT], "a model asked again while its pull ran was not pulled twice"
        view: ProviderModels = await _listed(provider, f"ollama:{_CHAT}")
        assert [option.ref for option in view.models] == [f"ollama:{_CHAT}"] and view.missing == []
    finally:
        await provider.aclose()


async def test_a_pull_the_registry_refuses_ends_on_its_words_and_nothing_is_added(
    ollama: tuple[OllamaState, str],
) -> None:
    server, base_url = ollama
    provider: OllamaProvider = _provider(base_url)

    async def local() -> OllamaProvider:
        return provider

    pulls: OllamaPulls = OllamaPulls(local)
    try:
        pulls.start(REFUSED)
        failed: PullState = await _settled(pulls, REFUSED)
    finally:
        await provider.aclose()
    assert failed.error == REFUSAL
    assert server.installed == [EMBEDDER]


async def test_a_connection_that_breaks_after_success_neither_fails_nor_repeats_the_pull() -> None:
    asked: list[str] = []

    class _Breaks(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield b'{"status": "pulling manifest"}\n{"status": "success"}\n'
            raise httpx.ReadError("the connection broke")

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        return httpx.Response(200, stream=_Breaks())

    provider: OllamaProvider = _provider("http://127.0.0.1:9")
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(answer))

    async def local() -> OllamaProvider:
        return provider

    pulls: OllamaPulls = OllamaPulls(local)
    try:
        pulls.start(_CHAT)
        done: PullState = await _settled(pulls, _CHAT)
    finally:
        await provider.aclose()
    assert (done.status, done.error, asked) == ("success", None, ["/api/pull"])


async def test_one_model_that_cannot_be_described_leaves_the_others_listed_and_few_are_asked_at_once() -> None:
    at_once: list[int] = []
    asking: set[str] = set()

    async def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": f"m{number}"} for number in range(12)]})
        model: str = json.loads(request.content)["model"]
        asking.add(model)
        at_once.append(len(asking))
        for _ in range(3):
            await asyncio.sleep(0)
        asking.discard(model)
        if model == "m3":
            return httpx.Response(400, json={"error": "a broken template"})
        return httpx.Response(200, json={"capabilities": ["completion", "tools"]})

    provider: OllamaProvider = _provider("http://127.0.0.1:9")
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    try:
        view: ProviderModels = await _listed(provider, "ollama:m1")
        assert len(view.models) == 11 and "ollama:m3" not in [option.ref for option in view.models]
        assert view.error is not None and "m3" in view.error and "a broken template" in view.error
        assert max(at_once) == 4
        # Who takes a model the list lacks as one the server lacks (the doctor) is told that the list failed.
        with pytest.raises(ProviderHttpError, match="a broken template"):
            await provider.list_models()
    finally:
        await provider.aclose()


async def test_a_server_that_does_not_answer_fails_the_pull_with_why() -> None:
    provider: OllamaProvider = _provider("http://127.0.0.1:9")
    provider._client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _request: httpx.Response(500, text="boom"))
    )

    async def local() -> OllamaProvider:
        return provider

    pulls: OllamaPulls = OllamaPulls(local)
    try:
        pulls.start(_CHAT)
        failed: PullState = await _settled(pulls, _CHAT)
    finally:
        await provider.aclose()
    assert failed.error is not None and "500" in failed.error and "boom" in failed.error


async def test_the_server_is_asked_its_list_once_and_a_failure_fails_ollama_alone_not_the_list() -> None:
    tags: list[int] = []

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            tags.append(1)
            return httpx.Response(200, json={"models": [{"name": _CHAT}]})
        return httpx.Response(500, text="restarting")

    # One try per call: the failure asked about is the description's, not how often it is retried, and the default
    # six tries waited out their pauses (about 23 s) before the list was told.
    config: OllamaConfig = load_default_config().providers.ollama.model_copy(
        update={"base_url": "http://127.0.0.1:11434", "attempts": 1}
    )
    provider: OllamaProvider = OllamaProvider(config, None, RetiredModels())
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    try:
        view: ProviderModels = await _listed(provider, f"ollama:{_CHAT}")
    finally:
        await provider.aclose()
    assert len(tags) == 1, "what the server lacks is told from the list it gave for its models"
    assert view.error is not None and "500" in view.error and view.models == [] and not view.pull
