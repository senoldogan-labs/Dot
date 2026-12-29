"""Routes for runs, their events and the approvals they wait for."""

import asyncio
import base64
import binascii
import time
from collections.abc import Set
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Header, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import JsonValue, SecretStr

from dotagent.agent.account import RunAccount, result_fact, run_account
from dotagent.agent.aside import AsideAnswer, answer_aside
from dotagent.agent.attachments import (
    AttachedFile,
    StoredAttachment,
    load_attachments,
    store_attachment,
    store_attachment_stream,
    store_secret,
    upload_limit,
)
from dotagent.agent.chat_choices import MessageChoices
from dotagent.agent.first_text import RETRIED_EVENT
from dotagent.agent.held_secrets import (
    SECRET_SEVERITY,
    HeldSecret,
    SecretAnswer,
    card_answers,
    forget_secrets,
    mark_held,
    save_secrets,
    save_sign_in,
    sign_in_key,
)
from dotagent.agent.keep_going import keep_going_ask
from dotagent.agent.loop import context_tokens_for
from dotagent.agent.manager import message_words
from dotagent.agent.mode_words import resolve_mode_with_reason, resolved_mode
from dotagent.agent.plan import EMPTY_PLAN, PLAN_EVENT, plan_from_event
from dotagent.agent.playbooks import save_playbook
from dotagent.agent.proof import added, checks_of
from dotagent.agent.question_cards import close_answered_cards
from dotagent.agent.recap import RecapView, recap_view, write_recap
from dotagent.agent.refusal import RESTARTED_ON_MODEL_EVENT
from dotagent.agent.resume import cut_off_by, origin_source
from dotagent.agent.rewind import (
    NOTHING_TO_TAKE_BACK,
    FilesTakenBack,
    keep_receipt,
    kept_receipt,
    not_yet_taken_back,
    opening_files,
    plan_take_back,
    rewind_chat,
    take_back,
)
from dotagent.agent.sign_ins import PASSWORD_FIELD, USERNAME_FIELD, SignInCard, sign_in_card
from dotagent.agent.stop_record import record_stopped
from dotagent.browser.remote_input import InputBatch, InputResult
from dotagent.config import CONTEXT_TOKENS, AppConfig
from dotagent.core.errors import InvalidValueError, NotFoundError, RunConflict
from dotagent.core.jsonutil import parse_json_object
from dotagent.core.logs import get_logger
from dotagent.core.paths import workspace_dir
from dotagent.core.types import JsonObject
from dotagent.llm.pricing import CostEstimate, PriceBook, TokenUse, estimate, tier_sizes
from dotagent.llm.router import ModelRef, offers_fast_mode, parse_model_ref
from dotagent.llm.traits import effective_effort
from dotagent.llm.types import Effort, ModelInfo, split_model_ref
from dotagent.notify.owner import tell_owner
from dotagent.policy.chat_permits import (
    CARD_SITE,
    EVERY_CHAT,
    key_of_record,
    may_open_site,
    may_remember,
    site_kind,
    spoken_card,
    voice_kind,
)
from dotagent.proactive import INITIATIVE_SOURCE
from dotagent.scheduler.loops import LoopRhythm, loop_goal, loop_name, loop_rhythm
from dotagent.scheduler.plans import ScheduleRequest, create_schedule, plan_schedule
from dotagent.scheduler.told import tell_schedules_changed
from dotagent.secrets import known_secrets
from dotagent.server import UI_SOURCE
from dotagent.server.actions import action_steps, file_edits, outside_steps
from dotagent.server.activity import current_activity
from dotagent.server.away import mark_read, read_away, read_mark
from dotagent.server.changes import ChangesView, chat_changes, chat_runs
from dotagent.server.context import ServerContext
from dotagent.server.guard import local_hosts
from dotagent.server.phone_changes import phone_of
from dotagent.server.routine_results import routine_results, usage_results
from dotagent.server.sending import accepted_send_error, send_once, settled_receipt
from dotagent.server.stop_events import stop_channel
from dotagent.server.stream import (
    UNREAD_BY_PAGES,
    event_stream,
    follow_lifecycle,
    follow_run,
    follow_screencast,
    resume_after,
)
from dotagent.server.views import (
    ActivityView,
    ApprovalsQuery,
    AsideRequest,
    AttachmentStreamQuery,
    AttachmentUpload,
    AwayMark,
    AwayQuery,
    AwayRead,
    AwayView,
    CompletionQuery,
    DecisionRequest,
    EventsQuery,
    LoopRequest,
    NotKept,
    NotKeptReason,
    RecapRequest,
    RestartRequest,
    ResumeRunRequest,
    RewindRequest,
    RewindView,
    RunActions,
    RunDetail,
    RunsQuery,
    SavedSkill,
    SecretGiven,
    SecretRequest,
    SecretValue,
    StartRunRequest,
    SteerRequest,
    StopRequest,
    StreamQuery,
    StuckRequest,
    StuckView,
    UndoRequest,
    UsageQuery,
    picks_of,
    sent_choices,
)
from dotagent.store.completion import CompletionReport
from dotagent.store.db import Store
from dotagent.store.endings import classify_ending
from dotagent.store.models import (
    NO_PICKS,
    UNKNOWN_RESTART_SOURCE,
    UNTRUSTED_REPLAY_SOURCES,
    AgentRecord,
    ApprovalRecord,
    ChatChoices,
    EventRecord,
    OwnerWord,
    ProofCheck,
    RewindCut,
    RunCursor,
    RunMode,
    RunName,
    RunPicks,
    RunRecord,
    ScheduleOptions,
    ScheduleRecord,
    SentClaim,
    SentMessage,
    TeamRecord,
    ThreadRecord,
    VaultRecord,
    chat_team,
    read_run_cursor,
)
from dotagent.store.results import RoutineResults, UsageResults
from dotagent.store.space import ensure_space, floor_bytes
from dotagent.store.stats import RunCosts, Usage, local_day_start
from dotagent.tools.browser import keep_typed_login
from dotagent.tools.schedule import chat_options, schedule_mode
from dotagent.undo.runs import UndoPlan, active_run_ids, plan_for, runs_with_children, undo_path
from dotagent.vault.items import MOST_PASSWORD_CHARS
from dotagent.vault.saved_keys import SavedKey, guessable, keychain_holds
from dotagent.vault.secretstore import VaultStoreError

# As many events as the Actions panel reads of a run: the acting steps are among them.
_ACTION_EVENTS: int = 20_000
# The most runs one question of names carries (the phone's ``taskNamesPerAsk``), and the characters their ids take: an
# id is at most 64, with the comma after it.
_NAMED_RUNS: int = 50
_NAMED_IDS_CHARS: int = _NAMED_RUNS * 65

log = get_logger(__name__)


def _loop_schedule(text: str, every: str, mode: RunMode, options: ScheduleOptions) -> ScheduleRequest:
    """The schedule of a chat's loop (item 281): its message ``text``, with how the loop ends, asked again on the rhythm
    ``every``, named for the message, in the chat's mode and with the chat's ``options``."""
    rhythm: LoopRhythm = loop_rhythm(every)
    name: str = loop_name(text)
    return ScheduleRequest(
        name=name,
        goal=loop_goal(text, rhythm, name),
        cron=rhythm.cron,
        at=None,
        mode=schedule_mode(None, mode),
        options=options,
    )


def _opening_options(request: StartRunRequest) -> ScheduleOptions:
    """The options a schedule of the chat that ``request`` opens takes (``chat_options`` of its first run), read from
    the request before the run is: what the configuration fills in stays None, as a schedule reads it, and the chat's
    agent is the schedule's (item 463)."""
    return ScheduleOptions(
        model=request.model,
        effort=request.effort,
        speed=request.speed,
        approvals=request.approvals,
        goal_mode=request.goal_mode,
        timezone=None,
        history_runs=None,
        same_chat=True,
        stop_after_failures=None,
        notify=None,
        agent_id=request.agent_id,
        # The loop's goal is the owner's message (item 2611).
        made_by_run=None,
    )


# The most tool results of a run its account reads (item 1746), the newest.
_ACCOUNT_RESULTS: int = 5000


