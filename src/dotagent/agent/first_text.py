"""When the owner sees a run's own first words (item 2303): the seconds from the run's start (the owner's message
taken in, ``runs.created_at``; for a message that waited in a chat's queue, the moment it left the queue) to the first
streamed text of the run's reply, whichever harness streams it (Dot's own loop, Claude Code's, OpenCode's).

The ``first_words`` event (item 2018) comes 0.1 s after the start and says what Dot looks at; it is not the run's own
words, so it does not measure what the owner waits for. This does, once per run, in a ``first_text`` event
``{"seconds": s, "model": "...", "says": "update" | "either" | "message"}`` that the daily numbers read
(:mod:`dotagent.store.daily`). ``says`` is what the words were as the run knew them then (an update folded with the
steps, or words that may be the answer).

Only a run the owner started in a chat of Dot's, typed or spoken, has it, as only such a run has first words: nobody
waits on a schedule's, a helper's or a review's."""

from dotagent.core.logs import get_logger
from dotagent.core.types import JsonObject
from dotagent.events import EventBus
from dotagent.server import APP_MESSAGE_SOURCES
from dotagent.store.models import EventRecord, RunRecord

log = get_logger(__name__)

FIRST_TEXT_EVENT: str = "first_text"
# The event of a run the owner's Retry started (item 2303): ``{"retry_of": "<the run it sent the message again for>"}``.
# The owner's corrections are counted from it, beside the stops, the steers and the questions.
RETRIED_EVENT: str = "retried"


def measures_first_text(source: str, parent_run_id: str | None) -> bool:
    """Whether a run of ``source`` (its parent ``parent_run_id``) records its first text: one the owner started in the
    app, typed or spoken (``APP_MESSAGE_SOURCES``), not a helper's."""
    return source in APP_MESSAGE_SOURCES and parent_run_id is None


def first_text_of(event: EventRecord, run: RunRecord) -> JsonObject | None:
    """The ``first_text`` event's data when ``event`` of ``run`` is a streamed delta of words with something in them,
    else ``None``. Pure."""
    if event.kind != "delta" or event.data.get("kind") != "text":
        return None
    if not str(event.data.get("text") or "").strip():
        return None
    says: object = event.data.get("says")
    return {
        "seconds": round(max(0.0, event.ts - run.created_at), 3),
        "model": run.model,
        "says": says if isinstance(says, str) else None,
    }


async def record_first_text(bus: EventBus, run: RunRecord) -> None:
    """Record ``run``'s first streamed words as a ``first_text`` event; cancelled with the run, which then has none (a
    run that streamed no words). Nothing awaits this task but its cancel, so a fault it did not expect is logged here
    with its traceback, where else it would be lost; the run goes on either way."""
    try:
        async with bus.subscribe_run_kinds(run.id, frozenset({"delta"})) as listening:
            while True:
                data: JsonObject | None = first_text_of(await listening.queue.get(), run)
                if data is not None:
                    await bus.emit(run.id, FIRST_TEXT_EVENT, data, True)
                    return
    except Exception:
        log.exception("first_text_crashed", run_id=run.id)
