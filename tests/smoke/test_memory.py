"""Long-term memory end to end: notes are saved and found again by meaning and by words.

The embeddings come from the real local Ollama server (``bge-m3``); the tests that need it are skipped when it is not
there. Covers recall by meaning and by words, duplicates, the notes that say nearly the same, the vectors
that belong to one embedding model, a note kept with no vector when the embedder is down, the words-only mode and
the tools the model calls. That model is multilingual: Turkish notes are found by meaning too.
"""

import asyncio
import math
import re
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.verify import new_facts
from dotagent.config import AppConfig, load_config
from dotagent.core.errors import ConfigError, ProviderAuthError, StoreError
from dotagent.core.paths import env_file_path, workspace_dir
from dotagent.core.types import JsonObject
from dotagent.memory.embedder import OpenAIEmbedder, build_embedder, build_ollama_embedder, build_openai_embedder
from dotagent.memory.service import (
    MemoryHit,
    MemoryIndex,
    Remembered,
    SavedMemory,
    close_memory_index,
    note_tokens,
    open_memory_index,
    prompt_memories,
    recall,
    save_memory,
    sync_embedding_model,
)
from dotagent.policy.engine import decide
from dotagent.policy.types import ActionInfo
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.store.db import Store
from dotagent.store.models import MemoryRecord
from dotagent.tools.base import PreparedCall, ToolResult
from dotagent.tools.context import ToolContext
from dotagent.tools.registry import tools_for_mode

pytestmark = pytest.mark.asyncio(loop_scope="module")

OLLAMA_ROOT: str = "http://localhost:11434"
EMBED_MODEL: str = "bge-m3"
MODEL_KEY: str = "memory.embed_model"

DOG: str = "The user's dog is called Biscuit and is a golden retriever."
DARK_MODE: str = "The user prefers dark mode in every code editor."
TEA: str = "Kullanıcı sabahları kahve yerine çay içmeyi tercih ediyor."
LAPTOP: str = "The user's work laptop is a MacBook Pro with an M3 chip."
WIFI: str = "The wifi network at the user's home is called Nebula."
DENTIST: str = "The user's dentist is Dr. Lindqvist in the old town."
MEETING_NOTES: str = "Toplantı notları Notion yerine Obsidian'da tutuluyor."
# Looks like a key to the policy; it is only classified here, never saved or sent anywhere.
KEY_LIKE: str = "sk-" + "Ab12Cd34" * 3
# Ollama answers the OpenAI wire format under /v1 and ignores the key, so the OpenAI embedder can run for real here.
COMPAT_KEY_ENV: str = "DOT_TEST_COMPAT_EMBED_KEY"
UNSET_KEY_ENV: str = "DOT_TEST_SURELY_UNSET_OPENAI_KEY"
# Not a credential: a made-up string the real OpenAI API refuses.
MADE_UP_KEY: str = "sk-dot-test-this-key-does-not-exist-0000000000000000"
OPENAI_EMBED_MODEL: str = "text-embedding-3-small"


def embedding_model_is_ready() -> bool:
    try:
        answer: httpx.Response = httpx.get(f"{OLLAMA_ROOT}/api/tags", timeout=2.0)
    except httpx.HTTPError:
        return False
    if answer.status_code != 200:
        return False
    return any(model["name"].startswith(EMBED_MODEL) for model in answer.json()["models"])


requires_embedder = pytest.mark.skipif(
    not embedding_model_is_ready(), reason=f"needs a local Ollama server with {EMBED_MODEL}"
)


class _Recorder:
    """Stands in for the run gate: lets every action through."""

    async def authorize(self, info: ActionInfo) -> str:
        return ""

    def add_instruction(self, text: str) -> None:
        return None


def _config(home: Path) -> AppConfig:
    """The config of ``home`` with the notes embedded by Ollama, which these tests ask for real vectors."""
    config: AppConfig = load_config(home / "config.toml")
    return config.model_copy(update={"memory": config.memory.model_copy(update={"embed_provider": "ollama"})})


def _without_embeddings(config: AppConfig) -> AppConfig:
    return config.model_copy(update={"memory": config.memory.model_copy(update={"embed_enabled": False})})


