"""Row types returned by the store."""

import base64
import binascii
import json
import math
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from dotagent.core.types import FrozenModel, JsonObject
from dotagent.llm.types import Effort, OneMessage, Speed
from dotagent.policy.types import ApprovalMode, PaceClass
from dotagent.store.kinds import KindBy, MemoryKind
from dotagent.vault.cards import Brand

# Which Chrome the browser tools work in: Dot's own, or the one the user has open (attached over its debugging port).
type BrowserMode = Literal["own", "attach"]

RunStatus = Literal["queued", "running", "done", "blocked", "failed", "cancelled", "ending"]
# A run in one of these has not ended.
# The states a run moves between while it works; only an end (``Store.end_run``) leaves them (item 1103).
WorkingStatus = Literal["queued", "running", "blocked"]
# A run whose end is decided but not stored yet (``ending``) is one of them: whatever asks whether a run works on a
# chat or a restart reads it as at work, so a new run does not start beside it, a chat is not deleted under
# it, and a restart closes it as a run left at work. Its own name keeps a page from showing it running, and nothing
# moves it back to running (``Store.set_run_status``).
WORKING_STATUSES: frozenset[RunStatus] = frozenset({"queued", "running", "blocked", "ending"})
OCCUPIED_STATUSES: frozenset[RunStatus] = WORKING_STATUSES
# The events that say whether a run is tainted after them (item 243): it starts so or not (``run_queued``), a tool's
# result may taint it (``tool_result``), and a message of the owner that steers it clears the taint (``steer``); Dot's
# words that the owner did a step kept for them vouch for nothing and keep it as it was (item 482).
TAINT_EVENTS: tuple[str, ...] = ("run_queued", "tool_result", "steer", "compacted")
# The event a run leaves when it asks as a run started by voice (item 2652): when it starts so, or when a spoken request
# is steered into it. The runs that resume it or carry it on read it, as does a schedule it makes; a page draws none.
SPOKEN_EVENT: str = "spoken"
# The event a run leaves when it goes on with work nobody started though its own source and its chat do not say so (item
# 4040): one a secret saved on such work's card starts, and one told in the owner's chat that a command of a schedule's
# firing ended. The runs that resume it or carry it on read it; a page draws none.
UNATTENDED_EVENT: str = "unattended"
# ``share`` is the mode of the runs a Dot that had the post card's Share (item 2356, removed by item 2732) stored: no
# run starts in it now, and the stored ones are read as they were.
RunMode = Literal["task", "chat", "research", "share"]
# The removed social starts could carry another person's words in their goals. Saved runs still have these sources.
LEGACY_OUTSIDE_RUN_SOURCES: frozenset[str] = frozenset({"share", "mention"})
# A model pick restarts a goal but does not restore its origin when a previous resume's link was pruned.
UNKNOWN_RESTART_SOURCE: str = "restart_unknown"
UNTRUSTED_REPLAY_SOURCES: frozenset[str] = LEGACY_OUTSIDE_RUN_SOURCES | {UNKNOWN_RESTART_SOURCE}
# What a message, and a chat's next follow-up, asks for (item 495): a run's mode, or ``auto``, which each message
# settles by its own words (agent/mode_words.py).
ChatMode = Literal["auto", "task", "chat", "research"]
# Whose words a chat's last line in the sidebar is: the owner's message, or the answer to it (item 277).
ChatLineRole = Literal["user", "assistant"]
# How a run was handed a note: at its start, by a memory_search call, or as a note changed while it ran.
# ``failure``: a lesson about a tool, handed with that tool's error (item 1111).
MemoryUseHow = Literal["start", "search", "live", "site", "failure"]
# ``pending``: a run waits for the answer; ``left``: a question a run left for the user and went on without (answering
# it carries the work on in its thread; it stays until it is answered, and expires when its chat is rewound to before
# its run, or when the time a kept step has runs out: ``kept_until``).
ApprovalStatus = Literal["pending", "left", "approved", "denied", "expired"]
# The application a draft goes out with (item 314): ``mail`` an email by Mail, ``message`` an iMessage by Messages.
DraftChannel = Literal["mail", "message"]
# ``waiting``: for the owner to send or discard it; ``sending``: handed to the application; ``failed``: the application
# refused it, and the owner may send it again or discard it; ``sent`` and ``discarded`` are final.
DraftStatus = Literal["waiting", "sending", "sent", "discarded", "failed"]
# The platforms a post card shows (items 2188, 2357).
PostPlatform = Literal["x", "linkedin", "facebook", "threads", "bluesky", "mastodon", "instagram"]
# Where a thing on Dot's own list stands (item 715): to do, being done by a run of its own, done, or let go.
TodoStatus = Literal["open", "doing", "done", "dropped"]
# Where a work order stands (item 907): ``assigned`` is recorded and its run not started; ``working`` an attempt's run
# is at work; ``in_review`` the attempt ended (or ran past its time, or failed) and the lead has not judged it;
# ``returned`` the lead sent it back and the next attempt has not started; ``accepted`` and ``cancelled`` are final;
# ``escalated`` waits for the owner: the lead can only cancel it, and the owner's answer sends it back to review
# (item 3047) or drops it.
WorkOrderStatus = Literal["assigned", "working", "in_review", "returned", "accepted", "escalated", "cancelled"]
# The moves between them: the store refuses any other, so that a late end of an attempt cannot undo a verdict. A move
# to the status an order has changes only its note and the rest.
WORK_ORDER_MOVES: dict[WorkOrderStatus, frozenset[WorkOrderStatus]] = {
    "assigned": frozenset({"working", "in_review", "cancelled", "escalated"}),
    "working": frozenset({"in_review", "cancelled", "escalated"}),
    "in_review": frozenset({"accepted", "returned", "assigned", "escalated", "cancelled"}),
    # Back to review when the attempt it was sent back for never started (item 1237).
    "returned": frozenset({"working", "in_review", "assigned", "cancelled", "escalated"}),
    "escalated": frozenset({"in_review", "cancelled"}),
    "accepted": frozenset(),
    "cancelled": frozenset(),
}
# An order in one of these is open: somebody still has to do or judge something about it.
OPEN_WORK_ORDERS: tuple[WorkOrderStatus, ...] = ("assigned", "working", "in_review", "returned", "escalated")
# The open orders a bot still holds: an escalated one waits for the owner, not for its bot (item 2067).
BOT_HELD_WORK_ORDERS: tuple[WorkOrderStatus, ...] = ("assigned", "working", "in_review", "returned")
Behavior = Literal["allow", "preapproved", "ask", "handoff"]
# How the end of a schedule's run is told (item 461): every end, only a first failure or an end that needs the owner,
# or nothing.
NotifyLevel = Literal["always", "problems", "never"]
# The reactions the owner can put on a message of Dot's (item 586), by what each means: 👍 good, ❤️ love it, 👎 not right
# (``wrong``), 🔁 do it again, 📌 remember this, ❓ explain, ✋ hold on.
ReactionName = Literal["good", "love", "wrong", "again", "remember", "explain", "hold"]


