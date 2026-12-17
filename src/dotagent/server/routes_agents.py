"""Routes for agents (item 86): the profiles the owner makes, each with a face, a role, its own chats and
what it learned for itself (item 94)."""

import asyncio
import time
from collections.abc import Sequence

from fastapi import APIRouter

from dotagent.agent import team_review_service
from dotagent.agent.bounds import AGENT_CORE_TOOLS
from dotagent.agent.instructions_writer import WriterQuestion, WrittenInstructions, tool_lines, write_instructions
from dotagent.agent.playbooks import PlaybookEntry, list_playbooks, release_playbooks
from dotagent.agent.team_load import LOAD_WINDOW_S, BotLoad, bot_load
from dotagent.agent.team_review import REVIEW_PERIODS, TeamReviewState
from dotagent.agent.template_catalogue import catalogue, find_any_template
from dotagent.agent.template_match import TemplateMatch, match_templates
from dotagent.agent.template_profile import (
    MOST_PROFILE_CHARS,
    BotDraft,
    CatalogueTemplate,
    draft_of_text,
    profile_address,
    readable_type,
)
from dotagent.agent.templates import (
    TEAMS,
    TEMPLATES,
    AgentFile,
    AgentTeam,
    AgentTemplate,
    agent_file,
    find_team,
    find_template,
    with_answers,
)
from dotagent.agent.welcome import WELCOME_SOURCE, welcome_goal
from dotagent.core.errors import ConfigError, DotError, InvalidValueError, RunConflict, WebError
from dotagent.core.logs import get_logger
from dotagent.core.paths import playbooks_dir
from dotagent.llm.router import ModelRef, parse_model_ref
from dotagent.llm.types import answers_single_question
from dotagent.secrets import known_secrets
from dotagent.server import REVIEW_SOURCE, UI_SOURCE
from dotagent.server.activity import start_of_today
from dotagent.server.context import ServerContext
from dotagent.server.routes_system import learned_skill_view
from dotagent.server.routes_teams import team_only_agents
from dotagent.server.views import (
    AgentDetail,
    AgentLearning,
    AgentRequest,
    AgentSummary,
    AgentUsage,
    AgentWelcomeRequest,
    AgentWork,
    BotInstructionsRequest,
    FreshChat,
    TeamMessage,
    TeamReviewSettings,
    TeamReviewView,
    TeamUse,
    TeamView,
    TemplateImport,
    TemplateMatchRequest,
    TemplateUse,
    WorkOrderAnswer,
    WorkOrderView,
)
from dotagent.store.bot_names import name_key, name_refusal
from dotagent.store.db import Store
from dotagent.store.models import (
    DOT_AGENT,
    DOT_AGENT_ID,
    FILE_IMPORT_SOURCE,
    NO_PICKS,
    OPEN_WORK_ORDERS,
    TEMPLATE_SOURCE,
    AgentLook,
    AgentRecord,
    AgentToolUse,
    BotLoadRow,
    ObjectiveRecord,
    RunRecord,
    TeamRecord,
    ThreadRecord,
    ThreadSummary,
    WorkOrderRecord,
)
from dotagent.store.provenance import MAIN_CHAT_RUNS
from dotagent.tools.registry import ACTION_GRANTS, current_tool_names
from dotagent.tools.team import MESSAGE_AGENT_TOOL, find_agent
from dotagent.web.text import decode_body
from dotagent.web.types import FetchedDocument

log = get_logger(__name__)

# The sources of the chats the owner started (item 1233): the pages' and ``dotx run``'s, an agent's welcome among them;
# a bot's main chat (item 2608) is one of these.
_HOME_SOURCES: tuple[str, ...] = MAIN_CHAT_RUNS
# How many of its newest runs an agent's page shows.
_PAGE_RUNS: int = 50
# How many work orders and objectives the Agents page lists (items 907, 908).
_WORK_ORDERS_LISTED: int = 60
# How many of the newest messages an agent sent or received its page shows.
_PAGE_MESSAGES: int = 50
# How many of its newest ended runs an agent's page reads for the tools it used (item 874), and how many must have
# ended before it names the ones none of them called: one run says little of what a role needs.
_USAGE_WINDOW: int = 20
_USAGE_ENOUGH: int = 3
# What trimming never takes away: the tools every agent's run has, and its way to its team.
_ALWAYS_KEPT: frozenset[str] = frozenset({*AGENT_CORE_TOOLS, MESSAGE_AGENT_TOOL})
# The most an import reads of a profile's file (item 2287): the longest text a profile may be, in UTF-8 at its widest.
_PROFILE_BYTES: int = MOST_PROFILE_CHARS * 4
# This view lists individual bots’ learned skills, not Dot’s shared catalogue.
_NOTHING_LEARNED: AgentLearning = AgentLearning(skills=())


def _checked(request: AgentRequest, known: frozenset[str]) -> AgentRequest:
    """A request whose tools are among the ``known`` ones, a renamed tool (item 2773) read as the tool it is now; a
    grant of one action (item 2775, ``memory_save``) is kept as it is, so that saving the agent again grants no more."""
    if request.tools is None:
        return request
    named: tuple[str, ...] = current_tool_names(request.tools)
    unknown: list[str] = sorted(set(named) - known - set(ACTION_GRANTS))
    if unknown:
        raise InvalidValueError(
            f"a bot names actions that do not exist here: {', '.join(unknown)}", {"tools": ", ".join(unknown)}
        )
    return request.model_copy(update={"tools": list(named)})


