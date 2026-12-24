"""What a run handed whole to another program's agent shares, whichever program it is: OpenCode's for Zen's free models
(item 283, :mod:`dotagent.opencode.run`) and Claude Code on the owner's plan (item 1013,
:mod:`dotagent.claude_code.run`). Each keeps the program's session of a chat from run to run (:class:`ChatSession`),
gives the agent Dot's own tools at the chat's door of the bridge, a call of one run as a call of Dot's own loop
(:func:`bridged_call`, in the context :func:`tool_context` makes), the same tools to both as Dot's own loop gives them
(:func:`door_tool`, :func:`withheld_out`), tells it Dot's own system prompt and hands it the notes recalled for its
message as Dot's own loop does (:func:`prompt_facts`, :func:`handed_notes`, items 1691 and 1695), and lets go of the
questions a run that ends still waits for (:func:`let_go`)."""

import asyncio
import hashlib
import sqlite3
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from pydantic import JsonValue

from dotagent.agent.bounds import agent_tools as bounded_agent_tools
from dotagent.agent.compact import unfinished_result
from dotagent.agent.continuity import CONTINUITY_MARK
from dotagent.agent.executor import ToolOutcome, execute_calls
from dotagent.agent.gate import RunGate
from dotagent.agent.held_secrets import all_held_values
from dotagent.agent.loop import (
    NOT_FOR_DELEGATED_RUNS,
    AgentRun,
    HandedNotes,
    PromptFacts,
    count_start_notes,
    gather_prompt_facts,
    goal_query,
    notes_to_hand,
    owners_words,
    run_helpers,
    run_skills,
    start_notes,
    withheld_tools,
)
from dotagent.agent.progress import can_ask_user, question_mode
from dotagent.agent.prompt import PromptInputs, started_note, turn_note
from dotagent.agent.prompt_pin import note_to_tell
from dotagent.agent.scaffold import PROFILE_RUNS, Scaffold, scaffold_for
from dotagent.agent.verify import RunFacts, new_facts
from dotagent.core.cancel import check_stop, uncancelled, until_stopped
from dotagent.core.errors import DotError
from dotagent.core.jsonutil import dumps_compact
from dotagent.core.logs import get_logger
from dotagent.core.text import mask_held, redact_json, truncate_middle
from dotagent.core.types import FrozenModel
from dotagent.llm.images import without_omitted_note
from dotagent.llm.router import ModelRef
from dotagent.llm.types import ImageData, Message, ToolCall, assistant_message, tool_message, user_message
from dotagent.memory.service import Remembered
from dotagent.runtime import Runtime
from dotagent.secrets import known_secrets
from dotagent.skills.types import Skill, SkillCatalog
from dotagent.store.db import Store
from dotagent.store.models import AgentRecord, RunRecord
from dotagent.tools.base import ToolResult
from dotagent.tools.consult import CONSULT_TOOL
from dotagent.tools.context import OwnerWords, ToolContext
from dotagent.tools.delegate import DELEGATE_TOOL
from dotagent.tools.meta import FINISH_TOOL, REACT_TOOL, USE_TOOLS_TOOL
from dotagent.tools.registry import ToolRegistry

log = get_logger(__name__)

# How long a run that ends lets the questions it still decides finish (:func:`let_go`).
ASK_GRACE_S: float = 10.0
# The tools of Dot's own loop, which a program's agent does not get: it finds its tools in its own way (use_tools is
# Claude Code's search of the door, item 1053), and a reaction is on a message of the owner's in Dot's own chat. finish
# is the door's since item 1076, where its mode has it, and the plan's tools since item 1693 (the plan the owner
# watches, which the goal check reads: 0 plans in 124 runs on the plan, against 22 % of the loop's runs). Every
# other tool of Dot's is the agent's, as a run of Dot's own loop has it (item 1063: a run on the plan had no tool to
# message an agent, give it work or delegate, nor the mail, the drafts, the vault or Dot's own list).
LOOP_OWN: frozenset[str] = frozenset({USE_TOOLS_TOOL, REACT_TOOL})


def door_tool(name: str, delegated: bool) -> bool:
    """Whether Dot's tool ``name`` is one a program's agent gets, as Dot's own loop gives it (item 1063): any but the
    loop's own (:data:`LOOP_OWN`), and for a run another run handed its work to (``delegated``) none of those it may
    not use (:data:`dotagent.agent.loop.NOT_FOR_DELEGATED_RUNS`: it asks the owner nothing and hands nothing on)."""
    return name not in LOOP_OWN and not (delegated and name in NOT_FOR_DELEGATED_RUNS)


