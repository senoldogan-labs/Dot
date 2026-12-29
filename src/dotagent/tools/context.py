"""What every tool receives while it runs."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol, runtime_checkable

from dotagent.agent.human_checks import CheckToPass, LeftCheck
from dotagent.config import ResumeMode
from dotagent.policy.payment_allow import PaymentAllowance
from dotagent.policy.sandbox import Sandbox
from dotagent.policy.types import ActionInfo, ApprovalMode
from dotagent.store.models import CountedStep, OwnerWord, RunMode, RunRecord
from dotagent.web.documents import ReadDocuments
from dotagent.web.refused import RefusedHosts

if TYPE_CHECKING:
    from dotagent.agent.orders import WorkDesk
    from dotagent.agent.verify import RunFacts
    from dotagent.browser.session import BrowserSession
    from dotagent.codemode.inner import NestedCalls
    from dotagent.runtime import Runtime


class Gate(Protocol):
    """Authorises one concrete action; raises when the policy or the user refuses. Returns the note the user wrote
    when approving it, or an empty string. What the user writes while a tool runs (the answer to a question) is passed
    on with ``add_instruction`` and ``add_words``.

    ``authorize`` takes the step as everything that records or shows it reads it (``info``, with the values a login
    filled masked, item 551) and, optionally, the same step unmasked (``weighed``, item 621): the owner's rules are
    matched against the latter, so that a rule fits a step alike whether or not a word in it is the password, while
    everything the gate records, shows or asks is of ``info``."""

    async def authorize(self, info: ActionInfo, weighed: ActionInfo | None = None) -> str: ...

    def add_instruction(self, text: str) -> None: ...

    def add_words(self, words: tuple[OwnerWord, ...]) -> None:
        """Pass on the owner's words told apart (item 2610): what they typed, what they picked of Dot's options, a
        short code they wrote on a secret card."""
        ...

    def lasting(self) -> tuple[OwnerWord, ...]:
        """The owner's words the run holds that may be kept beyond it (item 2611): all but their secret notes."""
        ...

    async def leave_check(self, info: ActionInfo, check: CheckToPass) -> LeftCheck:
        """Leave a human check the run could not pass to the owner on a card (item 4080); the run goes on."""
        ...

    def ready_check(self, host: str) -> CheckToPass | None:
        """The check of ``host`` the owner said they are ready to pass now, for this run to open its window."""
        ...

    def check_window_opened(self, host: str) -> None:
        """The window for the check of ``host`` is open: another one needs the owner's word again."""
        ...


def _untainted() -> bool:
    """A context outside a run of the loop, which has read nothing third parties can author."""
    return False


def _no_user_text() -> str:
    """A context outside a run of the loop, with no user message whose words a tool may trust."""
    return ""


@runtime_checkable
class ArrivalGuard(Protocol):
    """A ``superseded`` a wait can give way to: :meth:`wait` returns once the owner's message came
    (``dotagent.agent.attachments.StepGuard``)."""

    def __call__(self) -> bool: ...

    async def wait(self) -> None: ...


class OwnerWords(Protocol):
    """The owner's own messages that reached a run and that its model has not read yet (item 1685): a tool that waits
    (``wait_until``) gives way to one, so that the model reads it at once rather than when the wait ends. Only the
    owner's own words count, not a note about a reaction nor one of Dot's from another run. A wait gives way to a
    message once: :meth:`heed_owner` says it did, and a later wait does not end on the same message again.
    :meth:`owner_messages` counts those they wrote of their own accord, without their answers to cards. Beside them, and
    counted apart, the reports of helpers that ended (item 4406), which end a ``wait_until`` in the same way and no
    other wait."""

    def owner_unread(self) -> bool: ...

    def owner_messages(self) -> int: ...

    def heed_owner(self) -> None: ...

    async def owner_arrival(self) -> None:
        """Return once :meth:`owner_unread` holds."""
        ...

    def report_unread(self) -> bool: ...

    def heed_reports(self) -> None: ...

    async def news_arrival(self) -> None:
        """Return once :meth:`owner_unread` or :meth:`report_unread` holds."""
        ...


