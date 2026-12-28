"""Routes for what Dot keeps: rules for the policy, memories and schedules."""

import asyncio
import time
from datetime import datetime
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo

import regex
from fastapi import APIRouter, Query, Request
from pydantic import FiniteFloat

from dotagent.agent.held_notes import WaitingProposal, waiting_proposals
from dotagent.agent.review import RuleDrafter, RuleWordsRequest, ToolBrief, rule_drafter_for
from dotagent.config import SchedulerConfig, load_config
from dotagent.config_edit import set_memory_setting
from dotagent.core.errors import InvalidValueError, NotFoundError, RunConflict
from dotagent.core.logs import get_logger
from dotagent.core.paths import config_path
from dotagent.events import SYSTEM_RUN_ID
from dotagent.llm.pricing import PriceBook, tier_sizes
from dotagent.memory.document import memory_section
from dotagent.memory.lifecycle import (
    delete_for_good,
    pin_memory,
    rested_since,
    restore_note,
    trash_of,
    trash_total,
    unpin_memory,
)
from dotagent.memory.service import (
    AboutOwner,
    MemoryHit,
    MemoryIndex,
    OwnerSection,
    SavedMemory,
    about_owner,
    drop_proposed_change,
    forget_memory,
    notes_to_check,
    owner_section,
    recall,
    recent_scores,
    resting,
    save_memory,
    take_proposed_change,
    update_memory_note,
    vouch_memory_note,
)
from dotagent.memory.service import (
    set_owner_lines as write_owner_lines,
)
from dotagent.policy.chat_permits import EVERY_CHAT, reached_site, site_kind, site_of_kind
from dotagent.policy.drafting import DraftedRule, rule_note, rule_reading
from dotagent.proactive.brief import read_state
from dotagent.scheduler import SCHEDULE_SOURCE
from dotagent.scheduler.command import command_goal
from dotagent.scheduler.idle import IdleSuggestion, dismiss, idle_suggestion, idle_suggestions, taken
from dotagent.scheduler.loops import is_loop, renamed
from dotagent.scheduler.notes import ScheduleNote, ScheduleNotes, notes_stored
from dotagent.scheduler.plans import (
    ScheduleRequest,
    create_schedule,
    create_schedule_off,
    disable_schedule,
    edit_schedule,
    enable_schedule,
    ran_once,
    remove_schedule,
    schedule_order,
    schedule_revision,
    schedule_timing,
    schedule_zone,
)
from dotagent.scheduler.timing import format_local
from dotagent.scheduler.told import tell_schedules_changed
from dotagent.scheduler.watch import watch_sources
from dotagent.server.context import ServerContext
from dotagent.server.guard import refuse_from_a_phone
from dotagent.server.routine_results import routine_results
from dotagent.server.rule_replay import candidate_rule, preview_rule, rules_usage
from dotagent.server.rule_shadow import rule_views
from dotagent.server.views import (
    SCHEDULE_NAME_CHARS,
    FiringsQuery,
    MemoriesQuery,
    MemoryEmbeddingsRequest,
    MemoryEmbeddingsView,
    MemoryPage,
    MemoryRequest,
    OwnerLinesRequest,
    PinRequest,
    ProposalRequest,
    RuleDraftRequest,
    RuleEnabledRequest,
    RulePreview,
    RulePreviewRequest,
    RuleRequest,
    RulesUsage,
    RulesUsageQuery,
    RuleView,
    ScheduleAgent,
    ScheduleCreateRequest,
    ScheduleUpdateRequest,
    ScheduleView,
    SearchQuery,
    SiteView,
    StandingYesView,
    ThreadAutomation,
    TrashedNote,
    TrashView,
    UsageQuery,
    VouchRequest,
)
from dotagent.store.db import Store, command_unreadable
from dotagent.store.models import (
    DOT_AGENT_ID,
    AgentRecord,
    Behavior,
    MemoryRecord,
    MemoryScore,
    RuleRecord,
    RunRecord,
    ScheduleCommand,
    ScheduleFiring,
    ScheduleOptions,
    ScheduleRecord,
)
from dotagent.store.results import RoutineResults
from dotagent.store.stats import local_day_start
from dotagent.tools.schedule import edited_plan

log = get_logger(__name__)


def _checked_pattern(pattern: str) -> str:
    try:
        regex.compile(pattern)
    except regex.error as exc:
        raise InvalidValueError(
            "the pattern is not a valid regular expression", {"pattern": pattern, "error": str(exc)}
        ) from exc
    return pattern


async def _rule(store: Store, rule_id: str) -> RuleRecord:
    for rule in await store.list_rules():
        if rule.id == rule_id:
            return rule
    raise NotFoundError("rule not found", {"rule_id": rule_id})


# How a ``datetime-local`` input writes a moment.
_INPUT_MOMENT: str = "%Y-%m-%dT%H:%M"
# What a rule may answer that lets a step through unasked: such a rule is added or switched on on the Mac (item 678).
_WIDENING: frozenset[Behavior] = frozenset({"allow", "preapproved"})


def uncovers_preapproved(rule: RuleRecord, rules: list[RuleRecord]) -> bool:
    """Whether taking ``rule`` away (switched off or deleted) may hand its steps to a preapproved rule after it (item
    981, the security audit of 2026-11-05): the first rule that fits decides, and an allow rule asks of a run that read
    outside content where a preapproved one does not, so an allow rule above a preapproved one narrows what it fits."""
    return rule.behavior == "allow" and any(
        other.enabled and other.behavior == "preapproved" and other.position > rule.position for other in rules
    )