class ThreadRecord(FrozenModel):
    """A chat's thread. ``team_id`` is the team the chat is with (item 610), ``None`` for any other chat: every run of
    the thread is told that team's context, whoever started it. ``agent_id`` is the agent the chat is with, ``None`` for
    a chat that is nobody's or Dot's: a message the owner sends in it goes to that agent, and it is the agent's home
    chat however many chats are newer."""

    id: str
    title: str
    source: str
    created_at: float
    updated_at: float
    team_id: str | None
    agent_id: str | None = None
    # The chat this thread is a lane of (item 1984): a task that works beside the chat's own run, which the chat list
    # does not show; ``None`` for a chat, and for every thread from before lanes.
    lane_of: str | None = None


class BranchedChat(FrozenModel):
    """A chat started from a finished answer of another (item 2864): the new chat and its newest run (the copy of the
    answer, which the pages open it by), the chat and the answer it was started from, how many turns of the source it
    holds, and whether this call made it (``False`` when the same key had made it already)."""

    thread_id: str
    run_id: str
    title: str
    source_thread_id: str
    source_run_id: str
    runs: int
    created: bool


class BranchOrigin(FrozenModel):
    """Where a chat that was started from an answer came from (item 2864): the chat it was started from, by its
    current name, and the answer's run, which opens the source at that turn."""

    thread_id: str
    title: str
    run_id: str


class ModeAudit(FrozenModel):
    """What the owner chose and why it resolved as it did (item 2579); it never selects or authorizes a mode."""

    mode_asked: ChatMode
    mode_reason: Literal["asked", "only_looks", "default_task"]
    mode_phrase: str | None = None

    def event_data(self) -> JsonObject:
        data: JsonObject = {"mode_asked": self.mode_asked, "mode_reason": self.mode_reason}
        if self.mode_phrase is not None:
            data["mode_phrase"] = self.mode_phrase
        return data


class ChatChoices(FrozenModel):
    """What the next follow-up of a chat starts with, as its composer shows it (item 199): the mode (``auto`` lets each
    message's words settle it, item 495), the model and the reasoning level asked of it, the speed (fast mode, item
    223), the approval mode and goal mode. ``None`` takes the daemon's: its default model, the configured level,
    ``[policy] approvals`` and ``[agent] goal_mode``; a chat (the mode) has no goal mode. A chat's choices are those
    its first run started with, until the owner picks others in its composer."""

    mode: ChatMode
    model: str | None
    effort: Effort | None
    speed: Speed = "standard"
    approvals: ApprovalMode | None
    goal_mode: bool | None

    @model_validator(mode="after")
    def _goal_mode_fits(self) -> Self:
        if self.mode == "chat" and self.goal_mode is True:
            raise ValueError("goal mode is for task and research runs, not for a chat")
        return self


class RunPicks(FrozenModel):
    """What the owner picked in the composer for one message (item 318): ``plugins``, the MCP servers whose tools the
    run starts with (by the server's name, a connected app's among them); ``skills``, the skills whose instructions it
    starts with (by name); ``plan_first``, that it writes its plan and asks before it changes anything; ``accounts``,
    the Google and Microsoft accounts signed in whose mail and calendar the run starts with (by address, item 496; the
    picks kept before it name none)."""

    plugins: tuple[str, ...]
    skills: tuple[str, ...]
    plan_first: bool
    accounts: tuple[str, ...] = ()


NO_PICKS: RunPicks = RunPicks(plugins=(), skills=(), plan_first=False, accounts=())


class ChatTeam(FrozenModel):
    """The team a chat is with (item 610), as the chat's row and page name it: ``id`` (the chat's ``actor_id``), the
    team's name and the ids of its agents in order, whose faces the chat wears."""

    id: str
    name: str
    agents: tuple[str, ...]


class ThreadSummary(FrozenModel):
    """One chat of the sidebar: a thread with the runs a person started on it (``run_count`` of them) and the latest of
    those runs, which the chat opens on. ``updated_at`` is the later of the last message and the start of the latest
    run; ``latest_created_at`` is when the latest run was created, which a message during the run does not move (the
    sidebar counts a working chat's time from it). ``pinned_at`` is when the owner pinned the chat, ``None`` for one not
    pinned (item 130). ``unread`` is true when the latest run ended after the owner last saw the chat, or ended and the
    owner marked the chat unread (item 131). ``actor_id`` names whose face the chat wears (item 277): the agent of the
    latest run, else the team the chat is with (``team``, item 610);
    ``None`` for a chat with Dot, which wears a creature of its own. ``last_message`` is the chat's latest words on one
    plain line: the answer of the latest run once it ended with one, else the message that started it; ``last_role``
    says whose they are. ``loop_cron`` is the rhythm of the chat's loop (item 580): of the switched-on repeating
    schedule whose runs go on in the chat (``/loop``, or one a run of it made) that fires next, ``None`` for a chat
    with no such schedule; ``loop_next_at`` is when it fires next. Threads that only hold delegated runs are not chats
    and are never listed."""

    id: str
    title: str
    source: str
    created_at: float
    updated_at: float
    pinned_at: float | None
    run_count: int
    latest_run_id: str
    latest_status: RunStatus
    latest_mode: RunMode
    latest_created_at: float
    unread: bool
    actor_id: str | None
    last_message: str
    last_role: ChatLineRole
    loop_cron: str | None
    loop_next_at: float | None
    team: ChatTeam | None
    # Why the newest run ended as the store keeps it (``end_reason``, item 2096: the pages say "Not verified" for
    # ``unverified``, not "Failed"); ``None`` while it works or when no reason was kept.
    latest_end_reason: str | None = None
    # When the owner hid the chat (item 2465): the lists show it under Hidden, unless it waits on the owner; ``None``
    # for a chat in sight. A hidden chat's runs, asks and notifications go on as any chat's do.
    hidden_at: float | None = None
    # The bot whose main chat this is (item 2608): an agent's id, or ``"dot"`` for Dot's; ``None`` for any other chat.
    # A bot opens on its main chat, and Start fresh moves the bot's pointer away from it.
    main_of: str | None = None
    # The chat's tasks (its lanes, item 2013) whose newest run ended after the owner last saw them, by their threads'
    # ids (item 2756): no list holds a lane, so its chat carries what of it is unread, as a mark on its row and on its
    # Tasks; opening the task marks it seen.
    unread_tasks: list[str] = Field(default_factory=list)
    # How many of the chat's tasks (its lanes, item 2013) work now (item 4244): a task whose newest run is queued,
    # running or ending. One that waits for the owner is not counted, as its ask already says the chat needs them.
    # The chat's own run is ``latest_status``; without this a chat whose own run ended while a task works read as
    # at rest in the phone's list.
    working_tasks: int = 0


class MentionChat(FrozenModel):
    """A chat the composer's `@` panel offers (item 2755): every chat with a run a person started, a bot's tasks (the
    lanes of a chat, item 1984) and group chats among them, by its ``title``. ``latest_at`` is its newest activity, the
    later of its last message and the start of its latest run. Whose it is: the team's when ``team_id`` names one, else
    ``agent_id``'s, the bot it is bound to or the bot of its latest run, ``"dot"`` for Dot's own."""

    id: str
    title: str
    latest_at: float
    agent_id: str
    team_id: str | None


class ThreadRevision(FrozenModel):
    """A chat whose revision moved (item 1686): to ``revision``, or ``deleted`` at it."""

    thread_id: str
    revision: int
    deleted: bool


