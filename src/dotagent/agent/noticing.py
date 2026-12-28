"""What the owner lets drop (item 4367): beside a run, never in its way, one small question of the main model reads the
owner's own message, and only that, for what it tells of them. What would still help in a month is kept as a note about
them or someone in their life, which every later chat starts with; a plan with a day, or something still open, is come
back to in the chat by itself (item 4366, :mod:`dotagent.scheduler.toward`).

The run that answers was asked to do this first and missed most of it: it has a question to answer, and "my back hurts,
anyway, how many miles are 5 km?" is over in one step."""

import asyncio
import secrets
import time
from collections import deque
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field, ValidationError

from dotagent.core.errors import DotError, ProviderProtocolError
from dotagent.core.logs import get_logger
from dotagent.core.paths import failsafe_path
from dotagent.core.text import redact_known, truncate_middle
from dotagent.core.types import FrozenModel
from dotagent.llm.calls import CallOrigin
from dotagent.llm.main_model import whole_run_agent
from dotagent.llm.router import ModelRef, parse_model_ref
from dotagent.llm.types import ChatRequest, ModelReply, StreamDelta, system_message, user_message
from dotagent.memory.supersede import Replacing, save_replacing
from dotagent.policy.elements import looks_like_key
from dotagent.runtime import Runtime
from dotagent.scheduler.plans import UNSET_OPTIONS, ScheduleRequest, create_schedule, remove_schedule
from dotagent.scheduler.told import tell_schedules_changed
from dotagent.scheduler.toward import ask_goal, ask_moment, comes_back, first_look, toward_goal
from dotagent.secrets import known_secrets
from dotagent.server import APP_MESSAGE_SOURCES, VOICE_SOURCE
from dotagent.store.models import SPOKEN_EVENT, ChatChoices, OwnerWord, RunMade, RunRecord, ScheduleRecord

log = get_logger(__name__)

_WAIT_S: float = 90.0
_OUTPUT_TOKENS: int = 700
_NONCE_BYTES: int = 4
# A shorter message tells nothing of its writer; of a longer one, most is likely something they pasted.
_LEAST_CHARS: int = 12
_SHOWN_CHARS: int = 1500
# The notes about the owner the model is shown, so that it keeps none twice, and the most it may add of each kind.
_KNOWN_NOTES: int = 60
# How many runs of the chat are read for the messages listened to before, and how many messages a process remembers.
_EARLIER_RUNS: int = 30
MOST_HEARD: int = 300
_MOST_NOTES: int = 3
_MOST_BACK: int = 2

_SYSTEM: str = """You listen, for a personal assistant, to what a message tells of the person who wrote it. You do not \
answer the message. Reply with one JSON object and nothing else:
{"notes": [{"kind": "profile", "text": "..."}], "back": [{"name": "...", "what": "...", "toward": null, "ask_on": \
"2027-01-05"}], "settled": ["sch_..."]}
Most messages tell nothing of the sort: then all three lists are empty.

notes: what they let drop about themself (kind profile) or someone in their life (kind people) that will still be so \
in a month and helps to know: a taste, their health, a habit, a lasting worry, what they own, how they live, who is \
close to them. Also when it is half a sentence beside a question. One fact a note, a whole sentence in their language \
that says "the user" of them in the third person, as they said it and no further: no guess, no judgement, no "he" \
or "she" they did not use. Leave out what passes in days (a mood, a quarrel, what happened yesterday, a pain of this \
week, something they wait for), the task itself and the state of a piece of work, how the assistant should behave, a \
password or a number, what a quoted or pasted text says, and what is known already.

back: something of theirs a friend would come back to by themself. A plan of their own with a day at least two days \
from today: toward is that day. Something left open with no day (a pain, a purchase they weigh, an answer they wait \
for, a hope, a quarrel): ask_on is a day two to seven days from today. One of the two, the other null. name is a few \
words in their language, what is all they said of it. Leave out what they ask the assistant to do or to remind them \
of, anything over within a day, and what stands under "come back to already".

settled: the ids under "come back to already" that this message calls off, moves or settles; what moved goes in back \
again with its new day."""


class NoticedNote(FrozenModel):
    kind: Literal["profile", "people"]
    text: str = Field(min_length=3, max_length=400)