# Tells the pages that a rule was added, switched or deleted (a live event of the lifecycle stream), so that every page
# that shows the rules reads them again.
RULES_CHANGED_EVENT: str = "rules_changed"


async def last_command_result(store: Store, record: ScheduleRecord) -> str | None:
    """The answer of the newest ended firing of the command schedule ``record`` (item 2323): its exit line and the end
    of its output. ``None`` for a schedule of a model's runs, for one that has not ended a firing yet, and for one
    whose newest ended firing is damaged (item 3994: no older answer stands in its place)."""
    if record.options.command is None:
        return None
    ended: list[RunRecord] = await store.schedule_report_runs(record.id, SCHEDULE_SOURCE, 1)
    return ended[0].result if ended else None


def _schedule_view(
    record: ScheduleRecord,
    zone: ZoneInfo,
    agents: dict[str, AgentRecord],
    brief_id: str | None,
    last_result: str | None,
    notes: tuple[ScheduleNote, ...],
) -> ScheduleView:
    """``record`` as the UI shows it, with the agent of ``agents`` its runs run as (item 462); ``brief_id`` is the
    schedule that is the morning brief (item 570); ``last_result`` the answer of a command schedule's newest firing
    (:func:`last_command_result`); ``notes`` what its History holds beside its runs (item 3732)."""
    agent: AgentRecord | None = None if record.options.agent_id is None else agents.get(record.options.agent_id)
    return ScheduleView(
        record=record,
        when=schedule_timing(record, zone),
        next_local=None if record.next_run_at is None else format_local(record.next_run_at, zone),
        last_local=None if record.last_run_at is None else format_local(record.last_run_at, zone),
        run_at_input=None
        if record.run_at is None
        else datetime.fromtimestamp(record.run_at, tz=zone).strftime(_INPUT_MOMENT),
        zone=zone.key,
        agent=None
        if agent is None
        else ScheduleAgent(
            id=agent.id, name=agent.name, look=agent.look, approvals=agent.approvals, paused_at=agent.paused_at
        ),
        brief=record.id == brief_id,
        ran_once=ran_once(record),
        last_result=last_result,
        notes=notes,
        revision=schedule_revision(record),
    )


async def _tell_rules_changed(ctx: ServerContext) -> None:
    """Tell the pages that a rule was added, switched or deleted, so they read the rules again."""
    await ctx.runtime.bus.emit(SYSTEM_RUN_ID, RULES_CHANGED_EVENT, {}, False)


async def _list_rules(store: Store) -> list[RuleView]:
    """Every rule, as the Rules page shows them."""
    return rule_views(await store.list_rules())


async def _rule_view(store: Store, rule_id: str) -> RuleView:
    """The rule ``rule_id`` as the Rules page shows it, with what its pattern fits (item 4047)."""
    return next(view for view in rule_views(await store.list_rules()) if view.id == rule_id)


async def _add_rule(ctx: ServerContext, request: RuleRequest, http: Request) -> RuleView:
    """Add a rule; one that lets steps through unasked is added on the Mac, not from a phone."""
    store: Store = ctx.runtime.store
    if request.behavior in _WIDENING:
        refuse_from_a_phone(http.scope, "add a rule that lets steps through unasked")
    rule: RuleRecord = await store.add_rule(
        request.behavior, request.tool_glob, _checked_pattern(request.match_regex), request.description
    )
    await _tell_rules_changed(ctx)
    return await _rule_view(store, rule.id)


async def _rules_usage(store: Store, query: RulesUsageQuery) -> RulesUsage:
    """How each enabled rule was used on the steps of the last days, with today's rules (item 473)."""
    return await rules_usage(store, await store.list_rules(), query.days, time.time())


async def _preview_rule(store: Store, request: RulePreviewRequest) -> RulePreview:
    """What a rule would have done on the steps of the last days (item 469), before it is added."""
    existing: list[RuleRecord] = await store.list_rules()
    candidate: RuleRecord = candidate_rule(
        request.behavior, request.tool_glob, _checked_pattern(request.match_regex), existing
    )
    return await preview_rule(store, candidate, existing, request.days, time.time())


async def _draft_rule(ctx: ServerContext, request: RuleDraftRequest) -> DraftedRule:
    """A rule drafted by the main model from the owner's words, checked against the tools Dot has."""
    drafter: RuleDrafter = rule_drafter_for(
        ctx.runtime.router,
        ctx.runtime.main_model.current(),
        ctx.runtime.config.agent.model_call_timeout_s,
        f"rules:{int(time.time())}",
    )
    await ctx.runtime.mcp.ready()  # a rule may name a connected app's action (item 4260)
    tools: tuple[ToolBrief, ...] = tuple(
        ToolBrief(name=name, description=entry.spec.description)
        for name, entry in sorted(ctx.runtime.registry.tools.items())
    )
    drafted: DraftedRule = await drafter(RuleWordsRequest(sentence=request.sentence, tools=tools))
    _checked_pattern(drafted.match_regex)
    return drafted


