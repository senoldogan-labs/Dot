"""Routes for the queue of a chat (item 148): the messages sent while a run worked there, which start as the chat's next
runs one after the other; each can be edited, moved, sent to the run at work now (steer), started now in place of the
run at work (item 2106) or taken out, and a queue that
a stop, a failure or a crash of the daemon held goes on when the owner resumes it. Each answers with the queue as it
then is."""

import asyncio
import time
from collections.abc import Sequence
from contextlib import suppress
from typing import Annotated

from fastapi import APIRouter, Query

from dotagent.agent.attachments import StoredAttachment, load_attachment, load_attachments
from dotagent.agent.chat_choices import MessageChoices
from dotagent.agent.lanes import RoutedMessage, starts_apart
from dotagent.agent.mode_words import resolve_mode_with_reason
from dotagent.agent.question_cards import close_answered_cards
from dotagent.core.errors import NotFoundError
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel
from dotagent.llm.router import parse_model_ref
from dotagent.server import UI_SOURCE, VOICE_SOURCE
from dotagent.server.context import ServerContext
from dotagent.server.sending import SendingKind, send_once, sent_receipt, settled_receipt
from dotagent.server.views import (
    MoveRequest,
    QueuedFile,
    QueuedMessageView,
    QueueEditRequest,
    QueueMessageRequest,
    QueueOrderRequest,
    QueueView,
    picks_of,
    sent_choices,
)
from dotagent.store.db import Store
from dotagent.store.models import ModeAudit, QueuedMessage, RunMode, RunRecord, SentClaim, SentMessage, ThreadRecord

log = get_logger(__name__)

# What a message sent with ``steer`` that went into the run at work came to (item 2441), as :func:`send_once` keeps it:
# this prefix and the run's id, told apart from a run it started (a bare id) when the message is sent again.
_STEERED: str = "steered:"
# What a message the chat's router sent where it belongs came to (item 2012): this prefix and where it went, so that the
# same message sent again (an answer that was lost) says where it went as the first answer did; a phone that never
# heard the first answer otherwise kept the message where it was sent, waiting there for a run that never came.
_ROUTED: str = "routed:"


def _answered_task(target: str, thread_id: str) -> str | None:
    """The task whose choice cards a message sent to the chat ``thread_id`` answers at once (item 2683), from where it
    went (``target``, as :func:`send_once` keeps it): only a message delivered to its run now, steered into it or routed
    there and steered or continued. A queued message answers no card yet (item 2697): its card closes when the message
    leaves the queue for a run (:meth:`RunManager._start_queued`, :meth:`RunManager.steer_queued`), so one deleted or
    moved before then leaves it open. A request that started in a chat of its own (a run's bare id), a new task or a
    stop answers none."""
    if target.startswith(_ROUTED):
        routed: RoutedMessage = RoutedMessage.model_validate_json(target.removeprefix(_ROUTED))
        return routed.thread_id if routed.kind in ("steered", "continued") else None
    if target.startswith(_STEERED):
        return thread_id
    return None


async def _answered_again(store: Store, target: str, thread_id: str) -> str | None:
    """:func:`_answered_task` for a message sent again (item 3996). A first sending that failed before it was settled
    left the bare id of the run its words went into, whichever way they went there: that run's chat is the one they
    answered. A chat the message itself started has no card as old as the message, and a stop keeps a chat's id."""
    if not target.startswith("run_"):
        return _answered_task(target, thread_id)
    with suppress(NotFoundError):
        return (await store.get_run(target)).thread_id
    return None


def _picked(request: QueueMessageRequest) -> bool:
    """Whether the message carries picks of the composer (plugins, skills, accounts, plan first)."""
    return bool(request.plugins or request.skills or request.accounts or request.plan_first)


def _source(request: QueueMessageRequest) -> str:
    """Where the owner's message came from: typed, or said aloud in a call (item 3952)."""
    return VOICE_SOURCE if request.spoken else UI_SOURCE


async def _named_files(ctx: ServerContext, message: QueuedMessage) -> list[QueuedFile]:
    """The files of a queued message, named for the box that edits it (item 376). A file gone from the workspace
    is logged and left out, so one lost file does not take the whole queue from the page; the message that names
    it fails on it when it starts, with its id."""
    files: list[QueuedFile] = []
    for attachment_id in message.attachments:
        try:
            stored: StoredAttachment = await asyncio.to_thread(load_attachment, ctx.runtime.workspace, attachment_id)
        except NotFoundError:
            log.warning("queued_attachment_gone", message_id=message.id, attachment_id=attachment_id)
            continue
        files.append(QueuedFile(id=stored.id, name=stored.name, size=stored.size, kind=stored.kind))
    return files