class ChatHit(FrozenModel):
    """One find of the chat search (item 1740): the text it is in is a message of the chat's history (``kind`` ``m``,
    ``ref`` the role that said it, ``seq`` its place) or the answer of a run (``kind`` ``r``, ``ref`` the run's id,
    ``seq`` -1); ``snippet`` is the words around the match, the matched words in ``[...]`` brackets."""

    thread_id: str
    seq: int
    kind: Literal["m", "r"]
    ref: str
    snippet: str


class FileHit(FrozenModel):
    """One find of the files search (the Files chip of the chat search): a file the owner attached to a message of a
    chat (``kind`` ``attachment``, ``attachment_id`` its upload) or one a run of it wrote or edited with ``write_file``
    or ``edit_file`` and that call did its job (``kind`` ``made``, ``attachment_id`` ``None``). ``thread_id`` and
    ``run_id`` are the chat the owner sees and its run that opens it, a helper's file under the run at the root of its
    line; ``name`` is the file's name, ``path`` as the call named it (``~/`` for
    the home folder; an attachment's own name), ``at`` when it was attached or last written."""

    thread_id: str
    run_id: str
    kind: Literal["attachment", "made"]
    name: str
    path: str
    attachment_id: str | None
    at: float


class ChatMessage(FrozenModel):
    """A user's or an assistant's message of a chat's history, with its place in it (item 1740)."""

    seq: int
    role: Literal["user", "assistant"]
    text: str


class OwnerWord(FrozenModel):
    """A piece of what the owner told a run, which a reviewer takes as authority (items 2610, 2611): ``typed``, text
    the owner wrote (a message, a steer, a note, the words of an answer); ``pick``, the label of an option of a question
    Dot wrote, which the owner tapped (Dot's wording: the reviewers are told so, and no code check reads it); and
    ``secret``, a short code the owner wrote on a secret card (item 1073), which the reviewers and a secret field read
    as typed text but which is never recorded nor copied into a schedule."""

    kind: Literal["typed", "pick", "secret"]
    text: str


def run_cursor(created_at: float, run_id: str) -> str:
    """The opaque token a client sends back as ``before_cursor`` to read the page of runs before the run
    ``run_id``, which began at ``created_at`` (item 3636): the pair, encoded by the daemon, so that no client
    builds it and the page can end before that run in the list's own order, runs begun at the same instant as it
    included. It is a place in a list, not a secret: a client could as well send ``before``."""
    raw: bytes = json.dumps([created_at, run_id], separators=(",", ":")).encode()
    return "c1." + base64.urlsafe_b64encode(raw).decode().rstrip("=")


class RunCursor(FrozenModel):
    """What a :func:`run_cursor` token holds: when the run began and its id (item 3636)."""

    created_at: float
    run_id: str


def read_run_cursor(token: str) -> RunCursor | None:
    """The place :func:`run_cursor` encoded, or ``None`` when ``token`` is not such a token (item 3636)."""
    if not token.startswith("c1."):
        return None
    body: str = token[3:]
    try:
        raw: bytes = base64.b64decode(body + "=" * (-len(body) % 4), altchars=b"-_", validate=True)
        pair: object = json.loads(raw)
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(pair, list) or len(pair) != 2:
        return None
    began, run_id = pair
    if isinstance(began, bool) or not isinstance(began, (int, float)) or not math.isfinite(began) or began <= 0:
        return None
    # A run's id is ASCII; JSON can carry half of a surrogate pair, which the database cannot take.
    if not isinstance(run_id, str) or not run_id.isascii() or not 1 <= len(run_id) <= 64:
        return None
    return RunCursor(created_at=float(began), run_id=run_id)


class ListedHelper(FrozenModel):
    """The fields a chat row uses from one helper, without the full run, its events or result."""

    id: str
    thread_id: str
    parent_run_id: str
    status: RunStatus
    goal: str
    created_at: float


class RunName(FrozenModel):
    """What a run is called where a text names it by its id (item 4372): its chat's title, and the bot whose chat it is,
    ``None`` for Dot."""

    id: str
    title: str
    agent: str | None


class RunRecord(FrozenModel):
    """One run. ``effort`` is the reasoning level it was started with (``None`` for runs stored before it was kept);
    ``speed`` is ``fast`` when it was started in fast mode (item 223), which its steps on a model with fast mode use;
    ``once`` is the choice for one message it was started with (item 251; ``effort`` is then the level that choice
    asks for); ``approvals`` and ``goal_mode`` are the approval mode and the goal mode it ran with (runs stored before
    they were kept hold ``standard``, ``None``, ``ask`` and ``False``, which is how those runs behaved). ``agent_id`` is
    the agent the run belongs to (item 86), ``None`` for Dot. ``rewindable`` says whether its chat can be rewound to
    before its first message (item 282): Dot kept where that message went in the chat's history, which it does not for a
    delegated run, nor did for runs from before. ``follows_reaction`` is the
    reaction of the owner's that the run follows up (item 844), ``None`` for any other run: the conversation draws no
    message of the owner's for it, its goal being Dot's words for the reaction, which stands as a chip on the message
    reacted to. ``goes_on`` says the run goes on from an earlier one with that run's goal and nothing of the owner's
    added (item 4044): the conversation draws no message of the owner's for it either."""

    id: str
    thread_id: str
    goal: str
    mode: RunMode
    model: str
    status: RunStatus
    created_at: float
    finished_at: float | None
    result: str
    steps: int
    input_tokens: int
    output_tokens: int
    parent_run_id: str | None
    source: str
    effort: Effort | None
    speed: Speed
    once: OneMessage | None
    approvals: ApprovalMode
    goal_mode: bool
    agent_id: str | None
    rewindable: bool
    follows_reaction: ReactionName | None = None
    goes_on: bool = False
    # Why the run ended, stored beside the result text (which stays the words a person reads). ``None`` for a run that
    # has not ended, and for one stored before the reason was a column of its own.
    end_reason: str | None = None
    # Why the run failed, in one stable line for a phone row (item 3250), derived from the status, the result and
    # ``end_reason`` as the record is read (:func:`dotagent.store.endings.failure_reason`); ``None`` for a run not
    # shown failed. Never stored and never taken from a sender: the validator below works it out again, so a run an
    # older daemon sent without it gains it, and no sent line stands over the stored end.
    failure_reason: str | None = None
    # How many hand-offs between agents lie between this run and the message of a person, a schedule or a watcher that
    # began the chain of work it belongs to (item 1741): a run another run delegated or messaged, a work order's
    # attempt, the lead's run woken by its answer and a thing on Dot's list a run put there, each one more than the run
    # it came from. Set by the manager that launches the run and never by a model, so no run can lower it; 0 for a run
    # that began a chain.
    hops: int = 0
    # What of the owner's words the run's own start carries (item 2611): the goal of their message, the answer of a
    # continuation with the words of the run it goes on from, a schedule's firing's as its schedule says. Recorded as
    # the run is stored and read back by every later start of its chat, never worked out again from the goal. Empty
    # for a run of Dot's words, and for a run stored by any other path.
    owner_words: tuple[OwnerWord, ...] = ()
    # The token a client sends back as ``before_cursor`` to read the page before this run (item 3636,
    # :func:`run_cursor`). Derived as the record is read, never stored and never taken from a sender: the
    # validator below works it out again, so a run an older daemon sent without it gains it.
    cursor: str = ""

    @model_validator(mode="after")
    def _cursor_derived(self) -> Self:
        token: str = run_cursor(self.created_at, self.id)
        if token != self.cursor:
            object.__setattr__(self, "cursor", token)
        return self

    @model_validator(mode="after")
    def _failure_reason_derived(self) -> Self:
        # Read here, not at the top: ``store.endings`` reads this module's ``RunRecord``.
        from dotagent.store.endings import failure_reason

        line: str | None = failure_reason(self.status, self.result, self.end_reason)
        if line != self.failure_reason:
            object.__setattr__(self, "failure_reason", line)
        return self