async def _set_rule_enabled(ctx: ServerContext, rule_id: str, request: RuleEnabledRequest, http: Request) -> RuleView:
    """Switch a rule on or off; a switch that widens what runs do unasked is made on the Mac."""
    store: Store = ctx.runtime.store
    rule: RuleRecord = await _rule(store, rule_id)
    # Switching on a rule that lets steps through, or off one that asks, widens what runs do unasked; so does
    # switching off an allow rule above a preapproved one (item 981).
    if request.enabled == (rule.behavior in _WIDENING) or (
        not request.enabled and uncovers_preapproved(rule, await store.list_rules())
    ):
        refuse_from_a_phone(http.scope, "switch a rule so that steps go through unasked")
    await store.set_rule_enabled(rule_id, request.enabled)
    await _tell_rules_changed(ctx)
    return await _rule_view(store, rule_id)


async def _delete_rule(ctx: ServerContext, rule_id: str, http: Request) -> RuleView:
    """Delete a rule; deleting one that asks, or one shielding a preapproved rule, is done on the Mac."""
    store: Store = ctx.runtime.store
    rule: RuleRecord = await _rule(store, rule_id)
    if rule.behavior not in _WIDENING:
        refuse_from_a_phone(http.scope, "delete a rule that asks")
    if uncovers_preapproved(rule, await store.list_rules()):
        refuse_from_a_phone(http.scope, "delete an allow rule that a preapproved rule after it would stand in for")
    await store.delete_rule(rule_id)
    await _tell_rules_changed(ctx)
    return RuleView(
        **rule.model_dump(),
        reads=rule_reading(rule.tool_glob, rule.match_regex),
        note=rule_note(rule.tool_glob, rule.match_regex, rule.behavior, rule.description),
        never_decided_by=None,
    )


def _add_list_rules(router: APIRouter, ctx: ServerContext) -> None:
    """Register listing the rules."""

    @router.get("/rules")
    async def list_rules() -> list[RuleView]:
        return await _list_rules(ctx.runtime.store)


def _add_add_rule(router: APIRouter, ctx: ServerContext) -> None:
    """Register adding a rule."""

    @router.post("/rules", status_code=201)
    async def add_rule(request: RuleRequest, http: Request) -> RuleView:
        return await _add_rule(ctx, request, http)


def _add_rules_usage(router: APIRouter, ctx: ServerContext) -> None:
    """Register reading how the rules were used."""

    @router.get("/rules/usage")
    async def usage(query: Annotated[RulesUsageQuery, Query()]) -> RulesUsage:
        """How each enabled rule was used on the steps of the last days, with today's rules (item 473): nothing is
        written."""
        return await _rules_usage(ctx.runtime.store, query)


def _add_preview_rule(router: APIRouter, ctx: ServerContext) -> None:
    """Register previewing a rule before it is added."""

    @router.post("/rules/preview")
    async def preview(request: RulePreviewRequest) -> RulePreview:
        """What a rule would have done on the steps of the last days (item 469), before it is added: nothing is written
        and nothing decided."""
        return await _preview_rule(ctx.runtime.store, request)


def _add_draft_rule(router: APIRouter, ctx: ServerContext) -> None:
    """Register drafting a rule from the owner's words."""

    @router.post("/rules/draft")
    async def draft_rule(request: RuleDraftRequest) -> DraftedRule:
        """A rule drafted by the main model from the owner's words, checked against the tools Dot has, with what
        its pattern fits for the phone to word; nothing is kept until the owner adds it. Words that make no rule
        are answered 422 with the model's reason."""
        return await _draft_rule(ctx, request)


def _add_set_rule_enabled(router: APIRouter, ctx: ServerContext) -> None:
    """Register switching a rule on or off."""

    @router.patch("/rules/{rule_id}")
    async def set_rule_enabled(rule_id: str, request: RuleEnabledRequest, http: Request) -> RuleView:
        return await _set_rule_enabled(ctx, rule_id, request, http)


def _add_delete_rule(router: APIRouter, ctx: ServerContext) -> None:
    """Register deleting a rule."""

    @router.delete("/rules/{rule_id}")
    async def delete_rule(rule_id: str, http: Request) -> RuleView:
        return await _delete_rule(ctx, rule_id, http)


async def _open_sites(store: Store) -> list[SiteView]:
    return [
        SiteView(site=site, since=since)
        for kind, since in await store.permits_of(EVERY_CHAT)
        if (site := site_of_kind(kind)) is not None
    ]


def _add_open_sites(router: APIRouter, ctx: ServerContext) -> None:
    """Register the sites the owner gave Dot a free hand on (item 4371): listing them and taking one back."""

    @router.get("/policy/sites")
    async def open_sites() -> list[SiteView]:
        return await _open_sites(ctx.runtime.store)

    @router.delete("/policy/sites/{site}")
    async def close_site(site: str) -> list[SiteView]:
        """Have Dot ask again on ``site``, from every run's next step; answers what is left. It narrows: one request
        from anywhere, and a site that is not there is closed already."""
        await ctx.runtime.store.drop_chat_permit(EVERY_CHAT, site_kind(site.lower()))
        log.info("site_closed", site=site.lower())
        return await _open_sites(ctx.runtime.store)


async def _standing_yeses(store: Store) -> list[StandingYesView]:
    return [
        StandingYesView(
            id=yes.id,
            thread_id=yes.thread_id,
            chat=yes.chat,
            summary=yes.summary,
            site=reached_site(yes.kind),
            since=yes.since,
        )
        for yes in await store.standing_yeses()
    ]