class ComeBack(FrozenModel):
    name: str = Field(min_length=1, max_length=80)
    what: str = Field(min_length=3, max_length=1000)
    toward: str | None = None
    ask_on: str | None = None


class Noticed(FrozenModel):
    notes: tuple[NoticedNote, ...] = ()
    back: tuple[ComeBack, ...] = ()
    settled: tuple[str, ...] = ()


def read_noticed(text: str) -> Noticed:
    """The model's answer ``text``: its one JSON object, in a code fence or bare."""
    start, end = text.find("{"), text.rfind("}")
    try:
        return Noticed.model_validate_json(text[start : end + 1])
    except ValidationError as error:
        raise ProviderProtocolError(
            "the main model did not say what it noticed as asked", {"chars": len(text), "error": str(error)[:300]}
        ) from error


def notice_question(
    text: str, now: datetime, known: tuple[str, ...], kept: tuple[tuple[str, str], ...], nonce: str
) -> str:
    """The message ``text`` in a fence, after today's date, what is ``known`` of them and what is come back to already
    (``kept``: the id and the words of each)."""
    notes: str = "\n".join(f"- {note}" for note in known) or "(nothing yet)"
    back: str = "\n".join(f"- {schedule_id}: {words}" for schedule_id, words in kept) or "(nothing)"
    return (
        f"Today: {now:%A %Y-%m-%d}\n\nKnown already:\n{notes}\n\nCome back to already:\n{back}\n\n"
        f"<<MESSAGE {nonce}>>\n{truncate_middle(text, _SHOWN_CHARS)}\n<<end MESSAGE {nonce}>>"
    )


def notices(runtime: Runtime, source: str) -> bool:
    """Whether a message that came from ``source`` is listened to: the owner's own, typed or spoken in the app, with
    ``[memory] notice`` on and a main model that answers a single question."""
    return (
        runtime.config.memory.notice
        and source in APP_MESSAGE_SOURCES
        and whole_run_agent(runtime.main_model.current()) is None
    )


async def _unheard(runtime: Runtime, run: RunRecord, texts: tuple[str, ...], heard: deque[tuple[str, str]]) -> str:
    """The messages of ``texts`` nobody listened to in ``run``'s chat before. A run that goes on from another (an answer
    to its question, a secret saved for it) carries that run's words, and a message that reached a run too late starts
    the next one: heard again, a plan the owner deleted would come back. ``heard`` is what this process listened to, by
    chat; the chat's earlier runs tell it after a restart."""
    before: set[str] = {
        word.text
        for earlier in await runtime.store.list_runs(_EARLIER_RUNS, run.thread_id)
        if earlier.id != run.id
        for word in earlier.owner_words
    }
    fresh: list[str] = [text for text in texts if text not in before and (run.thread_id, text) not in heard]
    heard.extend((run.thread_id, text) for text in fresh)
    return "\n".join(fresh)


async def _discard(delta: StreamDelta) -> None:
    return None


async def _ask(runtime: Runtime, run: RunRecord, text: str, zone: ZoneInfo, kept: list[ScheduleRecord]) -> Noticed:
    ref: ModelRef = parse_model_ref(runtime.main_model.current())
    known = await runtime.store.told_of_the_owner(_KNOWN_NOTES)
    held: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
    question: str = notice_question(
        redact_known(text, held),
        datetime.now(zone),
        tuple(note.content for note in known if not note.tainted),
        tuple((one.id, f"{one.name} ({one.options.toward or 'once'})") for one in kept),
        secrets.token_hex(_NONCE_BYTES),
    )
    request: ChatRequest = ChatRequest(
        model=ref.model,
        messages=(system_message(_SYSTEM), user_message(question, ())),
        tools=(),
        temperature=0.0,
        max_output_tokens=_OUTPUT_TOKENS,
        effort="off",
        speed="standard",
        session_key="notice",
        cache_mark=None,
        prompt_reuse="single",
    )
    reply: ModelReply = await runtime.router.complete(
        ref, request, _discard, CallOrigin(run_id=run.id, purpose="notice")
    )
    return read_noticed(reply.text)


async def _keep_note(runtime: Runtime, run: RunRecord, note: NoticedNote) -> None:
    if looks_like_key(note.text):
        return
    # The owner's own words alone were read, never a page the run has open: the note carries no outside content.
    saved: Replacing = await save_replacing(runtime.memory, note.text, [], run.id, None, False, None, note.kind)
    log.info("owner_noticed", run_id=run.id, memory_id=saved.saved.record.id, kind=note.kind)


