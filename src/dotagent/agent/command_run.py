"""The run of a command schedule's firing (item 2323): no model, one step. The schedule's command goes through the run's
own ``shell`` tool as a call of a model's would (:func:`dotagent.agent.handover.bridged_outcome`): the run's gate weighs
it with the owner's rules, preset and approvals, the shell guard reads it, it runs in the run's sandbox and the login
environment a run's commands get, under the tool's time limits, and the run's page shows it as a step. The run ends
done when the command exits 0, else failed, with the exit line and the end of the output as its answer; a schedule then
tells and counts it as it does any run of its own. A stop of the run kills the command's process group."""

from dotagent.agent.bounds import SHELL_TOOL, agent_runs_commands
from dotagent.agent.handover import bridged_outcome
from dotagent.agent.loop import AgentRun, RunOutcome
from dotagent.agent.progress import can_ask_user, question_mode
from dotagent.agent.verify import RunFacts, new_facts
from dotagent.core.errors import ConfigError, ToolInputError
from dotagent.core.types import JsonObject
from dotagent.llm.types import ToolCall, assistant_message, user_message
from dotagent.runtime import Runtime
from dotagent.scheduler.command import ANSWER_TAIL_CHARS, command_answer
from dotagent.store.models import RunRecord, ScheduleCommand
from dotagent.tools.base import ToolResult
from dotagent.tools.context import ToolContext
from dotagent.tools.registry import ToolRegistry
from dotagent.tools.shell import build_shell_tool

# The most of the command's output its step carries, as a run of Dot's loop on a large model gets it.
_OUTPUT_CHARS: int = 32_000


def command_call(run_id: str, command: ScheduleCommand) -> ToolCall:
    """The ``shell`` call that runs ``command`` in the run ``run_id``."""
    arguments: JsonObject = {"command": command.command, "timeout_s": command.timeout_s}
    if command.cwd is not None:
        arguments["cwd"] = command.cwd
    return ToolCall(id=f"call_command_{run_id}", name=SHELL_TOOL, arguments=arguments)


def _context(agent: AgentRun) -> ToolContext:
    """What the shell tool gets in a command run: what a run of Dot's loop gives it, with no helpers to hand work on."""
    runtime: Runtime = agent.runtime
    run: RunRecord = agent.run
    facts: RunFacts = new_facts()
    return ToolContext(
        runtime=runtime,
        browser=runtime.browser,
        run_id=run.id,
        agent_id=run.agent_id,
        thread_id=run.thread_id,
        mode=run.mode,
        approvals=run.approvals,
        questions=question_mode(
            runtime.config.agent.questions,
            can_ask_user(run.source, run.parent_run_id, run.approvals, runtime.approvals.free),
            agent.spawner.answers_reach_runs,
        ),
        workspace=runtime.workspace,
        gate=agent.gate,
        cancel=agent.cancel,
        output_chars=_OUTPUT_CHARS,
        facts=lambda: facts,
        run_tools=frozenset({SHELL_TOOL}),
        user_text=agent.gate.checked_text,
        tainted=lambda: agent.gate.tainted,
        ever_tainted=lambda: agent.gate.ever_tainted,
        unattended=agent.gate.unattended,
        # No model reads this run's result, so a long output is not kept in a file nothing would name (item 4058).
        keep_long_output=False,
    )


async def run_command_firing(agent: AgentRun) -> RunOutcome:
    """Run ``agent``'s command (``RunOpening.command``) and end with what it came to. A run of the command provider
    with no command (one resumed by hand) fails at once: the schedule's next firing, or Run now, runs it again."""
    runtime: Runtime = agent.runtime
    run: RunRecord = agent.run
    command: ScheduleCommand | None = agent.opening.command
    if command is None:
        raise ConfigError(
            "a command run carries no command: run its schedule again instead of resuming it", {"run_id": run.id}
        )
    # An agent bounded without the shell runs no command (item 86), whoever gave it the schedule.
    if not await agent_runs_commands(runtime.store, run.agent_id):
        raise ToolInputError(
            "this schedule's agent may not run commands: its tools do not include shell",
            {"run_id": run.id, "agent_id": run.agent_id},
        )
    # The chat's history says what ran and how it went, for a later run in it to read.
    await runtime.store.append_messages(run.thread_id, [user_message(run.goal, ())])
    registry: ToolRegistry = ToolRegistry(tools={SHELL_TOOL: build_shell_tool()})
    result: ToolResult = (
        await bridged_outcome(registry, _context(agent), agent.gate, command_call(run.id, command))
    ).result
    answer: str = command_answer(result.text, ANSWER_TAIL_CHARS)
    await runtime.store.append_messages(run.thread_id, [assistant_message(answer, None, ())])
    return RunOutcome(status="failed" if result.is_error else "done", result=answer, needs="")
