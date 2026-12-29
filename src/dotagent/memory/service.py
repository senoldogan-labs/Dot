"""Long-term memory: notes saved by the agent (or the user) and found again by words and by meaning.

A search runs two rankers over the same notes - BM25 over the words and cosine similarity over the embeddings - and
merges their rankings with reciprocal rank fusion, so a name or an identifier is found as reliably as a paraphrase.
Embeddings come from Dot's own model, from Ollama or from the OpenAI API (``[memory] embed_provider``); with
``embed_enabled = false`` only the words are searched, and a failing provider is never answered by the other one.
Saving a note, rewriting one and searching go on when the embedding service fails
(:class:`~dotagent.core.errors.ProviderError`, item 1254): the failure is logged, the note is stored without a vector
and the search returns what the words found. A search or a save embeds at most one batch of notes that have no vector,
then uses the vectors already stored and the words (item 1263); the searches and saves that come while that pass runs
await it instead of embedding the same notes again (item 3715).
:func:`backfill` embeds the rest, and the daemon's scheduler runs that pass in the background. A caller that must hear
the failure (the notes a run starts with, a lesson checked by meaning) still gets the error. Any other error still
fails the call.

Each stored vector belongs to the embedding model that made it. The model name is kept in the ``kv`` table, and
:func:`sync_embedding_model` drops all vectors when the configured model is another one; :func:`backfill` embeds
the notes that have no vector. A process whose model is not the one kept there (the daemon still running the model it
started with after ``dotx memory`` took the new one: item 2641) neither keeps nor compares a vector: each embedding
is checked against the kept model before it is used, and fails with
:class:`~dotagent.core.errors.EmbeddingModelChangedError`, a provider's failure, until the process is restarted. A
search covers every note by its words, and by meaning the notes that already have a vector plus that one batch.
"""

import asyncio
import re
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from sqlite3 import Error as SQLiteError
from typing import Protocol

from pydantic import ConfigDict, ValidationError

from dotagent.config import AppConfig, MemoryConfig
from dotagent.core.errors import (
    DotError,
    EmbeddingModelChangedError,
    InvalidValueError,
    ProviderError,
    RunConflict,
    StoreError,
)
from dotagent.core.learned_text import OWNER_MARK
from dotagent.core.logs import get_logger
from dotagent.core.text import estimate_text_tokens
from dotagent.core.types import FrozenModel
from dotagent.memory.embedder import Embedder, build_embedder
from dotagent.memory.ranking import Similar, Vector, fused_scores, most_similar, ranked_by_use
from dotagent.memory.words import lowercase, search_terms
from dotagent.secrets import mask_filled
from dotagent.store.db import MemoryBrief, Store
from dotagent.store.embedding_identity import EmbeddingEpoch, MemoryEmbedding
from dotagent.store.kinds import REVIEW_PLAN, KindPlan, MemoryKind, NoteKind, kind_rank
from dotagent.store.models import AwakeNotes, MemoryRecord, MemoryRewrite, MemoryScore, SeenNote

log = get_logger("dotagent.memory")

CORE_TAG: str = "core"
# The tag of a day's journal note, which the nightly reflection wrote before item 2726; a note that rests, tagged
# ``rest``, is not found by a search while the Memory page still lists it.
JOURNAL_TAG: str = "journal"
REST_TAG: str = "rest"
# The source of a note the reflection wrote before item 2726, in place of a run's id.
REFLECTION_SOURCE: str = "reflection"
# The kv key of the owner section (item 93): the lines the owner wrote about themselves.
OWNER_KEY: str = "owner.section"
# The mark the prompt puts before a line that is the owner's own, and says outranks the others (item 93), is
# :data:`dotagent.core.learned_text.OWNER_MARK`: the gate refuses it in every text Dot learns (item 587).
# How many notes one embedding call takes. One call with hundreds of them broke Ollama's model runner.
_BACKFILL_BATCH: int = 32
# How many such calls a search or a save may spend on notes that have no vector. The query, or the note being saved,
# is one more call. The rest wait for :func:`backfill`, which the scheduler runs off the request path, one such
# pass at a time.
_REQUEST_BATCHES: int = 1
_QUERY_CHARS: int = 1500
_SIMILAR_SHOWN: int = 3
_MIN_NOTE_CHARS: int = 3
_MAX_TAGS: int = 6
_TAG_CHARS: int = 32
_TAG_NOISE: re.Pattern[str] = re.compile(r"\W+")
_MIN_NOTES_FOR_SHARE: int = 4
_MAX_NOTE_SHARE: float = 0.5


@dataclass
class _EmbeddingShape:
    """Width observed at startup or on the last response; compare before taking a changed width."""

    previous: EmbeddingEpoch | None = None


class _SharedPass:
    """The request-sized pass over notes that have no vector (:func:`_request_backfill`) under way, if any."""

    def __init__(self) -> None:
        self.task: asyncio.Task[int] | None = None


@dataclass(frozen=True)
class MemoryIndex:
    """The note store plus the embedder that makes it searchable by meaning (``None`` when embeddings are off).
    ``request_pass`` is the backfill pass the searches and saves made through this index share (item 3715)."""

    store: Store
    embedder: Embedder | None
    config: MemoryConfig
    shape: _EmbeddingShape = field(default_factory=_EmbeddingShape, compare=False, repr=False)
    request_pass: _SharedPass = field(default_factory=_SharedPass, compare=False, repr=False)


def _embedding_down(purpose: str, error: ProviderError) -> None:
    """The embedding service failed for ``purpose`` (a save, a rewrite or a search). The call goes on without it."""
    log.warning(
        "memory_embedding_failed",
        purpose=purpose,
        error_type=type(error).__name__,
        error=error.message,
    )


def words_only(index: MemoryIndex) -> MemoryIndex:
    """``index`` searched by the words of its notes alone, as with embeddings off: what a run starts with when the
    embedding service failed (item 256), which the run says."""
    return MemoryIndex(store=index.store, embedder=None, config=index.config)


class MemoryHit(FrozenModel):
    """A note found by a search; ``similarity`` is its cosine to the query, ``None`` when only the words matched."""

    record: MemoryRecord
    similarity: float | None


class MemorySearch(FrozenModel):
    """What a search found and what it may have left out: ``words_only`` when the embedding service failed, ``more``
    when more notes may match than ``hits`` holds."""

    hits: tuple[MemoryHit, ...]
    words_only: bool
    more: bool