async def queue_view(ctx: ServerContext, thread_id: str) -> QueueView:
    """A chat's queue as its page shows it (and a chat's view, item 1686), of what is committed alone."""
    return await ctx.runtime.store.read_committed(lambda: _queue_view(ctx, thread_id))


async def _queue_view(ctx: ServerContext, thread_id: str) -> QueueView:
    store: Store = ctx.runtime.store
    thread: ThreadRecord = await store.get_thread(thread_id)
    chat: ThreadRecord = thread if thread.lane_of is None else await store.get_thread(thread.lane_of)
    messages: list[QueuedMessageView] = await queued_views(ctx, chat, await store.list_queued(thread_id))
    return QueueView(held=await store.queue_held(thread_id), messages=messages)


async def queued_views(
    ctx: ServerContext, chat: ThreadRecord, messages: Sequence[QueuedMessage]
) -> list[QueuedMessageView]:
    """``messages``, queued in the chat ``chat`` or in a task of it, as a page shows them: their files named and
    whether each may start apart."""
    tasks: int = ctx.runtime.config.agent.chat_tasks
    return [
        QueuedMessageView(
            **message.model_dump(),
            files=await _named_files(ctx, message),
            separate=starts_apart(message, tasks, chat),
        )
        for message in messages
    ]


async def queue_receipt(ctx: ServerContext, thread_id: str, target: str, started: RunRecord | None = None) -> QueueView:
    """The same destination for the original send and a later read of its receipt."""
    shown: QueueView = await queue_view(ctx, thread_id)
    if target.startswith(_STEERED):
        return shown.model_copy(update={"steered_run_id": target.removeprefix(_STEERED)})
    run_id: str | None = target if target.startswith("run_") else None
    if target.startswith(_ROUTED):
        routed: RoutedMessage = RoutedMessage.model_validate_json(target.removeprefix(_ROUTED))
        shown = shown.model_copy(update={"routed": routed})
        # Only a new task is a start the answer says (beside_run_id), the first time and sent again.
        if routed.kind == "new":
            run_id = routed.run_id
    if started is None and run_id is not None:
        with suppress(NotFoundError):
            started = await ctx.runtime.store.get_run(run_id)
    if started is not None:
        return shown.model_copy(update={"beside_run_id": started.id, "beside_thread_id": started.thread_id})
    return shown if shown.routed is not None or run_id is not None else shown.model_copy(update={"message_id": target})


class MessageReceipt(FrozenModel):
    accepted: bool
    queue: QueueView | None = None
    run: RunRecord | None = None
    steered_run_id: str | None = None


async def _receipt(ctx: ServerContext, kind: SendingKind, key: str, thread_id: str | None) -> MessageReceipt:
    """Check a keyed send without placing it again, including when its old claim could be retaken."""
    store: Store = ctx.runtime.store
    receipt: SentMessage | None = await sent_receipt(store, kind, key)
    if receipt is None or receipt.target is None:
        return MessageReceipt(accepted=False)
    target: str = receipt.target
    if kind == "steer":
        return MessageReceipt(accepted=True, steered_run_id=target)
    # A confirmed message may have since been deleted; its receipt still proves the send happened.
    with suppress(NotFoundError):
        if kind == "run":
            return MessageReceipt(accepted=True, run=await store.get_run(target))
        if thread_id is not None:
            return MessageReceipt(accepted=True, queue=await queue_receipt(ctx, thread_id, target))
    return MessageReceipt(accepted=True)