async def _account_of(store: Store, run_id: str) -> RunAccount:
    """What the run did by its record (item 1746): its tool results, without their text, and its newest plan."""
    results: list[EventRecord] = await store.tool_results_without_text(run_id, 0, _ACCOUNT_RESULTS)
    latest: EventRecord | None = await store.last_event(run_id, PLAN_EVENT)
    return run_account(
        [result_fact(event) for event in results], EMPTY_PLAN if latest is None else plan_from_event(latest)
    )


async def _restart_origin(ctx: ServerContext, old: RunRecord) -> tuple[str, tuple[OwnerWord, ...]]:
    """The source and the owner's words a run restarted on another model starts with. A model pick does not vouch for
    a saved post, or restore an origin lost when its resume events were pruned: such a restart carries no owner's
    words. A run of the retired Share mode is not restarted."""
    if old.mode == "share":
        raise InvalidValueError("the retired Share mode cannot be restarted", {"run_id": old.id})
    origin: str | None = await origin_source(ctx.runtime, old)
    if origin is None:
        return UNKNOWN_RESTART_SOURCE, ()
    if origin in UNTRUSTED_REPLAY_SOURCES:
        return origin, ()
    return UI_SOURCE, old.owner_words


def _context_tokens_of(config: AppConfig, model: str) -> int:
    """The window the run page sends for a run on ``model`` (item 4077): the loop's window for that model. A stored
    reference that is not ``provider:model`` (an old or damaged row) keeps the usual budget, so reading the run's
    page or its chat never fails over the meter."""
    split: tuple[str, str] | None = split_model_ref(model)
    if split is None:
        return CONTEXT_TOKENS
    return context_tokens_for(config, ModelRef(provider=split[0], model=split[1]))


async def run_detail(ctx: ServerContext, run_id: str) -> RunDetail:
    """A run as its page shows it (``GET /runs/{id}``, and the newest run of a chat's view, item 1686)."""
    store: Store = ctx.runtime.store
    # A run's end is stored before it stops being active, so a run read after it was seen not to be active is read
    # with its end; read the other way round, a run that ends in between would show as neither active nor ended.
    active: bool = run_id in ctx.manager.active_run_ids()
    elsewhere: bool = run_id in ctx.manager.elsewhere_run_ids()
    run: RunRecord = ctx.manager.as_shown(await store.get_run(run_id))
    thread: ThreadRecord = await store.get_thread(run.thread_id)
    return RunDetail(
        run=run,
        title=thread.title,
        children=[ctx.manager.as_shown(child) for child in await store.list_child_runs(run_id)],
        active=active,
        elsewhere=elsewhere,
        resumable=await ctx.manager.resumable(run),
        cut_off=cut_off_by(run),
        questions=await store.list_left_questions(run_id),
        account=await _account_of(store, run_id),
        held=ctx.manager.held(run_id),
        holding=ctx.manager.holding(run_id),
        agent=None if run.agent_id is None else await store.get_agent(run.agent_id),
        keep_going=run.goal_mode and keep_going_ask(run.goal) is not None,
        choices=await store.chat_choices(run.thread_id),
        team=chat_team(await store.find_team(thread.team_id)),
        context_tokens=_context_tokens_of(ctx.runtime.config, run.model),
        auto_resume_at=await ctx.manager.auto_resume_at(run_id),
    )


def rewind_router(ctx: ServerContext) -> APIRouter:
    """The rewind routes: rewinding a chat, and telling what a rewind answered (item 3073). They stand apart from
    :func:`runs_router`, whose size may not grow (item 3081)."""
    router: APIRouter = APIRouter(prefix="/api")
    store: Store = ctx.runtime.store

    @router.post("/runs/{run_id}/rewind")
    async def rewind_run(run_id: str, request: RewindRequest) -> RewindView:
        """Rewind the run's chat to before its first message (Edit from here, item 282, see ``agent.rewind``), and take
        back the file changes of the runs taken out when ``files`` is ``revert``. Returns where the chat ends now and
        what goes back to the composer; what it answers is kept (item 3073, ``GET`` below) for a page that never gets
        the response. A chat rewound to before the message already is refused, as before."""
        files: list[AttachedFile] = await opening_files(store, run_id)
        taken_out: list[RunRecord] = await store.runs_from(run_id)
        plan: UndoPlan = (
            await plan_take_back(ctx.runtime, taken_out) if request.files == "revert" else NOTHING_TO_TAKE_BACK
        )
        cut: RewindCut = await rewind_chat(ctx.runtime, run_id, [run.id for run in taken_out])
        # The receipt is kept as soon as the chat is rewound, before any file is touched (item 3073): a file that cannot
        # be put back, or a store that fails here, gives the page an error and must not take the message with it. It
        # says that the files of the plan were not put back (``left``, with why), so that a rewind that stops while the
        # files go back never reads as one that left none; the fuller one below replaces it when the files are done.
        made: RewindView = RewindView(
            thread_id=cut.thread_id,
            back_to=cut.back_to,
            text=cut.rewound[0].goal,
            files=files,
            reverted=[],
            left=file_edits(not_yet_taken_back(plan)),
        )
        await keep_receipt(store, run_id, parse_json_object(made.model_dump_json(), "rewind receipt"))
        taken: FilesTakenBack = await take_back(ctx.runtime, plan)
        made = made.model_copy(update={"reverted": file_edits(taken.reverted), "left": file_edits(taken.left)})
        await keep_receipt(store, run_id, parse_json_object(made.model_dump_json(), "rewind receipt"))
        return made

    @router.get("/runs/{run_id}/rewind")
    async def rewind_made(run_id: str) -> RewindView:
        """What the rewind to before this run's message answered: for a page whose request for it never got its
        response, which cannot ask again (the chat was rewound already) and must still give the owner the message back.
        Nothing is rewound by asking; a chat not rewound to before this message is not found."""
        await store.get_run(run_id)
        kept: JsonObject | None = await kept_receipt(store, run_id)
        if kept is None:
            raise NotFoundError("the chat was not rewound to before this message", {"run_id": run_id})
        return RewindView.model_validate(kept)

    return router


async def _run_names(store: Store, ids: str) -> list[RunName]:
    """The names of the runs ``ids`` names, separated by commas."""
    asked: list[str] = ids.split(",")
    if len(asked) > _NAMED_RUNS:
        raise InvalidValueError("ask for fewer runs at once", {"asked": len(asked), "most": _NAMED_RUNS})
    return await store.run_names(asked)


async def _list_runs(ctx: ServerContext, query: RunsQuery) -> list[RunRecord]:
    """List the daemon's runs, newest first, with ``limit``, ``thread_id`` and ``before``, or ``before_cursor`` in
    its place when it is sent (item 3636)."""
    store: Store = ctx.runtime.store
    runs: list[RunRecord]
    if query.before_cursor is None:
        runs = await store.list_runs(query.limit, query.thread_id, query.before)
    else:
        cursor: RunCursor | None = read_run_cursor(query.before_cursor)
        if cursor is None:
            raise InvalidValueError("before_cursor is not a cursor the daemon gave", {"thread_id": query.thread_id})
        runs = await store.list_runs_before_cursor(query.limit, query.thread_id, cursor)
    return [ctx.manager.as_shown(run) for run in runs]


async def _keep_auto(ctx: ServerContext, run: RunRecord, mode: str) -> None:
    """Keep Auto as the mode of the chat of ``run`` when the message ran with Auto (item 495)."""
    if mode != "auto":
        return
    store: Store = ctx.runtime.store
    kept: ChatChoices | None = await store.chat_choices(run.thread_id)
    if kept is not None and kept.mode != "auto":
        await store.set_chat_choices(run.thread_id, kept.model_copy(update={"mode": "auto"}))


