"""The writer of a new bot's instructions (items 2149 and 2150) through the API: the request carries the bot's name, the
owner's brief, the actions it may use and the owner's language; a draft the skill lint finds lacking is sent back once;
the bot is saved with the text the owner edited; the default model writes it, and a model that answers only as its
own agent cannot be the default. The tokens of a draft for a bot with
every action are measured and held under a budget. No network and no model service: the scripted model answers."""

import asyncio
import time
import tomllib
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.context_parts import tokens_of
from dotagent.agent.instructions_writer import WRITER_PROMPT_VERSION
from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.core.paths import config_path
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "bot-writer-token"
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_WRITER: str = f"{_PROVIDER}:writer-model"
# What a draft for a bot with every action may send, in Dot's estimate (measured at 4,762 on 2026-11-28 with the
# registry of a fresh home, 125 actions: the system prompt is about 530 tokens, the action lines the rest).
_DRAFT_BUDGET_TOKENS: int = 5500
_GOOD: str = (
    "## Role and goal\nYou are Inbox Scout. You keep the owner's inbox answered.\n\n"
    "## Scope\n- Read new mail.\n- Never send mail yourself.\n\n"
    "## Actions\n- read_file: to read saved notes.\n\n"
    "## Way of working\n1. Read the new mail. Check: every new mail is listed.\n"
    "2. Sort what needs an answer. Verify: each one has a reason.\n\n"
    "## Reporting\n- A short list in English.\n\n"
    "## When to ask the owner\n- Before sending anything in their name.\n\n"
    "## When something fails\n| Failure | Fix |\n|---|---|\n| The inbox does not open | Report the error and stop |\n"
)
# A draft with no check on its steps and no table of failures, which the lint sends back.
_LACKING: str = "## Role and goal\nYou are Inbox Scout.\n\n## Way of working\n1. Read the mail.\n2. Sort it.\n"


class _Recorder:
    """The scripted model, keeping every request it is sent."""

    def __init__(self) -> None:
        self.script: ScriptedProvider = ScriptedProvider(_PROVIDER, [])
        self.requests: list[ChatRequest] = []

    @property
    def name(self) -> str:
        return _PROVIDER

    def answer(self, *texts: str) -> None:
        self.script = ScriptedProvider(_PROVIDER, [ScriptedTurn(text=text, calls=()) for text in texts])
        self.requests.clear()

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.requests.append(request)
        return await self.script.complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return await self.script.model_info(model)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return await self.script.list_models()

    async def aclose(self) -> None:
        return None


MODEL: _Recorder = _Recorder()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n[memory]\nembed_enabled = false\n',
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(_PROVIDER, MODEL)
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def client(runtime: Runtime) -> AsyncIterator[httpx.AsyncClient]:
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
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=30.0
        ) as http:
            yield http
    finally:
        server.should_exit = True
        stopping.set()
        await serving
        await manager.shutdown()


def _texts(request: ChatRequest) -> tuple[str, str]:
    system: str = next(message.content for message in request.messages if message.role == "system")
    user: str = next(message.content for message in request.messages if message.role == "user")
    return system, user


def _draft_body(tools: list[str] | None) -> dict[str, object]:
    return {
        "name": "Inbox Scout",
        "role": "",
        "brief": "Watch my inbox each morning and tell me what needs an answer",
        "tools": tools,
        "language": "Turkish",
    }