def _with_openai_embeddings(config: AppConfig, base_url: str, api_key_env: str) -> AppConfig:
    """``config`` with the notes embedded by the OpenAI connector, which reads its key from ``api_key_env``."""
    openai = config.providers.openai.model_copy(update={"base_url": base_url, "api_key_env": api_key_env})
    return config.model_copy(
        update={
            "memory": config.memory.model_copy(update={"embed_provider": "openai"}),
            "providers": config.providers.model_copy(update={"openai": openai}),
        }
    )


@asynccontextmanager
async def _opened(tmp_path: Path, config: AppConfig) -> AsyncIterator[MemoryIndex]:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    index: MemoryIndex = await open_memory_index(store, config)
    try:
        yield index
    finally:
        await close_memory_index(index)
        await store.close()


@pytest_asyncio.fixture(loop_scope="module")
async def memory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[MemoryIndex]:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    async with _opened(tmp_path, _config(tmp_path)) as index:
        yield index


@pytest_asyncio.fixture(loop_scope="module")
async def words_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[MemoryIndex]:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    async with _opened(tmp_path, _without_embeddings(_config(tmp_path))) as index:
        yield index


AGENT_RUN: str = "run_earlier_0000"
# The tokens a run's starting notes may take in these tests: room for every note of a test.
BUDGET: int = 2000


async def _save_all(index: MemoryIndex, notes: list[str]) -> None:
    for note in notes:
        await save_memory(index, note, [], None, None, None, False)


async def _best(index: MemoryIndex, query: str) -> str:
    hits: list[MemoryHit] = await recall(index, query, 3)
    assert hits, f"nothing found for {query!r}"
    return hits[0].record.content


@requires_embedder
async def test_notes_are_found_by_meaning_and_by_words(memory: MemoryIndex) -> None:
    await _save_all(memory, [DOG, DARK_MODE, TEA, LAPTOP, MEETING_NOTES])
    assert await _best(memory, "what pet does the user have?") == DOG
    assert await _best(memory, "which computer does the user work on?") == LAPTOP
    assert await _best(memory, "Biscuit") == DOG
    assert await _best(memory, "kahve") == TEA
    assert await _best(memory, "Notlarımı hangi uygulamada saklıyorum?") == MEETING_NOTES


@requires_embedder
async def test_a_query_that_fits_nothing_finds_nothing(memory: MemoryIndex) -> None:
    await _save_all(memory, [DOG, DARK_MODE, TEA, LAPTOP])
    assert await recall(memory, "quantum chromodynamics lattice gauge theory", 5) == []
    assert await recall(memory, "recipe for sourdough bread with rye flour", 5) == []


@requires_embedder
async def test_a_note_that_says_nearly_the_same_comes_back_with_the_old_one(memory: MemoryIndex) -> None:
    await _save_all(memory, ["The user lives in Istanbul.", DOG])
    moved = await save_memory(memory, "The user lives in Ankara.", [], None, None, None, False)
    assert moved.created
    assert [hit.record.content for hit in moved.similar] == ["The user lives in Istanbul."]
    assert moved.similar[0].similarity is not None
    assert moved.similar[0].similarity >= memory.config.similar_threshold
    assert (await save_memory(memory, LAPTOP, [], None, None, None, False)).similar == ()


@requires_embedder
async def test_vectors_of_another_embedding_model_are_dropped_and_made_again(memory: MemoryIndex) -> None:
    await _save_all(memory, [DOG, LAPTOP])
    assert len(await memory.store.all_memory_vectors()) == 2
    assert await memory.store.kv_get(MODEL_KEY) == EMBED_MODEL

    await memory.store.kv_set(MODEL_KEY, "an-older-model")
    await sync_embedding_model(memory)
    assert await memory.store.all_memory_vectors() == []
    assert await memory.store.kv_get(MODEL_KEY) == EMBED_MODEL

    assert await _best(memory, "what pet does the user have?") == DOG
    assert len(await memory.store.all_memory_vectors()) == 2