class PromptNote(Protocol):
    """A note as the start of a run reads it to choose and fit notes (item 3538): a built note (:class:`MemoryRecord`)
    or a stored note's brief (:class:`~dotagent.store.db.MemoryBrief`), which builds its record only when taken."""

    @property
    def id(self) -> str: ...

    @property
    def content(self) -> str: ...

    @property
    def tags(self) -> tuple[str, ...]: ...

    @property
    def updated_at(self) -> float: ...

    @property
    def expires_at(self) -> float | None: ...

    @property
    def tainted(self) -> bool: ...

    @property
    def kind(self) -> MemoryKind | None: ...

    @property
    def agent_id(self) -> str | None: ...

    @property
    def subject(self) -> str | None: ...

    @property
    def replaced_by(self) -> str | None: ...

    @property
    def merged_into(self) -> str | None: ...

    @property
    def rested_at(self) -> float | None: ...


def stands(record: MemoryRecord) -> bool:
    """Whether ``record`` stands for every run (item 613): tagged ``core`` and the owner's own, a note they wrote or one
    they pinned. A run may tag a note ``core`` to ask that it stand, and it stands once the owner pins it: until then it
    is handed when it fits, rests and may be proposed to be forgotten as any note of a run's. Every run of a week was
    handed the core notes runs had written of a thesis and a job search, whatever its goal, and no rule let them go."""
    return CORE_TAG in record.tags and (record.source_run is None or record.pinned_at is not None)


def visible_to(record: PromptNote, agent_id: str | None) -> bool:
    """Whether a run of the agent ``agent_id`` (``None`` for Dot) may be handed ``record`` (item 94): Dot's notes go
    to every run, an agent's own notes to its own runs alone. A note of the kind ``lesson`` goes to none: the automatic
    lessons are gone, and the ones they left stay in the notes without being handed (item 2726)."""
    return record.kind != "lesson" and (record.agent_id is None or record.agent_id == agent_id)


class SavedMemory(FrozenModel):
    """The outcome of saving: the note, whether it is new, and the existing notes that say nearly the same."""

    record: MemoryRecord
    created: bool
    similar: tuple[MemoryHit, ...]


class DraftedNote(FrozenModel):
    """A note of Dot's before it is written: its words and tags as they are kept and, when no note has the words yet,
    their vector and the notes that say nearly the same."""

    text: str
    tags: tuple[str, ...]
    vector: MemoryEmbedding | None
    similar: tuple[MemoryHit, ...]


def normalize_text(text: str) -> str:
    """A note as one line: runs of whitespace (newlines included) become a single space."""
    return " ".join(text.split())


def normalize_tags(tags: Sequence[str]) -> tuple[str, ...]:
    """Tags as short lowercase words, without duplicates. A tag never holds a comma: the store joins tags with it."""
    cleaned: dict[str, None] = {}
    for tag in tags:
        lowered: str = lowercase(tag.strip())
        slug: str = _TAG_NOISE.sub("-", lowered).strip("-")[:_TAG_CHARS].strip("-")
        if slug:
            cleaned[slug] = None
    return tuple(cleaned)[:_MAX_TAGS]


def checked_text(content: str, max_chars: int) -> str:
    # Every write of a note comes here, a model's save, a lesson, a pin and the owner's own: a value filled into a page
    # is never kept in one, nor sent to the embedding model (item 621). Nothing refuses a note for holding one, and
    # nothing about its size is judged after the mask: a mask is shorter or longer than the value, so a note of 608
    # characters with the password in it would fit the limit and the same note with a word of its shape would not, and
    # the refusal would tell a run whether the word is the password. The size is the note as it was written.
    written: str = normalize_text(content)
    if len(written) < _MIN_NOTE_CHARS:
        raise InvalidValueError("the note is empty", {"content": content})
    if len(written) > max_chars:
        raise InvalidValueError(
            f"the note is {len(written)} characters long; the limit is {max_chars}. Save one shorter, single fact.",
            {"chars": len(written), "max_chars": max_chars},
        )
    return normalize_text(mask_filled(content))


async def open_memory_index(store: Store, config: AppConfig) -> MemoryIndex:
    """The memory of ``store``; its stored vectors are checked against the configured embedding model."""
    embedder: Embedder | None = await build_embedder(config) if config.memory.embed_enabled else None
    index: MemoryIndex = MemoryIndex(store=store, embedder=embedder, config=config.memory)
    await sync_embedding_model(index)
    return index


async def close_memory_index(index: MemoryIndex) -> None:
    if index.embedder is not None:
        await index.embedder.aclose()


async def sync_embedding_model(index: MemoryIndex) -> None:
    """Drop every stored vector when another embedding model made them; they are made again on demand."""
    embedder: Embedder | None = index.embedder
    if embedder is None:
        return
    epoch = await index.store.embedding_identity()
    if epoch.model != embedder.model:
        epoch = await index.store.take_embedding_model(embedder.model)
    index.shape.previous = epoch


def _shape_changed(embedder: Embedder) -> EmbeddingModelChangedError:
    return EmbeddingModelChangedError(
        "the stored embedding identity changed: restart this process before reindexing",
        {"model": embedder.model},
    )


async def _kept_epoch(index: MemoryIndex, embedder: Embedder) -> EmbeddingEpoch:
    kept = await index.store.embedding_identity()
    if kept.model not in (None, embedder.model):
        raise EmbeddingModelChangedError(
            "the notes' vectors are of another embedding model than this process embeds with: restart it "
            "(dotx service restart) to find notes by meaning again",
            {"kept_model": kept.model, "process_model": embedder.model},
        )
    return kept


async def _embed(index: MemoryIndex, embedder: Embedder, texts: Sequence[str]) -> list[MemoryEmbedding]:
    """Bind the result to the epoch of the request. The store checks this same identity in every write."""
    known = index.shape.previous
    dispatched = await _kept_epoch(index, embedder)
    vectors = await embedder.embed(texts)
    kept = await _kept_epoch(index, embedder)
    width = len(vectors[0])
    # A fresh call may use another process's completed reindex. It may not replace the new width with one its
    # embedder still serves from an older generation. A response already in flight must keep its dispatch stamp.
    if known is not None and known != dispatched and dispatched.width not in (None, width):
        raise _shape_changed(embedder)
    if kept != dispatched or kept.width != width or kept.model != embedder.model:
        bound = await index.store.take_embedding_width(embedder.model, width, dispatched)
        if bound is None:
            raise _shape_changed(embedder)
        kept = bound
    index.shape.previous = kept
    return [MemoryEmbedding(epoch=kept, values=vector) for vector in vectors]