@dataclass(frozen=True)
class ChatNote:
    """A note a run sends to the run at work in another chat (item 957, ``send_to_chat``): ``text`` is what that run
    reads, the sender's words fenced under where they come from; ``shown`` the sender's words alone, which the chat's
    page draws; ``from_run_id`` and ``from_thread_id`` the run that sends it and its chat."""

    text: str
    shown: str
    from_run_id: str
    from_thread_id: str


@dataclass(frozen=True)
class DelegateOutcome:
    """A delegated run, and whether it read content that third parties can author. ``detached`` is set when the caller
    stopped waiting for it (item 1351): the run is then still at work as of its record, and its report reaches the chat
    when it ends."""

    run: RunRecord
    tainted: bool
    detached: bool = False
    # Why the wait was given up, for the words of the result: the owner wrote to the run, or the run asked for no wait.
    asked_no_wait: bool = False
    # What only the owner can give, as the ended run said it (``finish``'s ``needs_from_user``, item 4381): it could not
    # ask them, and its answer may not repeat it.
    needs: str = ""


# What ``ask_user`` does in a run (``agent.progress.question_mode``): ``leave`` every question for the user, ``wait``
# for every answer, or ``choose`` (item 508): wait for an answer the run cannot go on without, and leave the others,
# whose answers reach the run as the user's messages while it works.
AskMode = Literal["leave", "wait", "choose"]


class Spawner(Protocol):
    """Starts runs on behalf of a running one."""

    @property
    def answers_reach_runs(self) -> bool:
        """Whether the user's answer to a question a run left reaches the run while it works (item 508): true in the
        daemon, false in a ``dotx`` command, whose runs no other process steers."""
        ...

    def resume_mode(self) -> ResumeMode:
        """Whether Dot goes on by itself with a run that ended short of its goal, as the owner last set it."""
        ...

    @property
    def desk(self) -> "WorkDesk":
        """The work orders this process hands out and follows (item 907)."""
        ...

    async def delegate(
        self,
        parent_run_id: str,
        goal: str,
        mode: RunMode,
        model: str | None,
        agent_id: str | None,
        thread_id: str | None,
        opening: str | None = None,
        *,
        detachable: bool = False,
        wait: bool = True,
        plan_step: int | None = None,
    ) -> DelegateOutcome:
        """Run ``goal`` on ``model`` or, for ``None``, the parent's current model. If ``agent_id``
        names an agent, use its instructions, tools and bounds (item 87). ``thread_id`` is the chat of an earlier
        piece of that agent's work the run goes on in, reading its history (item 2718: only a return of the same work
        order does), ``None`` for a chat of its own, a fresh start. Wait until the run ends and report how it ended.
        ``opening`` is the first message its model reads in place of the goal, when it is more than the goal (item
        831: a group chat's conversation); the goal stays what its row and its page name.

        With ``detachable`` (item 1351) a message that reaches the caller's run while it waits ends the wait: the run
        goes on working, and the outcome comes back ``detached``; with ``wait`` false the wait is given up at once. A
        call that is cut while the caller's run goes on leaves it at work too, and a note tells that run (item 4406).
        ``plan_step`` is the step the caller named for the run, which a report that comes late does not close."""
        ...

    async def tell_member(self, from_run_id: str, to_agent_id: str, text: str) -> None:
        """Write ``text`` from the run ``from_run_id``, an agent working in a group chat, to the agent ``to_agent_id``
        of the same chat (item 2895): its run that works reads it as a note before its next step. Starts no run;
        refused with a ``RunConflict`` that says why (the agent does not work, a limit, a message that says nothing)."""
        ...

    async def tell_part(self, from_run_id: str, to_run_id: str, text: str) -> bool:
        """Write ``text`` from the run ``from_run_id``, which leads a group chat, to the run ``to_run_id`` of an agent
        at work on a part it sent (item 4406), which reads it as a note before its next step. Whether it reached the
        run: ``False`` when that run has ended. Refused with a ``RunConflict`` that says why (a message that says
        nothing, a run that has had its most notes)."""
        ...

    async def helpers_at_work(self, thread_id: str) -> list[str]:
        """The helpers that work in the background for the chat ``thread_id``: an agent by its name, any other by the
        first line of its goal and its run's id."""
        ...

    async def hand_reply(self, from_run_id: str, thread_id: str, goal: str, opening: str) -> RunRecord:
        """Start a run in the chat ``thread_id`` for a reply to a mail it sent (item 926), for the run ``from_run_id``
        that found it: ``goal`` is Dot's words, ``opening`` what the run reads first; it starts untrusted."""
        ...

    async def note_chat(self, thread_id: str, note: ChatNote) -> str | None:
        """Hand ``note`` to the run at work in the chat ``thread_id`` (item 957) and return its id, ``None`` when no run
        of this process works there: a note starts nothing."""
        ...