async def withheld_out(runtime: Runtime, run: RunRecord, tools: ToolRegistry, label: str) -> ToolRegistry:
    """``tools`` without those Dot's own loop withholds from ``run`` as it starts, by the same rules and what they read
    (items 1063 and 1068: :func:`withheld_tools`, :func:`run_skills`, :func:`run_helpers`); ``label`` is the run's
    model's, whose helpers are the run's."""
    team: list[AgentRecord] = [member for member in await runtime.store.list_agents() if member.id != run.agent_id]
    offered: frozenset[str] = frozenset(tools.tools)
    skills: SkillCatalog = await run_skills(runtime, run)
    helpers: tuple[str, ...] = await run_helpers(runtime, label) if offered & {CONSULT_TOOL, DELEGATE_TOOL} else ()
    withheld: frozenset[str] = await withheld_tools(
        runtime, run, team, offered, bool(await runtime.accounts.accounts()), bool(skills.skills), helpers
    )
    return ToolRegistry(tools={name: tool for name, tool in tools.tools.items() if name not in withheld})


class SessionSummary(FrozenModel):
    """Dot's note of the older part of a chat that a renewed Claude Code session is started with (item 2474): ``text``
    covers the chat's first ``covers`` messages, and ``tainted`` says whether that part held content others can write
    (a run of the chat read such content, or the note it carries on from did), which no word of the owner's clears:
    the note holds what was read. ``model`` is the model that wrote it."""

    text: str
    covers: int
    tainted: bool
    model: str
    # The mark of where it ends in the chat (:func:`message_mark`, item 4060); "" in a file kept before.
    mark: str = ""


class ChatSession(FrozenModel):
    """The session of a chat in another program's agent, how many of the chat's messages it has seen, and whether the
    run that last worked in it was stopped before it ended (item 2434): the session holds that run's goal and its work,
    and its next run tells it the goal is no longer in force (:func:`after_stop`)."""

    session_id: str
    seen: int
    # A file kept before item 2434 has no such field: its run ended as a run then had to, to keep its session.
    stopped: bool = False
    # Whether the run that last worked in it was tainted as it ended (it read content others can write, and no word of
    # the owner's cleared that since): the session holds what it read, so a run that goes on in it without the owner's
    # own words starts tainted (:func:`resumes_tainted`).
    tainted: bool = False
    # How large the session was as the run that last worked in it ended (item 2474): the input tokens of its last step,
    # which the next run compares with ``[providers.claude_code] renew_tokens``; 0 in a file kept before.
    tokens: int = 0
    # The note of the chat's older part the session was started with when it was renewed, carried on while it lasts
    # so that the next renewal writes it again only when the part after it has grown (item 2474).
    summary: SessionSummary | None = None
    # The newest run on the Claude plan whose message the session took in: a run that goes on from it is not told that
    # its steps are missing (item 4059). "" for a session of OpenCode's and in a file kept before.
    run_id: str = ""
    # The mark of the last messages the session has seen (:func:`message_mark`), which finds its place again when the
    # chat was written anew (item 4060); "" in a file kept before, whose ``seen`` is taken as it stands.
    mark: str = ""


def message_mark(message: Message) -> str:
    """A digest of ``message`` that stays the same through what a run rewrites in a stored chat without changing what
    was said (item 4060): an old tool result shortened (``shrink_old_tool_results``: a result is known by its call) and
    pictures dropped into a counted note (``drop_old_images``)."""
    said: str = "" if message.role == "tool" else without_omitted_note(message.content)[0].strip()
    calls: list[JsonValue] = [call.id for call in message.tool_calls]
    identity: str = dumps_compact([message.role, message.tool_call_id, message.tool_name, calls, said])
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


# How many messages a place is known by: the one at it and those before it, as one answer's words recur in a chat.
_MARKED: int = 3


def _mark_at(messages: Sequence[Message], count: int) -> str:
    """The mark of the place after the first ``count`` of ``messages``, "" when that is none of them."""
    if not 0 < count <= len(messages):
        return ""
    return "".join(message_mark(message) for message in messages[max(0, count - _MARKED) : count])