async def _backfill_pending(index: MemoryIndex, batches: int) -> int:
    """Embed notes that have no vector yet, one embedding call per batch, ``batches`` calls at most; returns how many
    were embedded. Each note's vector is stored before the next call, so a process that dies mid-way leaves the notes
    it wrote and the rest for the next pass."""
    embedder: Embedder | None = index.embedder
    if embedder is None:
        return 0
    embedded: int = 0
    for _ in range(batches):
        pending: list[MemoryRecord] = await index.store.memories_without_vectors(_BACKFILL_BATCH)
        if not pending:
            return embedded
        vectors = await _embed(index, embedder, [record.content for record in pending])
        for record, vector in zip(pending, vectors, strict=True):
            embedded += int(await index.store.set_memory_vector(record.id, vector, record.content))
    return embedded


async def backfill(index: MemoryIndex) -> int:
    """Embed every note that has no vector yet; returns how many were embedded. A pass over notes that already have
    vectors embeds nothing.

    It goes one request-sized pass after another through the pass searches and saves share (:func:`_request_backfill`,
    item 3796): a search or a save that comes meanwhile waits for the pass under way, never for the whole backfill,
    and the notes that pass embeds are embedded once for all of them. It ends with the first pass that finds nothing
    left to embed."""
    if index.embedder is None:
        return 0
    embedded: int = 0
    while True:
        made: int = await _request_backfill(index)
        if made == 0:
            return embedded
        embedded += made


async def _request_backfill(index: MemoryIndex) -> int:
    """One pass of :func:`_backfill_pending` of :data:`_REQUEST_BATCHES` calls, shared by every search and save that
    asks for one while it runs (item 3715), and by :func:`backfill` (item 3796): memory searches run side by side in a
    step, and each one starting its own pass embedded the same notes once per search. A caller that comes during a pass
    awaits that pass and gets its result or its error; one that comes after it ended starts a new one, so a failed pass
    is tried again by the next caller. A cancelled caller stops waiting while the pass goes on for the others, and
    stores what it embedded."""
    shared: _SharedPass = index.request_pass
    task: asyncio.Task[int] | None = shared.task
    if task is None:
        task = asyncio.create_task(_backfill_pending(index, _REQUEST_BATCHES), name="memory-request-backfill")
        shared.task = task
        task.add_done_callback(lambda done: _request_pass_ended(shared, done))
    return await asyncio.shield(task)


def _request_pass_ended(shared: _SharedPass, done: asyncio.Task[int]) -> None:
    """Free the slot of the pass that ended, and log its error: every caller may have stopped waiting for it."""
    if shared.task is done:
        shared.task = None
    if done.cancelled():
        return
    error: BaseException | None = done.exception()
    if error is not None:
        message: str = error.message if isinstance(error, DotError) else str(error)
        log.warning("memory_request_backfill_failed", error_type=type(error).__name__, error=message)


async def reindex(index: MemoryIndex) -> int:
    """Embed every note again; returns how many notes there are. A process whose model is no longer the kept one
    (:func:`_kept_epoch`) leaves the vectors as they are and raises."""
    if index.embedder is None:
        await index.store.clear_memory_vectors()
    else:
        kept = await _kept_epoch(index, index.embedder)
        known = index.shape.previous
        if known is not None and known.width != kept.width:
            raise _shape_changed(index.embedder)
        taken = await index.store.clear_vectors_for_identity(kept)
        if taken is None:
            raise _shape_changed(index.embedder)
        index.shape.previous = taken
    return await backfill(index)


def _rank_memory_vectors(
    query: Vector, rows: Iterable[tuple[str, Sequence[float]]], minimum: float, limit: int
) -> tuple[list[Similar], list[tuple[str, int]]]:
    """Rank valid vectors in one pass, recording only identities and widths of those that could not be compared."""
    bad: list[tuple[str, int]] = []

    def eligible() -> Iterator[tuple[str, Sequence[float]]]:
        for identifier, vector in rows:
            if len(vector) == len(query):
                yield identifier, vector
            else:
                bad.append((identifier, len(vector)))

    return most_similar(query, eligible(), minimum, limit), bad


async def _rank_memories(
    index: MemoryIndex, vector: MemoryEmbedding, rows: Iterable[tuple[str, Sequence[float]]], minimum: float, limit: int
) -> list[Similar]:
    close, bad = await asyncio.to_thread(_rank_memory_vectors, vector.values, rows, minimum, limit)
    if index.embedder is not None and await index.store.embedding_identity() != vector.epoch:
        raise _shape_changed(index.embedder)
    if bad and index.embedder is not None:
        for start in range(0, len(bad), _BACKFILL_BATCH):
            group = bad[start : start + _BACKFILL_BATCH]
            log.warning(
                "memory_vector_dimension_mismatch",
                count=len(group),
                memory_ids=[identifier for identifier, _ in group],
                query_dimension=len(vector.values),
            )
        await index.store.queue_vector_repairs(vector.epoch, bad)
    return close


async def _similar_notes(index: MemoryIndex, vector: MemoryEmbedding, saved_id: str | None) -> tuple[MemoryHit, ...]:
    candidates = await index.store.memory_vectors_for_search()
    close: list[Similar] = await _rank_memories(
        index,
        vector,
        ((mid, vec) for mid, vec in candidates if mid != saved_id),
        index.config.similar_threshold,
        _SIMILAR_SHOWN,
    )
    scores: dict[str, float] = {item.id: item.similarity for item in close}
    records: list[MemoryRecord] = await index.store.get_memories([item.id for item in close])
    return tuple(MemoryHit(record=record, similarity=scores[record.id]) for record in records)


async def _vector_to_save(index: MemoryIndex, text: str) -> MemoryEmbedding | None:
    """The vector of a note being saved; ``None`` with embeddings off, or when the embedding service fails, for
    :func:`backfill` to embed it later."""
    if index.embedder is None:
        return None
    try:
        return (await _embed(index, index.embedder, [text]))[0]
    except ProviderError as error:
        _embedding_down("save", error)
        return None


async def _near_notes(
    index: MemoryIndex, vector: MemoryEmbedding, saved_id: str | None, agent_id: str | None
) -> tuple[MemoryHit, ...]:
    """The notes the saver is handed that say nearly what ``vector`` says, but the note ``saved_id`` itself, after a
    pass over notes that have no vector. A save does not hang on it: a failure is logged and none are named."""
    try:
        await _request_backfill(index)
        return tuple(hit for hit in await _similar_notes(index, vector, saved_id) if visible_to(hit.record, agent_id))
    except ProviderError as error:
        _embedding_down("save", error)
    except (StoreError, SQLiteError) as error:
        log.warning("memory_save_enrichment_failed", error=type(error).__name__)
    return ()