def _template_request(chosen: AgentTemplate) -> AgentRequest:
    """What a template's Use asks for: a copy of it, which the owner then changes as any agent. One of Dot's own is made
    with every tool, whatever it names (item 2242, the owner's word of 2026-11-30: the owner narrows an agent's tools on
    its page when they want to; the template's list is the tools its role leans on). One of the catalogue is
    third-party words (item 2286): it is made with the tools it names and no more, and keeps where it came from, the
    address of its file; one of Dot's own keeps ``template:<id>`` (item 2619), so a bot made from it can be counted."""
    return AgentRequest(
        name=chosen.name,
        role=chosen.role,
        instructions=chosen.instructions,
        effort=None,
        approvals=None,
        tools=list(chosen.tools) if isinstance(chosen, CatalogueTemplate) else None,
        look=chosen.look,
        refuses="\n".join(chosen.refuses),
        source=chosen.source.url if isinstance(chosen, CatalogueTemplate) else f"{TEMPLATE_SOURCE}{chosen.id}",
    )


def _cannot_message(record: AgentRecord) -> bool:
    """Whether ``record`` names its tools without ``message_agent``; one with every tool (none named) has it."""
    return bool(record.tools) and MESSAGE_AGENT_TOOL not in record.tools


def new_agent_tools(said: list[str] | None) -> tuple[str, ...]:
    """The tools a new agent may use, as an :class:`AgentRequest` said them (``said``): every tool (empty) for
    ``None``, the named ones otherwise. An empty list keeps the tools an agent has, and a new one has none to keep."""
    if said is None:
        return ()
    if not said:
        raise InvalidValueError(
            "a new agent has no actions to keep: name the actions it may use, or leave actions out for every action",
            {"tools": "[]"},
        )
    return tuple(said)


def changed_agent_tools(said: list[str] | None, saved: tuple[str, ...]) -> tuple[str, ...]:
    """The tools an agent may use after a change that said ``said`` (:class:`AgentRequest`): every tool (empty) for
    ``None``, the ones it has (``saved``) for an empty list, the named ones otherwise (the code review's Y5)."""
    if said is None:
        return ()
    return tuple(said) if said else saved


def agent_work(orders: Sequence[WorkOrderRecord]) -> AgentWork:
    """How ``orders``, the work orders an agent has, went (item 1066): accepted, on the first attempt, sent back,
    escalated, open."""
    return AgentWork(
        orders=len(orders),
        accepted=sum(order.status == "accepted" for order in orders),
        accepted_first=sum(order.status == "accepted" and order.attempts == 1 for order in orders),
        returns=sum(max(0, order.attempts - 1) for order in orders),
        escalated=sum(order.status == "escalated" for order in orders),
        # Open with the lead or the agent: one escalated is the owner's, counted as such.
        open=sum(order.status in OPEN_WORK_ORDERS and order.status != "escalated" for order in orders),
    )


def agent_usage(record: AgentRecord, use: AgentToolUse, known: frozenset[str]) -> AgentUsage:
    """What the page says of the tools ``record`` used in its newest ended runs (``use``, item 874): once enough of
    them ended, the tools it names that none called, but for the ones every agent's run has (finishing, asking) and
    ``message_agent``, its way to its team."""
    enough: bool = use.runs >= _USAGE_ENOUGH
    unused: tuple[str, ...] = (
        tuple(tool for tool in record.tools if tool not in use.calls and tool not in _ALWAYS_KEPT) if enough else ()
    )
    return AgentUsage(
        window=_USAGE_WINDOW,
        runs=use.runs,
        tokens=use.tokens,
        newest=use.newest,
        calls=use.calls,
        enough=enough,
        unused=unused,
        own=tuple(tool for tool in use.calls if tool in known and tool not in _ALWAYS_KEPT),
    )


async def dot_record(store: Store) -> AgentRecord:
    """Dot as an agent record: ``DOT_AGENT`` wearing the look the owner chose (item 102), if any."""
    return DOT_AGENT.model_copy(update={"look": await store.dot_look()})


async def team_messages(store: Store, runs: list[RunRecord]) -> list[TeamMessage]:
    """The messages behind ``runs`` (runs of the ``team`` source, each the answer of an agent to the run that sent
    it); a sender or receiver whose agent is gone shows as Dot."""
    names: dict[str, str] = {agent.id: agent.name for agent in await store.list_agents()}
    messages: list[TeamMessage] = []
    for run in runs:
        if run.parent_run_id is None:
            continue
        sender: RunRecord = await store.get_run(run.parent_run_id)
        from_id: str = DOT_AGENT_ID if sender.agent_id is None or sender.agent_id not in names else sender.agent_id
        to_id: str = DOT_AGENT_ID if run.agent_id is None or run.agent_id not in names else run.agent_id
        messages.append(
            TeamMessage(
                run_id=run.id,
                parent_run_id=run.parent_run_id,
                from_id=from_id,
                from_name=names.get(from_id, DOT_AGENT.name),
                to_id=to_id,
                to_name=names.get(to_id, DOT_AGENT.name),
                message=run.goal,
                reply=None if run.finished_at is None else run.result,
                status=run.status,
                ts=run.created_at,
                finished_at=run.finished_at,
            )
        )
    return messages


