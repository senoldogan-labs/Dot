"""Routes for the owner's teams (item 610): agents put together under a name and a purpose. A chat with a team works as
the team: Dot leads its agents, hands each its part with ``message_agent`` and puts their answers together. A team is a
record, and nothing it names goes with it: removing a team keeps its agents and its chats. A team has one main chat, as
a bot has (item 2650): it opens on it, and Start fresh leaves it for an empty one."""

import time
from collections.abc import Collection, Mapping, Sequence

from fastapi import APIRouter

from dotagent.core.logs import get_logger
from dotagent.server.context import ServerContext
from dotagent.server.views import TeamDetail, TeamFreshChat, TeamRequest, TeamSummary
from dotagent.store.db import Store
from dotagent.store.models import AgentRecord, TeamRecord, ThreadSummary
from dotagent.store.provenance import MAIN_CHAT_RUNS

log = get_logger(__name__)

# How many of a team's newest chats its page lists.
_PAGE_CHATS: int = 100
# How many of a team's chats are read to find the one that was busy last, for its card: the list puts a pinned chat
# first, whatever its age.
_CARD_CHATS: int = 20


def members_of(team: TeamRecord, agents: Mapping[str, AgentRecord]) -> list[AgentRecord]:
    """The agents of ``team`` as they are now (``agents``, by id), in its order. One that is gone is left out: the
    store takes a deleted agent out of its teams, and the page never names one that is not there."""
    return [agents[each] for each in team.agents if each in agents]


def team_only_agents(
    agents: Sequence[AgentRecord], teams: Sequence[TeamRecord], with_own_chat: Collection[str]
) -> frozenset[str]:
    """The ids of the agents that exist only as members of a team (items 2892 and 3808), which the lists leave out as
    rows of their own: a team has it, and it has no chat of its own with the owner (``with_own_chat``). It is read from
    what stands now, never from how the agent was made: the owner makes a team from the phone, on a page, by a ready
    team or by asking Dot, and one that joined later is reached inside its team just the same. An agent with a chat of
    its own keeps its row, and one taken out of its last team gets it back."""
    members: frozenset[str] = frozenset(member for team in teams for member in team.agents)
    return frozenset(agent.id for agent in agents if agent.id in members and agent.id not in with_own_chat)


async def agents_by_id(store: Store) -> dict[str, AgentRecord]:
    return {agent.id: agent for agent in await store.list_agents()}


def teams_router(ctx: ServerContext) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")
    store: Store = ctx.runtime.store

    async def chats(team: TeamRecord, limit: int) -> Sequence[ThreadSummary]:
        return await store.list_thread_summaries(limit, ctx.runtime.config.scheduler.same_chat, team.id)

    async def homes() -> dict[str, ThreadSummary]:
        return await store.team_main_chats(MAIN_CHAT_RUNS, ctx.runtime.config.scheduler.same_chat)

    @router.get("/teams")
    async def list_teams() -> list[TeamSummary]:
        """The owner's teams, oldest first, each with its agents as they are now, its newest chat and its main chat."""
        agents: dict[str, AgentRecord] = await agents_by_id(store)
        teams: list[TeamRecord] = await store.list_teams()
        # No team, no main chat to find: the reading ranks every chat of the store (item 3045).
        main: dict[str, ThreadSummary] = await homes() if teams else {}
        return [
            TeamSummary(
                record=team,
                members=members_of(team, agents),
                latest=max(await chats(team, _CARD_CHATS), key=lambda chat: chat.updated_at, default=None),
                home=main.get(team.id),
            )
            for team in teams
        ]

    @router.post("/teams", status_code=201)
    async def create_team(request: TeamRequest) -> TeamRecord:
        """A team of agents the owner has (422 for an id that is no agent of theirs, or named twice)."""
        return await store.create_team(request.name, request.purpose, request.agents, None)

    @router.get("/teams/{team_id}")
    async def get_team(team_id: str) -> TeamDetail:
        team: TeamRecord = await store.get_team(team_id)
        return TeamDetail(
            record=team,
            members=members_of(team, await agents_by_id(store)),
            chats=list(await chats(team, _PAGE_CHATS)),
            chat_ids=await store.team_chat_ids(team_id),
            home=(await homes()).get(team.id),
        )

    @router.post("/teams/{team_id}/fresh")
    async def start_fresh(team_id: str) -> TeamFreshChat:
        """Start fresh with a team (item 2650), as with a bot (``POST /api/agents/{id}/fresh``): its main chat is the
        one it opens on and the owner's messages to it go on in, and Start fresh moves that pointer only. The chat it
        leaves keeps everything it holds and stays in the lists, the search and its link; the team opens on an empty
        chat, and the owner's next message to it starts its new main chat."""
        await store.get_team(team_id)
        left: ThreadSummary | None = (await homes()).get(team_id)
        await store.start_fresh_team(team_id, None if left is None else left.id)
        log.info("team_main_chat_fresh", team_id=team_id, left=None if left is None else left.id)
        return TeamFreshChat(team_id=team_id, left=None if left is None else left.id)

    @router.put("/teams/{team_id}")
    async def update_team(team_id: str, request: TeamRequest) -> TeamRecord:
        """Rename a team, say again what it is for, and name its agents anew (the agents the owner has, in the order
        the pages show them). Its chats stay with it; an agent it no longer names stays the owner's."""
        return await store.update_team(team_id, request.name, request.purpose, request.agents)

    @router.delete("/teams/{team_id}", status_code=204)
    async def delete_team(team_id: str) -> None:
        """Remove the team and nothing else: its agents stay the owner's, and its chats stay, as Dot's."""
        await store.delete_team(team_id)

    return router


def team_hiding_router(ctx: ServerContext) -> APIRouter:
    """Hiding a team from the lists and bringing it back (item 2880), as a bot is."""
    router: APIRouter = APIRouter(prefix="/api")
    store: Store = ctx.runtime.store

    @router.post("/teams/{team_id}/hide")
    async def hide_team(team_id: str) -> TeamRecord:
        """Hide the team from the lists (item 2880), as a bot is: its row moves under Hidden. Its chats and runs go on
        and its asks still reach the owner (a chat that waits keeps the row in sight)."""
        return await store.set_team_hidden(team_id, time.time())

    @router.post("/teams/{team_id}/unhide")
    async def unhide_team(team_id: str) -> TeamRecord:
        """Bring a hidden team back into the lists (item 2880)."""
        return await store.set_team_hidden(team_id, None)

    return router
