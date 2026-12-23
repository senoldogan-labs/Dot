"""Routes of a task the owner shows Dot once (item 423): the recording of their steps in a chat's tab, the steps as
they come, the skill the main model drafts from them, and its saving or discarding. The live view of the tab is the
same screencast the browser's own page shows, read while the recording goes on.

A recording belongs to one chat and to one tab, and only the last one started is kept (:mod:`dotagent.browser.teach`):
the panel that opened it reads its steps, and the skill writer reads them when the owner stops it. What is stopped is
kept here until it is saved or discarded, so that a draft which takes the model a moment still has its steps. A saved
one can repeat on a rhythm in the chat (item 666).
"""

import asyncio
from collections.abc import AsyncIterator

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, JsonValue

from dotagent.browser.teach import Recording
from dotagent.core.errors import NotFoundError
from dotagent.scheduler.told import tell_schedules_changed
from dotagent.server.context import ServerContext
from dotagent.server.stream import KEEPALIVE, encode_frame, event_stream
from dotagent.server.views import ScheduleRepeatView
from dotagent.store.models import ScheduleRecord
from dotagent.teach import TaughtSkill, draft_taught_skill, repeat_taught_skill, save_taught_skill


class ThreadRequest(BaseModel):
    """Which chat's tab: a recording is of one chat's tab, the one the owner works in."""

    thread_id: str


class WordsRequest(ThreadRequest):
    """What the task is for, in the owner's words: what the skill is offered by and when it fits."""

    words: str


class SaveRequest(ThreadRequest):
    """The skill as the owner keeps it: the draft they read. Its name is made again from its kind, so a client cannot
    choose it."""

    skill: TaughtSkill


class RepeatRequest(BaseModel):
    """A task the owner taught (the name its saving gave it) to repeat on ``cron``, read in the Mac's time zone."""

    name: str
    cron: str


def _lines(recording: Recording) -> list[JsonValue]:
    return [step.line for step in recording.steps]


def _address(recording: Recording) -> str:
    """The page the recording is on, for the panel's title: the last one it opened."""
    opened: list[str] = [step.label for step in recording.steps if step.kind == "page"]
    return opened[-1] if opened else ""


def _recorded(live: Recording | None, thread_id: str) -> Recording:
    """The live recording for ``thread_id``, or 404 when nothing is being recorded in that chat."""
    if live is None or live.thread_id != thread_id:
        raise NotFoundError("nothing is being recorded in this chat", {"thread_id": thread_id})
    return live


def _stopped(stopped: dict[str, Recording], thread_id: str) -> Recording:
    """The stopped recording waiting for a draft in ``thread_id``, or 404 when none is kept."""
    recording: Recording | None = stopped.get(thread_id)
    if recording is None:
        raise NotFoundError("no recorded task waits in this chat; record one first", {"thread_id": thread_id})
    return recording


def _recording_state(live: Recording | None, before: Recording | None, thread_id: str) -> JsonValue:
    """The steps recorded so far and any stopped steps kept for ``thread_id``."""
    going: Recording | None = live if live is not None and live.thread_id == thread_id else None
    return {
        "recording": going is not None,
        "steps": _lines(going) if going is not None else [],
        "address": _address(going) if going is not None else "",
        "stopped": _lines(before) if before is not None else [],
    }


async def _start_teaching(ctx: ServerContext, thread_id: str) -> JsonValue:
    recording: Recording = await ctx.runtime.browser.start_teaching(thread_id)
    return {"thread_id": recording.thread_id, "tab": recording.tab_index, "address": _address(recording)}


def _stop_teaching(ctx: ServerContext, stopped: dict[str, Recording], thread_id: str) -> JsonValue:
    recording: Recording = _recorded(ctx.runtime.browser.teaching, thread_id)
    ctx.runtime.browser.stop_teaching()
    stopped[thread_id] = recording
    return {"steps": _lines(recording), "address": _address(recording)}


async def _draft_skill(ctx: ServerContext, stopped: dict[str, Recording], thread_id: str, words: str) -> JsonValue:
    recording: Recording = _stopped(stopped, thread_id)
    skill: TaughtSkill = await draft_taught_skill(ctx.runtime, recording, words)
    # In JSON's own shapes: the skill's tuples are lists there, and the response refused them as they were.
    return skill.model_dump(mode="json")


async def _save_skill(stopped: dict[str, Recording], thread_id: str, skill: TaughtSkill) -> JsonValue:
    name: str = await asyncio.to_thread(save_taught_skill, skill)
    stopped.pop(thread_id, None)
    return {"name": name}