def _add_work_order_answer(router: APIRouter, ctx: ServerContext) -> None:
    """``POST /api/work-orders/{id}/answer``, the owner's answer to an escalated work order (item 3047)."""

    @router.post("/work-orders/{order_id}/answer")
    async def answer_work_order(order_id: str, body: WorkOrderAnswer) -> WorkOrderRecord:
        """The owner's answer to an escalated work order (item 3047): back to the lead's review with the owner's
        words, or dropped; 422 when it does not wait for the owner, 404 when there is no such order."""
        return await ctx.manager.desk.owner_answer(order_id, body.answer, body.drop)


def _known(ctx: ServerContext) -> frozenset[str]:
    """The tools an agent may be given now: the registry changes while the daemon runs, as an app of the owner's
    joins or leaves (item 689)."""
    return frozenset(ctx.runtime.registry.tools)


async def _team_view(store: Store) -> TeamView:
    """Today's messages between agents, oldest first."""
    return TeamView(messages=await team_messages(store, await store.team_runs(start_of_today(time.time()))))


def _tool_names(ctx: ServerContext) -> list[str]:
    """The names of the tools an agent may be given, in alphabetical order."""
    return sorted(_known(ctx))


async def _bot_loads(store: Store) -> dict[str, BotLoad]:
    """What every bot carries now, by its id (item 2067)."""
    now: float = time.time()
    rows: list[BotLoadRow] = await store.bot_load_rows(now - LOAD_WINDOW_S, now - 2 * LOAD_WINDOW_S, (REVIEW_SOURCE,))
    return {row.agent_id: bot_load(row) for row in rows}


async def _agent_summaries(ctx: ServerContext, store: Store) -> list[AgentSummary]:
    """Dot first, then the agents the owner made, oldest first, each with its newest run and the title of the chat
    that run is in: Dot's in a chat of its own (item 633), which its card said none of while the owner chatted
    with it every day; and each one's home chat, its conversation with the owner (items 1233 and 1245, Dot's
    too)."""
    latest: dict[str, RunRecord] = await store.latest_agent_runs()
    homes, own_chats = await store.agent_home_chats_and_own(_HOME_SOURCES, ctx.runtime.config.scheduler.same_chat)
    dots: RunRecord | None = await store.latest_dot_run()
    titles: dict[str, str] = await store.thread_titles(
        [run.thread_id for run in latest.values()] + ([] if dots is None else [dots.thread_id])
    )
    loads: dict[str, BotLoad] = await _bot_loads(store)
    owned: list[AgentRecord] = list(await store.list_agents())
    team_only: frozenset[str] = team_only_agents(
        owned,
        await store.list_teams(),
        own_chats,
    )
    dot: AgentSummary = AgentSummary(
        record=await dot_record(store),
        latest=dots,
        latest_title=None if dots is None else titles.get(dots.thread_id),
        home=await store.dot_home_chat(_HOME_SOURCES, ctx.runtime.config.scheduler.same_chat),
        load=loads.get(DOT_AGENT_ID),
    )
    return [dot] + [
        AgentSummary(
            record=agent,
            latest=latest.get(agent.id),
            latest_title=titles.get(latest[agent.id].thread_id) if agent.id in latest else None,
            home=homes.get(agent.id),
            load=loads.get(agent.id),
            team_only=agent.id in team_only,
        )
        for agent in owned
    ]


def _add_team_routes(router: APIRouter, ctx: ServerContext) -> None:
    """``GET /api/team``, ``GET /api/tools`` and ``GET /api/agents`` (item 3380, slice 1)."""
    store: Store = ctx.runtime.store

    @router.get("/team")
    async def team() -> TeamView:
        """Today's messages between agents, oldest first."""
        return await _team_view(store)

    @router.get("/tools")
    async def list_tools() -> list[str]:
        """The names of the tools an agent may be given, in alphabetical order."""
        return _tool_names(ctx)

    @router.get("/agents")
    async def list_agents() -> list[AgentSummary]:
        """Dot first, then the agents the owner made, oldest first, each with its newest run and the title of the chat
        that run is in: Dot's in a chat of its own (item 633), which its card said none of while the owner chatted
        with it every day; and each one's home chat, its conversation with the owner (items 1233 and 1245, Dot's
        too)."""
        return await _agent_summaries(ctx, store)


def _review_view(store: Store, reviews: set[asyncio.Task[None]], state: TeamReviewState) -> TeamReviewView:
    # Off: none is due; on and never tried, or due already (a try that failed counts as the period's): now, at
    # the scheduler's next tick.
    due: float | None = None
    if state.every != "off":
        now: float = time.time()
        due = now if state.last_at is None else max(now, state.last_at + REVIEW_PERIODS[state.every])
    return TeamReviewView(
        manager=state.manager,
        every=state.every,
        last_at=state.last_at,
        next_at=due,
        running=team_review_service.running(store) or any(not task.done() for task in reviews),
        review=state.review,
        error=state.error,
    )


