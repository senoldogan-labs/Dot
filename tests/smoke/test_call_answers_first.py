"""What the owner says in a call of their iPhone's own is answered at once; longer work goes on behind it (item 4359).

No network and no model service is used: a scripted model plays the runs (``test_helper_wake``)."""

import asyncio

import pytest
from test_helper_wake import (
    WAIT_S,
    _delegate,
    _ended,
    _finish,
    _report,
    _Roles,
    _runs_of_chat,
    _session,
    _settled,
    _thread_text,
    _turn,
    _until,
    login_env,
    pytestmark,
)

from dotagent.agent.lanes import RoutedMessage
from dotagent.agent.manager import RunManager
from dotagent.agent.prompt import ON_A_CALL, READ_IN_A_CALL
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.types import ScriptedTurn
from dotagent.llm.types import ModelInfo
from dotagent.server import UI_SOURCE, VOICE_SOURCE
from dotagent.store.models import NO_PICKS, ChatChoices, RunMode, RunRecord

__all__ = ["login_env", "pytestmark"]


class _Levels(_Roles):
    """The scripted models, with levels to choose from."""

    async def model_info(self, model: str) -> ModelInfo:
        return (await super().model_info(model)).model_copy(update={"thinking": True, "efforts": ("low", "high")})


# A command the policy takes for a sent mail; no such program is there.
_SENDMAIL: str = "/nonexistent/call-test/sendmail owner@example.invalid"
_SAID: str = "Look through my notes and sum them up."


async def _chat(manager: RunManager) -> str:
    """A chat whose first message was typed and answered, kept at ``high`` in the task mode."""
    first: RunRecord = await manager.start(
        "Hi", "chat", SCRIPTED_MODEL, None, UI_SOURCE, None, "high", "standard", None, "yolo", False, ()
    )
    await _ended(manager, first.id)
    return first.thread_id


async def _queue(manager: RunManager, thread_id: str, text: str, source: str, mode: RunMode, on_call: bool) -> None:
    await manager.queue(
        thread_id,
        text,
        (),
        mode,
        SCRIPTED_MODEL,
        "high",
        "standard",
        None,
        NO_PICKS,
        "yolo",
        False,
        None,
        source,
        on_call=on_call,
    )


async def test_a_call_answers_at_once_and_hears_the_work_when_it_is_done(login_env: dict[str, str]) -> None:
    roles: _Roles = _Levels(
        main=[
            ScriptedTurn(text="Hello. What do you need?", calls=()),
            ScriptedTurn(text="I am reading your notes.", calls=(_delegate("notes", wait=False),)),
            ScriptedTurn(text="I will tell you when it is done.", calls=()),
            ScriptedTurn(text="Three notes, all about the garden.", calls=()),
        ],
        helpers=[_finish(_report("notes"))],
    )
    async with _session(login_env, roles) as (runtime, manager):
        thread: str = await _chat(manager)
        # Dot's last words are a question, and still no model is asked where the owner's go.
        placed: RoutedMessage | None = await manager.route_message(
            thread, _SAID, (), "task", SCRIPTED_MODEL, "high", "standard", "yolo", False, VOICE_SOURCE
        )
        assert placed is None
        await _queue(manager, thread, _SAID, VOICE_SOURCE, "task", True)

        async def told() -> bool:
            runs: list[RunRecord] = await _runs_of_chat(runtime, thread)
            return any(run.result == "Three notes, all about the garden." for run in runs)

        await _until(told, "the report was told in the chat")
        await _settled(runtime, manager, thread)
        spoken: RunRecord = (await _runs_of_chat(runtime, thread))[1]
        assert (spoken.goal, spoken.source, spoken.mode, spoken.effort) == (_SAID, VOICE_SOURCE, "chat", "low")
        assert (spoken.status, spoken.result) == ("done", "I will tell you when it is done.")
        said: str = await _thread_text(runtime, thread)
        assert said.count(ON_A_CALL) == 1 and said.count(READ_IN_A_CALL) == 1
        kept: ChatChoices | None = await runtime.store.chat_choices(thread)
        assert kept is not None and kept.effort == "high", "the chat's own choices stand"
        (helper,) = await runtime.store.list_child_runs(spoken.id)
        assert (helper.mode, helper.effort) == ("task", "high"), "the work is thought through as the chat's is"