async def draft_note(index: MemoryIndex, content: str, tags: Sequence[str]) -> DraftedNote:
    """What a note of Dot's needs before it is written in one unit (item 3706). The embedding service is asked here,
    outside that unit, and nothing of the note is written."""
    text: str = checked_text(content, index.config.max_chars)
    vector: MemoryEmbedding | None = None
    similar: tuple[MemoryHit, ...] = ()
    if await index.store.find_memory_by_content(text, None) is None:
        vector = await _vector_to_save(index, text)
        if vector is not None:
            similar = await _near_notes(index, vector, None, None)
    return DraftedNote(text=text, tags=normalize_tags(tags), vector=vector, similar=similar)


def check_save_expiry(expires_at: float | None) -> None:
    """Reject an already-expired note instead of reporting a successful save that no search can find."""
    if expires_at is not None and expires_at <= time.time():
        raise InvalidValueError("a note's expiry must be in the future", {"expires_at": expires_at})


async def save_memory(
    index: MemoryIndex,
    content: str,
    tags: Sequence[str],
    run_id: str | None,
    agent_id: str | None,
    expires_at: float | None,
    tainted: bool,
) -> SavedMemory:
    """Save a note, Dot's or, with ``agent_id``, an agent's own (:func:`visible_to`), holding until ``expires_at``
    (``None``: until it is changed). The same text twice stays one note (the tags are merged, the owner kept, the time
    it holds is the latest save's), saved one after the other or at once, as long as the saver is handed the note that
    has it (another agent's note is not merged into); a resting note saved again is awake. A run that had read content
    third parties can author saves a tainted note (``tainted``): a note keeps where it came from. A note that had the
    text already keeps the mark it had, since the same words bring nothing new in; nor do the tags of such a run, which
    are its words too, come into an unmarked note (item 979). A new note comes back with the
    existing notes the saver is handed that are nearly the same, so the caller can retire the ones that are outdated.
    When the embedding service fails the note is stored with no vector, for :func:`backfill` to embed later, and no
    near notes are named."""
    check_save_expiry(expires_at)
    text: str = checked_text(content, index.config.max_chars)
    clean_tags: tuple[str, ...] = normalize_tags(tags)
    existing: MemoryRecord | None = await index.store.find_memory_by_content(text, agent_id)
    if existing is not None:
        return await _saved_again(index.store, text, agent_id, clean_tags, expires_at, tainted)
    vector: MemoryEmbedding | None = await _vector_to_save(index, text)
    check_save_expiry(expires_at)  # Embedding the note can outlast a short lifetime.
    record, created = await index.store.add_memory_once(text, clean_tags, run_id, agent_id, vector, expires_at, tainted)
    if not created:
        # Another save of the text, by another run or process, added it meanwhile.
        return await _saved_again(index.store, text, agent_id, clean_tags, expires_at, tainted)
    # After the add: a resave refused after the exact-match race must not backfill unrelated notes.
    similar: tuple[MemoryHit, ...] = () if vector is None else await _near_notes(index, vector, record.id, agent_id)
    return SavedMemory(record=record, created=True, similar=similar)


def merged_resave_tags(own: Sequence[str], saved: Sequence[str]) -> tuple[str, ...]:
    """The tags of a note saved again: its own, then the ones saved now, at most :data:`_MAX_TAGS`, or as many as it
    had: a note made by a merge holds the tags of every source (item 584), and saving its words again keeps them."""
    both: tuple[str, ...] = tuple(dict.fromkeys([*own, *normalize_tags(saved)]))
    return both[: max(_MAX_TAGS, len(own))]


async def _saved_again(
    store: Store,
    content: str,
    agent_id: str | None,
    tags: tuple[str, ...],
    expires_at: float | None,
    tainted: bool,
) -> SavedMemory:
    record = await store.resave_memory_match(content, agent_id, tags, expires_at, tainted)
    return SavedMemory(record=record, created=False, similar=())


async def _distinctive_terms(store: Store, terms: tuple[str, ...], total: int) -> tuple[str, ...]:
    """The ``terms`` that tell notes apart. A word found in more than half of the notes (``user``, when every note
    starts with "The user") matches everything and says nothing, once there are enough notes to tell."""
    if total < _MIN_NOTES_FOR_SHARE or not terms:
        return terms
    counts: dict[str, int] = await store.memory_term_counts(terms)
    return tuple(term for term in terms if counts[term] <= total * _MAX_NOTE_SHARE)


def expired(record: PromptNote, now: float) -> bool:
    """Whether the time a note was saved for has run out (item 306)."""
    return record.expires_at is not None and record.expires_at <= now


def retired(record: PromptNote) -> bool:
    """Whether a note was put aside and no run is handed it again (item 3621): tagged ``rest``, replaced by a newer
    note (``replaced_by``), merged into another (``merged_into``) or dated as resting (``rested_at``, which waking,
    undoing and restoring clear). The one rule every prompt path shares: the notes a run starts with (the standing
    ones and the user's own), the notes handed while it works (through :func:`resting`) and, in its SQL form, the
    store's briefs of the user's notes (:meth:`~dotagent.store.db.Store.user_memory_briefs`). A correction's
    successor is the owner's own note, so the owner's exemption from resting by age never exempted it from this: the
    note it replaced stayed in the prompt beside it. Whether its time ran out is :func:`expired`, judged apart."""
    return (
        REST_TAG in record.tags
        or record.replaced_by is not None
        or record.merged_into is not None
        or record.rested_at is not None
    )


def resting(record: MemoryRecord, now: float, rest_days: int, score: MemoryScore | None, min_uses: int) -> bool:
    """Whether a note rests: its time ran out (:func:`expired`), it was retired (:func:`retired`, whoever wrote it
    and pinned or not), or it is the agent's (the user's notes and the ones the owner pinned, the standing ones
    among them, never rest otherwise; a run's ``core`` note rests as any of a run's until the owner pins it, item
    613) and either no run was handed it in ``rest_days`` days since it was last handed or written (item 306: a note
    handed once long ago goes stale like one never handed), or its ``score`` (how the runs handed it lately ended)
    is negative over at least ``min_uses`` runs. A resting note is not handed to a run on its own; a search still
    finds it unless it was retired or its time ran out."""
    if expired(record, now) or retired(record):
        return True
    if record.pinned_at is not None or record.source_run is None:
        return False
    if score is not None and score.handed >= min_uses and score.done < score.failed:
        return True
    return max(record.created_at, record.updated_at, record.last_used_at or 0.0) < now - rest_days * 86400.0


