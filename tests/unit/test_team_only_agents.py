"""An agent that exists only as a member of a team (items 2892 and 3808) is not a row of its own in the lists: a team
has it and it has no chat of its own with the owner, however the two were made. One the owner chats with, one in no
team and one taken out of its team keep their rows. The rule is `team_only_agents`, which `GET /api/agents` answers as
`team_only`; the store says which agents have a chat of their own."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import httpx
from fastapi import FastAPI

from dotagent.agent.templates import TEAMS, TEMPLATES, AgentTeam
from dotagent.server.context import ServerContext
from dotagent.server.routes_agents import agents_router
from dotagent.server.routes_teams import team_only_agents, teams_router
from dotagent.store.db import Store
from dotagent.store.models import DOT_AGENT_ID, AgentRecord, RunRecord, TeamRecord, ThreadRecord

_OWNERS: tuple[str, ...] = ("ui", "cli")


async def _agent(store: Store, name: str) -> AgentRecord:
    return await store.create_agent(name, "", "", None, None, ("web_search",), None, None)


async def _chat(store: Store, agent: AgentRecord, source: str) -> ThreadRecord:
    thread: ThreadRecord = await store.create_thread(f"{agent.name} chat", source)
    run: RunRecord = await store.create_run(
        thread.id, "Hello", "chat", "ollama:m", None, source, "medium", "standard", None, "ask", False, agent.id, None
    )
    await store.finish_run(run.id, "done", "Done.")
    await asyncio.sleep(0.002)
    return thread


async def test_an_agent_of_a_team_with_no_chat_of_its_own_is_left_out_of_the_lists(
    tmp_path: Path,
) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        editor: AgentRecord = await _agent(store, "Editor")
        writer: AgentRecord = await _agent(store, "Reply Writer")
        radar: AgentRecord = await _agent(store, "Radar")
        await _agent(store, "Solo")
        team: TeamRecord = await store.create_team("Growth", "", [editor.id, writer.id, radar.id], None)
        agents: list[AgentRecord] = await store.list_agents()
        teams: list[TeamRecord] = await store.list_teams()
        own: set[str] = await store.agents_with_own_chat(_OWNERS, False)
        assert own == set()
        assert team_only_agents(agents, teams, own) == {editor.id, writer.id, radar.id}

        # The owner chats with Reply Writer: it keeps a row of its own. A schedule's chat is no chat with the owner.
        await _chat(store, writer, "ui")
        await _chat(store, radar, "schedule")
        own = await store.agents_with_own_chat(_OWNERS, False)
        assert own == {writer.id}
        assert team_only_agents(agents, teams, own) == {editor.id, radar.id}

        # Taken out of its team, Editor stands alone again; a team that is gone leaves no one team-only.
        await store.update_team(team.id, team.name, team.purpose, [writer.id, radar.id])
        assert team_only_agents(agents, await store.list_teams(), own) == {radar.id}
        await store.delete_team(team.id)
        assert team_only_agents(agents, await store.list_teams(), own) == frozenset()
    finally:
        await store.close()


async def test_the_list_of_agents_says_team_only_for_the_bots_of_a_team_until_the_owner_chats_with_one(
    tmp_path: Path,
) -> None:
    store: Store = await Store.open(tmp_path / "dot.sqlite3", tmp_path / "screenshots")
    try:
        tools: dict[str, object] = {name: object() for template in TEMPLATES for name in template.tools}
        runtime = SimpleNamespace(
            store=store,
            registry=SimpleNamespace(tools=tools),
            config=SimpleNamespace(scheduler=SimpleNamespace(same_chat=False)),
        )
        ctx = cast(ServerContext, SimpleNamespace(runtime=runtime))
        app = FastAPI()
        app.include_router(agents_router(ctx))
        app.include_router(teams_router(ctx))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://dot.test") as http:
            alone: AgentRecord = await _agent(store, "Loner")
            team: AgentTeam = next(each for each in TEAMS if each.id == "engineering")
            used = (await http.post(f"/api/agent-teams/{team.id}/use")).json()
            made: list[str] = [record["id"] for record in used["made"]]
            assert made and used["team"]["agents"] == made

            async def team_only() -> dict[str, bool]:
                rows = (await http.get("/api/agents")).json()
                return {row["record"]["id"]: row["team_only"] for row in rows}

            listed: dict[str, bool] = await team_only()
            assert listed[alone.id] is False and listed[DOT_AGENT_ID] is False
            assert all(listed[each] for each in made)
            # The phone makes a team as the owner's pages do, one bot after another, then the team of them (3808): its
            # bots, and the one made long before, are reached inside it.
            fresh: AgentRecord = await _agent(store, "Fresh")
            assert (await team_only())[fresh.id] is False
            teamed = await http.post(
                "/api/teams", json={"name": "Mixed", "purpose": "", "agents": [alone.id, fresh.id]}
            )
            assert teamed.status_code == 201
            listed = await team_only()
            assert listed[alone.id] and listed[fresh.id]
            # The owner chats with the first bot: it has a row of its own, the others stay inside the team.
            first: AgentRecord = await store.get_agent(made[0])
            await _chat(store, first, "ui")
            listed = await team_only()
            assert listed[made[0]] is False and all(listed[each] for each in made[1:])
    finally:
        await store.close()
