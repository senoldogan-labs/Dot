"""What a helper needs from the owner reaches the run that asked for its work (item 4381), through the real loop and
store with a scripted model: the helper may ask nobody and puts it in ``needs_from_user``, which no run read."""

import pytest

from dotagent.agent.manager import RunManager
from dotagent.config import AppConfig, load_default_config
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.runtime import close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.tools.delegate import DELEGATE_TOOL
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.shell import read_login_env

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_NEED: str = "The password of the shop's admin page."


def _turn(tool: str, **arguments: str | bool) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=tool, arguments=dict(arguments)),))


@pytest.mark.asyncio
async def test_what_a_helper_needs_from_the_owner_reaches_the_run_that_asked() -> None:
    config: AppConfig = eval_config(load_default_config())
    turns: list[ScriptedTurn] = [
        _turn(DELEGATE_TOOL, goal="Read the orders of the shop."),
        _turn(FINISH_TOOL, answer="The page wants a sign-in.", success=False, needs_from_user=_NEED),
        _turn(FINISH_TOOL, answer="I ask you for it.", success=False),
    ]
    login_env: dict[str, str] = await read_login_env(config.shell.login_env_timeout_s, ())
    with scratch_home() as home, eval_environment(home, {}):
        runtime = await open_runtime(config, login_env)
        try:
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, turns))
            manager: RunManager = RunManager(runtime)
            run = await manager.start(
                "Read them", "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
            )
            assert (await manager.wait(run.id)).result.startswith("I ask you for it.")
            told: list[str] = [
                str(event.data["text"])
                for event in await runtime.store.list_events(run.id, 0, 200)
                if event.kind == "tool_result" and event.data["tool"] == DELEGATE_TOOL
            ]
            await manager.shutdown()
        finally:
            await close_runtime(runtime)
    assert len(told) == 1 and f"Needs from the user: {_NEED}" in told[0] and "ask_secret" in told[0], told