async def test_the_draft_carries_the_name_the_brief_the_actions_and_the_language_and_the_bot_keeps_the_edit(
    client: httpx.AsyncClient,
) -> None:
    MODEL.answer(_GOOD)
    drafted: httpx.Response = await client.post("/api/agents/instructions", json=_draft_body(["read_file", "shell"]))
    assert drafted.status_code == 200, drafted.text
    draft = drafted.json()
    assert draft["instructions"] == _GOOD.strip()
    assert draft["model"] == SCRIPTED_MODEL
    assert draft["prompt_version"] == WRITER_PROMPT_VERSION
    assert draft["problems"] == []
    assert draft["calls"] == 1
    assert draft["input_tokens"] > 0 and draft["output_tokens"] > 0
    assert len(MODEL.requests) == 1
    request: ChatRequest = MODEL.requests[0]
    assert request.tools == (), "the writer is one question with no action of its own"
    system, user = _texts(request)
    assert "Turkish" in system
    assert "Inbox Scout" in user
    assert "Watch my inbox each morning" in user
    assert "- read_file:" in user and "- shell:" in user
    assert "- write_file:" not in user, "an action the bot does not have is not shown"

    edited: str = f"{draft['instructions']}\n\n## Owner's note\n- Only work mail."
    saved: httpx.Response = await client.post(
        "/api/agents",
        json={
            "name": "Inbox Scout",
            "role": "Watch my inbox",
            "instructions": edited,
            "effort": None,
            "approvals": None,
            "tools": ["read_file", "shell"],
        },
    )
    assert saved.status_code == 201, saved.text
    detail: httpx.Response = await client.get(f"/api/agents/{saved.json()['id']}")
    assert detail.json()["record"]["instructions"] == edited


async def test_a_lacking_draft_is_sent_back_once_with_what_it_lacks(client: httpx.AsyncClient) -> None:
    MODEL.answer(_LACKING, _LACKING)
    drafted: httpx.Response = await client.post("/api/agents/instructions", json=_draft_body(["read_file"]))
    assert drafted.status_code == 200, drafted.text
    draft = drafted.json()
    assert draft["calls"] == 2
    assert "it has no table of failures and their fixes" in draft["problems"]
    _, second = _texts(MODEL.requests[1])
    assert "step 1 says no check of its own" in second
    assert _LACKING.strip() in second


async def test_an_action_that_does_not_exist_is_refused_and_nothing_is_asked(client: httpx.AsyncClient) -> None:
    MODEL.answer()
    refused: httpx.Response = await client.post("/api/agents/instructions", json=_draft_body(["no_such_action"]))
    assert refused.status_code == 422, refused.text
    assert MODEL.requests == []


async def test_a_draft_for_a_bot_with_every_action_stays_within_its_budget(client: httpx.AsyncClient) -> None:
    MODEL.answer(_GOOD)
    drafted: httpx.Response = await client.post("/api/agents/instructions", json=_draft_body(None))
    assert drafted.status_code == 200, drafted.text
    system, user = _texts(MODEL.requests[0])
    tokens: int = tokens_of(len(system) + len(user))
    assert tokens <= _DRAFT_BUDGET_TOKENS, f"a draft with every action sends {tokens} tokens"
    print(f"draft with every action: {tokens} tokens, {user.count(chr(10) + '- ')} action lines")


async def test_the_writer_is_the_default_model_and_the_next_draft_goes_to_the_one_made_the_default(
    client: httpx.AsyncClient,
) -> None:
    """Item 2725: the writer has no model of its own; it asks the default model, so a draft goes to the model the owner
    made the default, and a model that answers only as its own agent cannot be the default."""
    MODEL.answer(_GOOD)
    first: httpx.Response = await client.post("/api/agents/instructions", json=_draft_body(["read_file"]))
    assert first.json()["model"] == SCRIPTED_MODEL
    refused: httpx.Response = await client.post("/api/models/main", json={"model": "opencode:big-pickle"})
    assert refused.status_code == 422, refused.text
    chosen: httpx.Response = await client.post("/api/models/main", json={"model": _WRITER})
    assert chosen.status_code == 200, chosen.text
    try:
        kept = tomllib.loads(config_path().read_text(encoding="utf-8"))
        assert kept["models"]["main"] == _WRITER
        MODEL.answer(_GOOD)
        drafted: httpx.Response = await client.post("/api/agents/instructions", json=_draft_body(["read_file"]))
        assert drafted.json()["model"] == _WRITER
        assert MODEL.requests[0].model == parse_model_ref(_WRITER).model
    finally:
        back: httpx.Response = await client.post("/api/models/main", json={"model": SCRIPTED_MODEL})
        assert back.status_code == 200, back.text