def _place_of(messages: Sequence[Message], count: int, mark: str) -> int | None:
    """How many of ``messages`` now come up to the place marked ``mark``, which was ``count``: ``count`` for no mark (a
    file kept before), else the place with that mark nearest to it; ``None`` when there is none."""
    if mark == "":
        return count
    places: list[int] = [at for at in range(1, len(messages) + 1) if _mark_at(messages, at) == mark]
    return min(places, key=lambda at: (abs(at - count), at), default=None)


def marked(chat: ChatSession, messages: Sequence[Message]) -> ChatSession:
    """``chat`` with the marks of the places it names in ``messages``, the stored chat, as it is kept."""
    summary: SessionSummary | None = chat.summary
    if summary is not None:
        summary = summary.model_copy(update={"mark": _mark_at(messages, summary.covers)})
    return chat.model_copy(update={"mark": _mark_at(messages, chat.seen), "summary": summary})


def placed(chat: ChatSession, messages: Sequence[Message]) -> ChatSession | None:
    """``chat`` with its places found again in ``messages``, the chat as it is stored now (item 4060); ``None`` when
    what the session saw last is gone from it. A note whose end is gone is dropped."""
    seen: int | None = _place_of(messages, chat.seen, chat.mark)
    if seen is None:
        return None
    summary: SessionSummary | None = chat.summary
    if summary is not None:
        covers: int | None = _place_of(messages, summary.covers, summary.mark)
        summary = None if covers is None else summary.model_copy(update={"covers": covers})
    return chat.model_copy(update={"seen": seen, "summary": summary})


# What a session is told first, before the next message, when the run that last worked in it was stopped (item 2434):
# its goal is in the session, or in the earlier chat a new session is sent, which would otherwise read it as still to be
# done. It says nothing of where the work is, so it holds in a session that resumed and in a new one alike.
STOPPED_NOTE: str = (
    "[system note] Your previous task in this conversation was stopped before it finished, by the owner or as Dot "
    "stopped, and its goal is no longer in force: do what the message below asks, and go on with that earlier work "
    "only if it asks you to."
)


def after_stop(text: str, chat: ChatSession | None) -> str:
    """``text``, the first message of a run that goes on in the chat's session ``chat``, with :data:`STOPPED_NOTE`
    before it when the run before it in that session was stopped."""
    if chat is None or not chat.stopped:
        return text
    return f"{STOPPED_NOTE}\n\n{text}"


async def taint_copied(agent: AgentRun, unheard: Sequence[Message]) -> None:
    """Start ``agent``'s run tainted when what its session is told of the chat (``unheard``) holds results of calls, or
    a note that folded some, a run of the chat read content others can write, and no word of the owner's starts this one
    (item 4062): that content is copied to it."""
    copied: bool = any(m.role == "tool" or m.content.startswith(CONTINUITY_MARK) for m in unheard)
    if owners_words(agent.run) or not copied:
        return
    if await agent.runtime.store.chat_ever_tainted(agent.run.thread_id):
        agent.gate.taint()


def resumes_tainted(chat: ChatSession | None, owners_words: bool) -> bool:
    """Whether a run that goes on in the chat's session ``chat`` starts tainted: the run before it in that session was,
    and this run's first message is not the owner's own (``owners_words``; a schedule, a watcher, a note of Dot's).
    The owner's own words clear the mark, as a message of theirs does while a run works (``RunGate.take``)."""
    return chat is not None and chat.tainted and not owners_words


def read_chat(path: Path) -> ChatSession | None:
    """The session kept at ``path``, or ``None`` when none is. Blocking."""
    return ChatSession.model_validate_json(path.read_bytes()) if path.exists() else None