async def _repeat_skill(ctx: ServerContext, thread_id: str, request: RepeatRequest) -> ScheduleRepeatView:
    await ctx.runtime.store.get_thread(thread_id)
    record: ScheduleRecord = await repeat_taught_skill(ctx.runtime, thread_id, request.name, request.cron)
    await tell_schedules_changed(ctx.runtime.bus)
    return ScheduleRepeatView(id=record.id, name=record.name, cron=record.cron or request.cron)


def _discard_teaching(ctx: ServerContext, stopped: dict[str, Recording], thread_id: str) -> JsonValue:
    live: Recording | None = ctx.runtime.browser.teaching
    mine: bool = live is not None and live.thread_id == thread_id
    had: bool = mine or thread_id in stopped
    if mine:
        ctx.runtime.browser.stop_teaching()
    stopped.pop(thread_id, None)
    if not had:
        raise NotFoundError("nothing is being recorded in this chat", {"thread_id": thread_id})
    return {"discarded": True}


def teach_router(ctx: ServerContext) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")
    # The recordings stopped and not yet saved or discarded, by the chat they belong to: a draft reads its steps once.
    stopped: dict[str, Recording] = {}

    @router.post("/teach", status_code=201)
    async def start_teaching(request: ThreadRequest) -> JsonValue:
        """Start recording the steps the owner takes in the chat's current tab, and bring that tab to the front: what
        they do there is what Dot is shown. A browser without a window refuses (there is nothing to work in), as does a
        second recording while one goes on."""
        return await _start_teaching(ctx, request.thread_id)

    @router.get("/teach/{thread_id}")
    async def recording_state(thread_id: str) -> JsonValue:
        """The steps recorded so far, as the panel lists them while the owner works."""
        return _recording_state(ctx.runtime.browser.teaching, stopped.get(thread_id), thread_id)

    @router.post("/teach/{thread_id}/stop")
    async def stop_teaching(thread_id: str) -> JsonValue:
        """End the recording: its steps are kept for the draft the owner asks for next, and nothing more is recorded."""
        return _stop_teaching(ctx, stopped, thread_id)

    @router.post("/teach/{thread_id}/draft")
    async def draft_skill(thread_id: str, request: WordsRequest) -> JsonValue:
        """Ask the main model for the skill of the recording and its words, and show it as the owner will keep it: the
        kind of work, when it fits, its steps and parameters, and the steps they showed. Nothing is saved yet."""
        return await _draft_skill(ctx, stopped, thread_id, request.words)

    @router.post("/teach/{thread_id}/save", status_code=201)
    async def save_skill(thread_id: str, request: SaveRequest) -> JsonValue:
        """Write the skill as the owner keeps it, under the playbooks: from the next run on it is offered like a learned
        one, and no failure retires it."""
        return await _save_skill(stopped, thread_id, request.skill)

    @router.post("/teach/{thread_id}/repeat", status_code=201)
    async def repeat_skill(thread_id: str, request: RepeatRequest) -> ScheduleRepeatView:
        """Make the task taught as ``name`` repeat on ``cron`` in this chat (item 666): a schedule whose runs start with
        the skill picked and with the chat's choices. 404 for a chat or a taught task that is not there, 422 for a
        rhythm the scheduler refuses."""
        return await _repeat_skill(ctx, thread_id, request)

    @router.delete("/teach/{thread_id}")
    async def discard_teaching(thread_id: str) -> JsonValue:
        """Throw the recording away, and the steps kept for its draft: nothing of it is saved."""
        return _discard_teaching(ctx, stopped, thread_id)

    @router.get("/teach/{thread_id}/screencast")
    async def teaching_screencast(thread_id: str) -> StreamingResponse:
        """The frames of the recorded tab, while the recording goes on and this client reads them: the same stream the
        browser's page shows, so the owner sees on a phone what they do on the Mac."""
        return event_stream(_follow_teaching(ctx, thread_id))

    return router


async def _follow_teaching(ctx: ServerContext, thread_id: str) -> AsyncIterator[bytes]:
    """The frames of the recorded tab until the recording ends or the daemon starts to stop."""
    async for frame in ctx.runtime.browser.screencast(thread_id):
        recording: Recording | None = ctx.runtime.browser.teaching
        if ctx.stopping.is_set() or recording is None or recording.thread_id != thread_id:
            return
        yield KEEPALIVE if frame is None else encode_frame(frame)
