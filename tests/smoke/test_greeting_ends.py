"""A greeting run ends after one reply (item 3579): the phone's plain greeting runs as a task in goal mode, and
its reply used to go to the goal checker, which sent the run back ``[agent] goal_patience`` times asking which
task to work on. The check stands down for a goal that holds no task; a goal with work in it is still checked
(``test_keep_going.py``).

No network and no model service is used: the scripted model plays the run, and its script holding one turn is
itself the proof that no checker and no second reply were called for.
"""

import pytest
import pytest_asyncio
from test_keep_going import _play

from dotagent.config import load_default_config
from dotagent.evals.types import ScriptedTurn
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

GREETING_REPLY: str = "Merhaba! Hangi göreve çalışayım?"


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


async def test_a_greeting_in_goal_mode_ends_after_one_reply(login_env: dict[str, str]) -> None:
    played = await _play(login_env, "Merhaba", True, [ScriptedTurn(text=GREETING_REPLY, calls=())])
    assert played.record.goal_mode, played.record
    assert (played.record.status, played.record.result) == ("done", GREETING_REPLY), played.record
    assert len(played.steps) == 1
    assert played.data("goal_check") == ()