async def _reviewed(ctx: ServerContext) -> None:
    """A review the owner asked for, in the background: its failure is stored as the state's error, and logged."""
    try:
        await team_review_service.review(
            ctx.runtime,
            time.time(),
            lambda: team_review_service.reviewer_of(ctx.runtime, time.time()),
        )
    except DotError as error:
        log.warning("team_review_failed", error=error.message, context=error.context)


def _add_team_review_routes(router: APIRouter, ctx: ServerContext) -> None:
    """The team-review routes (item 2068; item 3380, slice 1), owning the set of reviews under way."""
    store: Store = ctx.runtime.store
    reviews: set[asyncio.Task[None]] = set()

    @router.get("/team-review")
    async def team_review() -> TeamReviewView:
        """The manager review of the team (item 2068): its settings, the newest review and its proposals."""
        return _review_view(store, reviews, await team_review_service.load(store))

    @router.put("/team-review")
    async def set_team_review(settings: TeamReviewSettings) -> TeamReviewView:
        """Choose the bot that reviews the team and how often (``off`` until the owner turns it on)."""
        return _review_view(
            store, reviews, await team_review_service.configure(store, settings.manager, settings.every)
        )

    @router.post("/team-review/run", status_code=202)
    async def run_team_review() -> TeamReviewView:
        """Review the team now, whatever its settings say; 409 while a review is under way."""
        if team_review_service.running(store) or any(not task.done() for task in reviews):
            raise RunConflict("a review of the team is under way", {})
        task: asyncio.Task[None] = asyncio.create_task(_reviewed(ctx), name="team-review")
        reviews.add(task)
        task.add_done_callback(reviews.discard)
        return _review_view(store, reviews, await team_review_service.load(store))

    @router.post("/team-review/proposals/{proposal_id}/accept")
    async def accept_team_proposal(proposal_id: str) -> TeamReviewView:
        """Make the change a proposal of the newest review proposes, as the owner's own; 409 for one that no longer
        fits the team or was decided already, 404 for one that is not there."""
        return _review_view(
            store, reviews, await team_review_service.accept(store, ctx.manager.desk, proposal_id, time.time())
        )

    @router.post("/team-review/proposals/{proposal_id}/skip")
    async def skip_team_proposal(proposal_id: str) -> TeamReviewView:
        """Skip a proposal: nothing changes but its card."""
        return _review_view(store, reviews, await team_review_service.skip(store, proposal_id, time.time()))


async def _work_order_views(store: Store) -> list[WorkOrderView]:
    """The work orders the lead handed out (item 907): the open ones first, then the newest that were accepted or
    cancelled, each with its agent's name and the objective it serves."""
    orders: list[WorkOrderRecord] = await store.list_work_orders(None, _WORK_ORDERS_LISTED)
    names: dict[str, str] = {agent.id: agent.name for agent in await store.list_agents()}
    titles: dict[str, str] = {
        objective.id: objective.title
        for objective in await store.list_objectives(("active", "done", "dropped"), _WORK_ORDERS_LISTED)
    }
    ranked: list[WorkOrderRecord] = sorted(orders, key=lambda order: order.status not in OPEN_WORK_ORDERS)
    return [
        WorkOrderView(
            order=order,
            agent_name=names.get(order.agent_id, ""),
            objective_title=None if order.objective_id is None else titles.get(order.objective_id),
        )
        for order in ranked
    ]


def _add_work_order_routes(router: APIRouter, ctx: ServerContext) -> None:
    """``GET /api/work-orders`` and the owner's answer to an escalated one (item 3380, slice 1)."""
    store: Store = ctx.runtime.store

    @router.get("/work-orders")
    async def list_work_orders() -> list[WorkOrderView]:
        """The work orders the lead handed out (item 907): the open ones first, then the newest that were accepted or
        cancelled, each with its agent's name and the objective it serves."""
        return await _work_order_views(store)

    _add_work_order_answer(router, ctx)


async def _objective_records(store: Store) -> list[ObjectiveRecord]:
    """The owner's objectives Dot keeps (item 908): the active ones, then those done or let go, each with its
    dated lines of progress."""
    return [
        *await store.list_objectives(("active",), _WORK_ORDERS_LISTED),
        *reversed(await store.list_objectives(("done", "dropped"), _WORK_ORDERS_LISTED)),
    ]


def _add_objectives_route(router: APIRouter, ctx: ServerContext) -> None:
    """``GET /api/objectives`` (item 3380, slice 1)."""
    store: Store = ctx.runtime.store

    @router.get("/objectives")
    async def list_objectives() -> list[ObjectiveRecord]:
        """The owner's objectives Dot keeps (item 908): the active ones, then those done or let go, each with its
        dated lines of progress."""
        return await _objective_records(store)


def _add_grouped_routes(router: APIRouter, ctx: ServerContext) -> None:
    """The grouped ``agents_router`` routes, registered in their original order (items 3380 and 3388)."""
    _add_team_routes(router, ctx)
    _add_team_review_routes(router, ctx)
    _add_work_order_routes(router, ctx)
    _add_objectives_route(router, ctx)
    _add_creation_routes(router, ctx)


async def _saved_agent(store: Store, checked: AgentRequest) -> AgentRecord:
    """The agent of a request ``_checked`` passed."""
    return await store.create_agent(
        checked.name,
        checked.role,
        checked.instructions,
        checked.effort,
        checked.approvals,
        new_agent_tools(checked.tools),
        None,
        checked.look,
        checked.refuses or "",
        checked.source,
    )