async def _make_loop(
    ctx: ServerContext, making_loops: asyncio.Lock, run_id: str, every: str, text: str
) -> ScheduleRecord:
    """The chat's loop asking ``text`` again on ``every``, or the one there is (items 281 and 291)."""
    store: Store = ctx.runtime.store
    run: RunRecord = await store.get_run(run_id)
    owner: RunRecord = run if run.parent_run_id is None else await store.get_run(run.parent_run_id)
    choices: ChatChoices | None = await store.chat_choices(owner.thread_id)
    plan: ScheduleRequest = _loop_schedule(
        text,
        every,
        owner.mode if choices is None else resolved_mode(choices.mode, text),
        # The loop's goal is the owner's message, its rhythm's words the daemon's (item 2611).
        chat_options(owner, choices, None),
    )
    # The same loop asked for again (a page that sends it once more after a failure) is the one there is; two asks
    # at once (two tabs) look and make in turn, so the second finds the first's (the review of 2026-11-01).
    wanted: tuple[str, bool, str | None, str] = (owner.thread_id, True, plan.cron, plan.goal)
    async with making_loops:
        for kept in await store.list_schedules():
            if (kept.thread_id, kept.enabled, kept.cron, kept.goal) == wanted:
                return kept
        made: ScheduleRecord = await create_schedule(
            store, ctx.runtime.config.scheduler, ctx.runtime.schedule_zone, plan, time.time(), owner.thread_id
        )
    await tell_schedules_changed(ctx.runtime.bus)
    return made


async def _after_run_admission(ctx: ServerContext, run: RunRecord, request: StartRunRequest) -> None:
    stage = "auto"
    try:
        await _keep_auto(ctx, run, request.mode)
        if request.retry_of is not None:
            stage = "retry_event"
            await ctx.runtime.bus.emit(run.id, RETRIED_EVENT, {"retry_of": request.retry_of}, True)
    except Exception as error:  # noqa: BLE001 - report the accepted id for any later write failure.
        raise accepted_send_error("run", run.id, stage, error) from None


async def _taken_before(ctx: ServerContext, sent: StartRunRequest, making_loops: asyncio.Lock) -> RunRecord | None:
    """The run ``sent`` started when it came before with its key, and its loop, which may not have been made then."""
    settled: SentMessage | None = await settled_receipt(ctx.runtime.store, "run", sent.key)
    if settled is None or settled.target is None:
        return None
    # Sent again: the cards its words answered close now, as of the first sending (item 4009), whose later
    # write may have failed after the run was admitted and before they closed, as the steer and queue routes
    # already do on a retry (item 3996). The chat, the words and the source are the settled run's own
    # (item 4023): a replay naming another chat or other words answers no card of that chat, and its loop asks the
    # first sending's words again (item 4026).
    run: RunRecord = await ctx.runtime.store.get_run(settled.target)
    await close_answered_cards(ctx.manager, run.thread_id, run.goal, settled.sent_at, run.source)
    if sent.loop is not None:
        await _make_loop(ctx, making_loops, run.id, sent.loop, run.goal)
    return run


async def _start_run(ctx: ServerContext, sent: StartRunRequest, making_loops: asyncio.Lock) -> RunRecord:
    """Start a run; with ``loop`` it also makes a loop of its chat (items 400 and 2071)."""
    store: Store = ctx.runtime.store
    taken: RunRecord | None = await _taken_before(ctx, sent, making_loops)
    if taken is not None:
        return taken
    request: StartRunRequest = sent
    if sent.thread_id is not None:
        chosen: MessageChoices = await ctx.manager.chat_message_choices(
            sent.thread_id, sent_choices(sent), sent.model_fields_set
        )
        request = sent.model_copy(update=chosen.model_dump())
    if request.model is not None:
        parse_model_ref(request.model)
    files: tuple[StoredAttachment, ...] = await load_attachments(ctx.runtime.workspace, request.attachments)
    picks: RunPicks = picks_of(request.plugins, request.skills, request.accounts, request.plan_first)
    # Auto (item 495): the message's words settle the run's mode, and the chat keeps Auto for its next ones.
    mode, mode_audit = resolve_mode_with_reason(request.mode, request.goal)

    # The owner's proof checks (item 1853), each command once.
    proof: tuple[ProofCheck, ...] = added((), checks_of(request.proof, "owner"))

    # The moment the message came in, for the cards it answers, and whether this sending started it: a message sent
    # again with its key started nothing and answers nothing new (items 2683 and 2697). Taken before the send.
    sent_at: float = time.time()
    started: RunRecord | None = None

    async def start(claim: SentClaim | None) -> str:
        nonlocal started
        if request.loop is not None:
            # The loop's schedule is asked of the scheduler before the run starts: what it would refuse (a rhythm a
            # loop cannot keep, a gap under min_interval_s, no room for one more) starts nothing.
            loop: ScheduleRequest = _loop_schedule(request.goal, request.loop, mode, _opening_options(request))
            await plan_schedule(store, ctx.runtime.config.scheduler, ctx.runtime.schedule_zone, loop, time.time())
        run: RunRecord
        if request.team_id is not None:
            team: TeamRecord = await store.get_team(request.team_id)
            run = await ctx.manager.start_for_team(
                team,
                request.goal,
                mode,
                request.model,
                request.source,
                request.effort,
                request.speed,
                request.once,
                request.approvals,
                request.goal_mode,
                files,
                picks,
                mode_audit=mode_audit,
                sent_claim=claim,
            )
        elif request.agent_id is not None:
            agent: AgentRecord = await store.get_agent(request.agent_id)
            run = await ctx.manager.start_for_agent(
                agent,
                request.goal,
                mode,
                request.model,
                request.thread_id,
                request.source,
                request.effort,
                request.speed,
                request.once,
                request.approvals,
                request.goal_mode,
                files,
                picks,
                mode_audit=mode_audit,
                sent_claim=claim,
            )
        else:
            run = await ctx.manager.start_picked(
                request.goal,
                mode,
                request.model,
                request.thread_id,
                request.source,
                None,
                request.effort,
                request.speed,
                request.once,
                request.approvals,
                request.goal_mode,
                files,
                picks,
                owner_words=message_words(request.goal, request.source),
                proof=proof,
                mode_audit=mode_audit,
                sent_claim=claim,
            )
        started = run
        return run.id

    run_id: str = await send_once(store, "run", request.key, start)
    # The cards close outside the sending, so that a store that cannot write one never frees the key and makes a
    # retry start the message twice (item 2697). Only a source a person typed closes one: a code review's own run,
    # whose goal is the diff, or a spoken request answers no card (item 2697).
    if started is not None:
        await _after_run_admission(ctx, started, request)
        await close_answered_cards(ctx.manager, request.thread_id, request.goal, sent_at, request.source)
    if request.loop is not None:
        await _make_loop(ctx, making_loops, run_id, request.loop, request.goal)
    return await store.get_run(run_id)


async def _save_skill(ctx: ServerContext, run_id: str) -> SavedSkill:
    """Save what the run did as a skill (item 318)."""
    store: Store = ctx.runtime.store
    name, updated = await save_playbook(ctx.runtime, await store.get_run(run_id))
    return SavedSkill(name=name, updated=updated)


async def _get_run(ctx: ServerContext, run_id: str) -> RunDetail:
    """A run as its page shows it."""
    return await run_detail(ctx, run_id)


async def _run_stats(ctx: ServerContext, run_id: str) -> RunCosts:
    """What the run cost and where it went (item 53)."""
    store: Store = ctx.runtime.store
    await store.get_run(run_id)
    costs: RunCosts = await store.run_costs(run_id)
    # Dollars beside the tokens (item 1856): the run's own.
    book: PriceBook | None = ctx.runtime.prices.book
    sizes: tuple[int, ...] = tier_sizes(book)
    own: dict[str, list[TokenUse]] = await store.token_uses_of_runs([run_id], sizes)
    return costs.model_copy(update={"cost": estimate(book, own.get(run_id, []), sizes)})


