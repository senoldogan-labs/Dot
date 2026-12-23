"""Routes for the chats of the sidebar: every thread a person started a run on (but the code reviews' and the helpers',
item 2464), deleting several at once, naming, pinning or hiding one from its menu (items 130 and 2465), keeping what
its composer chose (item 199), the helpers its runs started (item 227), and its terminal sessions (item 229)."""

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Query
from starlette.requests import Request
from starlette.responses import StreamingResponse

from dotagent.agent.stop_record import record_stopped
from dotagent.agent.task_results import TaskResultSent
from dotagent.core.errors import ConfigError, NotFoundError
from dotagent.core.text import redact_known
from dotagent.llm.router import ModelRef, offers_fast_mode, parse_model_ref
from dotagent.memory.words import search_terms
from dotagent.notify.tell_ledger import mark_opened
from dotagent.secrets import known_secrets
from dotagent.server.context import ServerContext
from dotagent.server.diagnostics import shown_path
from dotagent.server.guard import PHONE_STATE
from dotagent.server.stop_events import stop_channel
from dotagent.server.stream import event_stream
from dotagent.server.thread_sync import (
    HEARTBEAT_S,
    QUIET_HEARTBEAT_S,
    STREAM_HEARTBEAT_HEADER,
    ThreadDockView,
    ThreadStreamQuery,
    ThreadsView,
    ThreadsViewQuery,
    ThreadView,
    ThreadViewQuery,
    check_cursors,
    follow_thread,
    follow_threads,
    helper_title,
    parse_cursors,
    requested_thread_view,
    tasks_view,
    terminals_of,
    threads_view,
)
from dotagent.server.views import (
    ChatSearchHit,
    ChatSearchQuery,
    ChatStopped,
    DeletedThreads,
    DeleteThreadsRequest,
    HelperRun,
    HelpersQuery,
    MentionChatsQuery,
    StopRequest,
    TasksView,
    TerminalView,
    ThreadChange,
    ThreadsQuery,
)
from dotagent.store.db import Store
from dotagent.store.models import ChatHit, FileHit, MentionChat, RunRecord, ThreadSummary


def _quiet_phone(http: Request) -> str | None:
    phone: object = getattr(http.state, PHONE_STATE, None)
    if isinstance(phone, str) and http.headers.get(STREAM_HEARTBEAT_HEADER) == str(QUIET_HEARTBEAT_S):
        return phone
    return None


def _thread_stream(body: AsyncIterator[bytes], quiet: bool) -> StreamingResponse:
    response: StreamingResponse = event_stream(body)
    if quiet:
        response.headers[STREAM_HEARTBEAT_HEADER] = str(QUIET_HEARTBEAT_S)
    return response


async def _search_hits(store: Store, query: ChatSearchQuery) -> list[ChatSearchHit]:
    terms: tuple[str, ...] = search_terms(query.q)
    hits: list[ChatHit] = await store.search_chat_text(terms, query.limit)
    if not hits:
        return []
    held: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
    found: list[ChatSearchHit] = []
    for hit in hits:
        run: RunRecord | None = None if hit.kind == "r" else await store.message_run(hit.thread_id, hit.seq)
        found.append(
            ChatSearchHit(
                thread_id=hit.thread_id,
                seq=hit.seq,
                kind=hit.kind,
                ref=hit.ref,
                snippet=redact_known(hit.snippet, held),
                run_id=hit.ref if hit.kind == "r" else None if run is None else run.id,
            )
        )
    return found


async def _search_files(store: Store, query: ChatSearchQuery) -> list[FileHit]:
    hits: list[FileHit] = await store.search_chat_files(search_terms(query.q), query.limit)
    return [
        hit if hit.kind == "attachment" else hit.model_copy(update={"path": shown_path(Path(hit.path))}) for hit in hits
    ]


def _threads_stream(ctx: ServerContext, store: Store, http: Request) -> StreamingResponse:
    phone: str | None = _quiet_phone(http)
    return _thread_stream(
        follow_threads(
            ctx.runtime.bus,
            store,
            ctx.stopping,
            heartbeat_s=HEARTBEAT_S if phone is None else QUIET_HEARTBEAT_S,
            phone=None if phone is None else (ctx.runtime.phone_link, phone),
        ),
        quiet=phone is not None,
    )


async def _one_thread_stream(
    ctx: ServerContext, store: Store, http: Request, thread_id: str, query: ThreadStreamQuery
) -> StreamingResponse:
    await store.get_thread(thread_id)
    cursors: dict[str, int] = parse_cursors(query.cursors)
    await check_cursors(store, thread_id, cursors)
    quiet: bool = _quiet_phone(http) is not None
    return _thread_stream(
        follow_thread(ctx, thread_id, cursors, heartbeat_s=QUIET_HEARTBEAT_S if quiet else HEARTBEAT_S),
        quiet,
    )