@requires_embedder
async def test_a_run_starts_with_the_standing_notes_and_the_ones_that_fit_its_goal(memory: MemoryIndex) -> None:
    standing: str = "Always answer the user in Turkish."
    await save_memory(memory, standing, ["core"], None, None, None, False)
    # Notes an earlier run saved: only the ones that fit the goal come along.
    for note in [DOG, LAPTOP, DARK_MODE]:
        await save_memory(memory, note, [], AGENT_RUN, None, None, False)
    related_records: tuple[MemoryRecord, ...] = (
        await prompt_memories(memory, "Take Biscuit the dog to the vet.", BUDGET, None)
    ).records
    related: list[str] = [r.content for r in related_records]
    assert related[0] == standing
    assert DOG in related
    assert len(related) == len(set(related))
    assert [
        r.content for r in (await prompt_memories(memory, "Find a recipe for sourdough bread.", BUDGET, None)).records
    ] == [standing]
    # A budget with room for the standing note alone leaves the dog's note to memory_search, and says what it
    # spent.
    tight: Remembered = await prompt_memories(
        memory, "Take Biscuit the dog to the vet.", note_tokens(related_records[0]), None
    )
    assert [r.content for r in tight.records] == [standing]
    assert tight.tokens == note_tokens(related_records[0])


async def test_a_note_of_a_run_that_fits_the_goal_reaches_the_run_however_many_notes_the_owner_wrote(
    words_only: MemoryIndex,
) -> None:
    """Item 154: each group of notes has its own share of the budget, so the owner's notes, which reach every run, do
    not crowd out a note of a run that fits the goal."""
    places: list[str] = [
        f"shelf {number} of the cupboard number {number * 7 % 41} in room {number % 9}" for number in range(40)
    ]
    for place in places:
        await save_memory(
            words_only,
            f"The owner keeps the paper records of the year in {place}, sorted by month, with the receipts in an "
            "envelope at the back and the warranty cards in a folder of their own, labelled by the shop.",
            [],
            None,
            None,
            None,
            False,
        )
    saved: str = "Convert invoices to text with pdftotext -layout, so that their tables keep the columns."
    await save_memory(words_only, saved, [], AGENT_RUN, None, None, False)
    given: list[str] = [
        r.content for r in (await prompt_memories(words_only, "Convert the invoices to text.", BUDGET, None)).records
    ]
    assert saved in given
    assert 0 < len(given) - 1 < len(places), "the owner's notes come along as far as their share and what is left"