async def _usage(ctx: ServerContext, query: UsageQuery) -> Usage:
    """What the owner's runs used in the last ``days`` days (item 1403): for each local day the runs started on it,
    their steps, the tokens in and out and their minutes, and the last window of the Claude plan each kind of
    window was seen in, each day and each of the runs that used the most with what its tokens cost in dollars, as
    estimated from the public price list (item 1856)."""
    store: Store = ctx.runtime.store
    used: Usage = await store.usage(query.days)
    book: PriceBook | None = ctx.runtime.prices.book
    sizes: tuple[int, ...] = tier_sizes(book)
    by_day: dict[str, list[TokenUse]] = await store.token_uses_by_day(
        local_day_start(time.time(), query.days - 1), sizes
    )
    by_run: dict[str, list[TokenUse]] = await store.token_uses_of_runs([run.run_id for run in used.top_runs], sizes)
    # What the period's runs came to beside what they cost (item 2139): every run's dollars, failed ones too, over
    # the runs that ended done is the cost of a verified result.
    since: float = local_day_start(time.time(), query.days - 1)
    routines: tuple[RoutineResults, ...] = await routine_results(store, book, sizes, since)
    whole: CostEstimate = estimate(book, [use for uses in by_day.values() for use in uses], sizes)
    results: UsageResults = await usage_results(store, routines, whole, since)
    return used.model_copy(
        update={
            "results": results,
            "days": tuple(
                day.model_copy(update={"cost": estimate(book, by_day.get(day.day, []), sizes)}) for day in used.days
            ),
            "top_runs": tuple(
                run.model_copy(update={"cost": estimate(book, by_run.get(run.run_id, []), sizes)})
                for run in used.top_runs
            ),
        }
    )


async def _run_actions(ctx: ServerContext, run_id: str) -> RunActions:
    """What the run did and what can be undone (see ``server.actions``)."""
    store: Store = ctx.runtime.store
    run: RunRecord = await store.get_run(run_id)
    runs: list[RunRecord] = await runs_with_children(store, run)
    plan: UndoPlan = await asyncio.to_thread(plan_for, ctx.runtime.undo_dir, runs)
    return RunActions(
        steps=action_steps(await store.list_events(run_id, 0, _ACTION_EVENTS)),
        approvals=await store.run_approvals(run_id),
        edits=file_edits(plan.steps),
        ended=not active_run_ids(runs) and run_id not in ctx.manager.active_run_ids(),
        outside=outside_steps(await store.ran_steps(run_id)),
        account=await _account_of(store, run_id),
    )


async def _run_changes_view(ctx: ServerContext, run_id: str) -> ChangesView:
    """The files the runs of the chat changed, up to this run, with their diffs (item 368, see ``server.changes``)."""
    store: Store = ctx.runtime.store
    runs: list[RunRecord] = await chat_runs(store, await store.get_run(run_id))
    # The secrets are read from Dot's .env file off the event loop, as the journals and the files are.
    known: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
    return await asyncio.to_thread(
        chat_changes, ctx.runtime.undo_dir, [run.id for run in runs], Path.home(), workspace_dir(), known
    )


async def _undo_run_path(ctx: ServerContext, run_id: str, request: UndoRequest) -> RunActions:
    """Take back the change of the run (or of a run it delegated to) to one file that is as the runs left it (see
    ``undo.runs.undo_path``). Returns the panel's view afresh."""
    store: Store = ctx.runtime.store
    runs: list[RunRecord] = await runs_with_children(store, await store.get_run(run_id))
    await undo_path(ctx.runtime.undo_dir, runs, request.path)
    return await _run_actions(ctx, run_id)


async def _run_events(ctx: ServerContext, run_id: str, query: EventsQuery, response: Response) -> list[EventRecord]:
    """A run's stored events after ``after`` (at most ``limit``), or with ``tail`` its newest that many, oldest first;
    the header ``X-Dot-Events-Tail`` says a daemon knows ``tail`` (an older one ignores it)."""
    store: Store = ctx.runtime.store
    await store.get_run(run_id)
    if query.tail is not None:
        response.headers["X-Dot-Events-Tail"] = str(query.tail)
        return await store.list_events_tail_without(run_id, query.tail, UNREAD_BY_PAGES)
    return await store.list_events_without(run_id, query.after, query.limit, UNREAD_BY_PAGES)


async def _run_stream(
    ctx: ServerContext, run_id: str, query: StreamQuery, last_event_id: str | None
) -> StreamingResponse:
    """A run's events from the id ``after`` (or the ``Last-Event-ID`` header, whichever is later, item 1352)."""
    store: Store = ctx.runtime.store
    await store.get_run(run_id)
    return event_stream(follow_run(ctx, run_id, resume_after(query.after, last_event_id), query.stored))


async def _steer_run(ctx: ServerContext, run_id: str, request: SteerRequest) -> RunDetail:
    """Send a message to the run at work; the message sent again with its ``key`` is not sent twice. It answers the
    choice cards of the run's chat (item 2683)."""
    store: Store = ctx.runtime.store
    run: RunRecord = await store.get_run(run_id)
    settled: SentMessage | None = await settled_receipt(store, "steer", request.key)
    if settled is not None and settled.target is not None:
        # Sent again: the cards its words answered close now, as of the first sending (item 3996), whose later
        # write may have failed after the steer was placed and before they closed.
        await close_answered_cards(ctx.manager, run.thread_id, request.text, settled.sent_at, UI_SOURCE)
        return await run_detail(ctx, settled.target)
    files: tuple[StoredAttachment, ...] = await load_attachments(ctx.runtime.workspace, request.attachments)

    sent_at: float = time.time()
    placed: bool = False

    async def steer(claim: SentClaim | None) -> str:
        nonlocal placed
        await ctx.manager.steer_claimed(run_id, request.text, files, claim)
        placed = True
        return run_id

    target: str = await send_once(store, "steer", request.key, steer)
    # The cards close outside the sending, so that a store that cannot write one never frees the key and makes a
    # retry steer the message twice (items 2683 and 2697). A steer is the app's typed message.
    if placed:
        await close_answered_cards(ctx.manager, run.thread_id, request.text, sent_at, UI_SOURCE)
    return await run_detail(ctx, target)


async def _upload_attachment(ctx: ServerContext, request: AttachmentUpload) -> StoredAttachment:
    """Keep a file for a message to come; the message names it by the returned id."""
    try:
        data: bytes = base64.b64decode(request.data_b64, validate=True)
    except binascii.Error as error:
        raise InvalidValueError("the file data is not valid base64", {"name": request.name}) from error
    # A disk nearly full refuses the file before it is written (item 1938), rather than half way.
    floor: int = floor_bytes(ctx.runtime.config.store.min_free_gb)
    await asyncio.to_thread(ensure_space, ctx.runtime.workspace, len(data), floor, "the uploaded file")
    return await asyncio.to_thread(store_attachment, ctx.runtime.workspace, request.name, request.media_type, data)


async def _upload_attachment_stream(
    ctx: ServerContext, request: Request, query: AttachmentStreamQuery
) -> StoredAttachment:
    """Keep a file sent as the raw body, written to disk as it arrives, for a video or a large file (item 1933); a
    body cut short leaves nothing. Named by ``name`` and ``media_type`` in the query. A disk nearly full refuses it
    before a byte is written (item 1938): for the length the sender declared, else for the most its kind may be."""
    limit: int = upload_limit(query.name, query.media_type)
    declared: str | None = request.headers.get("content-length")
    needed: int = min(int(declared), limit) if declared is not None and declared.isdigit() else limit
    floor: int = floor_bytes(ctx.runtime.config.store.min_free_gb)
    await asyncio.to_thread(ensure_space, ctx.runtime.workspace, needed, floor, "the uploaded file")
    return await store_attachment_stream(ctx.runtime.workspace, query.name, query.media_type, request.stream())


async def _ask_aside(ctx: ServerContext, run_id: str, request: AsideRequest) -> AsideAnswer:
    """A side question about the run, answered without the run seeing it (see ``agent.aside``)."""
    return await answer_aside(ctx.runtime, run_id, request.text)


async def _get_recap(ctx: ServerContext, run_id: str) -> RecapView:
    """The run's newest recap and whether a new one is due (item 536, ``agent.recap``)."""
    return await recap_view(ctx.runtime, run_id)


async def _post_recap(ctx: ServerContext, run_id: str, request: RecapRequest) -> RecapView:
    """Write a recap of the run when one is due, or with ``force``; one being written is waited for."""
    return await write_recap(ctx.runtime, run_id, request.force)


async def _start_loop(
    ctx: ServerContext, making_loops: asyncio.Lock, run_id: str, request: LoopRequest
) -> ScheduleRecord:
    """A loop of the chat of the run (:func:`_make_loop`), from ``/loop`` in the box of a run; the page sends the
    message itself as a follow-up at once."""
    return await _make_loop(ctx, making_loops, run_id, request.every, request.text)