async def recent_scores(index: MemoryIndex, memory_ids: Sequence[str], now: float) -> dict[str, MemoryScore]:
    """The scores of ``memory_ids`` over the last ``[memory] score_days``, from every run."""
    return await index.store.memory_scores(memory_ids, now - index.config.score_days * 86400.0)


async def recent_scores_for(
    index: MemoryIndex, memory_ids: Sequence[str], now: float, agent_id: str | None
) -> dict[str, MemoryScore]:
    """The scores of ``memory_ids`` over the last ``[memory] score_days`` as a run of ``agent_id`` ranks by them:
    from every run for Dot (``None``), from the agent's own runs for an agent (item 94)."""
    since: float = now - index.config.score_days * 86400.0
    if agent_id is None:
        return await index.store.memory_scores(memory_ids, since)
    return await index.store.agent_memory_scores(memory_ids, since, agent_id)


async def recall(index: MemoryIndex, query: str, limit: int) -> list[MemoryHit]:
    """The ``limit`` notes that best fit ``query``, best first, among every note (the owner's view: the Memory page,
    ``dotx memory``, the lesson writer's check for a note that says it already): the fusion of the two rankers, with
    the agent's notes lifted by how lately a run was handed them (:func:`dotagent.memory.ranking.ranked_by_use`,
    half-life ``[memory] use_half_life_days``) and by their score (:func:`recent_scores`), either way. A note
    that rests (tagged ``rest``) is never one, nor one whose time ran out (:func:`expired`). When the
    embedding service fails, the words alone are returned and the failure is logged."""
    return list((await _recall(index, query, limit, None, False, words_when_down=True)).hits)


async def recall_for(index: MemoryIndex, query: str, limit: int, agent_id: str | None) -> list[MemoryHit]:
    """Like :func:`recall`, as a run of the agent ``agent_id`` searches (``None`` for Dot's run): among the notes it
    may be handed (:func:`visible_to`), by the scores of its own runs (:func:`recent_scores_for`). A provider error
    is raised, which the notes a run starts with and a lesson checked by meaning rely on."""
    return list((await _recall(index, query, limit, agent_id, True, words_when_down=False)).hits)


async def search_for(index: MemoryIndex, query: str, limit: int, agent_id: str | None) -> MemorySearch:
    """The search a run of ``agent_id`` asks for, over the notes of :func:`recall_for`, with what it may have left out.
    When the embedding service fails, the words alone are searched, the failure is logged and the result says so."""
    return await _recall(index, query, limit, agent_id, True, words_when_down=True)


async def _recall(
    index: MemoryIndex, query: str, limit: int, agent_id: str | None, scoped: bool, *, words_when_down: bool
) -> MemorySearch:
    text: str = normalize_text(query)[:_QUERY_CHARS]
    total: int = await index.store.count_memories()
    if not text or limit <= 0 or total == 0:
        return MemorySearch(hits=(), words_only=False, more=False)
    config: MemoryConfig = index.config
    words_only: bool = False
    terms: tuple[str, ...] = await _distinctive_terms(index.store, search_terms(text), total)
    now: float = time.time()
    # The cut to the best ``candidate_pool`` notes is made among the notes that may be found (item 557): resting and
    # expired notes, and an agent's own notes in a search that is not its own, do not use up the places of the others.
    among: AwakeNotes = AwakeNotes(now=now, rest_tag=REST_TAG, scoped=scoped, agent_id=agent_id)
    rankings: list[list[str]] = [await index.store.search_memories_terms(terms, config.candidate_pool, among)]
    similarities: dict[str, float] = {}
    if index.embedder is not None:
        try:
            await _request_backfill(index)
            query_vector = (await _embed(index, index.embedder, [text]))[0]
            close: list[Similar] = await _rank_memories(
                index,
                query_vector,
                await index.store.memory_vectors_for_search(among),
                config.min_similarity,
                config.candidate_pool,
            )
            rankings.append([item.id for item in close])
            similarities = {item.id: item.similarity for item in close}
        except ProviderError as error:
            if not words_when_down:
                raise
            _embedding_down("search", error)
            words_only = True
    scores: dict[str, float] = fused_scores(rankings)
    candidates: list[MemoryRecord] = [
        record
        for record in await index.store.get_memories(list(scores))
        if REST_TAG not in record.tags and not expired(record, now) and (not scoped or visible_to(record, agent_id))
    ]
    balances: dict[str, MemoryScore] = await recent_scores_for(
        index, [record.id for record in candidates], now, agent_id
    )
    ranked: list[MemoryRecord] = ranked_by_use(
        scores, candidates, now, config.use_half_life_days * 86400.0, balances, config.score_min_uses, limit
    )
    return MemorySearch(
        hits=tuple(MemoryHit(record=record, similarity=similarities.get(record.id)) for record in ranked),
        words_only=words_only,
        # A ranker that filled the pool was cut there, so notes past it were never looked at.
        more=len(candidates) > len(ranked) or any(len(ranking) >= config.candidate_pool for ranking in rankings),
    )


def _closest_first[T: PromptNote](notes: Sequence[T], similarities: dict[str, float], limit: int) -> list[T]:
    """``limit`` of ``notes``: the ones closest to the query first, then the most recently changed."""
    ranked: list[T] = sorted(notes, key=lambda record: (-similarities.get(record.id, -1.0), -record.updated_at))
    return ranked[:limit]


class OwnerSection(FrozenModel):
    """What the owner told Dot about themselves: ``owner_lines``, their own corrections, kept as they are and never
    rewritten; ``updated_at`` is when they last changed (``0.0`` before anything was written). A section stored before
    the lines Dot wrote itself were removed still has them (``dot_lines``): they are read past and dropped."""

    model_config = ConfigDict(extra="ignore")

    owner_lines: tuple[str, ...]
    updated_at: float


EMPTY_OWNER: OwnerSection = OwnerSection(owner_lines=(), updated_at=0.0)


def _owner_section_from(raw: str | None) -> OwnerSection:
    """The owner section stored as ``raw``, empty when nothing is stored."""
    if raw is None:
        return EMPTY_OWNER
    try:
        return OwnerSection.model_validate_json(raw)
    except ValidationError as exc:
        raise StoreError("the owner section cannot be read", {"key": OWNER_KEY, "error": str(exc)}) from exc