class DeletedRunRecord(FrozenModel):
    """What the run ledger of item 1323 keeps of a run deleted with its chat, as the recall tool reads it back (item
    2077): where it came from, its model, how it ended, when, and the ids of its parent run and of its chat's schedule;
    no words of it."""

    id: str
    source: str
    model: str
    status: RunStatus
    created_at: float
    finished_at: float | None
    deleted_at: float
    parent_run_id: str | None
    schedule_id: str | None


class RewindCut(FrozenModel):
    """What a rewind of a chat to before one of its runs took out of it (item 282): ``rewound`` is that run and the
    chat's later runs, oldest first, and ``back_to`` the run the chat ends with now (``None`` when none is left)."""

    thread_id: str
    rewound: tuple[RunRecord, ...]
    back_to: str | None


CharacterShape = Literal["circle", "pebble", "squircle", "capsule", "triangle", "hexagon", "cloud", "droplet"]
CharacterExpression = Literal[
    "neutral",
    "attentive",
    "surprised",
    "excited",
    "happy",
    "laughing",
    "angry",
    "sad",
    "scared",
    "suspicious",
    "confused",
    "curious",
    "proud",
    "shy",
    "unimpressed",
    "sleepy",
]
CharacterColour = Literal[
    "ink", "brown", "red", "orange", "amber", "green", "teal", "blue", "violet", "pink", "grey", "cream"
]


class AgentLook(FrozenModel):
    """How an agent's character looks (item 102): one of the shapes, rest expressions and colours the phone
    draws (``ios/Next/App/BotFace.swift``)."""

    shape: CharacterShape
    expression: CharacterExpression
    colour: CharacterColour


# How long what an agent never does may be (item 875): a few lines, as a template's are.
REFUSES_CHARS: int = 2000


class AgentToolUse(FrozenModel):
    """What an agent's newest ended runs did (item 874): how many runs, the tokens they spent, when the newest
    began (``None`` before any ended) and the calls of each tool."""

    runs: int
    tokens: int
    newest: float | None
    calls: dict[str, int]


# Where a new agent came from when no address says it (item 2619), kept in its ``source`` so the ways bots are made can
# be counted: one of Dot's own templates (``template:<id>``), pasted text, an agent file (item 315), the owner's own
# words or a run's ``create_agent``. A catalogue template and an import of a link keep their address instead.
TEMPLATE_SOURCE: str = "template:"
TEXT_IMPORT_SOURCE: str = "import:text"
OWNER_SOURCE: str = "owner"
# The ``source`` of the runs that resume another run (``agent/resume.py``).
RESUME_SOURCE: str = "resume"
RUN_SOURCE: str = "run"
# What a request to make an agent may give as its ``source``: an address, or a kind of the above but the owner's and a
# run's, which the store gives the agent that comes with none.
AGENT_SOURCE_PATTERN: str = r"^(?:https?://\S+|template:[a-z0-9-]+|import:text|import:file)?$"


class AgentDeletionMessage(FrozenModel):
    id: str
    text: str
    attachments: int


class AgentDeletionReceipt(FrozenModel):
    revision: str


class AgentDeletionReview(AgentDeletionReceipt):
    messages: tuple[AgentDeletionMessage, ...]


class AgentRecord(FrozenModel):
    """An agent the owner made (item 86): a name, a role in one line, the instructions that join the system prompt of
    its runs, and the bounds of its runs: ``effort`` and ``approvals`` (``None`` for the configured ones) and ``tools``,
    the names of the tools it may use (empty for every tool). Its face is its ``look`` (item 102), or with ``None`` the
    shape and colour its id's hue gives it. It has no model of its own (item 2734): a run takes its chat's,
    else Dot's main one.
    ``made_by`` is the run that made it with ``create_agent`` (item 99), ``None`` for one the owner made.
    ``paused_at`` is when the owner paused it (item 465): its schedules start nothing by themselves until it is resumed;
    ``None`` while it works. Dot itself is ``DOT_AGENT``, never stored; its look lives in the kv store under
    ``look:dot``."""

    id: str
    name: str
    role: str
    instructions: str
    effort: Effort | None
    approvals: ApprovalMode | None
    tools: tuple[str, ...]
    created_at: float
    updated_at: float
    made_by: str | None
    look: AgentLook | None
    paused_at: float | None
    refuses: str = ""
    # Where it came from: the address its instructions came from (item 2286), the file of a catalogue template or what
    # an import read; else, for an agent made since item 2619, one of the kinds above (``TEMPLATE_SOURCE`` with its id,
    # ``TEXT_IMPORT_SOURCE``, ``FILE_IMPORT_SOURCE``, ``OWNER_SOURCE``, ``RUN_SOURCE``). Empty for one made before.
    source: str = ""
    # When the owner hid the agent from the lists (item 2465); ``None`` while it is in sight. Its schedules, watchers,
    # runs and asks go on as any agent's do: hiding only moves its row.
    hidden_at: float | None = None


class SplitBot(FrozenModel):
    """A bot a split of an agent makes (item 3676): its name, its role and the split agent's schedules it takes
    over."""

    name: str
    role: str
    schedule_ids: tuple[str, ...]


class BotLoadRow(FrozenModel):
    """What one bot carries, counted from the store with no model (item 2067): its open work orders, its routines
    switched on (and all of them), ``objectives`` (kept on the wire at 0 since item 3502 dropped the table), and its
    runs (Dot's own, not the parts its runs handed out) of the window and of the window before it: how many, how many
    ended done or failed, their steps in all, and when its newest run of any age (of those counted) began.
    ``agent_id`` is Dot's id for Dot."""

    agent_id: str
    open_orders: int
    active_routines: int
    routines: int
    objectives: int
    runs: int
    done: int
    failed: int
    steps: int
    prior_runs: int
    prior_done: int
    last_run_at: float | None


DOT_AGENT_ID: str = "dot"
DOT_AGENT: AgentRecord = AgentRecord(
    id=DOT_AGENT_ID,
    name="Dot",
    role="Your assistant",
    instructions="",
    effort=None,
    approvals=None,
    tools=(),
    created_at=0.0,
    updated_at=0.0,
    made_by=None,
    look=None,
    paused_at=None,
)


class TeamRecord(FrozenModel):
    """A team the owner has (item 610): a name, what it does, and its agents, by id, in the order the pages show them. A
    chat with the team (a thread whose ``team_id`` it is) works as the team: Dot leads its agents and hands each its
    part. ``ready_team`` is the ready team (item 504) it was made from, ``None`` for one the owner put together from
    their own agents, so that a second Use of that ready team finds this record. Its agents are the owner's: removing
    the team removes this record and nothing else."""

    id: str
    name: str
    purpose: str
    agents: tuple[str, ...]
    created_at: float
    ready_team: str | None
    # When the owner hid the team's row from the lists (item 2880); ``None`` while it is in sight. Its chats, asks and
    # runs go on as any team's do: hiding only moves its row.
    hidden_at: float | None = None