async def _resume_run(ctx: ServerContext, run_id: str, request: ResumeRunRequest | None) -> RunRecord:
    """The run gone on with on its own model, or on the one the owner picked."""
    if request is None:
        return await ctx.manager.resume(run_id)
    return await ctx.manager.resume_on(run_id, request.model)


async def _restart_run(ctx: ServerContext, run_id: str, request: RestartRequest) -> RunRecord:
    """Start the task of a run that ended again, on the model the owner picked (item 1889)."""
    store: Store = ctx.runtime.store
    parse_model_ref(request.model)
    old: RunRecord = await store.get_run(run_id)
    if old.finished_at is None:
        raise InvalidValueError("the run is still at work; stop it before restarting it", {"run_id": run_id})
    if classify_ending(old.status, old.result, old.end_reason) != "model_refused":
        raise InvalidValueError(
            "only a run whose model declined its task is restarted on another model; send a message instead",
            {"run_id": run_id, "status": old.status},
        )
    if request.model == old.model:
        raise InvalidValueError(
            f"{old.model} declined this task; pick another model to restart it on",
            {"run_id": run_id, "model": request.model},
        )
    source, owner_words = await _restart_origin(ctx, old)
    # The task starts again as the old run was set: its approvals (a yolo run stays yolo and asks nothing new), its
    # goal mode, and its reasoning level and speed as near as the new model offers them.
    ref = parse_model_ref(request.model)
    info: ModelInfo = await ctx.runtime.router.model_info(ref)
    effort: Effort | None = None if old.effort is None else effective_effort(info.efforts, old.effort)
    run: RunRecord = await ctx.manager.start_picked(
        old.goal,
        old.mode,
        request.model,
        old.thread_id,
        source,
        None,
        effort,
        old.speed if offers_fast_mode(ref) else "standard",
        None,
        old.approvals,
        None if old.mode == "chat" else old.goal_mode,
        (),
        NO_PICKS,
        # The task starts again with what the old run carried of the owner's words, never its goal as their
        # message: a schedule's or a continuation's goal is not theirs (item 2611).
        owner_words=owner_words,
        # No message was typed, so no note about how the old run ended goes in front of the task (item 4063).
        model_text=old.goal,
    )
    await ctx.runtime.bus.emit(
        run_id, RESTARTED_ON_MODEL_EVENT, {"model": request.model, "run_id": run.id, "chosen_by": "owner"}, True
    )
    log.info("run_restarted_on_model", run_id=run_id, new_run_id=run.id, model=request.model)
    return run


async def _run_stuck(ctx: ServerContext, run_id: str, request: StuckRequest) -> StuckView:
    """Tell the owner once of a run that worked ``quiet_s`` seconds with no event (item 925)."""
    store: Store = ctx.runtime.store
    run: RunRecord = await store.get_run(run_id)
    if run.status != "running":
        return StuckView(told=False)
    minutes: int = max(1, round(request.quiet_s / 60))
    goal: str = " ".join(run.goal.split())[:120]
    await tell_owner(
        ctx.runtime.bus,
        "A task makes no progress",
        f"{minutes} min with no step: {goal}",
        f"#/runs/{run.id}",
        "system",
        "",
    )
    log.warning("run_stuck_told", run_id=run.id, quiet_s=request.quiet_s)
    return StuckView(told=True)


async def _end_run_wait(ctx: ServerContext, run_id: str) -> RunDetail:
    """End the run's ``wait_until`` at work and tell the model to go on (item 2754)."""
    store: Store = ctx.runtime.store
    await store.get_run(run_id)
    if ctx.runtime.waits.end(run_id) == 0:
        raise RunConflict("the run is not waiting on a condition", {"run_id": run_id})
    log.info("run_wait_ended", run_id=run_id)
    return await run_detail(ctx, run_id)


async def _decide_approval(
    ctx: ServerContext, approval_id: str, request: DecisionRequest, phone: str | None
) -> ApprovalRecord:
    """Decide an approval or answer a question, and remember a permit when asked."""
    store: Store = ctx.runtime.store
    asked: ApprovalRecord = await store.get_approval(approval_id)
    if request.approve and asked.severity == SECRET_SEVERITY:
        raise InvalidValueError(
            "a card that asks for a secret is answered with the secret, at /approvals/{id}/secret",
            {"approval_id": approval_id},
        )
    # A card's short value may be sent as a message; a website's password may not (item 4378): it would be kept with
    # the card and read by the model.
    words: bool = request.by == UI_SOURCE and request.note.strip() != ""
    if words and asked.severity == SECRET_SEVERITY and sign_in_card(asked.args) is not None:
        raise InvalidValueError(
            "a website's login is typed on its card, not sent as a message: save it there, or decline",
            {"approval_id": approval_id},
        )
    if request.attachments:
        if not request.approve or request.remember or request.site or request.allow_payment:
            raise InvalidValueError("files go with the answer to a question alone", {"approval_id": approval_id})
        files: tuple[StoredAttachment, ...] = await load_attachments(ctx.runtime.workspace, request.attachments)
        return await ctx.manager.answer_with_files(approval_id, request.by, request.note, files)
    if request.site:
        return await _open_site(ctx, approval_id, request, phone)
    if not (request.approve and request.remember):
        return await ctx.manager.decide(
            approval_id, request.approve, request.by, request.note, request.proof, request.allow_payment
        )
    record: ApprovalRecord = await store.get_approval(approval_id)
    found: tuple[str, str] | None = await _rememberable(ctx, record)
    if found is None:
        # A run that no longer works here (the daemon started again while its card stood): the yes is stored, for
        # this step alone.
        return await ctx.manager.decide(approval_id, True, request.by, request.note, request.proof)
    chat, kind = found
    decided: ApprovalRecord = await ctx.manager.decide(approval_id, True, request.by, request.note, request.proof)
    # Kept once the yes is stored, so that no step goes on a yes that was not (the pre-push review of item 866).
    if decided.status == "approved":
        await store.add_chat_permit(chat, kind, approval_id)
        if spoken_card(record.args):
            await store.add_chat_permit(chat, voice_kind(kind), approval_id)
        log.info("chat_permit_given", approval_id=approval_id, run_id=record.run_id, tool=record.tool)
    return decided


async def _open_site(
    ctx: ServerContext, approval_id: str, request: DecisionRequest, phone: str | None
) -> ApprovalRecord:
    """Take the owner's yes to a step on a page as a free hand on its site (item 4371). A phone's is told on the Mac
    first, as its switch of free mode is; a notification that cannot be shown leaves the card as it was, and so does a
    phone removed, or a card answered, while it was shown."""
    store: Store = ctx.runtime.store
    site: str = await _site_to_open(ctx, await store.get_approval(approval_id))
    if phone is not None:
        await ctx.runtime.notify(
            f"Dot is getting a free hand on {site}",
            f"Your phone asked for it: from then on Dot sends, posts, puts live and deletes on {site} without asking, "
            "in every chat; a payment still waits for your yes. If this was not you, remove the phone in Dot Pair on "
            "your Mac: that takes it back too.",
        )
        if ctx.phones is not None and all(paired.id != phone for paired in ctx.phones.listed()):
            raise NotFoundError("that phone is not paired", {})
        await _site_to_open(ctx, await store.get_approval(approval_id))
    decided: ApprovalRecord = await ctx.manager.decide(approval_id, True, request.by, request.note, request.proof)
    if decided.status == "approved":
        await store.add_chat_permit(EVERY_CHAT, site_kind(site), approval_id)
        log.info("site_opened", approval_id=approval_id, run_id=decided.run_id, site=site, phone=phone)
    return decided


async def _site_to_open(ctx: ServerContext, record: ApprovalRecord) -> str:
    """The site the open card ``record`` may give a free hand on, as the gate wrote it on the card; the refusal of any
    other card: a step on no page, one never answered so, one no longer open and one of a chat of Dot's initiative."""
    site: object = record.args.get(CARD_SITE)
    flags: object = record.args.get("flags")
    listed: list[str] = [str(flag) for flag in flags] if isinstance(flags, list) else []
    run: RunRecord = await ctx.runtime.store.get_run(record.run_id)
    chat: str = ctx.manager.permit_chat(record.run_id) or run.thread_id
    if (
        not isinstance(site, str)
        or record.status != "pending"
        or not may_open_site(listed, record.severity, None)
        or await ctx.runtime.store.opened_by(chat) == INITIATIVE_SOURCE
    ):
        raise InvalidValueError("this card can give no free hand on a site", {"approval_id": record.id})
    return site