async def _helpers(store: Store, thread_id: str, query: HelpersQuery) -> list[HelperRun]:
    await store.get_thread(thread_id)
    records: list[RunRecord] = await store.list_thread_helpers(thread_id, query.limit)
    names: dict[str, str] = await store.queued_agent_names([record.id for record in records])
    return [
        HelperRun(**record.model_dump(), agent_name=names.get(record.id), title=helper_title(record.goal))
        for record in records
    ]


async def _close_terminal(ctx: ServerContext, thread_id: str, session_id: str) -> None:
    if session_id not in {session.id for session in ctx.runtime.terminals.sessions(thread_id)}:
        raise NotFoundError("the chat has no such terminal session", {"thread_id": thread_id, "session": session_id})
    await ctx.runtime.terminals.close(thread_id, session_id)


async def _delete_threads(ctx: ServerContext, store: Store, request: DeleteThreadsRequest) -> DeletedThreads:
    wanted: list[str] = list(dict.fromkeys(request.ids))
    with ctx.manager.deleting_threads(wanted):
        deleted: list[str] = await store.delete_threads(wanted)
    gone: set[str] = set(deleted)
    return DeletedThreads(deleted=deleted, missing=[thread_id for thread_id in wanted if thread_id not in gone])


async def _change_thread(ctx: ServerContext, store: Store, thread_id: str, change: ThreadChange) -> None:
    if change.choices is not None:
        ref: ModelRef = parse_model_ref(
            change.choices.model if change.choices.model is not None else ctx.manager.main_model()
        )
        if change.choices.speed == "fast" and not offers_fast_mode(ref):
            raise ConfigError("the model does not offer fast mode", {"model": ref.label})
    if change.title is not None:
        await store.rename_thread(thread_id, change.title)
    if change.pinned is not None:
        await store.pin_thread(thread_id, change.pinned)
    if change.hidden is not None:
        # A list filter only (item 2465): its runs, asks and notifications go on as any chat's do.
        await store.set_thread_hidden(thread_id, time.time() if change.hidden else None)
    if change.seen is not None:
        await store.see_thread(thread_id, change.seen)
        if change.seen:
            # The chat was opened: a tell that opens it, told within the half hour, is answered (item 1743).
            await mark_opened(store, thread_id, time.time())
    if change.choices is not None:
        await store.set_chat_choices(thread_id, change.choices)


def _list_routes(router: APIRouter, ctx: ServerContext, store: Store) -> None:
    @router.get("/threads")
    async def list_threads(query: Annotated[ThreadsQuery, Query()]) -> list[ThreadSummary]:
        rows = await store.list_thread_summaries(query.limit, ctx.runtime.config.scheduler.same_chat)
        return [ctx.manager.as_shown_thread(row) for row in rows]

    @router.get("/threads/mentions")
    async def mention_chats(query: Annotated[MentionChatsQuery, Query()]) -> list[MentionChat]:
        """The chats the composer's `@` panel offers by their titles (item 2755), the newest first: each of a bot's
        chats and tasks, the group chats and Dot's own, with whose each is (``Store.list_mention_chats``)."""
        return await store.list_mention_chats(query.limit)

    @router.get("/threads/view")
    async def view_threads(query: Annotated[ThreadsViewQuery, Query()]) -> ThreadsView:
        """The chats with their revisions and asks (item 1686, :mod:`dotagent.server.thread_sync`)."""
        return await threads_view(ctx, query.limit)

    @router.get("/threads/search")
    async def search_threads(query: Annotated[ChatSearchQuery, Query()]) -> list[ChatSearchHit]:
        """What the chats say that holds any of the words of ``q`` (item 1882, the search of the phone and the web),
        best first, at most ``limit``: a message of a chat's history or a run's answer, with the words around the match
        (the index of item 1740) and the run whose work it belongs to, which the web opens the chat on. A secret Dot
        holds is masked in a snippet, as the ``search_chats`` tool masks it. Words that fold to nothing find nothing."""
        return await _search_hits(store, query)

    @router.get("/threads/search/files")
    async def search_thread_files(query: Annotated[ChatSearchQuery, Query()]) -> list[FileHit]:
        """The files of the chats whose name or path holds every word of ``q`` (the Files chip of the chat search on
        the phone and the web), newest first, at most ``limit``: what the owner attached to a message and what a run
        wrote or edited (``Store.search_chat_files``), a path under the home folder as ``~/…``. Words that fold to
        nothing find nothing."""
        return await _search_files(store, query)