def chat_team(team: TeamRecord | None) -> ChatTeam | None:
    """The team as a chat's row and page name it (:class:`ChatTeam`); ``None`` for a chat with no team."""
    return None if team is None else ChatTeam(id=team.id, name=team.name, agents=team.agents)


class EventRecord(FrozenModel):
    id: int
    run_id: str
    ts: float
    kind: str
    data: JsonObject


class SentClaim(FrozenModel):
    """The key and timestamp distinguish this attempt from a stale claim taken over by another sender."""

    key: str
    """The kind of sending and the page's own key (``queue:3f1c…``), as the store holds them."""
    sent_at: float

    @property
    def page_key(self) -> str:
        """The key as the page gave it, by which the page knows its message."""
        return self.key.partition(":")[2]


class SentMessage(SentClaim):
    """A message the pages sent with a key of their own, kept so that the same message sent again (after an answer
    that was lost) is not done twice: ``target`` is the run it started or steered, or the queued message it became;
    ``None`` while its sending is under way."""

    target: str | None


class WorkingRun(FrozenModel):
    """A run at work (queued, running or blocked on a question), its chat, and the process that drives it
    (:mod:`dotagent.agent.owners`)."""

    run_id: str
    thread_id: str
    owner: str


class ApprovalRecord(FrozenModel):
    """A question a run asked: of the policy, of the agent itself, or one answered without a person. A step kept for the
    owner (item 482) also has ``digest``, the fingerprint of its action that keeps it once in its chat, and
    ``kept_until``, when it lapses; both are None for any other. The owner's yes to a kept ask (item 483) holds until
    ``permit_until`` and is spent at ``used_at``, the first time the run does the step; None for any other. A kept step
    belongs to the conversation ``scope_thread_id``, where it is kept once and its answer holds."""

    id: str
    run_id: str
    created_at: float
    decided_at: float | None
    status: ApprovalStatus
    tool: str
    summary: str
    severity: str
    args: JsonObject
    decided_by: str | None
    note: str
    digest: str | None
    kept_until: float | None
    permit_until: float | None
    used_at: float | None
    scope_thread_id: str | None


class TodoRecord(FrozenModel):
    """A thing Dot means to do for the owner on its own (item 715): what (``title``) and why it helps them (``why``),
    who put it on the list (``source``: a run's tool, the owner, the search for work) and the run that did
    (``source_run_id``), whether that run had read content third parties can author (``tainted``, which the run that
    does it starts with), how many runs tried it, the newest of them and what came of it (``note``)."""

    id: str
    title: str
    why: str
    source: str
    source_run_id: str | None
    tainted: bool
    status: TodoStatus
    attempts: int
    run_id: str | None
    note: str
    created_at: float
    updated_at: float


class WorkOrderRecord(FrozenModel):
    """A piece of work the lead (Dot, or an agent that leads a team) handed to one agent (item 907): what it is
    (``title``, ``brief``), what done means (``acceptance``), who has it and where it stands.
    ``run_ids`` are the runs of its attempts in order (``attempts`` counts them); ``run_id`` and ``thread_id`` are the
    run and the chat that assigned it, and ``lead_run_id`` the run that started the newest attempt, which is told when
    that attempt ends. ``tainted`` says whether the words of the order or of any attempt came of content third parties
    can author, so that no run reads them as the owner's. ``note`` is the last thing said of it: why it went to
    review, or what the lead wrote."""

    id: str
    agent_id: str
    title: str
    brief: str
    acceptance: str
    status: WorkOrderStatus
    attempts: int
    run_ids: tuple[str, ...]
    run_id: str | None
    thread_id: str | None
    lead_run_id: str | None
    due_at: float | None
    tainted: bool
    note: str
    created_at: float
    updated_at: float


class DraftMailbox(FrozenModel):
    """Where an email draft also is in the owner's own mailbox (item 2047): the account signed in (``provider``,
    ``account``), the provider's id of the draft and its version, the message it answers (None for a new mail), and
    the address that opens it in Gmail or Outlook on the web. Its Send goes through that account; without one, through
    Mail."""

    provider: Literal["google", "microsoft"]
    account: str
    remote_id: str
    # The draft's version as Dot last wrote it (Gmail's message id, Graph's changeKey): one that moved since was
    # changed in the mailbox, and Dot does not write over it.
    version: str
    reply_to: str | None
    link: str


class DraftRecord(FrozenModel):
    """An email or a message a run wrote for the owner (item 314). Nothing goes out until the owner presses Send, and
    then with the recipients and words as they stand on the card; ``error`` says why the last send failed; ``mailbox``
    is the draft's place in a mailbox of the owner's, None for one Mail or Messages sends."""

    id: str
    run_id: str
    channel: DraftChannel
    to: tuple[str, ...]
    cc: tuple[str, ...]
    subject: str
    body: str
    status: DraftStatus
    created_at: float
    decided_at: float | None
    error: str | None
    mailbox: DraftMailbox | None


class ShownPage(FrozenModel):
    """A page of HTML that a run wrote and showed in the conversation (``show_page``). Its id is all it takes to read
    it: the daemon serves the page to whoever names it (``GET /pages/<id>``), so the id is made to be unguessable."""

    id: str
    run_id: str
    title: str
    html: str
    created_at: float


# What a saved output is (item 2858). A run shows pages only, so far.
GalleryKind = Literal["image", "video", "file"]
SavedKind = Literal["page", "image", "video", "file"]


class GalleryAsset(FrozenModel):
    """Where the original kept in Saved is read, through the gallery's file limits."""

    path: str
    name: str
    kind: GalleryKind
    generated: bool = False


class LibraryChat(FrozenModel):
    """A chat the Library reads, and a time that nothing in its gallery is later than."""

    id: str
    title: str
    newest: float


class GalleryEvent(FrozenModel):
    """An event the chat Gallery reads: one of a run of the chat, or a picture a run it delegated to made, which the
    chat shows under its own run's answer (``chat_run``)."""

    chat_run: str
    event: EventRecord


# How a revision of a saved output came to be: the owner saved the page, Dot showed the page again under the output's
# title in its chat, or the owner restored an earlier revision as the current one.
SavedSource = Literal["save", "update", "restore"]


class SavedRevision(FrozenModel):
    """One version of a saved output: the page as it stood then. ``page_id`` is the id the page viewers load (served at
    ``/pages/<page_id>``, as any shown page is), so an earlier revision opens in the same sandboxed viewer; ``run_id``
    is the run that showed it, ``None`` for a restored one."""

    output_id: str
    revision: int
    page_id: str
    run_id: str | None
    source: SavedSource
    created_at: float


class SavedOutput(FrozenModel):
    """A page the owner saved (item 2858): it has an identity of its own, its title, its kind and the chat it came from,
    and one revision after another. ``revision`` is the current one, whose page is ``page_id``."""

    id: str
    thread_id: str
    title: str
    kind: SavedKind
    pinned_at: float | None
    created_at: float
    updated_at: float
    revision: int
    page_id: str


class SavedOutputDetail(FrozenModel):
    """A saved output with all its revisions, the newest first."""

    output: SavedOutput
    revisions: tuple[SavedRevision, ...]


# What an item of Dot's own vault is (item 621).
VaultKind = Literal["login", "card", "contact"]


