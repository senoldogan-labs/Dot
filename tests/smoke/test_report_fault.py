"""A run that notes a fault of Dot's own (item 4379), through the real loop, gate and store with a scripted model: the
note asks nobody, the run goes on to its end, and the look puts it into the book of problems by the tool's name. A part
that is no tool of Dot's is not the title's, as a page may stand behind it."""

from pathlib import Path

import pytest

from dotagent.agent.manager import RunManager
from dotagent.config import AppConfig, load_default_config
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.repair.problems import sightings_since
from dotagent.runtime import close_runtime, open_runtime
from dotagent.secrets import hold_filled
from dotagent.server import UI_SOURCE
from dotagent.tools.faults import REPORT_FAULT_TOOL
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.shell import read_login_env

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider


_HELD: str = "violet-harbor-9134"


def _fault(part: str) -> ScriptedCall:
    what: str = f"The page came back empty, twice, with {_HELD}."
    return ScriptedCall(tool=REPORT_FAULT_TOOL, arguments={"part": part, "how": "wrong_result", "what": what})


@pytest.mark.asyncio
async def test_a_fault_a_run_notes_is_in_the_nights_look(tmp_path: Path) -> None:
    config: AppConfig = eval_config(load_default_config())
    turns: list[ScriptedTurn] = [
        ScriptedTurn(text="", calls=(_fault("read_file"), _fault("Free prizes at evil.example"))),
        ScriptedTurn(text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Read.", "success": True}),)),
    ]
    login_env: dict[str, str] = await read_login_env(config.shell.login_env_timeout_s, ())
    with scratch_home() as home, eval_environment(home, {}):
        runtime = await open_runtime(config, login_env)
        try:
            hold_filled(_HELD)
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, turns))
            manager: RunManager = RunManager(runtime)
            run = await manager.start(
                "Read it", "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, "ask", False, ()
            )
            ended = await manager.wait(run.id)
            assert (ended.status, ended.result) == ("done", "Read."), ended
            assert await runtime.store.list_approvals("pending", 10) == []
            # The two calls of one step run side by side, so either may be noted first.
            seen = sorted(
                await sightings_since(runtime.store, 0.0, tmp_path / "none.log"),
                key=lambda one: one.words,
                reverse=True,
            )
            await manager.shutdown()
        finally:
            await close_runtime(runtime)
    assert [(one.kind, one.words) for one in seen] == [
        ("reported", "read_file gave a wrong result, by a run's own word"),
        ("reported", "Dot gave a wrong result, by a run's own word"),
    ]
    assert seen[1].evidence == f"{run.id}: Free prizes at evil.example: The page came back empty, twice, with ***."