def _stream_routes(router: APIRouter, ctx: ServerContext, store: Store) -> None:
    @router.get("/threads/stream")
    async def stream_threads(http: Request) -> StreamingResponse:
        """The list stream, with private ask notices and fewer keepalives for an opting-in paired phone."""
        return _threads_stream(ctx, store, http)

    @router.get("/threads/{thread_id}/view")
    async def view_thread(thread_id: str, query: Annotated[ThreadViewQuery, Query()]) -> ThreadView | ThreadDockView:
        """A chat's state at its revision (item 1686), or only its dock and branch link; 404 for no chat."""
        return await requested_thread_view(ctx, thread_id, query)

    @router.get("/threads/{thread_id}/stream")
    async def stream_thread(
        http: Request, thread_id: str, query: Annotated[ThreadStreamQuery, Query()]
    ) -> StreamingResponse:
        """The chat's stream (item 1686): its runs' and helpers' events from the client's cursors, its revision's
        moves, and ``synchronized``; 404 for no chat or a named run that is not the chat's."""
        return await _one_thread_stream(ctx, store, http, thread_id, query)

    @router.get("/threads/{thread_id}/tasks")
    async def chat_tasks(thread_id: str) -> TasksView:
        """The tasks of the chat of ``thread_id`` (item 2013), for the pages' row of tasks; 404 for no thread."""
        return await tasks_view(ctx, thread_id)


def _action_routes(router: APIRouter, ctx: ServerContext, store: Store) -> None:
    @router.post("/threads/{thread_id}/stop", status_code=202)
    async def stop_chat(thread_id: str, http: Request, request: StopRequest | None = None) -> ChatStopped:
        """Stop every task of the chat (item 1984): its own run and its lanes', each as its Stop would; a lane names its
        chat. 404 for no chat; a chat with nothing at work stops nothing. A message the body names as still on its way
        (:class:`StopRequest`) starts nothing when it comes."""
        ctx.manager.hold_on_the_way(thread_id, () if request is None else request.on_the_way)
        stopped: list[str] = await ctx.manager.stop_chat(thread_id)
        await record_stopped(ctx.runtime.bus, stopped, stop_channel(http))
        return ChatStopped(stopped=stopped)

    @router.post("/threads/{thread_id}/send-result")
    async def send_result(thread_id: str) -> TaskResultSent:
        """**Send to the chat** (item 2759): the result of the task's newest run goes to the chat it is a task of (a
        lane's chat, or the chat the main model's split started it from), to the run at work there, else to that chat's
        next run. Sent once: again, it answers ``already_sent``. 404 for no chat, 409 while the task works, 422 for a
        chat that is no task of another, a helper's or a review's, or one with no result yet."""
        return await ctx.manager.send_task_result(thread_id)

    @router.get("/threads/{thread_id}/helpers")
    async def list_helpers(thread_id: str, query: Annotated[HelpersQuery, Query()]) -> list[HelperRun]:
        """The runs the chat's runs started on their behalf, newest first (the side panel's Agents tab), each with the
        name of the bot it was a message to (item 2738); 404 for no chat."""
        return await _helpers(store, thread_id, query)

    @router.get("/threads/{thread_id}/terminals")
    async def list_terminals(thread_id: str) -> list[TerminalView]:
        """The chat's terminal sessions, in the order they opened (item 229): the line over the composer shows those
        whose program runs. 404 for no chat."""
        await store.get_thread(thread_id)
        return terminals_of(ctx, thread_id)

    @router.delete("/threads/{thread_id}/terminals/{session_id}", status_code=204)
    async def close_terminal(thread_id: str, session_id: str) -> None:
        """End the program of one of the chat's terminal sessions and everything it started, as Stop on the line over
        the composer does (item 229); the chat is told nothing. 404 for no such session."""
        await _close_terminal(ctx, thread_id, session_id)


def _change_routes(router: APIRouter, ctx: ServerContext, store: Store) -> None:
    @router.delete("/threads")
    async def delete_threads(request: DeleteThreadsRequest) -> DeletedThreads:
        """Delete chats with everything they hold. Nothing goes while one of them has a run under way: 409 names them.
        No run starts on them while they are deleted."""
        return await _delete_threads(ctx, store, request)

    @router.patch("/threads/{thread_id}", status_code=204)
    async def change_thread(thread_id: str, change: ThreadChange) -> None:
        """Give a chat the name the owner typed, pin it (first among the pinned) or unpin it, mark it seen or unseen,
        hide it from the lists or bring it back (item 2465), or keep the choices its composer shows for its next
        follow-up; 404 for no chat. Fast mode is kept only with a model that has it (item 223)."""
        await _change_thread(ctx, store, thread_id, change)


def threads_router(ctx: ServerContext) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")
    store: Store = ctx.runtime.store
    _list_routes(router, ctx, store)
    _stream_routes(router, ctx, store)
    _action_routes(router, ctx, store)
    _change_routes(router, ctx, store)
    return router
