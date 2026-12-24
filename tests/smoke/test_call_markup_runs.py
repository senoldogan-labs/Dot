"""A run whose model wrote a call's markup into its reply, or into its finish's answer, ends with its words alone: the
markup is in no result, stored message or event (item 4042). The scripted model plays the run; no network and no model
service is used.
"""

import asyncio

import pytest

from dotagent.agent.manager import RunManager
from dotagent.config import AppConfig, load_default_config
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import Message
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.store.models import EventRecord, RunMode, RunRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio

_BAR: str = "\uff5cDSML\uff5c"
_TAIL: str = (
    f'</{_BAR}parameter>\n<{_BAR}parameter name="success" string="false">true</{_BAR}parameter>\n'
    f"</{_BAR}invoke>\n</{_BAR}calls>"
)


@pytest.mark.parametrize(
    ("mode", "turn"),
    [
        ("chat", ScriptedTurn(text="Answer." + _TAIL, calls=())),
        (
            "task",
            ScriptedTurn(
                text="",
                calls=(ScriptedCall(tool="finish", arguments={"success": True, "answer": "Answer." + _TAIL}),),
            ),
        ),
    ],
    ids=["in the reply", "in the finish's answer"],
)
async def test_the_markup_reaches_neither_the_result_nor_what_is_stored(mode: RunMode, turn: ScriptedTurn) -> None:
    config: AppConfig = eval_config(load_default_config())
    login_env: dict[str, str] = await read_login_env(config.shell.login_env_timeout_s, ())
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(config, login_env)
        try:
            provider: str = parse_model_ref(SCRIPTED_MODEL).provider
            await runtime.router.register(provider, ScriptedProvider(provider, [turn]))
            manager: RunManager = RunManager(runtime)
            try:
                started: RunRecord = await manager.start(
                    "What is the answer?", mode, SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None,
                    "yolo", False, (),
                )  # fmt: skip
                async with asyncio.timeout(30.0):
                    ended: RunRecord = await manager.wait(started.id)
                assert (ended.status, ended.result) == ("done", "Answer.")
                messages: list[Message] = await runtime.store.load_messages(ended.thread_id, 0)
                stored: str = "".join(message.model_dump_json() for message in messages)
                events: list[EventRecord] = await runtime.store.list_events(ended.id, 0, 1000)
                told: str = "".join(event.model_dump_json() for event in events)
                assert "Answer." in stored and "DSML" not in stored
                assert "Answer." in told and "DSML" not in told
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)
