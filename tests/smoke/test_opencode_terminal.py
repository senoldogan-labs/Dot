"""Item 3637: drive the daemon's free-model route with the recorded tool/answer stream. Only the model
service is a stand-in. Read the resulting run, chat and timeline from the real throwaway store."""

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from test_queue import TOKEN, _served

from dotagent.core.types import JsonObject
from dotagent.evals.scripted import ScriptedProvider
from dotagent.opencode.server import FreeModel, OpenCodeServer

# Recorded from OpenCode 2.6.4 with a stand-in model (item 3824).
TAPE = Path(__file__).parents[1] / "fixtures" / "opencode_events.jsonl"
SESSION = "ses_d63f79f86ffebMDDdSrzCf0yy0"
PROMPT = "msg_29c086137001eMzJPL4fBnnHBT"
ANSWER = "All done."


class _Tape(httpx.AsyncByteStream):
    """The recorded service cannot reply to a prompt or approve a tool before the corresponding request."""

    def __init__(self, replay: bool) -> None:
        self.replay = replay
        self.prompted = asyncio.Event()
        self.answered = asyncio.Event()

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield b'data: {"type": "server.connected", "data": {}}\n\n'
        await self.prompted.wait()
        for line in TAPE.read_text(encoding="utf-8").splitlines():
            event = json.loads(line)
            if event["type"] == "permission.replied":
                await self.answered.wait()
            repeats = 8 if self.replay and event["type"] == "session.step.ended" else 1
            for _ in range(repeats):
                yield f"data: {line}\n\n".encode()
        # EOF stands for a server going away after it confirmed there was no more work.


@pytest.mark.asyncio
@pytest.mark.parametrize("replay", [True, False])
async def test_one_final_and_one_finished_run(replay: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    tape = _Tape(replay)
    prompts: list[str] = []
    chosen: list[str] = []
    tools: list[str] = []
    listed: JsonObject = {
        "providerID": "opencode",
        "id": "big-pickle",
        "name": "Big Pickle",
        "cost": [{"input": 0, "output": 0}],
        "capabilities": {"input": ["text"], "tools": True},
    }

    def serve(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/event":
            return httpx.Response(200, stream=tape)
        if path == "/api/model":
            return httpx.Response(200, json={"data": [listed]})
        if path == f"/api/session/{SESSION}/model":
            chosen.append(json.loads(request.content)["model"]["id"])
        if path.endswith("/reply"):
            assert json.loads(request.content) == {"decision": "once"}
            tape.answered.set()
        if path == f"/api/session/{SESSION}/prompt":
            prompts.append(json.loads(request.content)["text"])
            tape.prompted.set()
            return httpx.Response(200, json={"data": {"id": PROMPT}})
        if path.startswith("/api/experimental/mcp/") and request.method == "PUT":
            tools.append(path.rsplit("/", 1)[1])
        if path == "/api/mcp":
            return httpx.Response(200, json={"data": [{"name": tools[-1], "status": {"status": "connected"}}]})
        if path == "/api/session":
            return httpx.Response(200, json={"data": {"id": SESSION}})
        return httpx.Response(200, json={"data": []})

    async def catalog(self: OpenCodeServer) -> tuple[FreeModel, ...]:
        return (FreeModel(id="big-pickle", name="Big Pickle", vision=False, tools=True, thinking=False, efforts=()),)

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve), base_url="http://fixture") as service:

        async def client_for(self: OpenCodeServer) -> httpx.AsyncClient:
            return service

        monkeypatch.setattr(OpenCodeServer, "_client", client_for)
        monkeypatch.setattr(OpenCodeServer, "list_free_models", catalog)
        async with _served({}, ScriptedProvider("ollama", [])) as (runtime, manager, address):
            async with httpx.AsyncClient(
                base_url=address, trust_env=False, headers={"Authorization": f"Bearer {TOKEN}"}
            ) as client:
                body = {"goal": "Count the entries.", "mode": "task", "model": "opencode:big-pickle"}
                response = await client.post("/api/runs", json={**body, "approvals": "yolo", "goal_mode": False})
                assert response.status_code == 201, response.text
                async with asyncio.timeout(20):
                    run = await manager.wait(response.json()["id"])
            timeline = await runtime.store.events_of_kind(run.id, "assistant", 20)
            closing = [event for event in timeline if event.data.get("text") == ANSWER]
            history = await runtime.store.load_messages(run.thread_id, 0)
            assert (run.status, run.result, len(closing), run.steps) == ("done", ANSWER, 1, 2)
            # The answer once, beside the one call the agent made, which the chat keeps with its result (item 4061).
            assert [m.content for m in history if m.role == "assistant" and not m.tool_calls] == [ANSWER]
            assert [m.role for m in history if m.tool_calls or m.role == "tool"] == ["assistant", "tool"]
            assert chosen == ["big-pickle"]
            assert len(prompts) == 1 and "Count the entries." in prompts[0]
            # Two recorded steps, each 7 tokens in beside 4 read from the cache, and 7 out.
            assert (run.input_tokens, run.output_tokens) == (22, 14)
            assert len(await runtime.store.events_of_kind(run.id, "run_finished", 10)) == 1