class OffClock(Protocol):
    """Awaits a wait of a running tool off the tool's own clock (item 1890): a batch of desktop steps that waits for
    the owner to step away is not time the tool spent working, as an answer of the owner's is not."""

    async def __call__[T](self, waiting: Awaitable[T]) -> T: ...


async def _on_the_clock[T](waiting: Awaitable[T]) -> T:
    """The wait as it is, where no executor runs the tool on a clock (a test, a nested call)."""
    return await waiting


@dataclass(frozen=True)
class ToolContext:
    """``output_chars`` is the most one tool result of the run may carry; a tool that pages its output sizes each page
    to fit it, so nothing is cut from the middle of a page. ``approvals`` is the run's approval mode, which decides
    what happens at a field that takes a secret and where the run's processes start (:func:`run_sandbox`);
    ``questions`` is what ``ask_user`` does in the run. ``facts``
    gives what the run's calls did so far, as the harness measured it, for a tool that has a claim checked.
    ``tainted`` says whether the run has read content third parties can author as it stands; a tool that writes
    something lasting reads it when it runs, as the run may have read such content after the context was made."""

    runtime: "Runtime"
    # The browser session this run works in: the daemon's.
    # Named for the type checker, so importing a tool does not load the desktop frameworks.
    browser: "BrowserSession"
    run_id: str
    # The agent whose run it is (item 94), ``None`` for Dot's: what the memory tools search as.
    agent_id: str | None
    thread_id: str
    mode: RunMode
    approvals: ApprovalMode
    questions: AskMode
    workspace: Path
    gate: Gate
    cancel: asyncio.Event
    output_chars: int
    facts: Callable[[], "RunFacts"]
    spawner: Spawner | None = None
    # Whether the run has read content third parties can author as it stands (the gate's ``tainted``), read when a tool
    # that writes something lasting asks: the memory tools mark the notes they save with it.
    tainted: Callable[[], bool] = _untainted
    # Whether the run has read such content at any time, which the owner's next message does not clear (the gate's
    # ``ever_tainted``): what a tool writes that every later run follows as the owner's word reads it (item 893).
    ever_tainted: Callable[[], bool] = _untainted
    # What the user wrote in this run, the goal and every instruction since, read when a tool must tell a secret the
    # user gave from one a page or a tool's output carries (item 797).
    user_text: Callable[[], str] = _no_user_text
    # The names of the tools the run was given, which bound the agents it makes (item 307); ``None`` outside a run of
    # the loop, which makes no agent.
    run_tools: frozenset[str] | None = None
    # The hosts that refused this run's plain requests (item 98); the next fetch of one goes to the browser first.
    refused_hosts: RefusedHosts = field(default_factory=RefusedHosts)
    # The documents this run's web_fetch read (item 956), which the next part of one is cut from.
    read_documents: ReadDocuments = field(default_factory=ReadDocuments)
    # How a tool that makes further calls makes them (``code_run``, item 1501): handed to that tool by the executor for
    # the call, with the run's own registry and gate behind it; ``None`` for every other tool, and inside the calls it
    # makes.
    nested: "NestedCalls | None" = None
    # The owner's own messages that reached the run and its model has not read (item 1685), which end a wait; ``None``
    # where no message reaches the run while a tool works (a resumed run's look back, a hand-over, OpenCode).
    owner_words: OwnerWords | None = None
    # How a tool waits off its own clock (item 1890): handed to the tool by the executor for the call.
    off_clock: OffClock = _on_the_clock
    # Whether nobody started the run (item 2016): a schedule's, a watcher's, Dot's own initiative's, or one
    # that goes on from them, as Dot decided when the run started (``RunGate.unattended``), never a model. Its
    # processes start in the sandbox in every mode (:func:`run_sandbox`). ``False`` outside a run of the loop.
    unattended: bool = False
    # Whether the call was put to the owner or the main model and they said yes (item 2647), on a card that named
    # what it acts on: handed to the tool by the executor for the call. ``browser_act`` checks then, right before a
    # step acts, that its element still has the name the card showed. ``False`` for a call the policy let through,
    # every call of a yolo run and while free mode is on, and outside a run of the loop.
    approved: bool = False
    # The owner's proven yes to this one payment click (item 2965), handed to the tool by the executor: ``browser_act``
    # clicks only the one button, on the page and at the amount it was asked at, before it lapses.
    allowance: PaymentAllowance | None = None
    # What the gate counted for this call before it runs (item 3684), handed to the tool by the executor: a tool that
    # knows nothing of its step happened takes it back (``Store.uncount_step``); else it stays counted.
    counted: CountedStep | None = None
    # The id of the call, handed to the tool by the executor: what a command prints is told live under it (item 4021).
    call_id: str | None = None
    # One model step's inbox checkpoint; uninterruptible final steps and other callers have none.
    superseded: Callable[[], bool] = bool
    # Whether a shell command's output longer than one result holds is kept in a file the result names (item 4058).
    # A command schedule's firing turns it off: no model reads the result, so the file would be written unnamed and
    # nothing would read it back.
    keep_long_output: bool = True


