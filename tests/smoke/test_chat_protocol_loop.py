"""What a run on a chat protocol does with a reply that is not a clean step (item 4098): a refusal the service names in
words of its own, a call cut at the output limit, a call written as text, a tool a limited step leaves out and a tool
name from another program. A scripted model through the real loop, tools and store."""

import pytest

from dotagent.agent.manager import RunManager
from dotagent.config import AppConfig, load_default_config
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import Message, invalid_arguments
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.store.models import EventRecord, RunRecord

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider


def _call(tool: str, **arguments: object) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=tool, arguments=dict(arguments)),))


_FINISH: ScriptedTurn = _call("finish", answer="Done.", success=True)


class _Played:
    def __init__(self, run: RunRecord, events: list[EventRecord], messages: list[Message]) -> None:
        self.run: RunRecord = run
        self.results: dict[str, str] = {
            str(event.data["tool"]): str(event.data["text"]) for event in events if event.kind == "tool_result"
        }
        self.said: str = "\n".join(message.content for message in messages)


async def _play(turns: list[ScriptedTurn], max_tokens: int) -> _Played:
    base: AppConfig = eval_config(load_default_config())
    config: AppConfig = base.model_copy(
        update={
            "shell": base.shell.model_copy(update={"sandbox": False}),
            "agent": base.agent.model_copy(update={"run_max_tokens": max_tokens}),
        }
    )
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(config, {})
        manager: RunManager = RunManager(runtime)
        try:
            await runtime.router.register(_PROVIDER, ScriptedProvider(_PROVIDER, turns))
            run: RunRecord = await manager.start(
                "Look at the folder.", "task", SCRIPTED_MODEL, None, "ui", None, None, "standard", None, "yolo",
                False, (),
            )  # fmt: skip
            ended: RunRecord = await manager.wait(run.id)
            return _Played(
                ended,
                await runtime.store.list_events(run.id, 0, 10_000),
                await runtime.store.load_messages(ended.thread_id, 0),
            )
        finally:
            await manager.shutdown()
            await close_runtime(runtime)


@pytest.mark.asyncio
async def test_a_refusal_the_service_names_is_a_refusal_whatever_its_words_are() -> None:
    said: ScriptedTurn = ScriptedTurn(text="I will not be providing that.", calls=(), finish="refusal")
    played: _Played = await _play([said, said, said], 0)
    assert played.run.status == "failed"
    assert "declined" in played.run.result
    assert "cut short" not in played.said + played.run.result


@pytest.mark.asyncio
async def test_a_call_cut_at_the_output_limit_is_told_so_and_to_write_in_parts() -> None:
    cut: ScriptedTurn = ScriptedTurn(
        text="",
        calls=(ScriptedCall(tool="write_file", arguments=invalid_arguments('{"path": "a.txt", "content": "half')),),
        finish="length",
    )
    played: _Played = await _play([cut, _FINISH], 0)
    assert "cut at the output limit" in played.results["write_file"]
    assert "smaller parts" in played.results["write_file"]


@pytest.mark.asyncio
async def test_a_call_written_as_text_is_not_taken_for_the_answer() -> None:
    written: ScriptedTurn = ScriptedTurn(text='<|tool_call>call:list_dir{path:<|"|>.<|"|>}<tool_call|>', calls=())
    played: _Played = await _play([written, _FINISH], 0)
    assert played.run.result == "Done."
    assert "written as text" in played.said
    assert "<|tool_call>" not in played.said


@pytest.mark.asyncio
async def test_a_tool_a_limited_step_leaves_out_is_not_called_unknown() -> None:
    # The first step spends the run's 1,000 tokens, so the next one offers only what ends the run.
    played: _Played = await _play([_call("list_dir", path="."), _call("read_file", path="a"), _FINISH], 1_000)
    assert "Unknown tool" not in played.results["read_file"]
    assert "not available in this step" in played.results["read_file"]


@pytest.mark.asyncio
async def test_a_name_from_another_program_is_answered_with_the_tool_it_means() -> None:
    played: _Played = await _play([_call("bash", command="ls"), _call("functions.read_file", path="a"), _FINISH], 0)
    assert "The tool for that is shell." in played.results["bash"]
    assert "The tool for that is read_file." in played.results["functions.read_file"]