def _add_standing_yeses(router: APIRouter, ctx: ServerContext) -> None:
    """Register the owner's "Always allow" yeses in their chats (item 4385): listing them and taking one back."""

    @router.get("/policy/yeses")
    async def standing_yeses() -> list[StandingYesView]:
        return await _standing_yeses(ctx.runtime.store)

    @router.delete("/policy/yeses/{approval_id}")
    async def take_back_yes(approval_id: str) -> list[StandingYesView]:
        """Have Dot ask again for the steps of that yes, from every run's next step; answers what is left. It narrows:
        one request from anywhere, and a yes that is not there is taken back already."""
        await ctx.runtime.store.drop_yes(approval_id)
        log.info("chat_permit_taken_back", approval_id=approval_id)
        return await _standing_yeses(ctx.runtime.store)


def rules_router(ctx: ServerContext) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")
    _add_standing_yeses(router, ctx)
    _add_open_sites(router, ctx)
    _add_list_rules(router, ctx)
    _add_add_rule(router, ctx)
    _add_rules_usage(router, ctx)
    _add_preview_rule(router, ctx)
    _add_draft_rule(router, ctx)
    _add_set_rule_enabled(router, ctx)
    _add_delete_rule(router, ctx)
    return router


# The most notes with a change proposed by a run that the Memory page lists at once.
_MOST_PROPOSALS: int = 200


async def _memory_page(index: MemoryIndex, query: MemoriesQuery) -> MemoryPage:
    items: list[MemoryRecord] = await index.store.list_memories(query.limit, query.offset, query.order)
    now: float = time.time()
    ids: list[str] = [record.id for record in items]
    recent: dict[str, MemoryScore] = await recent_scores(index, ids, now)
    resting_ids: list[str] = [
        record.id
        for record in items
        if resting(record, now, index.config.rest_days, recent.get(record.id), index.config.score_min_uses)
    ]
    dated: dict[str, float] = {}
    for record in items:
        since: float | None = rested_since(record, now, index.config.rest_days)
        if record.id in resting_ids and since is not None:
            dated[record.id] = since
    return MemoryPage(
        total=await index.store.count_memories(),
        items=items,
        sections={record.id: memory_section(record) for record in items},
        resting=resting_ids,
        rested=dated,
        scores=await index.store.memory_scores(ids, 0.0),
        agents={agent.id: agent.name for agent in await index.store.list_agents()},
        to_check=await notes_to_check(index.store),
    )


async def _trash_view(index: MemoryIndex) -> TrashView:
    days: int = index.config.trash_days
    return TrashView(
        items=[
            TrashedNote(record=found.record, trashed_at=found.trashed_at, purged_at=found.trashed_at + days * 86400.0)
            for found in await trash_of(index)
        ],
        total=await trash_total(index),
        trash_days=days,
    )


async def _pin_or_unpin(index: MemoryIndex, memory_id: str, pinned: bool) -> MemoryRecord:
    if pinned:
        return await pin_memory(index, memory_id, time.time())
    return await unpin_memory(index, memory_id)


def memories_router(ctx: ServerContext) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")
    index: MemoryIndex = ctx.runtime.memory
    # In this order: "owner", "about-you", "embeddings", "search", "proposed" and "waiting" are not ids, so the routes
    # that name them register before "/memories/{memory_id}".
    _memory_collection_routes(router, index)
    _memory_waiting_routes(router, ctx, index)
    _memory_embeddings_routes(router, index)
    _memory_note_routes(router, index)
    return router


def _read_embeddings(active: bool) -> MemoryEmbeddingsView:
    """``[memory] embed_enabled`` from ``config.toml`` (or the startup state before a file exists), paired with
    whether this running daemon embeds notes now. Blocking."""
    path: Path = config_path()
    configured: bool = load_config(path).memory.embed_enabled if path.exists() else active
    return MemoryEmbeddingsView(embed_enabled=configured, active=active, restart_needed=configured != active)


def _write_embeddings(active: bool, embed_enabled: bool) -> MemoryEmbeddingsView:
    """Write ``[memory] embed_enabled`` into ``config.toml`` and read the resulting state back. Blocking."""
    set_memory_setting(config_path(), "embed_enabled", embed_enabled)
    return _read_embeddings(active)


def _memory_embeddings_routes(router: APIRouter, index: MemoryIndex) -> None:
    """Whether notes are embedded to be found by meaning as well as by words (``[memory] embed_enabled``, item 3398)."""
    changing: asyncio.Lock = asyncio.Lock()

    @router.get("/memories/embeddings")
    async def get_memory_embeddings() -> MemoryEmbeddingsView:
        return await asyncio.to_thread(_read_embeddings, index.embedder is not None)

    @router.put("/memories/embeddings")
    async def put_memory_embeddings(request: MemoryEmbeddingsRequest) -> MemoryEmbeddingsView:
        async with changing:
            return await asyncio.to_thread(_write_embeddings, index.embedder is not None, request.embed_enabled)


