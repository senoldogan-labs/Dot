"""A team of templates (item 315): it makes the agents the owner lacks and keeps those they have."""

import asyncio
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.agent.templates import TEAMS, TEMPLATES, AgentTeam
from dotagent.config import load_default_config
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "MARKER-agent-templates-token"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _daemon(
    login_env: dict[str, str], turns: Sequence[ScriptedTurn], *, desktop: bool = True
) -> AsyncIterator[tuple[Runtime, str]]:
    """The daemon in the home of the environment, served at the address it yields, its models answering ``turns`` in
    order. ``desktop`` says whether the Mac's own tools are registered, which ``[desktop] enabled`` in the configuration
    turns off; the eval configuration leaves them off (425)."""
    config = eval_config(load_default_config())
    config = config.model_copy(update={"desktop": config.desktop.model_copy(update={"enabled": desktop})})
    runtime: Runtime = await open_runtime(config, login_env)
    try:
        await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, turns))
        manager: RunManager = RunManager(runtime)
        stopping: asyncio.Event = asyncio.Event()
        listener = bind_listener("127.0.0.1", 0)
        port: int = listener.getsockname()[1]
        context: ServerContext = ServerContext(
            runtime=runtime,
            manager=manager,
            scheduler=None,
            token=TOKEN,
            host="127.0.0.1",
            port=port,
            started_at=time.time(),
            stopping=stopping,
        )
        server: DotServer = DotServer(serving_config(create_app(context)), stopping)
        serving: asyncio.Task[None] = asyncio.create_task(server.serve(sockets=[listener]))
        while not server.started:
            assert not serving.done(), "the server stopped while starting"
            await asyncio.sleep(0.05)
        try:
            yield runtime, f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            stopping.set()
            await serving
            await manager.shutdown()
    finally:
        await close_runtime(runtime)


async def test_a_team_makes_the_agents_the_owner_lacks_and_keeps_those_the_owner_has(login_env: dict[str, str]) -> None:
    """Item 504: Use team makes the agents of the team's templates, each as its template's Use makes one; an agent of
    the owner's with a member's name, in another case, is kept as it is, but for message_agent, which one that names
    its tools is given (item 512); used again, the team makes none and gives nothing; a team that is not there is a
    404. Each agent made has every tool (item 2242), so no template's list can stop a team."""
    team: AgentTeam = next(each for each in TEAMS if each.id == "engineering")
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _daemon(login_env, ()) as (_runtime, address),
            httpx.AsyncClient(base_url=address, headers={"Authorization": f"Bearer {TOKEN}"}) as http,
        ):
            listed: list[JsonObject] = (await http.get("/api/agent-teams")).raise_for_status().json()
            assert [each["id"] for each in listed] == [each.id for each in TEAMS]
            mine: JsonObject = (
                (
                    await http.post(
                        "/api/agents",
                        json={
                            "name": "REVIEWER",
                            "role": "Mine",
                            "instructions": "",
                            "effort": None,
                            "approvals": None,
                        },
                    )
                )
                .raise_for_status()
                .json()
            )
            bounded: JsonObject = (
                (
                    await http.post(
                        "/api/agents",
                        json={
                            "name": "bug reproduction",
                            "role": "Mine too",
                            "instructions": "",
                            "effort": None,
                            "approvals": None,
                            "tools": ["shell"],
                        },
                    )
                )
                .raise_for_status()
                .json()
            )
            used = await http.post(f"/api/agent-teams/{team.id}/use")
            assert used.status_code == 201, used.text
            body: JsonObject = used.json()
            made: list[JsonObject] = body["made"]
            assert [record["name"] for record in made] == ["Release QA"]
            assert [record["id"] for record in body["kept"]] == [bounded["id"], mine["id"]]
            # The agent that named its tools can hand its teammates their parts now; the one with every tool had it.
            assert body["joined"] == ["bug reproduction"]
            assert [record["tools"] for record in body["kept"]] == [["shell", "message_agent"], []]
            stored: JsonObject = (await http.get(f"/api/agents/{bounded['id']}")).raise_for_status().json()
            assert (stored["record"]["role"], stored["record"]["tools"]) == ("Mine too", ["shell", "message_agent"])
            for record in made:
                template = next(each for each in TEMPLATES if each.name == record["name"])
                assert (record["role"], record["instructions"], tuple(record["tools"])) == (
                    template.role,
                    template.instructions,
                    (),
                )
                assert record["look"] == template.look.model_dump(mode="json")
            again: JsonObject = (await http.post(f"/api/agent-teams/{team.id}/use")).raise_for_status().json()
            assert (again["made"], again["joined"]) == ([], [])
            assert [record["id"] for record in again["kept"]] == [bounded["id"], mine["id"], made[0]["id"]]
            assert (await http.post("/api/agent-teams/no-such-team/use")).status_code == 404
