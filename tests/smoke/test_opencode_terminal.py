"""Item 3637: drive the daemon's free-model route with the recorded tool/answer stream. Only the model
service is a stand-in. Read the resulting run, chat and timeline from the real throwaway store."""

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from test_queue import TOKEN, _served

from dotagent.evals.scripted import ScriptedProvider
from dotagent.opencode.server import FreeModel, OpenCodeServer

TAPE = Path(__file__).parents[1] / "fixtures" / "opencode_events.jsonl"
SESSION = "ses_ec014f256ffeJqrkLkfivVnEKB"
ANSWER = "It printed 3 entries (alpha.txt, beta.txt, gamma.md)."


class _Tape(httpx.AsyncByteStream):
    """The recorded service cannot reply to a prompt or approve a tool before the corresponding request."""

    def __init__(self, replay: bool, legacy_idle: bool) -> None:
        self.replay = replay
        self.legacy_idle = legacy_idle
        self.prompted = asyncio.Event()
        self.answered = asyncio.Event()

    async def __aiter__(self) -> AsyncIterator[bytes]:
        await self.prompted.wait()
        for line in TAPE.read_text(encoding="utf-8").splitlines():
            event = json.loads(line)
            if event["type"] == "permission.replied":
                await self.answered.wait()
            if event["type"] == "session.idle" and not self.legacy_idle:
                continue
            part = event["properties"].get("part", {})
            repeats = 8 if self.replay and part.get("type") == "step-finish" and part.get("reason") == "stop" else 1
            for _ in range(repeats):
                yield f"data: {line}\n\n".encode()
        # EOF stands for a server going away after it confirmed there was no more work.


@pytest.mark.asyncio
@pytest.mark.parametrize(("replay", "legacy_idle"), [(True, True), (False, False), (True, False)])
async def test_one_final_and_one_finished_run(replay: bool, legacy_idle: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    tape = _Tape(replay, legacy_idle)
    prompts: list[str] = []

    def serve(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/event":
            return httpx.Response(200, stream=tape)
        if path.startswith("/permission/") and path.endswith("/reply"):
            tape.answered.set()
        if path.endswith("/prompt_async"):
            prompts.append(json.loads(request.content)["model"]["modelID"])
            tape.prompted.set()
        if path == "/mcp":
            return httpx.Response(200, json={json.loads(request.content)["name"]: {"status": "connected"}})
        return httpx.Response(200, json={"id": SESSION})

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
            assert [m.content for m in history if m.role == "assistant"] == [ANSWER]
            assert prompts == ["big-pickle"]
            assert (run.input_tokens, run.output_tokens) == (8084 + 8149, 49 + 21)
            assert len(await runtime.store.events_of_kind(run.id, "run_finished", 10)) == 1