async def _rememberable(ctx: ServerContext, record: ApprovalRecord) -> tuple[str, str] | None:
    """The chat and the kind a "don't ask again" of the card ``record`` holds for (item 866), the refusal of a card
    that may never hold (a step never remembered, a deletion of a run started by voice, a chat of Dot's initiative),
    or ``None`` for one whose run no longer works here."""
    store: Store = ctx.runtime.store
    refused = InvalidValueError("this card cannot hold for the rest of the chat", {"approval_id": record.id})
    flags: object = record.args.get("flags")
    listed: list[str] = [str(flag) for flag in flags] if isinstance(flags, list) else []
    step_kind: str = str(record.args.get("kind") or "")
    source: str | None = "voice" if spoken_card(record.args) else None
    if record.status != "pending" or not may_remember(listed, record.severity, source, record.tool, step_kind):
        raise refused
    chat: str | None = ctx.manager.permit_chat(record.run_id)
    kind: str | None = key_of_record(record.args, record.tool)
    if chat is None or kind is None:
        return None
    if await store.opened_by(chat) == INITIATIVE_SOURCE:
        raise refused
    return chat, kind


def _why_not_kept(answer: SecretAnswer) -> NotKeptReason | None:
    """Why the value of ``answer`` may not be kept, whatever is saved; ``None`` when it may. Pure."""
    if guessable(answer):
        return "too_short"
    return None if keychain_holds(answer.value) else "too_long"


def _replaced_names(args: JsonObject) -> frozenset[str]:
    """The names whose field on the secret card ``args`` said that a saved key has them. Pure."""
    fields: JsonValue = args.get("fields")
    listed: list[JsonValue] = fields if isinstance(fields, list) else []
    return frozenset(str(field["name"]) for field in listed if isinstance(field, dict) and field.get("saved") is True)


async def _keep_keys(
    ctx: ServerContext, thread_id: str, answers: list[SecretAnswer], replaced: Set[str]
) -> list[NotKept]:
    """Keep each value of an answered card as the saved key of its name (item 4079); returns the ones not kept, which
    the chat holds all the same: the card is answered, so a refusal here is told and not raised."""
    not_kept: list[NotKept] = []
    for answer in answers:
        why: NotKeptReason | None = _why_not_kept(answer)
        if why is not None:
            not_kept.append(NotKept(name=answer.name, reason=why))
            continue
        try:
            kept: SavedKey | None = await ctx.runtime.saved_keys.keep(answer, thread_id, answer.name in replaced)
        except VaultStoreError as error:
            log.warning("saved_key_not_kept", name=answer.name, error=error.message)
            not_kept.append(NotKept(name=answer.name, reason="keychain"))
            continue
        if kept is None:
            not_kept.append(NotKept(name=answer.name, reason="taken"))
    return not_kept


def _sign_in_answers(card: SignInCard, answers: list[SecretAnswer]) -> tuple[str, str]:
    """The username and password of a sign-in card's ``answers``: the username typed, or the one its run knew. Pure."""
    typed: dict[str, str] = {answer.name: answer.value for answer in answers}
    return card.username or typed[USERNAME_FIELD], typed[PASSWORD_FIELD]


async def _keep_sign_in(
    ctx: ServerContext, thread_id: str, website: str, username: str, password: str, said_replaces: bool
) -> list[NotKept]:
    """Keep an answered sign-in card as a login of the vault (item 4378), and mark the chat's hold as that login's, so
    that removing the login ends it too; returns what was not kept and why, which the chat holds all the same."""
    value: str = password.strip()
    try:
        record: VaultRecord | None = await keep_typed_login(
            ctx.runtime.vault_items,
            website,
            username.strip(),
            SecretStr(value),
            time.strftime("%Y-%m-%d"),
            said_replaces,
        )
    except (VaultStoreError, InvalidValueError) as error:
        log.warning("sign_in_not_kept", error=error.message)
        reason: NotKeptReason = "keychain" if isinstance(error, VaultStoreError) else "too_long"
        return [NotKept(name=PASSWORD_FIELD, reason=reason)]
    if record is None:
        return [NotKept(name=PASSWORD_FIELD, reason="vault")]
    await asyncio.to_thread(mark_held, thread_id, sign_in_key(website), value, record.id)
    return []


async def _give_secret(ctx: ServerContext, approval_id: str, request: SecretRequest) -> SecretGiven:
    """Hold the secret a run's card asks for and answer the card (item 857); with ``keep``, keep it as a saved key
    once the card is answered (item 4079), or a sign-in card's as a login of the vault (item 4378)."""
    store: Store = ctx.runtime.store
    record: ApprovalRecord = await store.get_approval(approval_id)
    if record.severity != SECRET_SEVERITY or record.status not in ("pending", "left"):
        raise InvalidValueError("no open card asks for a secret here", {"approval_id": approval_id})
    card: SignInCard | None = sign_in_card(record.args)
    # A client that keeps where the card offered none is told so, before anything is held (item 4378).
    if request.keep and "keep_max_chars" not in record.args:
        raise InvalidValueError("this card offers no keeping: answer it without keep", {"approval_id": approval_id})
    try:
        answers: list[SecretAnswer] = card_answers(record.args, request.value, request.answers_by_name())
        run: RunRecord = await store.get_run(record.run_id)
        # Held before the card is answered, so that the run, woken by the answer, finds them; taken back when the card
        # was answered otherwise meanwhile (two tabs, its deadline). All or none, in one write (item 2040).
        saved: list[HeldSecret]
        values: dict[str, str]
        if card is None:
            saved = await asyncio.to_thread(save_secrets, run.thread_id, answers)
            values = {answer.name: answer.value for answer in answers}
        else:
            username, password = _sign_in_answers(card, answers)
            saved = [
                await asyncio.to_thread(
                    save_sign_in,
                    run.thread_id,
                    card.website,
                    username,
                    password,
                    MOST_PASSWORD_CHARS,
                    record.run_id,
                    record.created_at,
                    time.time(),
                )
            ]
            values = {saved[0].name: password}
    except InvalidValueError as error:
        ctx.runtime.approvals.note_card_refusal(approval_id, error.message)
        raise
    ctx.runtime.approvals.forget_card_refusal(approval_id)
    try:
        # A card a run left carries the work on in its chat (item 4040); one a run waits on wakes it, as before.
        answered: ApprovalRecord = await ctx.manager.decide(approval_id, True, UI_SOURCE, "", None)
    except Exception:
        # Whatever kept the card from being answered (another answer, a run deleted meanwhile), the secrets are
        # not left held for the chat (the review of 2026-11-01).
        await asyncio.to_thread(forget_secrets, saved, run.thread_id, values)
        raise
    log.info("secret_held", approval_id=approval_id, run_id=record.run_id, names=[answer.name for answer in answers])
    not_kept: list[NotKept] = []
    if request.keep and card is None:
        not_kept = await _keep_keys(ctx, run.thread_id, answers, _replaced_names(record.args))
    elif request.keep and card is not None:
        said: bool = PASSWORD_FIELD in _replaced_names(record.args)
        not_kept = await _keep_sign_in(ctx, run.thread_id, card.website, *_sign_in_answers(card, answers), said)
    return SecretGiven.model_validate({**dict(answered), "not_kept": not_kept})


def _register_run_reads(router: APIRouter, ctx: ServerContext) -> None:
    """Register the routes that list and read runs."""

    @router.get("/runs")
    async def list_runs(query: Annotated[RunsQuery, Query()]) -> list[RunRecord]:
        """List the daemon's runs, newest first."""
        return await _list_runs(ctx, query)

    # Before ``/runs/{run_id}``, which would take ``names`` for a run's id.
    @router.get("/runs/names")
    async def run_names(ids: Annotated[str, Query(max_length=_NAMED_IDS_CHARS)]) -> list[RunName]:
        """The names of the runs ``ids`` (by commas, at most :data:`_NAMED_RUNS`), an unknown one left out."""
        return await _run_names(ctx.runtime.store, ids)