def write_chat(path: Path, chat: ChatSession) -> None:
    """Keep ``chat`` at ``path``, in a folder only the owner reads, whole or not at all. Blocking."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    staged: Path = path.with_suffix(".tmp")
    staged.write_text(chat.model_dump_json() + "\n", encoding="utf-8")
    staged.replace(path)


@dataclass
class ChatCalls:
    """The calls of a run on another program's agent, kept in its chat as Dot's own loop keeps its steps (item 4061):
    each call is a reply of no words that makes it, with its result, both stored as the call begins and the result
    filled in as it ends, so that a run that does not end leaves them too and calls at once stay paired. The finish is
    not among them: its answer is the chat's. ``rows`` counts the messages added."""

    store: Store
    thread_id: str
    # The run's cap of a tool's output, and whether its model sees pictures: a result is kept as the loop keeps one.
    output_chars: int
    vision: bool
    rows: int = 0

    async def begins(self, call: ToolCall) -> None:
        """Keep ``call``, its arguments masked, with no result yet."""
        if call.name == FINISH_TOOL:
            return
        known, held = await _secrets()
        shown: ToolCall = call.model_copy(update={"arguments": redact_json(call.arguments, (*known, *held))})

        async def stored() -> None:
            await self.store.append_messages(
                self.thread_id, [assistant_message("", None, (shown,)), unfinished_result(shown)]
            )
            self.rows += 2

        # To its end though the run is stopped meanwhile: a write under way commits though its waiter is cancelled.
        await uncancelled(stored())

    async def ended(self, call: ToolCall, text: str, images: tuple[ImageData, ...]) -> None:
        """Fill in what ``call`` ended with: ``text`` masked and cut as the loop's results are."""
        if call.name == FINISH_TOOL:
            return
        known, held = await _secrets()
        kept: str = truncate_middle(mask_held(text, known, held), self.output_chars)
        result: Message = tool_message(call, kept, images if self.vision else ())
        try:
            await uncancelled(self.store.fill_result(self.thread_id, unfinished_result(call), result))
        except (DotError, sqlite3.Error, OSError) as error:
            # The call ran: the model reads its result all the same, rather than an error that would have it run again.
            log.warning("chat_call_result_not_kept", thread_id=self.thread_id, tool=call.name, error=str(error))


async def _secrets() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The secrets Dot knows and the values it holds, which nothing it stores may show."""
    return await asyncio.to_thread(known_secrets, filled=True), await asyncio.to_thread(all_held_values)


async def let_go(runtime: Runtime, run_id: str, asks: tuple[asyncio.Task[None], ...]) -> None:
    """End the permissions a run that ends still decides. The questions it waits for are let go, and each task stores
    its question as decided before it ends, so no page keeps offering one; a task cancelled in the middle of that would
    leave its question open. One still under way after ``ASK_GRACE_S`` is cancelled, and one that failed is logged:
    the run's own ending is what it reports."""
    runtime.approvals.release_run(run_id)
    if not asks:
        return
    _, late = await asyncio.wait(asks, timeout=ASK_GRACE_S)
    for task in late:
        task.cancel()
    for ended in await asyncio.gather(*asks, return_exceptions=True):
        if isinstance(ended, Exception):
            log.warning("handover_permission_failed", run_id=run_id, error=str(ended), error_type=type(ended).__name__)


def _ignore(outcome: ToolOutcome) -> None:
    """A call of the agent to one of Dot's tools ends alone: only its caller waits for its outcome."""


async def bridged_outcome(registry: ToolRegistry, context: ToolContext, gate: RunGate, call: ToolCall) -> ToolOutcome:
    """A call of the agent to one of Dot's tools, run as Dot's loop runs a call of its own model's: checked, decided by
    the run's gate (the owner's rules, the preset and the approvals), held to the tool's time limit and shown in the
    run's timeline under the tool's own name; its outcome, as the loop reads it (the action the gate weighed, the
    result)."""

    async def dispatch() -> ToolOutcome:
        # The request is not the run's task. Stop may arrive before this child takes its first turn.
        check_stop(context.cancel, context.run_id)
        outcomes = await execute_calls((call,), registry, {}, context, gate, 1, _ignore)
        return outcomes[0]

    return await until_stopped(context.cancel, context.run_id, dispatch())


async def bridged_call(registry: ToolRegistry, context: ToolContext, gate: RunGate, call: ToolCall) -> ToolResult:
    """The result of :func:`bridged_outcome`."""
    return (await bridged_outcome(registry, context, gate, call)).result