async def _place_queued(
    ctx: ServerContext,
    thread_id: str,
    request: QueueMessageRequest,
    files: tuple[StoredAttachment, ...],
    mode: RunMode,
    mode_audit: ModeAudit,
    sent_claim: SentClaim | None,
) -> tuple[str, RunRecord | None]:
    """Where a message sent to a chat's queue goes (item 3116): routed to its task, started beside the run at work,
    steered into it, or queued here; and the run it started beside, when it started one."""
    store: Store = ctx.runtime.store
    source: str = _source(request)
    # The pages name the agent of an agent's chat with each of its messages: the chat's own, not another's.
    own_agent: str | None = (await store.get_thread(thread_id)).agent_id
    plain: bool = request.agent_id in (None, own_agent) and request.once is None and not _picked(request)
    # A chat with several tasks (item 2012) sends a plain message where it belongs: a stop, a quote, `/new`, or
    # the open task the main model names; what nothing settles is queued here, as before.
    if plain and ctx.runtime.config.agent.chat_tasks > 1:
        routed: RoutedMessage | None = await ctx.manager.route_message(
            thread_id,
            request.text,
            files,
            mode,
            request.model,
            request.effort,
            request.speed,
            request.approvals,
            request.goal_mode,
            source,
            mode_audit=mode_audit,
            sent_claim=sent_claim,
        )
        if routed is not None:
            return _ROUTED + routed.model_dump_json(), None
    # A request of its own, sent while the chat's run works, starts at once in a chat of its own (item 915):
    # not one for an agent, for one message's level, or with picks, which the queue carries to its run.
    elif plain:
        beside: RunRecord | None = await ctx.manager.start_beside(
            thread_id,
            request.text,
            files,
            mode,
            request.model,
            request.effort,
            request.speed,
            request.approvals,
            request.goal_mode,
            source,
            mode_audit=mode_audit,
            sent_claim=sent_claim,
        )
        if beside is not None:
            return beside.id, beside
    # Steer (item 2441): what the router left here goes into the run at work, as a steer did before routing.
    # Not one the owner stopped since: it would take the message with it.
    if request.steer and not await ctx.manager.stopped_since_entry(thread_id):
        into: str | None = await ctx.manager.steer_at_work(
            thread_id, request.text, files, source=source, sent_claim=sent_claim
        )
        if into is not None:
            return _STEERED + into, None
    # What starts here, where it was sent, waits for a free task of a chat with several (item 2012).
    await ctx.manager.hold_for_free_task(thread_id)
    message: QueuedMessage = await ctx.manager.queue(
        thread_id,
        request.text,
        files,
        mode,
        request.model,
        request.effort,
        request.speed,
        request.once,
        picks_of(request.plugins, request.skills, request.accounts, request.plan_first),
        request.approvals,
        request.goal_mode,
        request.agent_id,
        source,
        mode_audit=mode_audit,
        sent_claim=sent_claim,
        on_call=request.spoken,
    )
    return message.id, None


async def _queue_message(ctx: ServerContext, thread_id: str, sent: QueueMessageRequest) -> QueueView:
    """:func:`_place_message` as one start from the moment the message came in: a stop that comes while any of it is
    read or stored holds the message (item 3823)."""
    with ctx.manager.sending(sent.key):
        return await _place_message(ctx, thread_id, sent)


async def _place_message(ctx: ServerContext, thread_id: str, sent: QueueMessageRequest) -> QueueView:
    """Put a message at the end of the chat's queue; with no run at work there it starts at once, unless the queue
    is held. A choice the message leaves out is the chat's (item 2071: the iPhone sends none). The message sent
    again with its ``key`` is not queued twice (:func:`send_once`). Sent with ``steer`` (item 2441), it is routed
    as any message is, and where the router leaves it here it goes into the run at work rather than the queue."""
    store: Store = ctx.runtime.store
    settled: SentMessage | None = await settled_receipt(store, "queue", sent.key)
    if settled is not None and settled.target is not None:
        # Sent again: the cards its words answered close now, as of the first sending (item 3996), whose later
        # write may have failed after it was placed and before they closed. One left in the queue answers none yet.
        answered: str | None = await _answered_again(store, settled.target, thread_id)
        await close_answered_cards(ctx.manager, answered, sent.text, settled.sent_at, _source(sent))
        return await queue_receipt(ctx, thread_id, settled.target)
    chosen: MessageChoices = await ctx.manager.chat_message_choices(
        thread_id, sent_choices(sent), sent.model_fields_set
    )
    request: QueueMessageRequest = sent.model_copy(update=chosen.model_dump())
    if request.model is not None:
        parse_model_ref(request.model)
    files: tuple[StoredAttachment, ...] = await load_attachments(ctx.runtime.workspace, request.attachments)

    # The message's own words settle Auto. Preserve the same decision down whichever path starts the run.
    mode, mode_audit = resolve_mode_with_reason(request.mode, request.text)

    # The moment the message came in, for the cards it answers (item 2683), and whether this sending placed it: a
    # message sent again with its key placed nothing and answers nothing new (item 2697).
    sent_at: float = time.time()
    placed: bool = False
    started: RunRecord | None = None

    async def queue(claim: SentClaim | None) -> str:
        nonlocal placed, started
        target, started = await _place_queued(ctx, thread_id, request, files, mode, mode_audit, claim)
        placed = True
        return target

    target: str = await send_once(store, "queue", request.key, queue)
    # The cards close outside the sending, so that a store that cannot write one never frees the key and makes a
    # retry queue the message twice (item 2697). Only a message delivered to its run answers now: one left in the
    # queue answers when it reaches a run, so deleting or moving it leaves its card open (item 2697).
    if placed:
        await close_answered_cards(
            ctx.manager, _answered_task(target, thread_id), request.text, sent_at, _source(request)
        )
    return await queue_receipt(ctx, thread_id, target, started)


