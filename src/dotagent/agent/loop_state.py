"""The ledger and the progress ladder of a run, stored so a resumed run does not start them again.

The loop writes one ``loop_state`` event as a step begins, after the owner's words are taken in, after a compaction and
after a step's calls (item 3786). A run that goes on from another
reads that run's newest event and continues from it. A run with no such event starts both again, and its note says so.
The limit clock is not in the snapshot: a resumed run starts its own minutes and tokens.

Only the newest snapshot of a run is ever read, so a run keeps only that one (item 2272): each write takes the run's
older ones out of the store. Kept, they were 7,992 rows and 112 MB of the owner's store in two days (2026-11-29 and
11-30, 78 % of all event bytes; 572 of the 1,892 events of the longest run), since a snapshot repeats the ledger's
every action and was written twice a step.

Masking the snapshot was most of the loop's own time on a step (item 2320: 9 ms a step at 30 steps, 22 ms at 150, the
ledger's every string run through the secrets' patterns twice a step). A run keeps what it last stored
(:class:`KeptLoopState`): a snapshot the same as that one, under the same secrets, is not stored again, and a string
masked for it under the same secrets is not masked again. Once the secrets Dot holds change (one learned mid-run),
every string is masked again, so what is stored is what masking the whole snapshot gives, byte for byte.
"""

import asyncio
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from pydantic import JsonValue, ValidationError

from dotagent.agent.continuity import RunLedger
from dotagent.agent.progress import WatchState
from dotagent.agent.verify import RunFacts, new_facts
from dotagent.core.errors import DotError
from dotagent.core.logs import get_logger
from dotagent.core.text import redact_json_by, redact_known
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.events import LOOP_STATE_EVENT as LOOP_STATE_EVENT
from dotagent.events import EventBus
from dotagent.secrets import known_secrets
from dotagent.store.db import Store
from dotagent.store.models import EventRecord

log = get_logger(__name__)

# A reminder a finish is sent back with once in a run: for a call that failed beside it (``failure``, item 552), for
# paths its answer names that do not exist (``paths``), and for acts no call of the run was seen to hold (item 2096) or
# an outcome the owner's request owes that its record does not show delivered (item 2581): one ``evidence`` for both.
type Reminder = Literal["failure", "paths", "evidence"]


class LoopState(FrozenModel):
    """What a resumed run picks up: the ledger, the watchdog's rung, what its calls showed, and the counters that decide
    whether a finish is sent back."""

    ledger: RunLedger
    watch: WatchState
    nudges: int = 0
    sent_back: int = 0
    plan_reminders: int = 0
    plan_handed: bool = False
    # Whether the run's model was given the grounds of a task it declined (item 1889): once per run, resumed or not.
    refusal_asked: bool = False
    # Whether the run moved to a model of another family on a refusal, and whether a model that declined again was
    # asked to do the parts it would (item 2201).
    refusal_moved: bool = False
    refusal_narrowed: bool = False
    # What the run's calls showed and whether it made any (item 3786): an act it made before it was cut off and never
    # looked at holds the end of the run that goes on, as it would have held its own.
    facts: RunFacts = new_facts()
    used_tools: bool = False
    reminded: tuple[Reminder, ...] = ()


@dataclass(frozen=True)
class KeptLoopState:
    """The snapshot a run stored last: its state, the secrets it was masked under, and each string of it as masked."""

    state: LoopState
    known: tuple[str, ...]
    masked: Mapping[str, str]


def masked_loop_state(
    state: LoopState, known: tuple[str, ...], before: KeptLoopState | None
) -> tuple[JsonValue, dict[str, str]]:
    """``state`` as it is stored, masked as :func:`dotagent.core.text.redact_json` masks it under ``known``, and each
    string of it as masked. A string ``before`` masked under the same secrets is taken from it; under others, every
    string is masked again. Pure: the strings are those of this snapshot alone, so they never outgrow it."""
    recalled: Mapping[str, str] = before.masked if before is not None and before.known == known else {}
    masked: dict[str, str] = {}

    def mask(text: str) -> str:
        done: str | None = masked.get(text)
        if done is None:
            done = recalled.get(text)
            if done is None:
                done = redact_known(text, known)
            masked[text] = done
        return done

    return redact_json_by(state.model_dump(mode="json"), mask), masked


async def remember_loop_state(
    bus: EventBus, store: Store, run_id: str, state: LoopState, before: KeptLoopState | None
) -> KeptLoopState | None:
    """Store ``state`` for ``run_id`` in place of the snapshots it stored before, and give what is stored now for the
    next call (``before`` is what the last one gave): a state the same as ``before``'s, under the same secrets, is not
    stored again. A store that refuses is logged, ``before`` is given back and the next call tries again: the step goes
    on. The older snapshots that could not be taken out are logged as that, apart from a snapshot that was not stored:
    the newest one is there then, and a resumed run reads it."""
    # The ledger keeps each call's arguments as the model sent them: masked as a call's own event masks them (item 551),
    # since the snapshot is an event of the store (the pages' reads leave it out, item 1170).
    known: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
    if before is not None and before.state == state and before.known == known:
        return before
    masked, strings = masked_loop_state(state, known, before)
    data: JsonObject = masked if isinstance(masked, dict) else {}
    try:
        kept: EventRecord = await bus.emit(run_id, LOOP_STATE_EVENT, data, True)
    except (DotError, sqlite3.Error, OSError) as exc:
        log.warning(
            "loop_state_not_stored",
            run_id=run_id,
            error=str(exc),
            error_type=type(exc).__name__,
        )
        return before
    stored: KeptLoopState = KeptLoopState(state=state, known=known, masked=strings)
    try:
        await store.forget_events_before(run_id, LOOP_STATE_EVENT, kept.id)
    except (DotError, sqlite3.Error, OSError) as exc:
        log.warning(
            "loop_state_not_pruned",
            run_id=run_id,
            error=str(exc),
            error_type=type(exc).__name__,
        )
    return stored


async def load_loop_state(store: Store, run_id: str) -> LoopState | None:
    """The newest snapshot of ``run_id``, or ``None`` when it kept none or the one it kept cannot be read. A field a
    later release added, at any depth, is passed over, so that a snapshot it wrote is still read after a step back to
    this one."""
    event = await store.last_event(run_id, LOOP_STATE_EVENT)
    if event is None:
        return None
    try:
        return LoopState.model_validate(event.data, extra="ignore")
    except ValidationError as exc:
        log.warning("loop_state_unreadable", run_id=run_id, error=str(exc))
        return None