async def tool_context(
    agent: AgentRun, ref: ModelRef, run_tools: frozenset[str], owner_words: OwnerWords | None
) -> ToolContext:
    """What Dot's tools get while they run for the agent: what a run of Dot's own loop gives them, its ``run_tools``
    (the tools the agent was given) and the run's spawner, through which the team's tools hand work on (item 1063).
    ``owner_words`` are the owner's messages the program has not taken in, which end a wait (item 1685); ``None`` for
    a program that says nothing of when it takes one in."""
    runtime: Runtime = agent.runtime
    run = agent.run
    scaffold: Scaffold = scaffold_for(runtime.config.agent, await runtime.store.model_profile(ref.label, PROFILE_RUNS))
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
        output_chars=scaffold.tool_output_chars,
        facts=lambda: facts,
        spawner=agent.spawner,
        run_tools=run_tools,
        # The owner's words, which a skill saved in their words keeps (skill_save), as in Dot's own loop.
        user_text=agent.gate.checked_text,
        tainted=lambda: agent.gate.tainted,
        ever_tainted=lambda: agent.gate.ever_tainted,
        owner_words=owner_words,
        unattended=agent.gate.unattended,
    )


async def agent_tools(runtime: Runtime, agent_id: str | None) -> frozenset[str] | None:
    """The tools the agent ``agent_id`` is bounded to, with the core ones (item 86); ``None`` when it is not bounded
    (:func:`dotagent.agent.bounds.agent_tools`)."""
    return await bounded_agent_tools(runtime.store, agent_id)


async def prompt_facts(agent: AgentRun, ref: ModelRef, offered: frozenset[str]) -> PromptFacts:
    """What the run's system prompt is built from, gathered as Dot's own loop gathers it (items 1691 and 1695), for a
    run whose door offers the tools ``offered``."""
    runtime: Runtime = agent.runtime
    run: RunRecord = agent.run
    record: AgentRecord | None = None if run.agent_id is None else await runtime.store.get_agent(run.agent_id)
    team: tuple[AgentRecord, ...] = tuple(
        member for member in await runtime.store.list_agents() if member.id != run.agent_id
    )
    held: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=False)
    helpers: tuple[str, ...] = await run_helpers(runtime, ref.label) if offered & {CONSULT_TOOL, DELEGATE_TOOL} else ()
    return await gather_prompt_facts(
        agent,
        await goal_query(runtime, run),
        await run_skills(runtime, run),
        record,
        team,
        await runtime.accounts.accounts(),
        helpers,
        held,
    )


async def handed_notes(
    agent: AgentRun, carried: str, inputs: PromptInputs, skills: list[Skill]
) -> tuple[str, Callable[[], Awaitable[None]]]:
    """What the run's message is handed under it (item 1055), as Dot's own loop hands it (``turn_note``,
    :func:`notes_to_hand`): the time of day, the notes of Dot's memory recalled for the goal and the goals before it in
    the chat, within the notes' budget, but those ``carried`` holds with the same text (the user messages the program's
    session took in whole: a note changed since comes again), and the notes it quotes that were forgotten since. Before
    them, how the run was started (``inputs``, item 1219), and after them the ``skills`` that fit the goal that the
    prompt does not list (item 1691). With the text, the counting of the notes it hands as used, which the caller runs
    only once the note is stored with the chat (item 3788), as Dot's own loop does: a start that fails before then
    counts none."""
    runtime: Runtime = agent.runtime
    run: RunRecord = agent.run
    seen_at: float = time.time()
    recalled: Remembered = await start_notes(
        runtime, run, await goal_query(runtime, run), runtime.config.memory.inject_tokens
    )
    handed: HandedNotes = await notes_to_hand(runtime, run, recalled.records, carried)
    noted: str = turn_note(
        datetime.now().astimezone(), list(handed.fresh), recalled.tainted_left_out, skills, list(handed.forgotten)
    )
    # The program is sent the instructions of the moment, never a chat's kept ones (item 2268): a note of what a kept
    # prompt listed otherwise, which a run of Dot's own loop left in the chat, is said to hold no more.
    listed: str = note_to_tell("", [carried])

    async def count() -> None:
        await count_start_notes(runtime, run, recalled, handed, seen_at)

    return "\n\n".join(part for part in (started_note(inputs), listed, noted) if part != ""), count


async def store_start(
    agent: AgentRun, goal: Message, carried: str, inputs: PromptInputs, skills: list[Skill]
) -> Message:
    """The run's goal and the notes handed under it (:func:`handed_notes`), stored with the chat in one append; the
    notes count as used only once that append is done (item 3788). Returns the message that holds the notes."""
    note_text, count_notes = await handed_notes(agent, carried, inputs, skills)
    noted: Message = user_message(note_text, ())
    await agent.runtime.store.append_messages(agent.run.thread_id, [goal, noted])
    await count_notes()
    return noted