async def owner_section(store: Store) -> OwnerSection:
    """The owner section the store holds, empty before the owner wrote a line."""
    return _owner_section_from(await store.kv_get(OWNER_KEY))


async def set_owner_lines(store: Store, lines: tuple[str, ...], now: float) -> OwnerSection:
    """Replace the owner's lines (item 1141); ``now`` does not move the section's time backwards past a later save."""

    def update(raw: str | None) -> str:
        current: OwnerSection = _owner_section_from(raw)
        return OwnerSection(owner_lines=lines, updated_at=max(current.updated_at, now)).model_dump_json()

    return _owner_section_from(await store.kv_update(OWNER_KEY, update))


def owner_prompt_lines(section: OwnerSection) -> tuple[str, ...]:
    """The section as the prompt lists it: the owner's own lines, each marked as theirs and masked of any value the
    owner filled into a page (item 621)."""
    return tuple(mask_filled(f"{OWNER_MARK} {line}") for line in section.owner_lines)


class Remembered(FrozenModel):
    """The notes a run starts with, the tokens they are estimated to take, and how many of the notes that matched it
    were left out as saved while reading outside content, whether or not they would have fit (``tainted_left_out``,
    item 384)."""

    records: tuple[MemoryRecord, ...]
    tokens: int
    tainted_left_out: int
    # How close in meaning each note taken is to the goal (rounded; item 1715), for a note found by meaning; empty when
    # the notes were found by their words alone.
    similarities: dict[str, float]
    # The kind plan the notes were ranked by (item 1975, :func:`dotagent.store.kinds.kind_plan`), ``None`` when the
    # run's source has none, and how many of the notes taken had no kind told yet (ranked after every kind).
    plan: str | None
    untold: int


class LiveNotes(FrozenModel):
    """The notes changed while a run works that it is handed, and how many more it could be handed that did not fit."""

    records: tuple[MemoryRecord, ...]
    left_out: int


# The tokens a note's rendered line adds to its text and tags: who wrote it and when.
_NOTE_LINE_TOKENS: int = 12
# How many standing and user notes are read before the budget picks among them.
_FETCH_NOTES: int = 200


def note_tokens(record: PromptNote) -> int:
    """The tokens a note takes in the prompt, estimated: its text, its tags and the line around them."""
    about: str = "" if record.subject is None else f" about {record.subject}"
    return estimate_text_tokens(record.content + "".join(f" #{tag}" for tag in record.tags) + about) + _NOTE_LINE_TOKENS


def fit_notes[T: PromptNote](notes: Sequence[T], budget: int, spent: int) -> tuple[list[T], int]:
    """``notes`` in order, each taken when it still fits ``budget`` after ``spent`` tokens; a note that does not fit
    is passed over, a shorter one after it may still fit. Returns the taken notes and the tokens spent in all."""
    taken: list[T] = []
    for note in notes:
        cost: int = note_tokens(note)
        if spent + cost <= budget:
            taken.append(note)
            spent += cost
    return taken, spent


def fit_groups[T: PromptNote](groups: Sequence[Sequence[T]], budget: int) -> tuple[list[T], int]:
    """The notes of ``groups`` that fit ``budget`` tokens (:func:`fit_notes`), group by group in their order: first
    each group within its own share (an equal part of the budget), then, in the same order, the notes left over in what
    is left, so that a long group cannot crowd out the ones after it (item 154). Returns the taken notes and the tokens
    spent in all."""
    share: int = budget // max(len(groups), 1)
    picked: set[str] = set()
    spent: int = 0
    for group in groups:
        part, cost = fit_notes(group, share, 0)
        picked.update(note.id for note in part)
        spent += cost
    for group in groups:
        part, spent = fit_notes([note for note in group if note.id not in picked], budget, spent)
        picked.update(note.id for note in part)
    return [note for group in groups for note in group if note.id in picked], spent


# The tags of a note about code, the repository and its checks: the only notes a code review starts with (audit
# 2026-11-24, D3: the pre-push review was handed the owner's business and character notes, 1,606 tokens a review).
CODE_TAGS: frozenset[str] = frozenset(
    {
        "code",
        "code-review",
        "review",
        "repo",
        "dot-repo",
        "git",
        "github",
        "ci",
        "tests",
        "python",
        "rust",
        "javascript",
        "typescript",
    }
)


def about_code(record: PromptNote) -> bool:
    """Whether ``record`` is tagged as a note about code (:data:`CODE_TAGS`)."""
    return not CODE_TAGS.isdisjoint(record.tags)


def any_note(record: PromptNote) -> bool:
    """Every note may be among a run's starting notes, as far as its subject goes."""
    return True


async def review_memories(index: MemoryIndex, query: str, budget: int, agent_id: str | None) -> Remembered:
    """The notes a code review starts with: :func:`prompt_memories` of the notes tagged as about code alone
    (:func:`about_code`), the standing ones among them, ranked by :data:`REVIEW_PLAN`. A review reads a diff, and the
    owner's other notes, their business and Dot's character, tell it nothing about the code."""
    return await _starting_notes(index, query, budget, agent_id, about_code, REVIEW_PLAN)


async def prompt_memories(index: MemoryIndex, query: str, budget: int, agent_id: str | None) -> Remembered:
    """:func:`_starting_notes` of every note (:func:`any_note`), in the order they were before kinds."""
    return await _starting_notes(index, query, budget, agent_id, any_note, None)


async def planned_memories(
    index: MemoryIndex, query: str, budget: int, agent_id: str | None, plan: KindPlan
) -> Remembered:
    """:func:`_starting_notes` of every note (:func:`any_note`), ranked by kind as ``plan`` says (item 1975)."""
    return await _starting_notes(index, query, budget, agent_id, any_note, plan)


def _stands_in(record: PromptNote, plan: KindPlan | None) -> bool:
    """Whether a standing or owner-written note is handed whatever the goal under ``plan``: always without a plan,
    and with one when its kind is one the plan keeps standing, or is not told yet (it is not left out unread)."""
    return plan is None or record.kind is None or record.kind in plan.standing


def _by_kind[T: PromptNote](notes: Sequence[T], plan: KindPlan | None) -> list[T]:
    """``notes`` in ``plan``'s order of kinds, keeping their order within a kind; as they are without a plan."""
    if plan is None:
        return list(notes)
    return sorted(notes, key=lambda record: kind_rank(record.kind, plan))