@pytest.mark.parametrize("source", [UI_SOURCE, VOICE_SOURCE])
async def test_a_typed_message_and_one_of_a_gemini_call_run_as_before(login_env: dict[str, str], source: str) -> None:
    """Google's call queues the work it hands over with the source ``voice`` too, and speaks by itself."""
    roles: _Roles = _Levels(main=[ScriptedTurn(text="Hello.", calls=()), _finish("Typed.")], helpers=[])
    async with _session(login_env, roles) as (runtime, manager):
        thread: str = await _chat(manager)
        await _queue(manager, thread, _SAID, source, "task", False)
        run: RunRecord = (await _runs_of_chat(runtime, thread))[1]
        ended: RunRecord = await _ended(manager, run.id)
        assert (ended.mode, ended.effort) == ("task", "high")
        assert ON_A_CALL not in await _thread_text(runtime, thread)


async def test_a_helpers_report_is_told_whole_outside_a_call_of_the_iphone(login_env: dict[str, str]) -> None:
    """The work of a Gemini call has the source ``voice`` as well: its report keeps its paths and links in the chat."""
    roles: _Roles = _Levels(
        main=[
            ScriptedTurn(text="Hello.", calls=()),
            ScriptedTurn(text="", calls=(_delegate("notes", wait=False),)),
            _finish("On it."),
            _finish("The report is in notes.md."),
        ],
        helpers=[_finish(_report("notes"))],
    )
    async with _session(login_env, roles) as (runtime, manager):
        thread: str = await _chat(manager)
        await _queue(manager, thread, _SAID, VOICE_SOURCE, "task", False)

        async def told() -> bool:
            return "Report of notes" in await _thread_text(runtime, thread)

        await _until(told, "the report reached the chat")
        await _settled(runtime, manager, thread)
        assert READ_IN_A_CALL not in await _thread_text(runtime, thread)


async def test_a_research_chat_stays_read_only_in_a_call(login_env: dict[str, str]) -> None:
    roles: _Roles = _Levels(main=[ScriptedTurn(text="Hello.", calls=()), _finish("Looked.")], helpers=[])
    async with _session(login_env, roles) as (runtime, manager):
        thread: str = await _chat(manager)
        await _queue(manager, thread, _SAID, VOICE_SOURCE, "research", True)
        ended: RunRecord = await _ended(manager, (await _runs_of_chat(runtime, thread))[1].id)
        assert (ended.mode, ended.effort, ended.status) == ("research", "low", "done")


async def test_a_helper_of_a_call_waits_for_the_tap_before_it_sends(login_env: dict[str, str]) -> None:
    """The microphone hears the room: what a call sets off sends nothing without the owner's tap, in yolo too, also when
    a helper does it (items 2652 and 4359)."""
    roles: _Roles = _Levels(
        main=[
            ScriptedTurn(text="Hello.", calls=()),
            ScriptedTurn(text="I am having it sent.", calls=(_delegate("mail", wait=False),)),
            ScriptedTurn(text="I will tell you.", calls=()),
            _finish("It was not sent."),
        ],
        helpers=[_turn("shell", {"command": _SENDMAIL}), _finish(_report("mail"))],
    )
    async with (
        _session(login_env, roles) as (runtime, manager),
        runtime.bus.subscribe_kinds(frozenset({"approval_requested"})) as asked,
    ):
        thread: str = await _chat(manager)
        await _queue(manager, thread, "Mail Ayse.", VOICE_SOURCE, "task", True)
        async with asyncio.timeout(WAIT_S):
            asking: RunRecord = await runtime.store.get_run((await asked.queue.get()).run_id)
        assert asking.parent_run_id is not None, "the helper asks"
        (pending,) = await runtime.store.list_approvals("pending", 10)
        await runtime.approvals.resolve(pending.id, False, "test", "", None)
        await _ended(manager, asking.id)
        await _settled(runtime, manager, thread)