def _register_run_start(router: APIRouter, ctx: ServerContext, making_loops: asyncio.Lock) -> None:
    """Register the routes that start a run and read its skill, detail, stats and usage."""

    @router.post("/runs", status_code=201)
    async def start_run(sent: StartRunRequest) -> RunRecord:
        """Start a run; the same ``key`` gets the same run, and ``loop`` makes a loop of its chat."""
        return await _start_run(ctx, sent, making_loops)

    @router.post("/runs/{run_id}/skill", status_code=201)
    async def save_skill(run_id: str) -> SavedSkill:
        """Save what the run did as a skill (item 318, :func:`save_playbook`)."""
        return await _save_skill(ctx, run_id)

    @router.get("/runs/{run_id}")
    async def get_run(run_id: str) -> RunDetail:
        """A run as its page shows it (``GET /runs/{id}``)."""
        return await _get_run(ctx, run_id)

    @router.get("/runs/{run_id}/stats")
    async def run_stats(run_id: str) -> RunCosts:
        """What the run cost and where it went (item 53), as ``dotx stats --run`` reads it."""
        return await _run_stats(ctx, run_id)


def _register_run_usage(router: APIRouter, ctx: ServerContext) -> None:
    """Register the route that reads the owner's usage."""

    @router.get("/usage")
    async def usage(query: Annotated[UsageQuery, Query()]) -> Usage:
        """What the owner's runs used in the last ``days`` days (item 1403): for each local day the runs started on it,
        their steps, the tokens in and out and their minutes, and the last window of the Claude plan each kind of
        window was seen in, each day and each of the runs that used the most with what its tokens cost in dollars, as
        estimated from the public price list (item 1856)."""
        return await _usage(ctx, query)


def _register_run_actions(router: APIRouter, ctx: ServerContext) -> None:
    """Register the routes that read a run's actions, changes and file undo, and cancel its auto-resume."""

    @router.post("/runs/{run_id}/auto-resume/cancel")
    async def cancel_auto_resume(run_id: str) -> RunDetail:
        """Cancel the run going on by itself after the Claude plan's reset (item 4066): it waits for the owner."""
        await ctx.manager.cancel_auto_resume(run_id)
        return await run_detail(ctx, run_id)

    @router.get("/runs/{run_id}/actions")
    async def run_actions(run_id: str) -> RunActions:
        """What the run did and what can be undone (see ``server.actions``)."""
        return await _run_actions(ctx, run_id)

    @router.get("/runs/{run_id}/changes")
    async def run_changes_view(run_id: str) -> ChangesView:
        """The files the runs of the chat changed, up to this run, with their diffs (item 368, see
        ``server.changes``)."""
        return await _run_changes_view(ctx, run_id)

    @router.post("/runs/{run_id}/undo")
    async def undo_run_path(run_id: str, request: UndoRequest) -> RunActions:
        """Take back the change of the run (or of a run it delegated to) to one file that is as the runs left it (see
        ``undo.runs.undo_path``). Returns the panel's view afresh."""
        return await _undo_run_path(ctx, run_id, request)


def _register_run_events(router: APIRouter, ctx: ServerContext) -> None:
    """Register the routes that read a run's events and stream, steer it, and upload attachments."""

    @router.get("/runs/{run_id}/events")
    async def run_events(run_id: str, query: Annotated[EventsQuery, Query()], response: Response) -> list[EventRecord]:
        """A run's stored events after ``after`` (at most ``limit``), or with ``tail`` its newest that many, oldest
        first; the header ``X-Dot-Events-Tail`` says a daemon knows ``tail`` (an older one ignores it)."""
        return await _run_events(ctx, run_id, query, response)

    @router.get("/runs/{run_id}/stream")
    async def run_stream(
        run_id: str, query: Annotated[StreamQuery, Query()], last_event_id: Annotated[str | None, Header()] = None
    ) -> StreamingResponse:
        """A run's events from the id ``after`` (or the ``Last-Event-ID`` header, whichever is later, item 1352)."""
        return await _run_stream(ctx, run_id, query, last_event_id)

    @router.post("/runs/{run_id}/steer", status_code=202)
    async def steer_run(run_id: str, request: SteerRequest) -> RunDetail:
        """Send a message to the run at work; the message sent again with its ``key`` is not sent twice. It answers
        the choice cards of the run's chat (item 2683)."""
        return await _steer_run(ctx, run_id, request)

    @router.post("/attachments", status_code=201)
    async def upload_attachment(request: AttachmentUpload) -> StoredAttachment:
        """Keep a file for a message to come; the message names it by the returned id."""
        return await _upload_attachment(ctx, request)

    @router.post("/attachments/secret", status_code=201)
    async def add_secret(request: SecretValue) -> StoredAttachment:
        """Hold a secret for a message to come (item 4421), which names it by the returned id as it does a file: the
        run that reads the message is told its name, and its chat's commands read the value, 24 hours."""
        return await asyncio.to_thread(store_secret, ctx.runtime.workspace, request.name, request.value)

    @router.put("/attachments/stream", status_code=201)
    async def upload_attachment_stream(
        request: Request, query: Annotated[AttachmentStreamQuery, Query()]
    ) -> StoredAttachment:
        """Keep a file sent as the raw body, written to disk as it arrives, for a video or a large file (item 1933); a
        body cut short leaves nothing. Named by ``name`` and ``media_type`` in the query. A disk nearly full refuses it
        before a byte is written (item 1938): for the length the sender declared, else for the most its kind may be."""
        return await _upload_attachment_stream(ctx, request, query)


def _register_run_notes(router: APIRouter, ctx: ServerContext) -> None:
    """Register the routes that answer beside a run and read or write its recap."""

    @router.post("/runs/{run_id}/btw")
    async def ask_aside(run_id: str, request: AsideRequest) -> AsideAnswer:
        """A side question about the run, answered without the run seeing it (see ``agent.aside``)."""
        return await _ask_aside(ctx, run_id, request)

    @router.get("/runs/{run_id}/recap")
    async def get_recap(run_id: str) -> RecapView:
        """The run's newest recap and whether a new one is due (item 536, ``agent.recap``)."""
        return await _get_recap(ctx, run_id)

    @router.post("/runs/{run_id}/recap")
    async def post_recap(run_id: str, request: RecapRequest) -> RecapView:
        """Write a recap of the run when one is due, or with ``force``; one being written is waited for."""
        return await _post_recap(ctx, run_id, request)


def _register_run_loop(router: APIRouter, ctx: ServerContext, making_loops: asyncio.Lock) -> None:
    """Register the route that starts a loop of the run's chat."""

    @router.post("/runs/{run_id}/loop", status_code=201)
    async def start_loop(run_id: str, request: LoopRequest) -> ScheduleRecord:
        """A loop of the chat of the run (:func:`_make_loop`), from ``/loop`` in the box of a run; the page sends the
        message itself as a follow-up at once."""
        return await _start_loop(ctx, making_loops, run_id, request)


def _register_run_routes(router: APIRouter, ctx: ServerContext) -> None:
    """Register the run routes up to the loop route."""
    _register_completion(router, ctx.runtime.store)
    _register_run_reads(router, ctx)
    making_loops: asyncio.Lock = asyncio.Lock()
    _register_run_start(router, ctx, making_loops)
    _register_run_usage(router, ctx)
    _register_run_actions(router, ctx)
    _register_run_events(router, ctx)
    _register_run_notes(router, ctx)
    _register_run_loop(router, ctx, making_loops)


def _register_completion(router: APIRouter, store: Store) -> None:
    """Register the weekly completion rate (item 3253)."""

    @router.get("/completion")
    async def completion(query: Annotated[CompletionQuery, Query()]) -> CompletionReport:
        """The weekly completion rate of the last ``weeks`` weeks (item 3253): of the runs started in each week, how
        many ended done, whole and by provider and by schedule, oldest week first."""
        return await store.completion(query.weeks)