class VaultRecord(FrozenModel):
    """An item of Dot's own vault as the database keeps it (item 621): what a list shows and a run is told, never a
    secret (those are in the Keychain, :mod:`dotagent.vault.secretstore`). A login has a website and a username, a
    card a brand, its last four digits and a nickname, a contact its ``fields`` (``name``, ``address``, ``address2``,
    ``city``, ``region``, ``postal_code``, ``country``, ``phone``, ``email``); a card's ``fields`` are its billing
    address, if it has one."""

    id: str
    kind: VaultKind
    label: str
    website: str | None = None
    username: str | None = None
    brand: Brand | None = None
    last4: str | None = None
    nickname: str | None = None
    fields: dict[str, str] = Field(default_factory=dict)
    created_at: float
    updated_at: float


class RuleRecord(FrozenModel):
    id: str
    position: int
    enabled: bool
    behavior: Behavior
    tool_glob: str
    match_regex: str
    description: str
    created_at: float


class FollowUpOf(FrozenModel):
    """What the follow-up run that a reaction started or queued follows up (item 586): the reaction ``reaction`` of the
    owner on the message ``message`` of the run ``run_id``, and ``context``, what the run reads under the owner's
    words: that message, quoted as Dot's own earlier text. The owner's words (the run's goal) never hold the quote,
    since what a reviewer takes as the owner's instruction must be theirs alone; the run starts as untrusted as the run
    of the message, or the chat's last, ended (:meth:`RunManager._carried_by`)."""

    run_id: str
    message: str
    reaction: ReactionName
    context: str


class QueuedMessage(FrozenModel):
    """A message sent to a chat while a run worked there: it waits in the chat's queue, in ``position`` order, and
    starts as the chat's next run, with the choices it was sent with, once the run before it has ended done (see
    ``RunManager.queue``); ``once`` is one of them, for this message only (item 251), and so are ``picks`` (item
    318). ``attachments`` are the ids of its uploaded files; ``source`` is where it was sent from, and the source of the
    run it starts. ``follow_up`` is set for the follow-up of a reaction (item 586), which starts with the context it
    carries."""

    id: str
    thread_id: str
    position: int
    text: str
    attachments: tuple[str, ...]
    mode: RunMode
    model: str | None
    effort: Effort | None
    speed: Speed
    once: OneMessage | None
    picks: RunPicks
    approvals: ApprovalMode | None
    goal_mode: bool | None
    agent_id: str | None
    source: str
    created_at: float
    follow_up: FollowUpOf | None = None
    # The question card this message answers (item 1984): the answer to a question whose run's thread had another run
    # at work then waits here for it, and starts as the continuation of the run that asked (``RunManager._carry_on``);
    # the note of the owner's answer to a step kept for them waits so too (item 2298, ``RunManager._carry_kept``).
    answers: str | None = None
    # The run whose words this message is carried from (item 2012): the main model sent it to a task, so it starts that
    # task's next run as carried words, which clear nothing, not as the owner's own message.
    carried_from: str | None = None
    # Internal audit data belongs to the started run, not the queue's wire representation.
    mode_audit: ModeAudit | None = Field(default=None, exclude=True)


class ReactionRecord(FrozenModel):
    """A reaction of the owner on a message of Dot's that stands now (item 586). ``message`` is ``answer`` for the
    answer a run ended with, or ``step-<n>`` for what it said in its step ``n``; ``thread_id`` is the chat of the run;
    ``follow_up_run_id`` is the run that the reaction started as a follow-up, once it has started (none while it waits
    in the chat's queue, and for a reaction that started none); ``note_id`` is the note a 📌 made, none for one that
    found the note there already."""

    run_id: str
    message: str
    reaction: ReactionName
    thread_id: str
    created_at: float
    follow_up_run_id: str | None
    note_id: str | None


class MergedSource(FrozenModel):
    """A note a merged note was made of, as it was when it was merged (item 584): where it came from and when, so that
    the merged note keeps every source's provenance whatever becomes of the source."""

    id: str
    source_run: str | None
    agent_id: str | None
    created_at: float
    updated_at: float
    last_used_at: float | None
    used_count: int
    tags: tuple[str, ...]
    tainted: bool


# The Memory page's correction of a note a run wrote. Not a run id: run ids are ``run_`` plus a time.
OWNER_EDIT: str = "owner"


class ProposedChange(FrozenModel):
    """A run's rewrite of a note the owner wrote or approved, kept beside the note for the owner to take or drop on the
    Memory page (item D1 of the 2026-11-24 audit): the note runs are handed keeps the owner's words until then.
    ``run_id`` is the run that proposed it, ``tainted`` whether that run had read content third parties can author,
    ``at`` when it was proposed (the page sends it back, so that it takes or drops the change it showed)."""

    content: str
    tags: tuple[str, ...]
    run_id: str
    tainted: bool
    at: float


# Where a note came from (item 1864): the owner, a run of a chat, a schedule, a watcher, a helper another run started,
# Dot's own initiative, or the nightly reflection. Set by the store from the saving run, never by a model
# (:mod:`dotagent.store.provenance`).
MemoryOrigin = Literal["owner", "chat", "schedule", "watcher", "helper", "initiative", "reflection"]


class MemoryRecord(FrozenModel):
    """One note. ``source_run`` is the run that saved it, ``None`` for a note the user wrote; ``agent_id`` is the
    agent whose lesson it is (item 94), ``None`` for Dot's, which every run may be handed; ``used_count`` and
    ``last_used_at`` say how often and when a run was handed it. ``expires_at`` is when a note saved for a while stops
    holding (item 306), ``None`` for one that holds until it is changed; ``replaced_by`` is the newer note that made it
    outdated, when the reflection put it aside for that (item 306). ``tainted`` says the note was written while the run
    that saved it had read content third parties can author: a search that returns it taints the run that read it.
    The fields with a default are NULL in a note written before them (item 584): ``merged_from`` names the notes a
    merged note was made of, ``merged_into`` the merged note a resting one was merged into, ``pinned_at`` is when the
    owner pinned the note (it never rests) and ``rested_at`` when it began to rest. ``edited_by`` is
    :data:`OWNER_EDIT` when the owner later corrected a note a run wrote. ``proposed`` is a run's rewrite of a note the
    owner wrote or approved, which waits for them. ``subject`` is the slot the saving run named (item 1729)."""

    id: str
    content: str
    tags: tuple[str, ...]
    created_at: float
    updated_at: float
    source_run: str | None
    agent_id: str | None = None
    used_count: int
    last_used_at: float | None
    expires_at: float | None = None
    replaced_by: str | None = None
    tainted: bool = False
    merged_into: str | None = None
    merged_from: tuple[MergedSource, ...] = ()
    pinned_at: float | None = None
    rested_at: float | None = None
    # ``owner`` when the owner rewrote the note on the Memory page. The author (``source_run``) stays, and a run
    # that saved the note is still handed the correction. A run's own rewrite clears it. NULL on a note the owner
    # has not rewritten, including every note stored before the column.
    edited_by: str | None = None
    # A run's rewrite that waits for the owner, when the note is the owner's (written, pinned or corrected by them);
    # ``None`` otherwise, and on every note stored before the columns.
    proposed: ProposedChange | None = None
    # What the run that saved the note said it is about (item 1729): a newer note of the same subject replaces it.
    # ``None`` for a note saved with no subject, and on every note stored before the column.
    subject: str | None = None
    # Where the note came from (item 1864), set by the store from the run that saved it. ``None`` when that is not
    # known: a note stored before the column whose run is gone, or one saved under an id no run has.
    origin: MemoryOrigin | None = None
    # What the note is (item 1975, :mod:`dotagent.store.kinds`) and who told it: the rules, the main model, the run
    # that saved it or the owner. ``None`` for both while neither the rules nor the main model's pass has told it.
    kind: MemoryKind | None = None
    kind_by: KindBy | None = None


