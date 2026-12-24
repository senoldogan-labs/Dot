"""The run page's context window (item 4077): the window the loop uses for the run's model."""

from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import pytest

from dotagent.config import CONTEXT_TOKENS, AppConfig, load_default_config
from dotagent.server.context import ServerContext
from dotagent.server.routes_runs import run_detail
from dotagent.store.models import RunRecord, ThreadRecord

pytestmark = pytest.mark.asyncio


def _run(model: str) -> RunRecord:
    return RunRecord(
        id="run_1",
        thread_id="thread_1",
        goal="goal",
        mode="task",
        model=model,
        status="done",
        created_at=0.0,
        finished_at=1.0,
        result="ok",
        steps=1,
        input_tokens=0,
        output_tokens=0,
        parent_run_id=None,
        source="ui",
        effort="medium",
        speed="standard",
        once=None,
        approvals="ask",
        goal_mode=False,
        agent_id=None,
        rewindable=False,
    )


def _context(run: RunRecord, config: AppConfig) -> ServerContext:
    store = SimpleNamespace(
        get_run=AsyncMock(return_value=run),
        get_thread=AsyncMock(
            return_value=ThreadRecord(
                id="thread_1", title="Chat", source="ui", created_at=0.0, updated_at=0.0, team_id=None
            )
        ),
        list_child_runs=AsyncMock(return_value=[]),
        list_left_questions=AsyncMock(return_value=[]),
        tool_results_without_text=AsyncMock(return_value=[]),
        last_event=AsyncMock(return_value=None),
        chat_choices=AsyncMock(return_value=None),
        find_team=AsyncMock(return_value=None),
    )
    manager = SimpleNamespace(
        active_run_ids=set,
        elsewhere_run_ids=set,
        as_shown=lambda shown: shown,
        resumable=AsyncMock(return_value=False),
        held=lambda _run_id: False,
        holding=lambda _run_id: False,
        auto_resume_at=AsyncMock(return_value=None),
    )
    runtime = SimpleNamespace(store=store, config=config)
    return cast(ServerContext, SimpleNamespace(runtime=runtime, manager=manager))


async def test_a_local_models_run_answers_with_that_models_window() -> None:
    config = load_default_config()
    ollama = config.providers.ollama.model_copy(update={"num_ctx": 32_768})
    config = config.model_copy(update={"providers": config.providers.model_copy(update={"ollama": ollama})})
    detail = await run_detail(_context(_run("ollama:qwen3:8b"), config), "run_1")
    assert detail.context_tokens == 32_768


async def test_a_cloud_models_run_answers_with_the_cloud_window() -> None:
    detail = await run_detail(_context(_run("anthropic:claude-sonnet-4-5"), load_default_config()), "run_1")
    assert detail.context_tokens == CONTEXT_TOKENS == 400_000


async def test_an_ollama_cloud_models_run_answers_with_the_cloud_window() -> None:
    detail = await run_detail(_context(_run("ollama:gpt-oss:120b-cloud"), load_default_config()), "run_1")
    assert detail.context_tokens == CONTEXT_TOKENS


async def test_a_run_whose_stored_model_is_no_reference_still_answers() -> None:
    detail = await run_detail(_context(_run("llama3"), load_default_config()), "run_1")
    assert detail.context_tokens == CONTEXT_TOKENS