async def _starting_notes(
    index: MemoryIndex,
    query: str,
    budget: int,
    agent_id: str | None,
    admits: Callable[[PromptNote], bool],
    plan: KindPlan | None,
) -> Remembered:
    """The notes a run of the agent ``agent_id`` (``None`` for Dot) starts with, of those ``admits`` takes, without
    repeats, as many as fit
    ``budget`` tokens, each group within its own share first (:func:`fit_groups`), in this order: the standing ones
    (:func:`stands`: tagged ``core`` and the owner's, newest first; then the rules told in a chat,
    :meth:`~dotagent.store.db.Store.told_rules`, which do not rest: they go to every run, so neither their use nor how
    the runs ended says anything of them), the ones the user wrote (closest to ``query`` first), what a chat's run
    learned of them (:meth:`~dotagent.store.db.Store.told_of_the_owner`, item 4367), the agent's own notes
    and then Dot's notes related to ``query`` (the goal and the earlier goals of its thread; by fit and the agent's own
    scores) that do not rest (:func:`resting`). Only the notes the run may be handed are among them
    (:func:`visible_to`); a note that does not fit is left to ``memory`` (action
    search). A retired note (:func:`retired`) is never among them, standing or the user's own (item 3621). A note
    saved while reading outside content (``tainted``) is never among them (item 384): the start notes
    are handed as trusted data, with no reader in between, so it is left to ``memory_search``, whose answer
    counts as outside content, and the notes left out so are counted (``tainted_left_out``).

    A goal is full of everyday words that match unrelated notes, so when embeddings are on only the notes whose
    meaning clearly fits the query are taken; ``memory_search`` still finds the others, and the
    resting ones.

    With a ``plan`` (item 1975), the standing and owner-written notes of a kind the plan does not keep standing are
    handed only when they fit the goal, as Dot's other notes are, and each group is in the plan's order of kinds."""
    config: MemoryConfig = index.config
    now: float = time.time()
    # The reads do not depend on one another: asked together, none of them waits for the one before it to come
    # back before it is sent to the store.
    tagged, candidates, written, rules, people = await asyncio.gather(
        index.store.memories_with_tag(CORE_TAG, _FETCH_NOTES),
        recall_for(index, query, config.candidate_pool, agent_id),
        index.store.user_memory_briefs(_FETCH_NOTES, REST_TAG),
        index.store.told_rules(_FETCH_NOTES),
        index.store.told_of_the_owner(_FETCH_NOTES),
    )
    core: list[MemoryRecord] = [record for record in tagged if stands(record)]
    told: list[MemoryRecord] = [record for record in rules if record not in core]
    standing: list[MemoryRecord] = [
        record
        for record in (*core, *told)
        if visible_to(record, agent_id)
        and not retired(record)
        and not expired(record, now)
        and _stands_in(record, plan)
    ]
    similarities: dict[str, float] = {hit.record.id: hit.similarity for hit in candidates if hit.similarity is not None}
    known: set[str] = {record.id for record in standing}
    users: list[MemoryBrief] = _closest_first(
        [
            record
            for record in written
            if record.id not in known
            and visible_to(record, agent_id)
            and not retired(record)
            and not expired(record, now)
            and _stands_in(record, plan)
        ],
        similarities,
        _FETCH_NOTES,
    )
    known.update(record.id for record in users)
    about: list[MemoryRecord] = [
        record
        for record in people
        if record.id not in known
        and visible_to(record, agent_id)
        and not retired(record)
        and not expired(record, now)
        and _stands_in(record, plan)
    ]
    known.update(record.id for record in about)
    related: list[MemoryHit] = (
        candidates
        if index.embedder is None
        else [
            hit for hit in candidates if hit.similarity is not None and hit.similarity >= config.inject_min_similarity
        ]
    )
    balances: dict[str, MemoryScore] = await recent_scores_for(index, [hit.record.id for hit in related], now, agent_id)
    fresh: list[MemoryRecord] = [
        hit.record
        for hit in related
        if hit.record.id not in known
        and not resting(hit.record, now, config.rest_days, balances.get(hit.record.id), config.score_min_uses)
    ]
    own: list[MemoryRecord] = [record for record in fresh if record.agent_id is not None]
    shared: list[MemoryRecord] = [record for record in fresh if record.agent_id is None]
    groups: tuple[Sequence[MemoryRecord | MemoryBrief], ...] = (standing, users, about, own, shared)
    filtered = tuple(_by_kind([record for record in group if admits(record)], plan) for group in groups)
    tainted: int = sum(1 for group in filtered for record in group if record.tainted)
    taken, spent = fit_groups(tuple([record for record in group if not record.tainted] for group in filtered), budget)
    # Only the notes taken are built: the user-written ones were read as briefs, of their rows (item 3538).
    records: tuple[MemoryRecord, ...] = tuple(
        record.record() if isinstance(record, MemoryBrief) else record for record in taken
    )
    return Remembered(
        records=records,
        tokens=spent,
        tainted_left_out=tainted,
        similarities={note.id: round(similarities[note.id], 3) for note in records if note.id in similarities},
        plan=None if plan is None else plan.name,
        untold=sum(1 for note in records if note.kind is None),
    )


async def live_memories(
    index: MemoryIndex, changed: Sequence[MemoryRecord], budget: int, agent_id: str | None
) -> LiveNotes:
    """Of the notes ``changed`` while a run of the agent ``agent_id`` works, the ones it would be handed at its start
    (item 157): those it may be handed (:func:`visible_to`) that do not rest (:func:`resting`) and were not saved while
    reading outside content (item 384), in their order, as many as fit ``budget`` tokens (:func:`fit_notes`)."""
    config: MemoryConfig = index.config
    now: float = time.time()
    visible: list[MemoryRecord] = [record for record in changed if visible_to(record, agent_id) and not record.tainted]
    balances: dict[str, MemoryScore] = await recent_scores_for(index, [record.id for record in visible], now, agent_id)
    fresh: list[MemoryRecord] = [
        record
        for record in visible
        if not resting(record, now, config.rest_days, balances.get(record.id), config.score_min_uses)
    ]
    taken, _ = fit_notes(fresh, budget, 0)
    return LiveNotes(records=tuple(taken), left_out=len(fresh) - len(taken))


async def update_memory_note(
    index: MemoryIndex, memory_id: str, content: str, tags: Sequence[str], *, seen_at: float | None = None
) -> MemoryRecord:
    """The user's rewrite of a note in place (text and tags): it keeps its id, its author and its use count and is
    embedded again. The user vouches for the text they saved, so a note saved while reading outside content no longer
    counts as such, and goes back among the notes a run starts with (item 384). A run that wrote the note is handed
    the correction at its next step; the author stays the run."""
    existing: MemoryRecord = await index.store.get_memory(memory_id)
    text, vector = await _embedded(index, content)
    return await index.store.update_memory_vouched(
        memory_id, text, normalize_tags(tags), vector, existing.source_run, seen_at=seen_at
    )