async def _created_agent(ctx: ServerContext, request: AgentRequest) -> AgentRecord:
    """An agent made from ``request``, its name and tools checked first (item 3388, slice 2)."""
    store: Store = ctx.runtime.store
    # A new agent never takes the lead's name (the review of 2026-11-01) nor another bot's (item 2717); one named
    # so before is still changed.
    refusal: str | None = name_refusal(request.name, [agent.name for agent in await store.list_agents()])
    if refusal is not None:
        raise InvalidValueError(refusal, {"name": request.name})
    return await _saved_agent(store, _checked(request, _known(ctx)))


async def _written_instructions(ctx: ServerContext, request: BotInstructionsRequest) -> WrittenInstructions:
    """A new bot's instructions written from the owner's brief, nothing saved (item 3388, slice 2)."""
    known_tools: frozenset[str] = _known(ctx)
    unknown: list[str] = sorted(set(request.tools or ()) - known_tools)
    if unknown:
        raise InvalidValueError(
            f"a bot names actions that do not exist here: {', '.join(unknown)}", {"tools": ", ".join(unknown)}
        )
    ref: ModelRef = parse_model_ref(ctx.manager.main_model())
    if not answers_single_question(ref.provider):
        raise ConfigError(
            f"{ref.label} cannot write a bot's instructions: it answers only as its own agent; make another "
            "model the default in the model menu of the message box",
            {"model": ref.label},
        )
    descriptions: dict[str, str] = {
        name: tool.spec.description for name, tool in ctx.runtime.registry.tools.items() if name in known_tools
    }
    question: WriterQuestion = WriterQuestion(
        name=request.name,
        role=request.role,
        brief=request.brief,
        tools=tool_lines(descriptions, request.tools),
        language=request.language,
    )
    secrets_held: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
    return await write_instructions(ctx.runtime.router, ref, question, secrets_held)


async def _imported_template(ctx: ServerContext, request: TemplateImport) -> BotDraft:
    """A draft of a bot from a pasted or addressed profile, nothing made (item 3388, slice 2)."""
    known_now: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=False)
    if request.url.strip() == "":
        return draft_of_text(request.text, "", known_now)
    address: str = profile_address(request.url)
    try:
        document: FetchedDocument = await ctx.runtime.web.get(address, _PROFILE_BYTES)
        if document.status >= 400:
            raise InvalidValueError(
                f"the address answered HTTP {document.status}", {"url": address, "status": document.status}
            )
        if not readable_type(document.media_type):
            raise InvalidValueError(
                "the address is a web page, not a profile's file: give the address of its raw file, or paste its text",
                {"url": document.url, "media_type": document.media_type},
            )
        if document.truncated:
            raise InvalidValueError(
                "the file is too long to be a bot's profile", {"url": document.url, "limit": _PROFILE_BYTES}
            )
        text: str = decode_body(document.body, document.charset)
    except WebError as exc:
        # An address refused by the address rules, or one that could not be reached: the owner's to change.
        raise InvalidValueError(f"the address could not be read: {exc.message}", exc.context) from exc
    return draft_of_text(text, document.url, known_now)


async def _matched_templates(ctx: ServerContext, request: TemplateMatchRequest) -> TemplateMatch:
    """The ready-made bots that fit what the owner needs, nothing made (item 3388, slice 2)."""
    secrets_held: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
    return await match_templates(
        ctx.runtime.router,
        parse_model_ref(ctx.runtime.main_model.current()),
        request.need,
        request.language,
        (*TEMPLATES, *catalogue()),
        secrets_held,
    )


async def _used_template(ctx: ServerContext, template_id: str, use: TemplateUse | None) -> AgentRecord:
    """An agent made from a template, with the owner's answers in its instructions (item 3388, slice 2)."""
    chosen: AgentTemplate = find_any_template(template_id)
    request: AgentRequest = _template_request(chosen)
    if use is not None and any(answer.strip() for answer in use.answers):
        known_now: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=False)
        request = request.model_copy(update={"instructions": with_answers(chosen, use.answers, known_now)})
    return await _created_agent(ctx, request)


async def _joined_agent(store: Store, record: AgentRecord) -> AgentRecord:
    """``record`` able to message its teammates: ``message_agent`` added to the tools it names."""
    return await store.update_agent(
        record.id,
        record.name,
        record.role,
        record.instructions,
        record.effort,
        record.approvals,
        (*record.tools, MESSAGE_AGENT_TOOL),
        record.look,
    )