def _memory_collection_routes(router: APIRouter, index: MemoryIndex) -> None:
    """The memory page's list, the forget proposals and the trash, and what Dot knows about the owner."""

    @router.get("/memories")
    async def list_memories(query: Annotated[MemoriesQuery, Query()]) -> MemoryPage:
        return await _memory_page(index, query)

    @router.get("/memories/trash")
    async def memory_trash() -> TrashView:
        """The notes the owner forgot, the newest first, with when each is deleted for good."""
        return await _trash_view(index)

    @router.post("/memories/trash/{memory_id}/restore")
    async def restore_memory_note(memory_id: str) -> MemoryRecord:
        """Bring a forgotten note back from the trash, awake (404 for one that is not there)."""
        return await restore_note(index, memory_id, time.time())

    @router.delete("/memories/trash/{memory_id}")
    async def delete_trashed_note(memory_id: str) -> TrashView:
        """Delete a forgotten note for good, at the owner's word (404 for one that is not in the trash); the trash after
        it."""
        if not await delete_for_good(index, memory_id):
            raise NotFoundError("the note is not in the trash", {"memory_id": memory_id})
        return await _trash_view(index)

    @router.get("/memories/owner")
    async def get_owner_section() -> OwnerSection:
        """What Dot knows about the owner: the lines Dot wrote earlier and the owner's own."""
        return await owner_section(index.store)


def _memory_waiting_routes(router: APIRouter, ctx: ServerContext, index: MemoryIndex) -> None:
    """The owner's lines, search, proposed changes, and the notes runs held for the owner to save or dismiss."""

    @router.put("/memories/owner")
    async def set_owner_lines(request: OwnerLinesRequest) -> OwnerSection:
        """Replace the owner's own lines; Dot's lines stay as they are."""
        return await write_owner_lines(index.store, tuple(request.lines), time.time())

    @router.get("/memories/about-you")
    async def get_about_owner() -> AboutOwner:
        """The notes about the owner (item 2297; kind ``profile``, then ``fact``, each the one changed last first),
        shown under the owner section, and how many of them wait for the owner to say they are right."""
        return await about_owner(index.store)

    @router.get("/memories/search")
    async def search_memories(query: Annotated[SearchQuery, Query()]) -> list[MemoryHit]:
        return await recall(index, query.q, query.limit)

    @router.get("/memories/proposed")
    async def proposed_changes() -> list[MemoryRecord]:
        """The owner's notes a run proposed a change of that waits for them, the newest proposal first."""
        return await index.store.memories_with_proposals(_MOST_PROPOSALS)

    @router.get("/memories/waiting")
    async def waiting_to_remember() -> list[WaitingProposal]:
        """What scheduled tasks, watchers' tasks and helpers proposed to remember, for the
        owner to save or dismiss (item 1865), the newest run first."""
        return await waiting_proposals(index.store, time.time())

    @router.post("/memories/waiting/{run_id}/{index}/save")
    async def save_waiting_note(run_id: str, index: int) -> list[WaitingProposal]:
        """Save a note a run held for the owner, as the run would have saved it (409 when it was decided already)."""
        await ctx.manager.save_held_note(run_id, index)
        return await waiting_proposals(ctx.runtime.store, time.time())

    @router.post("/memories/waiting/{run_id}/{index}/dismiss")
    async def dismiss_waiting_note(run_id: str, index: int) -> list[WaitingProposal]:
        """Dismiss a note a run held for the owner: it is not saved (409 when it was decided already)."""
        await ctx.manager.dismiss_held_note(run_id, index)
        return await waiting_proposals(ctx.runtime.store, time.time())


def _memory_note_routes(router: APIRouter, index: MemoryIndex) -> None:
    """One note at a time: reading, saving, editing, vouching, proposals, forgetting, pinning and unmerging it."""

    # After the routes above: "owner", "about-you", "search", "proposed" and "waiting" are not ids.
    @router.get("/memories/{memory_id}")
    async def get_memory(memory_id: str) -> MemoryRecord:
        return await index.store.get_memory(memory_id)

    @router.post("/memories", status_code=201)
    async def add_memory(request: MemoryRequest) -> SavedMemory:
        # The owner's own note, from the Memory page: they vouch for its text.
        return await save_memory(index, request.content, request.tags, None, None, None, False)

    @router.patch("/memories/{memory_id}")
    async def edit_memory(
        memory_id: str, request: MemoryRequest, updated_at: FiniteFloat | None = None
    ) -> MemoryRecord:
        return await update_memory_note(index, memory_id, request.content, request.tags, seen_at=updated_at)

    @router.post("/memories/{memory_id}/vouch")
    async def vouch_memory(memory_id: str, request: VouchRequest) -> MemoryRecord:
        """The owner says the note is right as it stands (item 2297): saved unchanged in one tap, so a note saved
        while reading outside content is handed to runs again (409 when it changed since the page showed it)."""
        return await vouch_memory_note(index, memory_id, request.updated_at)

    @router.post("/memories/{memory_id}/proposal/take")
    async def take_proposal(memory_id: str, request: ProposalRequest) -> MemoryRecord:
        """Take the change a run proposed for the owner's note: the note gets its words as the owner's own correction
        (409 when the proposal is not the one shown)."""
        return await take_proposed_change(index, memory_id, request.at)

    @router.post("/memories/{memory_id}/proposal/drop")
    async def drop_proposal(memory_id: str, request: ProposalRequest) -> MemoryRecord:
        """Drop the change a run proposed for the owner's note; the note stays (409 when it is not the one shown)."""
        return await drop_proposed_change(index, memory_id, request.at)

    @router.delete("/memories/{memory_id}")
    async def delete_memory(memory_id: str, updated_at: FiniteFloat | None = None) -> MemoryRecord:
        """Forget a note: it goes to the trash, from which it can be restored (item 584)."""
        return await forget_memory(index, memory_id, seen_at=updated_at)

    @router.put("/memories/{memory_id}/pin")
    async def pin_memory_note(memory_id: str, request: PinRequest) -> MemoryRecord:
        """Pin a note, so that it never rests (a resting note wakes), or take the pin off (item 584)."""
        return await _pin_or_unpin(index, memory_id, request.pinned)