async def test_a_failing_embedder_saves_the_note_without_a_vector(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A provider that cannot be reached does not lose the note: it is stored with no vector, for backfill."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    config: AppConfig = _config(tmp_path)
    broken: AppConfig = config.model_copy(
        update={
            "providers": config.providers.model_copy(
                update={"ollama": config.providers.ollama.model_copy(update={"base_url": "http://127.0.0.1:9"})}
            )
        }
    )
    async with _opened(tmp_path, broken) as index:
        saved: SavedMemory = await save_memory(index, DOG, [], None, None, None, False)
        assert saved.created
        assert saved.record.content == DOG
        assert await index.store.all_memory_vectors() == []
        assert await index.store.count_memories() == 1


@requires_embedder
async def test_the_openai_embedder_gets_the_vectors_of_the_native_route_over_the_openai_wire_format(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    monkeypatch.setenv(COMPAT_KEY_ENV, "ollama-ignores-this")
    config: AppConfig = _with_openai_embeddings(_config(tmp_path), f"{OLLAMA_ROOT}/v1", COMPAT_KEY_ENV)
    over_openai: OpenAIEmbedder = await build_openai_embedder(config)
    native = await build_ollama_embedder(config)
    try:
        texts: list[str] = [DOG, TEA, LAPTOP]
        agreement: list[float] = [
            round(math.sumprod(first, second), 3)
            for first, second in zip(await over_openai.embed(texts), await native.embed(texts), strict=True)
        ]
        assert agreement == [1.0, 1.0, 1.0]
        assert await over_openai.embed([]) == []
        assert (await over_openai.served_model()).startswith(EMBED_MODEL)
    finally:
        await over_openai.aclose()
        await native.aclose()


@requires_embedder
async def test_the_openai_provider_setting_drives_the_whole_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    monkeypatch.setenv(COMPAT_KEY_ENV, "ollama-ignores-this")
    config: AppConfig = _with_openai_embeddings(_config(tmp_path), f"{OLLAMA_ROOT}/v1", COMPAT_KEY_ENV)
    async with _opened(tmp_path, config) as index:
        assert isinstance(index.embedder, OpenAIEmbedder)
        await _save_all(index, [DOG, LAPTOP, TEA])
        assert await _best(index, "what pet does the user have?") == DOG
        assert await index.store.kv_get(MODEL_KEY) == EMBED_MODEL
        assert len(await index.store.all_memory_vectors()) == 3


async def test_the_openai_provider_without_a_key_is_an_error_and_never_a_change_of_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    monkeypatch.delenv(UNSET_KEY_ENV, raising=False)
    config: AppConfig = _with_openai_embeddings(_config(tmp_path), "https://api.openai.com/v1", UNSET_KEY_ENV)
    with pytest.raises(ConfigError) as caught:
        await build_embedder(config)
    assert caught.value.context["name"] == UNSET_KEY_ENV
    assert "dotx auth set" in str(caught.value.context["hint"])


@pytest.mark.internet
async def test_the_real_openai_api_refuses_a_made_up_key_with_a_typed_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Proves the URL paths and the error mapping of the OpenAI embedder against the real service; no credential."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    openai = _config(tmp_path).providers.openai
    embedder: OpenAIEmbedder = OpenAIEmbedder(openai, MADE_UP_KEY, None, None, OPENAI_EMBED_MODEL)
    try:
        with pytest.raises(ProviderAuthError) as embedding:
            await embedder.embed(["ping"])
        with pytest.raises(ProviderAuthError) as listing:
            await embedder.served_model()
    finally:
        await embedder.aclose()
    assert embedding.value.status == 401
    assert embedding.value.context["url"] == "https://api.openai.com/v1/embeddings"
    assert "invalid_api_key" in str(embedding.value.context["response_body"])
    assert listing.value.context["url"] == f"https://api.openai.com/v1/models/{OPENAI_EMBED_MODEL}"


async def test_a_note_whose_time_ran_out_is_neither_handed_nor_found_until_it_is_saved_again(
    words_only: MemoryIndex,
) -> None:
    """Item 306: a note saved for a while is handed and found while it holds; once its time ran out a run starts
    without it and a search no longer finds it; saved again (it holds again) it is back."""
    trip: str = "The user is in Helsinki for a conference until Friday."
    now: float = time.time()
    held = await save_memory(words_only, trip, [], AGENT_RUN, None, now + 3 * 86400.0, False)
    assert [hit.record.content for hit in await recall(words_only, "Helsinki conference", 5)] == [trip]
    assert trip in [record.content for record in (await prompt_memories(words_only, "Helsinki", BUDGET, None)).records]
    await words_only.store.wake_memory(held.record.id, held.record.tags, now, now - 1.0)
    assert await recall(words_only, "Helsinki conference", 5) == []
    assert (await prompt_memories(words_only, "Helsinki", BUDGET, None)).records == ()
    again = await save_memory(words_only, trip, [], AGENT_RUN, None, None, False)
    assert not again.created and again.record.expires_at is None
    assert [hit.record.content for hit in await recall(words_only, "Helsinki conference", 5)] == [trip]


async def test_a_word_found_in_most_notes_does_not_make_a_match(words_only: MemoryIndex) -> None:
    await _save_all(words_only, [DOG, LAPTOP, DARK_MODE, WIFI])
    assert [hit.record.content for hit in await recall(words_only, "user Biscuit", 5)] == [DOG]
    assert await recall(words_only, "the user", 5) == []


async def test_a_note_must_be_a_single_short_fact(words_only: MemoryIndex) -> None:
    with pytest.raises(StoreError, match="empty"):
        await save_memory(words_only, " \n ", [], None, None, None, False)
    with pytest.raises(StoreError, match=str(words_only.config.max_chars)):
        await save_memory(words_only, "word " * 200, [], None, None, None, False)
    assert await words_only.store.count_memories() == 0


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    home: Path = tmp_path_factory.mktemp("home")
    patch.setenv("DOT_HOME", str(home))
    built: Runtime = await build_runtime(_config(home))
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


async def _prepare(runtime: Runtime, name: str, arguments: JsonObject) -> tuple[PreparedCall, ToolContext]:
    ctx: ToolContext = ToolContext(
        runtime=runtime,
        browser=runtime.browser,
        run_id="memory-test",
        agent_id=None,
        thread_id="memory-test",
        mode="task",
        approvals="ask",
        questions="wait",
        workspace=workspace_dir(),
        gate=_Recorder(),
        cancel=asyncio.Event(),
        output_chars=runtime.config.agent.tool_output_chars,
        facts=new_facts,
    )
    # The tools that wrote the notes are the actions of ``memory`` (item 2775): a call is named by the tool it was.
    if name in {"memory_save", "memory_update", "memory_forget"}:
        return await runtime.registry.tools["memory"].prepare(
            {"action": name.removeprefix("memory_"), **arguments}, ctx
        ), ctx
    return await runtime.registry.tools[name].prepare(arguments, ctx), ctx


async def _call(runtime: Runtime, name: str, arguments: JsonObject) -> tuple[ToolResult, ActionInfo]:
    prepared, ctx = await _prepare(runtime, name, arguments)
    return await prepared.run(ctx), prepared.action


@requires_embedder
async def test_the_model_can_save_search_and_forget_notes(runtime: Runtime) -> None:
    saved, action = await _call(runtime, "memory_save", {"content": WIFI, "tags": ["Home"]})
    assert not saved.is_error
    assert (action.tool, action.kind, action.risk, action.flags) == (
        "memory_save",
        "memory_write",
        "low",
        ("persistence",),
    )
    identified: re.Match[str] | None = re.match(r"Saved: \[(\w+)\] ", saved.text)
    assert identified is not None, saved.text
    assert re.search(r" #home \((you saved it|the user wrote it), \d{4}-\d{2}-\d{2}\)$", saved.text), saved.text

    found, action = await _call(runtime, "memory_search", {"query": "what is the name of the wifi network at home?"})
    assert WIFI in found.text
    assert not found.untrusted
    assert (action.kind, action.risk) == ("memory_read", "safe")

    # The search handed the run the note: its words saved again are recall's echo, not saved (item 1866).
    again, _ = await _call(runtime, "memory_save", {"content": WIFI, "tags": []})
    assert again.text.startswith("Not saved: these are the words of a note you were handed"), again.text
    assert identified.group(1) in again.text
    assert await runtime.store.count_memories() == 1

    renamed: str = WIFI.replace("Nebula", "Orion")
    updated, action = await _call(
        runtime, "memory_update", {"memory_id": identified.group(1), "content": renamed, "tags": ["home"]}
    )
    assert updated.text.startswith(f"Updated: [{identified.group(1)}] {renamed}"), updated.text
    assert action.kind == "memory_write"
    moved, _ = await _call(runtime, "memory_search", {"query": "what is the name of the wifi network at home?"})
    assert renamed in moved.text
    assert WIFI not in moved.text

    with pytest.raises(StoreError, match="not found"):
        await _call(runtime, "memory_forget", {"memory_id": "mem_missing"})
    forgotten, action = await _call(runtime, "memory_forget", {"memory_id": identified.group(1)})
    assert action.summary == f"Forget: {renamed}"
    assert forgotten.text.startswith("Forgot: ")

    gone, _ = await _call(runtime, "memory_search", {"query": "wifi network at home"})
    assert gone.text.startswith("No saved notes match")


@requires_embedder
async def test_a_run_rewrite_of_a_note_the_owner_wrote_waits_for_the_owner(runtime: Runtime) -> None:
    """Audit 2026-11-24, D1: a run's rewrite of the owner's note no longer makes it the run's; it waits beside the
    note as a proposal, which the tool says, and the note keeps the owner's words."""
    owners: SavedMemory = await save_memory(runtime.memory, DENTIST, [], None, None, None, False)
    assert owners.record.source_run is None
    rewritten: str = "The user's dentist is now Dr. Korhonen, near the station."
    updated, _ = await _call(
        runtime, "memory_update", {"memory_id": owners.record.id, "content": rewritten, "tags": []}
    )
    assert not updated.is_error, updated.text
    assert updated.text.startswith("Proposed: "), updated.text
    record: MemoryRecord = await runtime.store.get_memory(owners.record.id)
    assert (record.content, record.source_run, record.agent_id) == (DENTIST, None, None)
    assert record.proposed is not None
    assert (record.proposed.content, record.proposed.run_id, record.proposed.tainted) == (
        rewritten,
        "memory-test",
        False,
    )


async def test_the_policy_gates_what_the_model_may_remember(runtime: Runtime) -> None:
    plain, _ = await _prepare(runtime, "memory_save", {"content": DARK_MODE})
    keyed, _ = await _prepare(runtime, "memory_save", {"content": f"The OpenAI key is {KEY_LIKE}"})
    assert keyed.action.flags == ("persistence", "exfiltration")
    assert decide(plain.action, "task", False, "aggressive", [], None).verdict == "allow"
    tainted = decide(plain.action, "task", True, "aggressive", [], None)
    assert (tainted.verdict, tainted.source) == ("ask", "taint")
    refused = decide(keyed.action, "task", False, "aggressive", [], None)
    assert (refused.verdict, refused.source) == ("deny", "auto_review")
    # A research run may keep memory notes (item 34): the mode does not gate a save.
    assert decide(plain.action, "research", False, "aggressive", [], None).source == "preset"
    assert "memory" in {tool.spec.name for tool in tools_for_mode(runtime.registry, "research")}


async def test_a_note_that_holds_a_secret_is_refused_and_nothing_is_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 384: a key-like text and the daemon's own key are refused before anything is written, and the model is told
    to record where the key lives instead."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    daemon_key: str = "dot-daemon-key-0123456789"
    env_file_path().write_text(f"DOT_TEST_MEMORY_KEY={daemon_key}\n", encoding="utf-8")
    built: Runtime = await build_runtime(_config(tmp_path))
    try:
        for content in (f"The OpenAI key is {KEY_LIKE}", f"The daemon key is {daemon_key}"):
            refused, _ = await _call(built, "memory_save", {"content": content})
            assert refused.is_error, refused.text
            assert "record where the key lives" in refused.text.lower(), refused.text
        assert await built.store.count_memories() == 0
    finally:
        await close_runtime(built)


async def test_a_run_that_corrects_a_note_for_a_while_moves_its_time_and_keeps_a_lasting_one_lasting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 1143: ``memory`` action update takes ``valid_days`` as action save does, so a corrected short-lived fact
    holds from the correction rather than running out on the old clock. Without it a note keeps the time it had: a
    lasting note stays lasting and a timed one keeps its day. A pinned note keeps its time, as when its words are saved
    again."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    built: Runtime = await build_runtime(_without_embeddings(_config(tmp_path)))
    try:
        day: float = 86400.0
        old_clock: float = time.time() + day
        trip: MemoryRecord = (
            await save_memory(
                built.memory, "The user is in Lisbon until Friday.", [], "memory-test", None, old_clock, False
            )
        ).record
        lasting: MemoryRecord = (await save_memory(built.memory, DOG, [], "memory-test", None, None, False)).record
        rule: MemoryRecord = (await save_memory(built.memory, LAPTOP, [], "memory-test", None, None, False)).record
        await built.store.set_memory_pin(rule.id, time.time())

        before: float = time.time()
        moved, _ = await _call(
            built,
            "memory_update",
            {"memory_id": trip.id, "content": "The user is in Lisbon until next Friday.", "tags": [], "valid_days": 9},
        )
        assert not moved.is_error, moved.text
        record: MemoryRecord = await built.store.get_memory(trip.id)
        assert record.expires_at is not None
        assert before + 9 * day <= record.expires_at <= time.time() + 9 * day

        kept, _ = await _call(
            built, "memory_update", {"memory_id": trip.id, "content": "The user is in Lisbon, Alfama.", "tags": []}
        )
        assert not kept.is_error, kept.text
        assert (await built.store.get_memory(trip.id)).expires_at == record.expires_at

        await _call(
            built, "memory_update", {"memory_id": lasting.id, "content": DOG.replace("golden", "red"), "tags": []}
        )
        assert (await built.store.get_memory(lasting.id)).expires_at is None

        await _call(built, "memory_update", {"memory_id": rule.id, "content": LAPTOP, "tags": [], "valid_days": 2})
        assert (await built.store.get_memory(rule.id)).expires_at is None
    finally:
        await close_runtime(built)