async def _used_team(ctx: ServerContext, team_id: str) -> TeamUse:
    """A ready team's agents made or kept, and the team the owner's (item 3388, slice 2)."""
    store: Store = ctx.runtime.store
    chosen: AgentTeam = find_team(team_id)
    agents: list[AgentRecord] = await store.list_agents()
    have_them: list[AgentRecord] = []
    to_make: list[AgentRequest] = []
    for template in (find_template(member) for member in chosen.members):
        have: AgentRecord | None = find_agent(agents, template.name)
        if have is None:
            to_make.append(_checked(_template_request(template), _known(ctx)))
        else:
            have_them.append(have)
    made: list[AgentRecord] = [await _saved_agent(store, request) for request in to_make]
    joined: list[str] = [record.name for record in have_them if _cannot_message(record)]
    kept: list[AgentRecord] = [
        await _joined_agent(store, record) if _cannot_message(record) else record for record in have_them
    ]
    by_name: dict[str, AgentRecord] = {record.name.casefold(): record for record in [*made, *kept]}
    members: list[AgentRecord] = [by_name[find_template(each).name.casefold()] for each in chosen.members]
    team: TeamRecord | None = await store.find_ready_team(chosen.id)
    if team is None:
        team = await store.create_team(chosen.name, chosen.purpose, [member.id for member in members], chosen.id)
        await store.mark_made_with_team(team.id, [record.id for record in made])
        return TeamUse(made=made, kept=kept, joined=joined, team=team, created=True, added=[])
    lacking: list[AgentRecord] = [member for member in members if member.id not in team.agents]
    if lacking:
        team = await store.update_team(
            team.id, team.name, team.purpose, [*team.agents, *(member.id for member in lacking)]
        )
    await store.mark_made_with_team(team.id, [record.id for record in made])
    return TeamUse(
        made=made, kept=kept, joined=joined, team=team, created=False, added=[member.name for member in lacking]
    )


def _add_agent_create_routes(router: APIRouter, ctx: ServerContext) -> None:
    """``POST /api/agents/instructions`` and ``POST /api/agents`` (item 3388, slice 2)."""

    @router.post("/agents/instructions")
    async def write_agent_instructions(request: BotInstructionsRequest) -> WrittenInstructions:
        """Write a new bot's instructions from its name, the owner's role line and brief and the actions it may use
        (item 2150), on the main model. Nothing is saved: the owner reads the draft, edits it and saves the bot with
        it. An action the registry does not hold is refused, as the bot's own save refuses it; so is a main model that
        answers only as its own agent."""
        return await _written_instructions(ctx, request)

    @router.post("/agents", status_code=201)
    async def create_agent(request: AgentRequest) -> AgentRecord:
        return await _created_agent(ctx, request)


def _add_agent_template_routes(router: APIRouter, ctx: ServerContext) -> None:
    """The agent-template routes (items 315, 2286-2287, 2684; item 3388, slice 2)."""

    @router.get("/agent-templates")
    async def agent_templates() -> list[AgentTemplate]:
        """The agents to start from (item 315), in the gallery's order."""
        return list(TEMPLATES)

    @router.get("/agent-templates/catalogue")
    async def template_catalogue() -> list[CatalogueTemplate]:
        """The ready-made bots of the catalogue (item 2286): templates of open collections, each with its category and
        its source, in the gallery's order; Dot's own come first, from ``/agent-templates``."""
        return list(catalogue())

    @router.post("/agent-templates/import")
    async def import_template(request: TemplateImport) -> BotDraft:
        """A draft of a bot from a profile the owner pasted or the address of one (item 2287): a ``template.yaml``, a
        profile in Markdown or plain instructions, read as the catalogue's are. Nothing is made: the owner reads the
        draft in the new bot's form, changes it and saves it, and its tools are the ones its words lean on, never every
        tool. An address is read by the web tools' client: public addresses only, every redirect checked as the first
        request, the time the web tools have and a size limit; a web page is refused (its raw file is read)."""
        return await _imported_template(ctx, request)

    @router.post("/agent-templates/match")
    async def match_need(request: TemplateMatchRequest) -> TemplateMatch:
        """The ready-made bots that fit what the owner needs (item 2684), Dot's own and the catalogue's, best first with
        why each fits, and a one-job bot for just that, its name and the questions it asks: one call of the main model,
        with no tool, the owner's sentence fenced as data and the secrets Dot holds masked from it. Nothing is made: a
        pick is used as its card's Use makes it, and the one-job bot goes through the new-bot form."""
        return await _matched_templates(ctx, request)

    @router.post("/agent-templates/{template_id}/use", status_code=201)
    async def use_template(template_id: str, use: TemplateUse | None = None) -> AgentRecord:
        """An agent made from a template, Dot's own or the catalogue's: a copy, which the owner then changes as any
        agent, with what the owner answered its questions in its instructions (item 876)."""
        return await _used_template(ctx, template_id, use)


def _add_agent_team_routes(router: APIRouter, ctx: ServerContext) -> None:
    """The agent-team routes (item 504; item 3388, slice 2)."""

    @router.get("/agent-teams")
    async def agent_teams() -> list[AgentTeam]:
        """The teams to start from (item 504), in the gallery's order."""
        return list(TEAMS)

    @router.post("/agent-teams/{team_id}/use", status_code=201)
    async def use_team(team_id: str) -> TeamUse:
        """A team's agents (item 504), each made as its template's Use makes one. A member with the name of an agent
        the owner has, read without regard to case as the team tools read it, is that agent, kept as it is but for one
        thing (item 512): one that names its tools without ``message_agent`` is given it, so that it can hand its
        teammates their parts (``joined``). The others are all checked (their tools) before any is made or given
        anything, so a team one of whose agents this home cannot make makes none; each is made with every tool (item
        2242). Past the checks they are made
        one by one, not in one transaction: a store that fails part way leaves the ones made, and two Uses at once may
        make an agent twice, as two clicks of a template's Use may.

        The team is then the owner's (item 610): a record of the agents, in the team's order, made when the owner has
        none from this ready team and found, completed with the members it lacked, when they have. The owner may
        have renamed it or taken an agent out; a Use brings the missing members back and keeps the rest as it is."""
        return await _used_team(ctx, team_id)