async def thread_automations(ctx: ServerContext, thread_id: str) -> list[ThreadAutomation]:
    """The schedules of the chat (item 1333), switched-on ones first and soonest first, each with whether it is the
    chat's loop: the side panel's Automations, and a chat's view (item 1686)."""
    store: Store = ctx.runtime.store
    agents: dict[str, AgentRecord] = {agent.id: agent for agent in await store.list_agents()}
    brief_id: str | None = (await read_state(store)).schedule_id
    records: list[ScheduleRecord] = [record for record in await store.list_schedules() if record.thread_id == thread_id]
    notes: ScheduleNotes = await notes_stored(store)
    return [
        ThreadAutomation(
            schedule=_schedule_view(
                record,
                await schedule_zone(record.options, ctx.runtime.schedule_zone),
                agents,
                brief_id,
                await last_command_result(store, record),
                notes.schedules.get(record.id, ()),
            ),
            loop=is_loop(record),
        )
        for record in sorted(records, key=schedule_order)
    ]


async def _agents_by_id(store: Store) -> dict[str, AgentRecord]:
    """The agents by their id."""
    return {agent.id: agent for agent in await store.list_agents()}


async def _view_of(store: Store, zone: ZoneInfo, record: ScheduleRecord) -> ScheduleView:
    """A schedule as the panel shows it."""
    return _schedule_view(
        record,
        await schedule_zone(record.options, zone),
        await _agents_by_id(store),
        (await read_state(store)).schedule_id,
        await last_command_result(store, record),
        (await notes_stored(store)).schedules.get(record.id, ()),
    )


async def _schedules_of(
    store: Store, agents: dict[str, AgentRecord], agent: str | None, team: str | None
) -> list[ScheduleRecord]:
    """The stored schedules, narrowed as the phone's pages count them (item 4259): ``agent`` keeps a bot's own, Dot's
    being those of no bot, and ``team`` those that go on in one of the team's chats. ``None`` narrows nothing."""
    records: list[ScheduleRecord] = await store.list_schedules()
    if agent is not None:
        records = [
            record
            for record in records
            if (record.options.agent_id if record.options.agent_id in agents else DOT_AGENT_ID) == agent
        ]
    if team is not None:
        chats: set[str] = set(await store.team_chat_ids(team))
        records = [record for record in records if record.thread_id in chats]
    return records


async def _list_schedules(store: Store, zone: ZoneInfo, agent: str | None, team: str | None) -> list[ScheduleView]:
    """The schedules as the panel shows them, all of them or the ones of ``agent`` or ``team`` (:func:`_schedules_of`),
    switched-on ones first and soonest first."""
    agents: dict[str, AgentRecord] = await _agents_by_id(store)
    brief_id: str | None = (await read_state(store)).schedule_id
    notes: ScheduleNotes = await notes_stored(store)
    return [
        _schedule_view(
            record,
            await schedule_zone(record.options, zone),
            agents,
            brief_id,
            await last_command_result(store, record),
            notes.schedules.get(record.id, ()),
        )
        for record in sorted(await _schedules_of(store, agents, agent, team), key=schedule_order)
    ]


async def _schedules_results(ctx: ServerContext, query: UsageQuery) -> tuple[RoutineResults, ...]:
    """What each schedule's recent runs came to beside what they cost."""
    book: PriceBook | None = ctx.runtime.prices.book
    since: float = local_day_start(time.time(), query.days - 1)
    return await routine_results(ctx.runtime.store, book, tier_sizes(book), since)


async def _watch_idle_schedule(store: Store, config: SchedulerConfig, zone: ZoneInfo, schedule_id: str) -> ScheduleView:
    """Take the watch offer for the schedule; 409 when there is no offer now."""
    offer: IdleSuggestion | None = await idle_suggestion(store, schedule_id)
    if offer is None:
        raise RunConflict(
            "there is no offer to watch a source for this schedule now: it watches one, runs a check, was changed"
            " or the offer was dismissed",
            {"schedule_id": schedule_id},
        )
    record: ScheduleRecord = await store.get_schedule(schedule_id)
    plan: ScheduleRequest = edited_plan(record, watch_sources(offer.sources), record.options.precheck, False)
    edited: ScheduleRecord = await edit_schedule(store, config, zone, schedule_id, plan, record.enabled, time.time())
    await taken(store, schedule_id)
    return await _view_of(store, zone, edited)