class SeenNote(FrozenModel):
    """A note as it was read before a change of it was judged (item 3813): the write is refused when the note is no
    longer that. ``tags`` are its tags, which a retag changes without moving ``updated_at``; ``None`` leaves them out,
    for the owner's own edit, whose word replaces whatever tags the note has."""

    updated_at: float
    tags: tuple[str, ...] | None


class MemoryRewrite(FrozenModel):
    """What a run's rewrite of a note did: the note as it stands, and whether the rewrite only waits beside it for the
    owner (``proposed``) because the note is the owner's."""

    record: MemoryRecord
    proposed: bool


class NoteRetirement(FrozenModel):
    """An older note a newer note of the fact puts aside: the ``tags`` it rests with, and why it is taken for the same
    fact (``subject`` or ``wording``)."""

    older: MemoryRecord
    tags: tuple[str, ...]
    why: str


class Supersession(FrozenModel):
    """What a newer note does to the older notes of its fact: the ones it puts aside and the ones that stay."""

    replaced: tuple[NoteRetirement, ...]
    kept: tuple[MemoryRecord, ...]


class RunSave(FrozenModel):
    """What a run's save wrote, in one unit (item 3706): the note as it stands, whether it is new, the notes it put
    aside as they rest now, and what was decided about the notes of its fact."""

    record: MemoryRecord
    created: bool
    resting: tuple[MemoryRecord, ...]
    supersession: Supersession


class ResultStep(FrozenModel):
    """What a step of a run said of itself when it ended (item 585): the tool, the kind of its action, what it acted on
    (a path, a command, an address, as the run's record shows it), the flags its action raised and, when the call's
    arguments named something Dot guards or loads (an MCP call's target is its server, so the executor reads its
    arguments where it classifies it), what they named: ``""`` for a step that named nothing, or that an older Dot
    recorded. ``helper`` says the step is one of a run the run delegated (the steps of a family are read together)."""

    tool: str
    kind: str
    target: str
    flags: tuple[str, ...]
    names_dot: str = ""
    helper: bool = False


class RanStep(FrozenModel):
    """A step the gate let run, as its ``tool_result`` event says it (item 1404): the kind of its action, the flags the
    action raised and how many steps a batched call (``browser_act``, ``desktop_act``) carried, 1 for any other."""

    kind: str
    flags: tuple[str, ...]
    steps: int


class TrashedMemory(FrozenModel):
    """A note the owner forgot, kept whole for a while so that it can come back (item 584): the note as it was and
    when it went to the trash."""

    record: MemoryRecord
    trashed_at: float


# How the list of notes is ordered (item 584): by what changed last, by the last use, by the most or the fewest uses.
type MemoryOrder = Literal["changed", "used", "most_used", "least_used"]


class AwakeNotes(FrozenModel):
    """Which notes a search may find, asked of the store so that the cut to the best ones is made among them (item 557):
    the notes not tagged ``rest_tag``, whose time has not run out at ``now``, and, with ``scoped``, the ones a run of
    ``agent_id`` may be handed (Dot's, and that agent's own)."""

    now: float
    rest_tag: str
    scoped: bool
    agent_id: str | None


class MemoryScore(FrozenModel):
    """How the runs a note was handed to ended: ``handed`` runs in all, of which ``done`` ended done and ``failed``
    failed (the rest were cancelled, or still work)."""

    handed: int
    done: int
    failed: int


# The model reference of a command schedule's run (item 2323): its provider runs the schedule's command through the
# run's ``shell`` tool and asks no model (``dotagent.agent.command_run``).
COMMAND_PROVIDER: str = "command"
COMMAND_MODEL: str = f"{COMMAND_PROVIDER}:shell"


class ScheduleCommand(FrozenModel):
    """What a command schedule runs at each firing instead of a model's run (item 2323): a zsh command line, the folder
    it runs in (``None``: Dot's workspace) and the seconds after which it is killed."""

    command: str = Field(min_length=1, max_length=4000)
    cwd: str | None = Field(max_length=1024)
    timeout_s: int = Field(ge=1)


class RunMade(FrozenModel):
    """A schedule a run made (item 2611): ``owner_words`` are the owner's words that run held when it made it (what they
    typed and the options of Dot's they picked, never a secret note), which its firings take as their own words, since
    its goal is Dot's wording."""

    owner_words: tuple[OwnerWord, ...]
    # Made by a run started by voice (item 2652): every firing asks as that run did, its messages, posts, releases and
    # deletions waiting for the owner's tap. False for every schedule made before.
    spoken: bool = False


class ScheduleOptions(FrozenModel):
    """How the runs of a schedule are started. ``None`` takes what the configuration says when the schedule fires:
    the main model, its default reasoning level, the standard speed, the configured approvals, no goal mode, the
    configured time zone, ``[scheduler] history_runs`` earlier runs' answers in front of the goal and ``[scheduler]
    same_chat`` (item 257), and ``[scheduler] stop_after_failures`` for how many failed runs in a row switch a
    repeating schedule off (item 458), and ``[scheduler] notify`` for how its runs' ends are told (item 461). A
    schedule a run makes keeps that run's choices and its chat (item 291). ``agent_id`` names the owner's agent its runs
    run as, within that agent's bounds (item 462), and ``None`` is Dot, as every schedule was before."""

    model: str | None
    effort: Effort | None
    speed: Speed | None
    approvals: ApprovalMode | None
    goal_mode: bool | None
    timezone: str | None
    history_runs: int | None
    same_chat: bool | None
    stop_after_failures: int | None
    notify: NotifyLevel | None
    agent_id: str | None
    # The skills its runs start with, as a message's picks of skills do (item 666): a task the owner taught Dot and
    # asked it to repeat. None for every schedule before.
    skills: tuple[str, ...] = ()
    # Made by a run that had read content third parties can author (the review of 2026-11-01): its goal may hold their
    # words, so every firing starts tainted, as a watcher's run does. False for every schedule before and the owner's.
    from_outside: bool = False
    # The file name of a check in Dot's checks folder that each firing runs first, without a model (item 1855): the
    # run starts only when the check says to wake, with what it printed. None for every schedule before, and for one
    # without a check. Only the owner sets it (the API); the schedule tool does not.
    precheck: str | None = None
    # The sources each firing looks at first, without a model (item 2138): a page's address, ``mail`` or ``github``.
    # A firing whose sources all look as they did when its last run ended done starts no run. Empty for every schedule
    # before. Only the owner sets it (the phone, the API); the schedule tool does not.
    watch: tuple[str, ...] = ()
    # The command each firing runs, with no model, in place of a run of the goal (item 2323); the goal then says what it
    # runs. None for every schedule before, and for one whose firings run a model.
    command: ScheduleCommand | None = None
    # The day (``2027-01-20``) of a plan of the owner's that a schedule with no cron comes back to every few days until
    # the day before (item 4366, scheduler/toward.py). None for every schedule before, and for any other.
    toward: str | None = None
    # Who wrote the goal (item 2611): None, the owner (Settings, the phone, the API, `dotx schedule`, a loop, a taught
    # task, the brief and the check-in they switch on), whose goal its firings take as their words; a run's
    # (`schedule_create`), whose goal is Dot's wording, and whose firings take the owner's words of the run that made it
    # instead. No default: whatever makes a schedule says which.
    made_by_run: RunMade | None