def _register_run_control(router: APIRouter, ctx: ServerContext) -> None:
    """Register the routes that restart, resume, stop and steer a run, and end its wait."""

    @router.post("/runs/{run_id}/restart", status_code=201)
    async def restart_run(run_id: str, request: RestartRequest) -> RunRecord:
        """Start the task of a run that ended again, in its chat, on the model the owner picked (item 1889): the offer
        on the page of a run whose model declined it. The old run's ``restarted_on_model`` event records the pick as
        the owner's choice. A run still at work is refused."""
        return await _restart_run(ctx, run_id, request)

    @router.post("/runs/{run_id}/resume", status_code=201)
    async def resume_run(run_id: str, request: ResumeRunRequest | None = None) -> RunRecord:
        """Resume a run that was cut off, blocked, failed or stopped: a new run on its thread goes on from where it
        stopped (see ``agent.resume``), optionally on another ``model`` (item 4048). Returns the new run."""
        return await _resume_run(ctx, run_id, request)

    @router.post("/runs/{run_id}/cancel", status_code=202)
    async def cancel_run(run_id: str, http: Request, request: StopRequest | None = None) -> RunDetail:
        """Stop the run: one of the daemon at once, one of a dotx command once that command reads the ask. A message the
        body names as still on its way (:class:`StopRequest`) starts nothing when it comes."""
        run: RunRecord = await ctx.runtime.store.get_run(run_id)
        ctx.manager.hold_on_the_way(run.thread_id, () if request is None else request.on_the_way)
        await ctx.manager.stop(run_id)
        await record_stopped(ctx.runtime.bus, [run_id], stop_channel(http))
        return await run_detail(ctx, run_id)

    @router.post("/runs/{run_id}/stuck")
    async def run_stuck(run_id: str, request: StuckRequest) -> StuckView:
        """The watchdog saw the run work for ``quiet_s`` seconds with no event (item 925): the owner is told, once the
        watchdog asks, with the run's page to open; a run that no longer works is not told."""
        return await _run_stuck(ctx, run_id, request)

    @router.get("/runs/{run_id}/screencast")
    async def run_screencast(run_id: str) -> StreamingResponse:
        """The page of the run's browser as Chrome paints it, one ``frame`` event per paint, while the run is active
        and this client reads (see ``stream.follow_screencast``)."""
        await ctx.runtime.store.get_run(run_id)
        return event_stream(follow_screencast(ctx, run_id))

    @router.post("/runs/{run_id}/takeover", status_code=202)
    async def take_over_run(run_id: str) -> RunDetail:
        """Hold the run at its next tool call and bring its tab to the front: the user uses the browser themselves
        until ``handback``."""
        await ctx.runtime.store.get_run(run_id)
        await ctx.manager.take_over(run_id, UI_SOURCE)
        return await run_detail(ctx, run_id)

    @router.post("/runs/{run_id}/takeover/screen", status_code=202)
    async def take_over_run_on_screen(run_id: str, request: Request) -> RunDetail:
        """Hold the run at its next tool call for the owner to use its page from the screen that shows it (item 470):
        nothing comes to the front of the Mac, so a browser without a window is held too. Refused (409) while
        ``[browser] remote_input`` is off."""
        await ctx.runtime.store.get_run(run_id)
        via_reach_name: bool = request.headers.get("host", "").lower() not in local_hosts(ctx.port)
        await ctx.manager.take_over_on_screen(run_id, UI_SOURCE, via_reach_name)
        return await run_detail(ctx, run_id)

    @router.post("/runs/{run_id}/input")
    async def send_run_input(run_id: str, batch: InputBatch) -> InputResult:
        """The owner's taps, scrolls and keys on the page of a run they hold (item 470): 409 when it is not held, has
        no page, a step of it is still going after a moment, or ``[browser] remote_input`` is off. Nothing of what is
        typed is kept."""
        await ctx.runtime.store.get_run(run_id)
        return await ctx.manager.send_input(run_id, batch)

    @router.post("/runs/{run_id}/handback", status_code=202)
    async def hand_back_run(run_id: str) -> RunDetail:
        await ctx.runtime.store.get_run(run_id)
        await ctx.manager.hand_back(run_id, UI_SOURCE)
        return await run_detail(ctx, run_id)


def _register_run_activity(router: APIRouter, ctx: ServerContext) -> None:
    """Register the routes that end a wait and read activity, the away mark and lifecycle events."""

    @router.post("/runs/{run_id}/wait/end", status_code=202)
    async def end_run_wait(run_id: str) -> RunDetail:
        """End the run's ``wait_until`` at work (item 2754), the X on its "Waiting for a condition" row: the wait comes
        back as held, telling the model to treat the condition as met and go on; the run goes on. Refused (409) when no
        wait of the run is at work in this process."""
        return await _end_run_wait(ctx, run_id)

    @router.get("/activity")
    async def activity() -> ActivityView:
        """Everything in motion in one list: what waits for the user, what works now, what ended today."""
        return await current_activity(ctx.runtime.store, ctx.manager)

    @router.get("/away")
    async def away(query: Annotated[AwayQuery, Query()]) -> AwayView:
        """What Dot did on its own since ``since`` (items 466 and 1424), for the Home's "while you were away"."""
        return await read_away(ctx.runtime.store, query.since, time.time())

    @router.get("/away/read")
    async def away_read() -> AwayRead:
        """When the owner last marked "while you were away" read, on any device (item 1356)."""
        return AwayRead(read_at=await read_mark(ctx.runtime.store))

    @router.post("/away/read")
    async def away_mark(body: AwayMark) -> AwayRead:
        """Mark "while you were away" read up to ``until``, for every device (item 1356); never back, never past now."""
        return AwayRead(read_at=await mark_read(ctx.runtime.store, body.until, time.time()))

    @router.get("/stream")
    async def lifecycle_stream() -> StreamingResponse:
        return event_stream(follow_lifecycle(ctx.runtime.bus, ctx.stopping))


def _register_run_approvals(router: APIRouter, ctx: ServerContext) -> None:
    """Register the routes that list approvals and answer or decide them."""

    @router.get("/approvals")
    async def list_approvals(query: Annotated[ApprovalsQuery, Query()]) -> list[ApprovalRecord]:
        return await ctx.runtime.store.list_approvals(query.status, query.limit)

    @router.get("/approvals/{approval_id}")
    async def get_approval(approval_id: str) -> ApprovalRecord:
        """One approval, as it is stored: how it was decided, which the terminal of a ``dotx run`` whose run the daemon
        drives says when it was decided without it."""
        return await ctx.runtime.store.get_approval(approval_id)

    @router.post("/approvals/{approval_id}/decision")
    async def decide_approval(approval_id: str, request: DecisionRequest, http: Request) -> ApprovalRecord:
        """Decide an approval or answer a question; the answer to a question a run left carries the work on in its
        thread (see ``RunManager.decide``). A card that asks for a secret (item 857) is answered with its value through
        its own route alone: here it may only be skipped, as a yes with no value would tell the run one was given.
        ``by`` is who decided: the pages, or the terminal of a ``dotx run`` that handed its run to the daemon.
        ``site`` gives Dot a free hand on the site the step is on (item 4371)."""
        return await _decide_approval(ctx, approval_id, request, phone_of(http))

    @router.post("/approvals/{approval_id}/secret")
    async def give_secret(approval_id: str, request: SecretRequest) -> SecretGiven:
        """Give the secret a run's card asks for (item 857): held for the run's chat, under the name the card names,
        for its commands, 24 hours; the card is then answered with no note, and nothing records the value. A card
        that is no secret's, or no longer open, is refused before anything is held. A card a run left and went on
        without carries the work on (``RunManager.decide``). With ``keep`` each value is also kept as a saved key for
        later chats (item 4079); what could not be kept is named in ``not_kept``."""
        return await _give_secret(ctx, approval_id, request)


def runs_router(ctx: ServerContext) -> APIRouter:
    """The routes for runs, their events and the approvals they wait for."""
    router: APIRouter = APIRouter(prefix="/api")
    _register_run_routes(router, ctx)
    _register_run_control(router, ctx)
    _register_run_activity(router, ctx)
    _register_run_approvals(router, ctx)
    return router