def _add_creation_routes(router: APIRouter, ctx: ServerContext) -> None:
    """The second group of ``agents_router`` routes, registered in their original order (item 3388, slice 2)."""
    _add_agent_create_routes(router, ctx)
    _add_agent_template_routes(router, ctx)
    _add_agent_team_routes(router, ctx)


def agents_router(ctx: ServerContext) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")
    store: Store = ctx.runtime.store

    _add_grouped_routes(router, ctx)

    @router.post("/agents/import", status_code=201)
    async def import_agent(file: AgentFile) -> AgentRecord:
        """An agent from its file (item 315): the same agent, whose tools must be at hand in this home."""
        return await _created_agent(
            ctx,
            AgentRequest(
                name=file.name,
                role=file.role,
                instructions=file.instructions,
                effort=file.effort,
                approvals=file.approvals,
                tools=list(file.tools) or None,
                look=file.look,
                refuses=file.refuses,
                source=FILE_IMPORT_SOURCE,
            ),
        )

    @router.get("/agents/{agent_id}/export")
    async def export_agent(agent_id: str) -> AgentFile:
        """An agent as a file (item 315): its name, role, instructions, bounds and face; not its memory, its
        chats or a secret."""
        if agent_id == DOT_AGENT_ID:
            raise InvalidValueError("Dot is not an agent to export", {"agent_id": agent_id})
        # A refusal, so the values filled into a page are not among the secrets it looks for (item 621); the file is
        # made with them masked.
        return agent_file(await store.get_agent(agent_id), await asyncio.to_thread(known_secrets, filled=False))

    @router.get("/agents/{agent_id}")
    async def get_agent(agent_id: str) -> AgentDetail:
        if agent_id == DOT_AGENT_ID:
            return AgentDetail(
                record=await dot_record(store),
                runs=[],
                messages=[],
                learned=_NOTHING_LEARNED,
                home=await store.dot_home_chat(_HOME_SOURCES, ctx.runtime.config.scheduler.same_chat),
                load=(await _bot_loads(store)).get(DOT_AGENT_ID),
            )
        record: AgentRecord = await store.get_agent(agent_id)
        return AgentDetail(
            record=record,
            runs=await store.agent_runs(agent_id, _PAGE_RUNS),
            messages=await team_messages(store, await store.agent_messages(agent_id, _PAGE_MESSAGES)),
            learned=await agent_learning(store, agent_id, ctx.runtime.config.agent.skill_rest_days),
            usage=agent_usage(record, await store.agent_tool_use(agent_id, _USAGE_WINDOW), _known(ctx)),
            work=agent_work(await store.agent_work_orders(agent_id)),
            home=(await store.agent_home_chats(_HOME_SOURCES, ctx.runtime.config.scheduler.same_chat, agent_id)).get(
                agent_id
            ),
            load=(await _bot_loads(store)).get(agent_id),
        )

    @router.put("/agents/{agent_id}")
    async def update_agent(agent_id: str, request: AgentRequest) -> AgentRecord:
        if agent_id == DOT_AGENT_ID:
            raise InvalidValueError("Dot is not an agent to change", {"agent_id": agent_id})
        checked: AgentRequest = _checked(request, _known(ctx))
        saved: AgentRecord = await store.get_agent(agent_id)
        # A name that is taken is refused, a bot's own name (in any case) and the name of a duplicate kept from before
        # item 2717 are not: such a bot loads and is changed as any, and is told to take another name when it renames.
        if name_key(checked.name) != name_key(saved.name):
            refusal: str | None = name_refusal(
                checked.name, [agent.name for agent in await store.list_agents() if agent.id != agent_id]
            )
            if refusal is not None:
                raise InvalidValueError(refusal, {"name": checked.name})
        return await store.update_agent(
            agent_id,
            checked.name,
            checked.role,
            checked.instructions,
            checked.effort,
            checked.approvals,
            changed_agent_tools(checked.tools, saved.tools),
            checked.look,
            checked.refuses,
        )

    @router.put("/agents/{agent_id}/look")
    async def set_look(agent_id: str, look: AgentLook) -> AgentRecord:
        """Give an agent, or Dot, a look (item 102); the record as it is now."""
        if agent_id == DOT_AGENT_ID:
            await store.set_dot_look(look)
            return await dot_record(store)
        return await store.set_agent_look(agent_id, look)

    @router.post("/agents/{agent_id}/pause")
    async def pause_agent(agent_id: str) -> AgentRecord:
        """Pause the agent (item 465): its schedules start nothing by themselves until it is resumed. What the owner
        sends it, Run now of its schedules and the messages of other agents still reach it."""
        if agent_id == DOT_AGENT_ID:
            raise InvalidValueError(
                "Dot is not an agent to pause; switch its schedules off instead", {"agent_id": agent_id}
            )
        return await store.set_agent_paused(agent_id, time.time())

    @router.post("/agents/{agent_id}/resume")
    async def resume_agent(agent_id: str) -> AgentRecord:
        """Let a paused agent's schedules fire again (item 465)."""
        if agent_id == DOT_AGENT_ID:
            raise InvalidValueError("Dot is not an agent to resume", {"agent_id": agent_id})
        return await store.set_agent_paused(agent_id, None)

    @router.post("/agents/{agent_id}/hide")
    async def hide_agent(agent_id: str) -> AgentRecord:
        """Hide the agent from the lists (item 2465): its row moves under Hidden. Its schedules, watchers and runs go
        on, and its asks still reach the owner; Dot is always in sight."""
        if agent_id == DOT_AGENT_ID:
            raise InvalidValueError("Dot is not an agent to hide", {"agent_id": agent_id})
        return await store.set_agent_hidden(agent_id, time.time())

    @router.post("/agents/{agent_id}/unhide")
    async def unhide_agent(agent_id: str) -> AgentRecord:
        """Bring a hidden agent back into the lists (item 2465)."""
        if agent_id == DOT_AGENT_ID:
            raise InvalidValueError("Dot is not an agent to bring back", {"agent_id": agent_id})
        return await store.set_agent_hidden(agent_id, None)

    @router.post("/agents/{agent_id}/fresh")
    async def start_fresh(agent_id: str) -> FreshChat:
        """Start fresh with a bot, Dot (its id ``dot``) or an agent (item 2608): its main chat is the one it opens on
        and the owner's messages to it go on in, and Start fresh moves that pointer only. The chat it leaves keeps its
        runs, its words and their marks, and stays in the lists, the search and its link; the bot opens on an empty
        chat, and the owner's next message to it starts its new main chat."""
        same_chat: bool = ctx.runtime.config.scheduler.same_chat
        left: ThreadSummary | None
        if agent_id == DOT_AGENT_ID:
            left = await store.dot_home_chat(_HOME_SOURCES, same_chat)
        else:
            await store.get_agent(agent_id)
            left = (await store.agent_home_chats(_HOME_SOURCES, same_chat, agent_id)).get(agent_id)
        await store.start_fresh(agent_id, None if left is None else left.id)
        log.info("main_chat_fresh", agent_id=agent_id, left=None if left is None else left.id)
        return FreshChat(agent_id=agent_id, left=None if left is None else left.id)

    @router.post("/agents/{agent_id}/welcome", status_code=201)
    async def welcome_agent(agent_id: str, request: AgentWelcomeRequest) -> RunRecord:
        """Start the first meeting of an agent the owner has just made (item 993): its first message, on the main model
        with a goal that asks for no tool (item 1962), says who it is and what it does and asks the one question that
        starts it, in their language. An agent that has had a chat already has met them (409), and Dot, who is no agent
        of theirs, has no such meeting."""
        if agent_id == DOT_AGENT_ID:
            raise InvalidValueError("Dot is no agent the owner made: it has no first meeting", {"agent_id": agent_id})
        agent: AgentRecord = await store.get_agent(agent_id)
        if await store.agent_runs(agent_id, 1):
            raise RunConflict("the agent has met you already: it has a chat", {"agent_id": agent_id})
        # The chat is named after the agent, not after Dot's words for the meeting (the pre-push review).
        # A chat made for a meeting that did not start goes, as a watcher's does: none is left empty in the list.
        thread: ThreadRecord = await store.create_thread(agent.name, UI_SOURCE, None)
        try:
            # The agent's own reasoning level was chosen for the model its runs use, not the main model of the meeting.
            return await ctx.manager.start_for_agent(
                agent.model_copy(update={"effort": None}),
                welcome_goal(agent, request.language),
                "chat",
                # One answer on the main model (item 1962): the owner waits at the chat for it.
                ctx.runtime.main_model.current(),
                thread.id,
                WELCOME_SOURCE,
                None,
                "standard",
                None,
                None,
                None,
                (),
                NO_PICKS,
            )
        except DotError:
            await store.delete_threads([thread.id])
            raise

    @router.delete("/agents/{agent_id}", status_code=204)
    async def delete_agent(agent_id: str) -> None:
        if agent_id == DOT_AGENT_ID:
            raise InvalidValueError("Dot is not an agent to delete", {"agent_id": agent_id})
        # A run of the bot at work would go on as Dot's own once the delete cleared its agent (item 2717): the owner
        # stops it first.
        working: list[RunRecord] = [run for run in await store.working_runs() if run.agent_id == agent_id]
        if working:
            raise RunConflict(
                "this agent has a run at work: stop it first, then delete the agent",
                {"agent_id": agent_id, "run_id": working[0].id},
            )
        await store.delete_agent(agent_id)
        await asyncio.to_thread(release_playbooks, playbooks_dir(), agent_id)

    return router


async def agent_learning(store: Store, agent_id: str, rest_days: int) -> AgentLearning:
    """What the agent kept (item 94): its skills, which rest when no run read them for ``rest_days`` days (item
    585)."""
    entries: tuple[PlaybookEntry, ...] = await asyncio.to_thread(list_playbooks, playbooks_dir())
    return AgentLearning(
        skills=tuple(
            learned_skill_view(entry, time.time(), rest_days) for entry in entries if entry.meta.agent_id == agent_id
        ),
    )