async def _edit_queued(ctx: ServerContext, message_id: str, request: QueueEditRequest) -> QueueView:
    """Change a queued message's text, and the files it carries when the request names them (item 376), checked
    as a new message's are; a request that names none leaves its files as they were."""
    if request.attachments is None:
        return await queue_view(ctx, await ctx.manager.edit_queued(message_id, request.text))
    files: tuple[StoredAttachment, ...] = await load_attachments(ctx.runtime.workspace, request.attachments)
    return await queue_view(ctx, await ctx.manager.edit_queued_with_files(message_id, request.text, files))


def _register_queue_routes(router: APIRouter, ctx: ServerContext) -> None:
    """The receipt, a chat's queue, and one queued message's edit, removal and order (item 3116)."""
    store: Store = ctx.runtime.store

    @router.get("/outbox/receipt")
    async def receipt(
        kind: SendingKind, key: Annotated[str, Query(min_length=1, max_length=128)], thread_id: str | None = None
    ) -> MessageReceipt:
        return await _receipt(ctx, kind, key, thread_id)

    @router.get("/threads/{thread_id}/queue")
    async def get_queue(thread_id: str) -> QueueView:
        """The queue of a chat; 404 for no chat."""
        await store.get_thread(thread_id)
        return await queue_view(ctx, thread_id)

    @router.post("/threads/{thread_id}/queue", status_code=201)
    async def queue_message(thread_id: str, sent: QueueMessageRequest) -> QueueView:
        return await _queue_message(ctx, thread_id, sent)

    @router.patch("/queue/{message_id}")
    async def edit_queued(message_id: str, request: QueueEditRequest) -> QueueView:
        return await _edit_queued(ctx, message_id, request)

    @router.delete("/queue/{message_id}")
    async def remove_queued(message_id: str) -> QueueView:
        return await queue_view(ctx, await ctx.manager.remove_queued(message_id))

    @router.put("/threads/{thread_id}/queue")
    async def order_queue(thread_id: str, request: QueueOrderRequest) -> QueueView:
        """Put the queue in the order given, which names each of its messages once."""
        await ctx.manager.order_queue(thread_id, request.ids)
        return await queue_view(ctx, thread_id)


def _register_queued_run_routes(router: APIRouter, ctx: ServerContext) -> None:
    """Steering, starting or moving a queued message or a run, and resuming a held queue (item 3116)."""
    store: Store = ctx.runtime.store

    @router.post("/queue/{message_id}/steer")
    async def steer_queued(message_id: str) -> QueueView:
        """Send a queued message to the run at work on its chat now, and take it out of the queue; 409 when no run
        works there."""
        return await queue_view(ctx, await ctx.manager.steer_queued(message_id))

    @router.post("/queue/{message_id}/now")
    async def send_queued_now(message_id: str) -> QueueView:
        """Start a queued message as its chat's next run now (item 2106): the run at work there is stopped and the
        message starts in its place, the rest of the queue after it, also in a chat with no run left; 409 for a run
        another process drives or one still starting."""
        return await queue_view(ctx, await ctx.manager.send_queued_now(message_id))

    @router.post("/queue/{message_id}/move")
    async def move_queued(message_id: str, request: MoveRequest) -> RoutedMessage:
        """Move a queued message to another task of its chat (item 2012, **Move**), or to a new task (no thread:
        **Start as a separate task**, item 2131, when the view's ``separate`` allows it). Returns 409 while it starts
        as its task's next run, or 422 for a task of another chat or a message that is not plain."""
        return await ctx.manager.move_queued(message_id, request.to_thread_id)

    @router.post("/runs/{run_id}/move")
    async def move_run(run_id: str, request: MoveRequest) -> RoutedMessage:
        """Stop a task's run at work that the router started for the wrong task and send its words to another task of
        its chat, or to a new task (item 2012, **Move**); 409 for a run not at work."""
        return await ctx.manager.move_run(run_id, request.to_thread_id)

    @router.post("/threads/{thread_id}/queue/resume")
    async def resume_queue(thread_id: str) -> QueueView:
        """Let a held queue go on: its next message starts now when no run works on the chat, also in a chat with no
        run left."""
        await store.get_thread(thread_id)
        await ctx.manager.resume_queue(thread_id)
        return await queue_view(ctx, thread_id)


def queue_router(ctx: ServerContext) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")
    _register_queue_routes(router, ctx)
    _register_queued_run_routes(router, ctx)
    return router