class StandingYes(FrozenModel):
    """A yes of the owner's that holds for the steps of ``kind`` in one chat (item 4385): ``id`` is its approval's,
    ``chat`` the chat's title and ``summary`` what the card asked."""

    id: str
    thread_id: str
    chat: str
    kind: str
    summary: str
    since: float


class ScheduleRecord(FrozenModel):
    id: str
    name: str
    cron: str | None
    run_at: float | None
    goal: str
    mode: RunMode
    enabled: bool
    created_at: float
    last_run_at: float | None
    next_run_at: float | None
    thread_id: str | None
    last_status: str
    options: ScheduleOptions
    # How many of its runs in a row ended failed (item 458): a run that ends done sets it to 0, one cancelled leaves it,
    # and switching the schedule on again or changing it starts it afresh.
    runs_failed_in_row: int
    # How many of its firings in a row were skipped, whatever the reason, with no run (item 1401): a busy chat, a task
    # still going, a paused agent, the emergency stop, a late one. A task that starts (a firing's or one by hand) and a
    # firing that fails to start set it to 0, and so does switching the schedule on again or changing it. 0 for every
    # schedule before the column.
    skipped_in_row: int = 0

    @property
    def repeats(self) -> bool:
        """Whether it fires more than once: on its cron, or coming back to a plan of the owner's (item 4366)."""
        return self.cron is not None or self.options.toward is not None


class StepRow(FrozenModel):
    """A step of a past run as a rule's try-out reads it (item 469): the ``tool_result`` event's tool, the kind and risk
    the policy gave its action, its summary and target, whether it succeeded, and what the policy decided of it (raw, as
    the event keeps it). ``recorded`` says whether the event has that field at all: written since item 468, it is
    ``None`` for a step the gate did not let through or that never reached it; ``stopped_by`` is then the source,
    verdict and taint (item 474) of the ``policy`` event of its call, when the gate emitted one. ``flags`` are those of
    its action (kept since item 468), ``tainted_before`` whether its run was tainted before the step's result, and
    ``yolo`` whether its run asked nothing (item 443)."""

    event_id: int
    run_id: str
    at: float
    tool: str
    kind: str
    risk: str
    summary: str
    target: str
    ok: bool
    decision: JsonObject | None
    recorded: bool
    stopped_by: JsonObject | None
    flags: tuple[str, ...]
    tainted_before: bool
    yolo: bool


class ScheduleFiring(FrozenModel):
    """A run a schedule started, at its time or by hand (item 455), with the title of the chat it went in, which says
    which of the two it was."""

    run: RunRecord
    chat_title: str


# Who decided an approval for the owner without asking them (item 443's records): the main model, or yolo.
type AutoDecider = Literal["reviewer", "yolo"]


class AwayRule(FrozenModel):
    """Which runs "while you were away" reads (items 466 and 1424): those of a source of ``sources`` (Dot's own starts,
    which nobody waits for), and those of an agent's own chat under a source that is none of ``owners`` (the sources the
    owner starts a run with, who then waits for it). ``delegated`` names the sources whose runs another run sends by
    design (an agent's work): they have a parent run, which is no helper's mark for them, and one with a run of
    ``owners`` above it, however many runs it went through, is left out, as the owner waits for the run at the top."""

    sources: tuple[str, ...]
    owners: tuple[str, ...]
    delegated: tuple[str, ...]


class UnattendedRun(FrozenModel):
    """A run that "while you were away" lists (items 466 and 1424), with the name of the schedule whose chat it went in
    and the title of its chat; a firing from before item 257 names no
    schedule."""

    run: RunRecord
    schedule_name: str | None
    thread_title: str | None


class UnattendedCount(FrozenModel):
    """How many of the runs "while you were away" lists ended with ``status``, or work (items 466 and 1424)."""

    status: RunStatus
    count: int


class AutoDecisionCount(FrozenModel):
    """How many approvals ``decided_by`` answered ``status`` for the owner (item 466) in the run ``run``, which "while
    you were away" lists, and in its helpers; with what names the run, as :class:`UnattendedRun` has it."""

    run: UnattendedRun
    decided_by: AutoDecider
    status: Literal["approved", "denied"]
    count: int


type ProofBy = Literal["owner", "run"]
ProofCommand = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
# The longest a proof check may run, in seconds; the limit of one the owner gives none for (an external contract of
# ``dotx run --proof`` and the API); and how many a run may carry, as each runs at every finish.
MAX_PROOF_TIMEOUT_S: int = 3600
DEFAULT_PROOF_TIMEOUT_S: int = 300
MAX_PROOF_CHECKS: int = 5


class ProofCheck(FrozenModel):
    """A proof check a run carries (item 1853): a command line that has to exit 0 within ``timeout_s``
    seconds before it is done, and who set it (``dotagent.agent.proof``)."""

    command: ProofCommand
    timeout_s: int = Field(ge=1, le=MAX_PROOF_TIMEOUT_S)
    by: ProofBy


type ApnsEnvironment = Literal["sandbox", "production"]


class ApnsDevice(FrozenModel):
    """A phone's app as APNs knows it (item 997): the paired phone it is, its device token (alerts), its token that
    starts a Live Activity (``None`` before iOS gives one), and the APNs environment both belong to."""

    phone_id: str
    device_token: str
    start_token: str | None
    environment: ApnsEnvironment
    updated_at: float


class LiveActivity(FrozenModel):
    """The token of a phone's Live Activity (item 997), kept under ``fleet`` since item 1093 (one a run before it):
    the token APNs updates and ends it with."""

    run_id: str
    phone_id: str
    token: str
    created_at: float


class Correspondent(FrozenModel):
    """An address a run of the chat ``thread_id`` wrote to (item 926): the run, when, and when a reply from it was last
    handed to that chat (None: never)."""

    address: str
    thread_id: str
    run_id: str
    at: float
    handed_at: float | None


class SpendAsk(FrozenModel):
    """A spend to count against the site ``host``'s day, with what the day must have room for: it is counted only while
    what was counted there after ``since`` and it add up to ``day_limit`` at most."""

    host: str
    amount: float
    currency: str
    since: float
    day_limit: float


class PaceAsk(FrozenModel):
    """A public or social action to count toward the pace of the site ``host``."""

    host: str
    pace: PaceClass


class StepCount(FrozenModel):
    """What the gate counts for a step before it runs, in one write: the addresses a message of the chat ``chat_id``
    goes to, the public or social action its site's pace counts and the spend."""

    run_id: str
    ts: float
    chat_id: str | None
    addresses: tuple[str, ...]
    pace: PaceAsk | None
    spend: SpendAsk | None


class CountedStep(FrozenModel):
    """The rows :class:`StepCount` wrote, which :meth:`dotagent.store.db.Store.uncount_step` takes back when the step
    surely did not happen (item 3684): its spend's and its pace's, each with the run and the time, so that only that
    row goes."""

    run_id: str
    ts: float
    spend_row: int | None
    pace_row: int | None