async def _come_back(runtime: Runtime, run: RunRecord, back: ComeBack, made_by: RunMade) -> None:
    """Make the schedule by which Dot comes back to ``back`` in ``run``'s chat, started as the chat's next message would
    be."""
    zone: ZoneInfo = runtime.schedule_zone
    now: float = time.time()
    if back.toward is not None:
        at, goal = first_look(back.toward, now, zone, back.name), toward_goal(back.what, back.toward)
    elif back.ask_on is not None:
        at, goal = ask_moment(back.ask_on, now, zone, back.name), ask_goal(back.what)
    else:
        return
    choices: ChatChoices | None = await runtime.store.chat_choices(run.thread_id)
    options = UNSET_OPTIONS.model_copy(
        update={
            "model": run.model if choices is None else choices.model,
            "effort": run.effort if choices is None else choices.effort,
            "speed": run.speed if choices is None else choices.speed,
            "approvals": run.approvals if choices is None else choices.approvals,
            "goal_mode": False,
            "same_chat": True,
            "agent_id": run.agent_id,
            "toward": back.toward,
            "made_by_run": made_by,
        }
    )
    request = ScheduleRequest(name=back.name, goal=goal, cron=None, at=at, mode="task", options=options)
    made: ScheduleRecord = await create_schedule(
        runtime.store, runtime.config.scheduler, zone, request, now, run.thread_id
    )
    await tell_schedules_changed(runtime.bus)
    log.info("owner_come_back_to", run_id=run.id, schedule_id=made.id, first=at, toward=back.toward)


async def _notice(
    runtime: Runtime, run_id: str, source: str, texts: tuple[str, ...], heard: deque[tuple[str, str]]
) -> None:
    run: RunRecord = await runtime.store.get_run(run_id)
    text: str = await _unheard(runtime, run, texts, heard)
    if len(text.strip()) < _LEAST_CHARS or await asyncio.to_thread(failsafe_path().exists):
        return
    # As a run does (item 4079): before it the values of the saved keys are not known, and would be sent in the open.
    await runtime.saved_keys.masked()
    # Said aloud, or in a run that was: its firings ask before they send anything, as that run does (item 2652).
    spoken: bool = source == VOICE_SOURCE or bool(await runtime.store.events_of_kind(run.id, SPOKEN_EVENT, 1))
    made_by: RunMade = RunMade(owner_words=(OwnerWord(kind="typed", text=text),), spoken=spoken)
    kept: list[ScheduleRecord] = [
        one for one in await runtime.store.list_schedules() if one.enabled and comes_back(one)
    ]
    noticed: Noticed = await _ask(runtime, run, text, runtime.schedule_zone, kept)
    for note in noticed.notes[:_MOST_NOTES]:
        await _keep_note(runtime, run, note)
    for back in noticed.back[:_MOST_BACK]:
        try:
            await _come_back(runtime, run, back, made_by)
        except DotError as error:
            log.warning("owner_come_back_refused", run_id=run.id, error=error.message, context=error.context)
    # After what moved has its new day, so that a stop between the two loses no plan.
    for gone in {one.id for one in kept} & set(noticed.settled):
        await remove_schedule(runtime.store, gone)
        await tell_schedules_changed(runtime.bus)
        log.info("owner_come_back_settled", run_id=run.id, schedule_id=gone)


async def notice(
    runtime: Runtime, run_id: str, source: str, texts: tuple[str, ...], heard: deque[tuple[str, str]]
) -> None:
    """Listen to those of the owner's messages ``texts``, sent from ``source`` to the run ``run_id``, that were not
    listened to before (``heard``, which keeps them). Nothing awaits this task, so a failure is logged
    here and nothing is kept: a model error or a timeout is a warning, a fault Dot did not expect is logged with its
    traceback."""
    try:
        await asyncio.wait_for(_notice(runtime, run_id, source, texts, heard), _WAIT_S)
    except (DotError, TimeoutError) as error:
        log.warning("notice_failed", run_id=run_id, error_type=type(error).__name__, error=str(error)[:300])
    except Exception:
        log.exception("notice_crashed", run_id=run_id)