def _create_plan(request: ScheduleCreateRequest) -> ScheduleRequest:
    """The plan a create request asks for."""
    command: ScheduleCommand | None = request.command
    return ScheduleRequest(
        name=request.name,
        goal=request.goal if command is None else command_goal(command),
        cron=request.cron,
        at=request.at,
        mode=request.mode,
        options=ScheduleOptions(
            model=request.model,
            effort=request.effort,
            speed=request.speed,
            approvals=request.approvals,
            goal_mode=request.goal_mode,
            timezone=request.timezone,
            history_runs=request.history_runs,
            same_chat=request.same_chat,
            stop_after_failures=request.stop_after_failures,
            notify=request.notify,
            agent_id=request.agent_id,
            precheck=request.precheck,
            watch=watch_sources(request.watch),
            command=command,
            # The owner wrote the goal (item 2611).
            made_by_run=None,
        ),
    )


async def _add_schedule(
    store: Store, config: SchedulerConfig, zone: ZoneInfo, request: ScheduleCreateRequest
) -> ScheduleView:
    plan: ScheduleRequest = _create_plan(request)
    if not request.enabled:
        return await _view_of(store, zone, await create_schedule_off(store, config, zone, plan, time.time()))
    return await _view_of(store, zone, await create_schedule(store, config, zone, plan, time.time(), None))


def _update_plan(current: ScheduleRecord, request: ScheduleUpdateRequest) -> ScheduleRequest:
    """The plan an update request asks for, keeping what it leaves out."""
    kept: ScheduleOptions = current.options
    # A change that does not name the agent keeps the schedule's (item 462): only an explicit null makes it Dot's.
    agent_id: str | None = request.agent_id if "agent_id" in request.model_fields_set else kept.agent_id
    # Its check likewise (item 1855): left out it stays, null removes it.
    precheck: str | None = request.precheck if "precheck" in request.model_fields_set else kept.precheck
    # Its watched sources likewise (item 2138): left out they stay, an empty list removes them.
    watch: tuple[str, ...] = watch_sources(request.watch) if "watch" in request.model_fields_set else kept.watch
    # Its command likewise (item 2323): left out it stays, as a client from before it sends none, null removes it;
    # a command schedule's goal is what its command runs, whatever goal a client sends.
    command: ScheduleCommand | None = request.command if "command" in request.model_fields_set else kept.command
    # Its run choices likewise (item 3407): the phone's edit sheet sends none of these five, and saving a name there
    # must not reset them to the configured ones; a field sent as null clears it, as the web form sends.
    sent: set[str] = request.model_fields_set
    goal: str = request.goal if command is None else command_goal(command)
    return ScheduleRequest(
        name=renamed(current, request.name, request.cron is not None, SCHEDULE_NAME_CHARS),
        goal=goal,
        cron=request.cron,
        at=request.at,
        mode=request.mode,
        options=ScheduleOptions(
            model=request.model,
            effort=request.effort,
            speed=request.speed if "speed" in sent else kept.speed,
            approvals=request.approvals,
            goal_mode=request.goal_mode,
            timezone=request.timezone,
            history_runs=request.history_runs if "history_runs" in sent else kept.history_runs,
            same_chat=request.same_chat if "same_chat" in sent else kept.same_chat,
            stop_after_failures=request.stop_after_failures
            if "stop_after_failures" in sent
            else kept.stop_after_failures,
            notify=request.notify if "notify" in sent else kept.notify,
            agent_id=agent_id,
            # The form has no field for them: a taught task's skill stays with its schedule (item 666).
            skills=kept.skills,
            # Nor for where its goal came from: one a run made after reading a page stays so (the review of
            # 2026-11-01); a schedule the owner makes anew is theirs.
            from_outside=kept.from_outside,
            precheck=precheck,
            watch=watch,
            command=command,
            # The form has no field for it either (item 4366): a schedule that comes back to a plan goes on doing so,
            # unless it is given a rhythm of its own.
            toward=kept.toward if request.cron is None else None,
            # A goal the owner wrote anew is theirs; one the form sends back as it was keeps who wrote it, so that
            # saving a run's schedule for its time or its notices never makes its goal the owner's words (item
            # 2611).
            made_by_run=kept.made_by_run if goal == current.goal else None,
        ),
        written_over=request.revision,
    )


async def _change_schedule(
    store: Store, config: SchedulerConfig, zone: ZoneInfo, schedule_id: str, request: ScheduleUpdateRequest
) -> ScheduleView:
    current: ScheduleRecord = await store.get_schedule(schedule_id)
    if command_unreadable(current) and "command" not in request.model_fields_set:
        # Kept as it reads, it would be a goal's schedule whose goal names a command a model then runs (item 2323).
        raise InvalidValueError(
            "this schedule's command cannot be read: send a new command, or null to make it a goal's; "
            "it stays switched off until it is switched on",
            {"schedule_id": schedule_id},
        )
    plan: ScheduleRequest = _update_plan(current, request)
    # Left out, on or off stays as it is now, not as a form saw it when it opened (item 723).
    enabled: bool = (await store.get_schedule(schedule_id)).enabled if request.enabled is None else request.enabled
    edited: ScheduleRecord = await edit_schedule(store, config, zone, schedule_id, plan, enabled, time.time())
    return await _view_of(store, zone, edited)


async def _told(ctx: ServerContext, changed: ScheduleView) -> ScheduleView:
    """``changed``, once every open list of schedules was told to read them again."""
    await tell_schedules_changed(ctx.runtime.bus)
    return changed