async def read_outside(ctx: ToolContext) -> bool:
    """Whether what the run writes down may carry a page's words: it read content third parties can author at any
    time, or a run of its chat, or of a chat above it, ever did (items 4266 and 4267). The owner's next message
    clears a run's taint, not the page's words, which the chat's history keeps; a helper starts in a chat of its own
    with what the run that delegated to it wrote, so the chats above it count. What a run writes to start later (a
    schedule, a work order, a thing on Dot's list, a saved browser action) and a skill it saves read this, so the
    work that starts from it is marked as the page's words are. A memory note does not: it goes by what its own run
    read, so the owner's "remember this" in a chat that once read a page is still saved by itself."""
    return ctx.ever_tainted() or await ctx.runtime.store.line_ever_tainted(ctx.run_id)


def run_sandbox(ctx: ToolContext) -> Sandbox:
    """Where the processes of the run start (:meth:`dotagent.policy.sandbox.SwitchedSandbox.for_run`): a run nobody
    started in the sandbox in every mode (item 2016); else in the sandbox of the runtime while it is on — with its
    file rules left out while free mode is on, as the file tools reach those paths then (item 3479) — or as they
    are in a yolo run, whose lines the guard lets change Dot's own files as well."""
    return ctx.runtime.sandbox.for_run(ctx.approvals, ctx.unattended, free=ctx.runtime.approvals.free)


def mcp_run_sandbox(ctx: ToolContext) -> Sandbox:
    """Where the run's MCP calls reach a server Dot starts (item 3769): by :func:`run_sandbox`'s rule, in the MCP
    profile (:meth:`dotagent.policy.sandbox.SwitchedSandbox.for_mcp`), on a session of that sandbox's own."""
    return ctx.runtime.sandbox.for_mcp(ctx.approvals, ctx.unattended, free=ctx.runtime.approvals.free)
