"""The outbox's active lead and unrelated queued message, without a browser or native tools."""

import asyncio

import httpx
import pytest
from dock_scenario import QUEUED, read_login, scene


@pytest.mark.asyncio
async def test_an_accepted_steer_leaves_the_outbox_lead_and_unrelated_queue_intact() -> None:
    async with scene(await read_login(), "outbox") as working:
        waiting = working.outbox_lead_waiting
        assert waiting is not None
        thread_id = working.run.thread_id
        store = working.runtime.store
        words = "Then check the build log too."
        before = await store.list_queued(thread_id)
        assert [message.text for message in before] == [QUEUED]

        async with httpx.AsyncClient(
            base_url=working.address, headers={"Authorization": f"Bearer {working.token}"}
        ) as client:
            response = await client.post(f"/api/threads/{thread_id}/queue", json={"text": words, "steer": True})
        assert response.status_code == 201 and response.json()["steered_run_id"] == working.run.id

        # A second lead request either stays pending as intended, or exhausts the fixture and starts the old row.
        async with asyncio.timeout(15):
            while not waiting.is_set():
                if any(run.goal == QUEUED for run in await store.list_runs(20, thread_id)):
                    break
                await asyncio.sleep(0.05)
        assert await store.owners_steers(thread_id) == [words]
        assert [message.id for message in await store.list_queued(thread_id)] == [message.id for message in before]
        assert waiting.is_set() and (await store.get_run(working.run.id)).status == "running"