async def _run_schedule_now(ctx: ServerContext, schedule_id: str) -> RunRecord:
    """Start a run of the schedule now, by hand; 409 when schedules are not running."""
    if ctx.scheduler is None:
        raise RunConflict("Schedules are not running right now, so this one cannot start", {"schedule_id": schedule_id})
    return await ctx.scheduler.fire_by_hand(schedule_id, time.time())


async def _list_firings(store: Store, schedule_id: str, query: FiringsQuery) -> list[ScheduleFiring]:
    """The schedule's last firings, newest first."""
    await store.get_schedule(schedule_id)
    return await store.schedule_firings(schedule_id, SCHEDULE_SOURCE, query.limit)


def _register_schedule_read_and_offer_routes(
    router: APIRouter, ctx: ServerContext, store: Store, config: SchedulerConfig
) -> None:
    # The zone is read at each request: it follows the Mac while Dot runs (item 3689).
    @router.get("/schedules")
    async def list_schedules(agent: str | None = None, team: str | None = None) -> list[ScheduleView]:
        """Every schedule, switched-on ones first and soonest first; ``agent`` (``dot`` for Dot's) or ``team`` asks
        for one bot's or one team's chats' alone."""
        return await _list_schedules(store, ctx.runtime.schedule_zone, agent, team)

    @router.get("/schedules/results")
    async def schedules_results(query: Annotated[UsageQuery, Query()]) -> tuple[RoutineResults, ...]:
        """What each schedule's runs of the last ``days`` local days came to beside what they cost (item 2139)."""
        return await _schedules_results(ctx, query)

    @router.get("/schedule-offers")
    async def idle_schedules() -> tuple[IdleSuggestion, ...]:
        """The schedules whose runs keep finding nothing new, with the sources offered to watch (item 2362)."""
        return await idle_suggestions(store)

    @router.post("/schedule-offers/{schedule_id}/watch")
    async def watch_idle_schedule(schedule_id: str) -> ScheduleView:
        """Take the offer of item 2362: the schedule watches the sources offered; 409 when there is no offer now."""
        return await _told(ctx, await _watch_idle_schedule(store, config, ctx.runtime.schedule_zone, schedule_id))

    @router.post("/schedule-offers/{schedule_id}/dismiss", status_code=204)
    async def dismiss_idle_schedule(schedule_id: str) -> None:
        """Dismiss the offer of item 2362 for the schedule: it is not offered again."""
        await dismiss(store, schedule_id)

    @router.get("/schedules/{schedule_id}")
    async def get_schedule(schedule_id: str) -> ScheduleView:
        """One schedule by its id."""
        return await _view_of(store, ctx.runtime.schedule_zone, await store.get_schedule(schedule_id))


def _register_schedule_change_routes(
    router: APIRouter, ctx: ServerContext, store: Store, config: SchedulerConfig
) -> None:
    @router.post("/schedules", status_code=201)
    async def add_schedule(request: ScheduleCreateRequest) -> ScheduleView:
        """Make a schedule from the form's plan, switched on unless the form says off."""
        return await _told(ctx, await _add_schedule(store, config, ctx.runtime.schedule_zone, request))

    @router.patch("/schedules/{schedule_id}")
    async def change_schedule(schedule_id: str, request: ScheduleUpdateRequest) -> ScheduleView:
        """Change a schedule from the form's plan; fields left out keep what the schedule has. 409 when the form's
        ``revision`` is not the schedule's any more."""
        return await _told(ctx, await _change_schedule(store, config, ctx.runtime.schedule_zone, schedule_id, request))

    @router.post("/schedules/{schedule_id}/enable")
    async def switch_on_schedule(schedule_id: str) -> ScheduleView:
        """Switch a schedule on."""
        record: ScheduleRecord = await enable_schedule(
            store, config, ctx.runtime.schedule_zone, schedule_id, time.time()
        )
        return await _told(ctx, await _view_of(store, ctx.runtime.schedule_zone, record))

    @router.post("/schedules/{schedule_id}/disable")
    async def switch_off_schedule(schedule_id: str) -> ScheduleView:
        """Switch a schedule off."""
        return await _told(
            ctx, await _view_of(store, ctx.runtime.schedule_zone, await disable_schedule(store, schedule_id))
        )

    @router.delete("/schedules/{schedule_id}")
    async def delete_schedule(schedule_id: str) -> ScheduleView:
        """Delete a schedule."""
        return await _told(
            ctx, await _view_of(store, ctx.runtime.schedule_zone, await remove_schedule(store, schedule_id))
        )

    @router.post("/schedules/{schedule_id}/run", status_code=201)
    async def run_schedule_now(schedule_id: str) -> RunRecord:
        """Start a run of the schedule now, by hand (item 455); its next time and switch stay as they are."""
        return await _run_schedule_now(ctx, schedule_id)

    @router.get("/schedules/{schedule_id}/firings")
    async def list_firings(schedule_id: str, query: Annotated[FiringsQuery, Query()]) -> list[ScheduleFiring]:
        """The schedule's last firings, at its time and by hand, newest first (item 455)."""
        return await _list_firings(store, schedule_id, query)


def schedules_router(ctx: ServerContext) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")
    store: Store = ctx.runtime.store
    config: SchedulerConfig = ctx.runtime.config.scheduler
    _register_schedule_read_and_offer_routes(router, ctx, store, config)
    _register_schedule_change_routes(router, ctx, store, config)
    return router