# The kinds of the notes about the owner that Settings › Access › Memory's "What Dot knows about you" lists, in its
# order.
ABOUT_OWNER_KINDS: tuple[NoteKind, ...] = ("profile", "rule", "fact")
# The most notes about the owner it lists.
_MOST_ABOUT_OWNER: int = 100


class AboutOwner(FrozenModel):
    """The notes about the owner that Settings › Access › Memory shows at its head under the owner section
    (:data:`ABOUT_OWNER_KINDS`, each kind the one changed last first), and how many of them were saved while reading
    outside content and wait for the owner to say whether they are right (``to_check``)."""

    notes: tuple[MemoryRecord, ...]
    to_check: int


async def about_owner(store: Store) -> AboutOwner:
    """The notes about the owner (:class:`AboutOwner`)."""
    return AboutOwner(
        notes=tuple(await store.memories_of_kinds(ABOUT_OWNER_KINDS, _MOST_ABOUT_OWNER)),
        to_check=await store.count_tainted_of_kinds(ABOUT_OWNER_KINDS),
    )


async def notes_to_check(store: Store) -> int:
    """How many notes about the owner wait for them to say whether they are right (:class:`AboutOwner`)."""
    return await store.count_tainted_of_kinds(ABOUT_OWNER_KINDS)


async def vouch_memory_note(index: MemoryIndex, memory_id: str, seen_at: float) -> MemoryRecord:
    """The owner says a note is right as it stands, one tap: the same as saving it unchanged
    (:func:`update_memory_note`), so a note saved while reading outside content goes back among the notes a run starts
    with and is handed while it works (item 384). Its words are not embedded again, as they did not change. A note
    changed since the owner was shown it (``seen_at``, its ``updated_at`` then) is a conflict."""
    return await index.store.vouch_memory(memory_id, seen_at)


async def rewrite_memory_note(
    index: MemoryIndex,
    memory_id: str,
    content: str,
    tags: Sequence[str],
    run_id: str,
    tainted: bool,
    new_expiry: float | None,
    seen: SeenNote | None,
) -> MemoryRewrite:
    """A run's rewrite of a note. A note the owner wrote, pinned or corrected on the Memory page keeps its words,
    author, mark and time, and the rewrite waits beside it for the owner as a proposal, marked as from outside content
    when ``tainted`` (``proposed``): every run is handed the owner's words until they take the change, and a run that
    had read a page never changes what every run starts with (audit 2026-11-24, D1: a tainted run's rewrite of two
    pinned notes had made them tainted, and no run was handed them since). Any other note is rewritten in place, as
    :func:`update_memory_note`, except that the run becomes its author: the text is the model's now (item 157). A run
    that had read content third parties can author leaves the note tainted, and a clean one leaves the mark a note
    had. ``new_expiry`` is when the corrected fact stops holding, so that it does not run out on the old clock (item
    1143); ``None`` keeps the time the note had, a lasting note lasting. The store judges which of the two in the write
    itself. ``seen`` is the note as the rewrite was judged for it (items 3711 and 3813): one whose words or tags changed
    since is a conflict, and nothing is written; ``None`` for a rewrite of the note as it stands."""
    await index.store.get_memory(memory_id)
    text, vector = await _embedded(index, content)
    return await index.store.update_memory(
        memory_id, text, normalize_tags(tags), vector, run_id, tainted, new_expiry, seen
    )


async def propose_memory_rewrite(
    index: MemoryIndex,
    memory_id: str,
    content: str,
    tags: Sequence[str],
    run_id: str,
    tainted: bool,
    seen: SeenNote | None,
) -> MemoryRecord:
    """A run's rewrite of a note that waits for the owner whoever wrote the note (item 1865: the run is a scheduled
    task's, a watcher's or a helper's, which change no note on their own): the text is checked as a note's is, and the
    owner takes it or drops it as the change proposed for one of their notes (:func:`take_proposed_change`).
    ``seen`` as for :func:`rewrite_memory_note`."""
    text: str = checked_text(content, index.config.max_chars)
    return await index.store.propose_memory_change(memory_id, text, normalize_tags(tags), run_id, tainted, seen)


async def take_proposed_change(index: MemoryIndex, memory_id: str, at: float) -> MemoryRecord:
    """The owner takes the change a run proposed for their note at ``at``: the note gets its words and tags as the
    owner's own correction would (:func:`update_memory_note`, which vouches for the text), and the proposal goes, in
    one write of the store, which checks the proposal again: one that is no longer the one shown is a conflict, and a
    text the store refuses (a ``[memory] max_chars`` lowered since) leaves the proposal where it was."""
    record: MemoryRecord = await index.store.get_memory(memory_id)
    if record.proposed is None or record.proposed.at != at:
        raise RunConflict(
            "the change proposed for this note is not the one shown; read the note again",
            {"memory_id": memory_id, "at": at},
        )
    text, vector = await _embedded(index, record.proposed.content)
    return await index.store.take_proposed_change(memory_id, text, normalize_tags(record.proposed.tags), vector, at)


async def drop_proposed_change(index: MemoryIndex, memory_id: str, at: float) -> MemoryRecord:
    """The owner drops the change a run proposed for their note at ``at``; the note stays as it is."""
    await index.store.settle_proposed_change(memory_id, at)
    return await index.store.get_memory(memory_id)


async def _embedded(index: MemoryIndex, content: str) -> tuple[str, MemoryEmbedding | None]:
    """A note's text, checked, and its embedding, or ``None`` when embeddings are off or the service fails."""
    text: str = checked_text(content, index.config.max_chars)
    if index.embedder is None:
        return text, None
    try:
        return text, (await _embed(index, index.embedder, [text]))[0]
    except ProviderError as error:
        _embedding_down("update", error)
        return text, None


async def forget_memory(index: MemoryIndex, memory_id: str, *, seen_at: float | None = None) -> MemoryRecord:
    """Forget a note, whoever asks (the owner on the Memory page or with ``dotx memory forget``, a run with
    ``memory`` (action forget)): it goes to the trash, whole, for ``[memory] trash_days`` (item 584), from which the
    owner can bring it back (:func:`dotagent.memory.lifecycle.restore_note`). Returns the note. An unknown id is an
    error."""
    return await index.store.trash_memory(memory_id, time.time(), seen_at=seen_at)
