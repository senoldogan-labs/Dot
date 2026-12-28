"""Per-run authorisation: turns policy decisions into proceed / refuse / ask the user / hand off, and in the autonomous
approval modes answers the policy's questions without the user."""

import asyncio
import math
import re
import secrets
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, NoReturn

from dotagent.agent.approvals import TIMEOUT_DECIDER, ApprovalBroker, ApprovalOutcome, Kept
from dotagent.agent.authorization import Answerer, Authorization, StepSuperseded, step_decision
from dotagent.agent.declined import (
    OWNER_DECIDERS,
    Declined,
    declined_key,
    refusal_text,
    still_declined,
)
from dotagent.agent.human_checks import (
    READY_TTL_S,
    CheckToPass,
    LeftCheck,
    check_args,
    check_digest,
    check_summary,
)
from dotagent.agent.owner_words import checked_text, lasting, reviewed, typed
from dotagent.agent.parking import (
    EXACT_KEY,
    KEPT_SEND_KEY,
    PERMIT_DECIDER,
    SEND_FLAGS,
    SEND_KEEP_S,
    UNKEPT_SOURCES,
    Parking,
    kept_ask_text,
    kept_digest,
    kept_send_digest,
    kept_send_text,
    kept_text,
    permit_parkable,
    skipped_text,
)
from dotagent.agent.review import (
    Reviewer,
    ReviewRequest,
    ReviewVerdict,
    review_reads_instructions,
    review_reads_whole,
    shorten_reason,
)
from dotagent.config import PaceConfig, SpendCap
from dotagent.core.errors import (
    ApprovalNoted,
    ApprovalParked,
    ApprovalRejected,
    HandedOff,
    PolicyDenied,
    RunConflict,
)
from dotagent.core.logs import get_logger
from dotagent.core.noted import noted_text
from dotagent.core.text import redact_known
from dotagent.core.types import JsonObject
from dotagent.events import EventBus
from dotagent.policy.chat_permits import (
    CARD_SITE,
    CHAT_PERMIT_DECIDER,
    EVERY_CHAT,
    SPOKEN_CARD,
    key_of_action,
    may_open_site,
    may_remember,
    site_kind,
    site_of_step,
    voice_kind,
)
from dotagent.policy.egress import carries_secret
from dotagent.policy.engine import (
    approval_severity,
    card_granted,
    checked_when_tainted,
    decide_off_loop,
    decide_past_review_off_loop,
    haystack_of,
    initiative_guard,
    mode_gate,
    payment_guard,
    route_for,
    ruling_rule,
    supervised,
    voice_guard,
    waived_in_yolo,
)
from dotagent.policy.pace import DAY_S, PacedAction, pace_refusal, paced_action, spacing_wait
from dotagent.policy.payment_allow import (
    TYPED_YES_TTL_S,
    PaymentAllowance,
    allowable,
    bindable,
    grant,
    is_payment_yes,
    shown_payment,
)
from dotagent.policy.sandbox import Seal, sealed_step
from dotagent.policy.spend import SpendState, render_amount, spend_allowance, spend_host, spend_state
from dotagent.policy.types import TAINTING_KINDS, ActionInfo, ApprovalMode, Decision, Preset, Route
from dotagent.secrets import known_secrets
from dotagent.server import UI_SOURCE
from dotagent.store.db import Store
from dotagent.store.models import TAINT_EVENTS as STORED_TAINT_EVENTS
from dotagent.store.models import (
    ApprovalRecord,
    CountedStep,
    EventRecord,
    OwnerWord,
    PaceAsk,
    RuleRecord,
    RunMode,
    SpendAsk,
    StepCount,
)

if TYPE_CHECKING:
    # For a type alone: attachments reads the runtime, which reads this module.
    from dotagent.agent.attachments import UserInput

log = get_logger(__name__)

# What the main model is told of a step yolo's taint check asks it about (item 525).
_TAINT_CHECK_REASON: str = (
    "this run read outside content, and the step is one an instruction planted there would be after; a yolo run "
    "asks the owner nothing, so a step their instructions do not call for is refused"
)
# How a run goes on past a step yolo's check refused as too long for the main model to read whole (K3-01).
_TOO_LONG_FOR_TAINT_CHECK: str = (
    "a step it did not read is not cleared; split it into shorter steps (a long text into a file first, then a short "
    "step that uses it)"
)
# Why a step goes to the owner without the main model (item 1947): their instructions are longer than it reads
# together, and one it left out could forbid the step.
_INSTRUCTIONS_UNREAD: str = (
    "Your instructions in this chat are too long for the review model to read all of them with this step, so you "
    "decide it."
)
# Who decided, as the approval records and the ``approval_auto`` event state it.
YOLO_DECIDER: str = "yolo"
REVIEWER_DECIDER: str = "reviewer"

# The user took the browser (and with it the run) over, and gave it back: the run waits at its next tool call in
# between (see ``RunGate.hold``). ``held_s`` of the handback is how long.
TAKEOVER_EVENT: str = "takeover"
HANDBACK_EVENT: str = "handback"


# The events that say whether a run is tainted after them (item 243), as the store names them for what it keeps of
# them (item 952).
TAINT_EVENTS: tuple[str, ...] = STORED_TAINT_EVENTS


def hold_note(seconds: float) -> str:
    """What a tool result says when the user held the run while it waited to run that tool."""
    return (
        f"[The user took over the browser and used it themselves for {seconds:.0f} s before this ran. The page may "
        "have changed: take a snapshot before you act on it.]"
    )


def tainted_after(events: Sequence[EventRecord]) -> bool:
    """Whether a run was tainted after the newest of ``events``, its newest event of each of :data:`TAINT_EVENTS`: a
    steer of the owner clears the taint, and the others, a steer that vouches for nothing among them, hold whether the
    run was tainted then. An event stored before they held it counts as untainted, as a run that went on from it was
    then."""
    if not events:
        return False
    newest: EventRecord = max(events, key=lambda event: event.id)
    if newest.kind == "steer" and newest.data.get("vouches") is not False:
        return False
    return newest.data.get("tainted") is True


def _describe(info: ActionInfo) -> JsonObject:
    """A step as a record keeps it (an event, an approval, the context of an error): pass it the step as
    :func:`masked_action` gives it, which is the one that may be recorded (item 551)."""
    return {
        "tool": info.tool,
        "kind": info.kind,
        "risk": info.risk,
        "summary": info.summary,
        "target": info.target,
        "amount": None if info.amount is None else render_amount(info.amount),
        "flags": list(info.flags),
        **({"body": info.body} if info.body else {}),
    }


def _card(shown: ActionInfo, decision: Decision) -> JsonObject:
    """What the card of a step records, asked now or kept for later: the step (:func:`_describe`), marked when it is a
    voice task's question (item 4368), so that what a lasting yes reaches is told from what was asked, with the site a
    yes may open (item 4371)."""
    site: str | None = site_of_step(shown) if may_open_site(shown.flags, "", decision.source) else None
    return {
        **_describe(shown),
        **({SPOKEN_CARD: True} if decision.source == "voice" else {}),
        **({CARD_SITE: site} if site is not None and decision.verdict == "ask" else {}),
    }


async def _rule_asks(info: ActionInfo, rules: Sequence[RuleRecord]) -> bool:
    """Whether a rule of the owner's asks them about the step ``info``, unmasked, as the policy reads it (item 4371).
    Matched off the loop, as the policy matches them (item 3498)."""
    rule: RuleRecord | None = await asyncio.to_thread(ruling_rule, info.tool, haystack_of(info), rules)
    return rule is not None and rule.behavior == "ask"


def masked_action(info: ActionInfo, known: Sequence[str]) -> ActionInfo:
    """``info`` as the records of its step show it (its ``tool_result`` and ``policy`` events, its approval and the card
    of it): the secrets Dot holds (``known``) and keys of a known form masked in its summary and its target, as they are
    in the arguments of its call (item 551). The policy and the main model weigh the step as it is."""
    return info.model_copy(
        update={
            "summary": redact_known(info.summary, known),
            "target": redact_known(info.target, known),
            "body": redact_known(info.body, known),
        }
    )


def _masked_reason(decision: Decision, known: Sequence[str]) -> Decision:
    """``decision`` as a record shows it: the policy's reason may quote the step's summary (a hand-off of a credential,
    item 429), so it is masked as the summary is."""
    return decision.model_copy(update={"reason": redact_known(decision.reason, known)})


async def _shown(info: ActionInfo, decision: Decision) -> tuple[ActionInfo, Decision]:
    """The step and the policy's decision of it as their records show them (item 551): what a ``policy`` event, an
    approval, its card and the error a refusal raises keep of it. The secrets Dot holds are read off the event loop
    (:func:`dotagent.secrets.known_secrets` reads the env file)."""
    known: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
    return masked_action(info, known), _masked_reason(decision, known)


def _with_instead(refusal: str, info: ActionInfo) -> str:
    """``refusal`` with the other way to the same end that ``info`` leaves open, where it does (item 4214)."""
    return f"{refusal}. {info.instead}" if info.instead else refusal


def _rejection(outcome: ApprovalOutcome) -> str:
    """Why the action did not run, with the note the user gave; an expired approval has no author to quote."""
    note: str = outcome.note.strip()
    if outcome.status == "expired" or note == "":
        return f"the user did not approve this action ({outcome.status})"
    return f"the user did not approve this action ({outcome.status}, with the note “{note}”)"


def _waives_up_front(decision: Decision, mode: ApprovalMode, owners: bool) -> bool:
    """Whether ``mode`` waives ``decision`` up front (item 443): in yolo, any question or hand-off that ``owners``
    does not hold to the owner (items 850, 2140, 2652); never an allow or a policy denial."""
    return mode == "yolo" and decision.verdict not in ("allow", "deny") and not owners


def _take_noted_yes(info: ActionInfo, noted_yes: frozenset[str]) -> tuple[bool, frozenset[str]]:
    """Consume a one-time noted yes matching ``info`` whole (item 1140), returning ``(matched, remaining)``."""
    noted: str = info.model_dump_json()
    if noted not in noted_yes:
        return False, noted_yes
    return True, noted_yes - {noted}


def _asks_send(info: ActionInfo, decision: Decision) -> bool:
    """Whether ``decision`` asks about a message, a post or a release (:data:`SEND_FLAGS`, item 922)."""
    return decision.verdict == "ask" and bool(SEND_FLAGS.intersection(info.flags))


def _initiative_send_parking(
    decision: Decision,
    owners: bool,
    sends: Parking | None,
    *,
    owner_there: bool,
    owner_answers_sends: bool,
) -> Parking | None:
    """Where an asked send of a chat Dot opened on its own initiative is kept at once when nobody is there to answer
    it and no kept send's yes has brought the owner back (item 922); ``None`` when the gate goes on."""
    if not (owners and decision.source == "initiative" and not owner_there and not owner_answers_sends):
        return None
    return sends


def _decision_route(decision: Decision, mode: ApprovalMode, owners: bool) -> Route:
    """Who answers ``decision`` in ``mode``: the owner whenever ``owners`` holds the step to them (items 850, 2140,
    2652), else :func:`route_for`."""
    return "user" if owners else route_for(decision, mode)


# A mail address as a run writes one (item 926), an address a search names as a sender (`from:x@y`, which the run
# looked for and does not write to), how many of the run's newest calls are read for them when it sends a message (the
# compose, the field "To" and the Send are a few steps apart), and how many are kept of one message.
_MAIL_ADDRESS: re.Pattern[str] = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_SEARCHED_SENDER: re.Pattern[str] = re.compile(r"\bfrom:\s*[\"']?[^\s\"']+", re.IGNORECASE)
_CALLS_READ: int = 20
_MOST_ADDRESSES: int = 20


class SiteLocks:
    """The locks the gates of all runs share, per site: one for its pace and one for its spending. Whether a public
    action or a payment may go ahead depends on what the other runs did on the site, so the gates read that, decide
    and record the action one at a time; a payment's question holds the next one on the same site, as does the pace
    wait of a payment that also posts (item 3791), and a public action's question is asked outside the pace lock (item
    922). A spend lock is always taken before a pace lock, never inside one."""

    def __init__(self) -> None:
        self._pace: dict[str, asyncio.Lock] = {}
        self._spend: dict[str, asyncio.Lock] = {}

    def pace(self, host: str) -> asyncio.Lock:
        return self._pace.setdefault(host, asyncio.Lock())

    def spend(self, host: str) -> asyncio.Lock:
        return self._spend.setdefault(host, asyncio.Lock())


def _spend_ask(yes: "_Yes", now: float) -> SpendAsk | None:
    """The spend a yes to a payment step counts against its site's day, or ``None``. A yes the caps raised counts
    only while the day still has room for it; the owner's own yes past the caps, typed (item 2965) or given on the
    hand-off's card (item 3965), is theirs to give and counts all the same."""
    state: SpendState | None = yes.state
    if state is None or yes.authorization.allowance is None:
        return None
    return SpendAsk(
        host=state.host,
        amount=state.amount.value,
        currency=state.amount.currency,
        since=now - DAY_S,
        day_limit=state.cap.per_day if yes.allowance is not None and yes.allowance.source == "spend" else math.inf,
    )


def _require_current(superseded: Callable[[], bool]) -> None:
    """Raise :class:`StepSuperseded` when a newer instruction superseded the step (item 3632), before anything a
    yes to it would record is recorded for a step that will not run."""
    if superseded():
        raise StepSuperseded


@dataclass(frozen=True, slots=True)
class _Yes:
    """A step the gate let through, before what its yes records is recorded (item 3791): the authorization the step
    runs under, and the site's spend state and the caps' allowance its spend is recorded from."""

    authorization: Authorization
    state: SpendState | None
    allowance: Decision | None


class RunGate:
    """Authorises the actions of one run and remembers whether untrusted content has been seen.

    ``approval_mode`` says who answers a question the policy raises: the user (``supervised``, which also asks before
    every change the policy lets through, and ``ask``), the main model (``auto``) or nobody (``yolo``: the action runs
    and only a record is kept). A yolo run asks nothing but a payment (items 443 and 2140; and, when ``spoken``, a
    message, a post, a release or a deletion, item 2652) — the guard of credentials,
    messages and posts of item 429 included, and the refusal of secrets and exfiltration of item 433 — and the record of
    the step keeps the reason it would have asked for. A change of Dot's own files is the user's in every mode but yolo
    (item 398); a research run stays read-only and a refusal that stands still refuses. ``owners_word`` is set for a run
    of a chat Dot opened on its own initiative (item 850): a message, a post or a release there is the owner's question
    in every mode but yolo, auto's too (:func:`dotagent.policy.engine.initiative_guard`). ``owners_chat`` is set for a
    run of a chat the owner opened (item 860). A payment is the owner's question in every run and every mode, free mode
    included (:func:`dotagent.policy.engine.payment_guard`, item 2140). ``spoken`` is set for a run whose work began
    with a request spoken to Dot (item 2652): its messages, posts, releases and deletions are the owner's tap on the
    screen in every mode, free mode included (:func:`dotagent.policy.engine.voice_guard`). ``unattended`` is set for a
    run nobody started (item 2016), whose processes keep the sandbox in every mode. ``words`` are the owner's own words
    so far, typed apart from the options of Dot's questions they picked (items 2610, 2611), which is all the reviewer
    takes as authority. ``pace`` bounds the public and social actions of the browser on each site, in every mode.
    ``locks`` are the runtime's :class:`SiteLocks`, shared with the gates of the other runs.
    """

    def __init__(
        self,
        store: Store,
        bus: EventBus,
        approvals: ApprovalBroker,
        run_id: str,
        mode: RunMode,
        preset: Preset,
        pace: PaceConfig,
        spend: Mapping[str, SpendCap],
        approval_mode: ApprovalMode,
        reviewer: Reviewer,
        words: tuple[OwnerWord, ...],
        locks: SiteLocks,
        taint_check: bool = True,
        owners_word: bool = False,
        owners_chat: bool = False,
        owner_there: bool = True,
        chat_id: str | None = None,
        unattended: bool = False,
        seal: Seal | None = None,
        spoken: bool = False,
    ) -> None:
        self._store: Store = store
        # Whether the run's work began with a request spoken to Dot (item 2652): its messages, posts, releases and
        # deletions wait for the owner's tap on the screen in every mode, yolo and free mode included.
        self.spoken: bool = spoken
        # Whether the run is of a chat Dot opened on its own initiative (item 850), whose messages, posts and releases
        # wait for the owner in every mode but yolo.
        self.owners_word: bool = owners_word
        # Whether the run is of a chat the owner opened (item 860), which a note from a run of Dot's own initiative may
        # reach (``RunManager.note_chat``).
        self.owners_chat: bool = owners_chat
        # Whether the owner is there to answer such a step: a run nobody is there for, in a chat of Dot's own
        # initiative, keeps a message, a post or a release for their yes rather than waits (item 922).
        self.owner_there: bool = owner_there
        # Whether nobody started the run (item 2016, :func:`dotagent.agent.unattended.unattended_origin`): its
        # processes start in the sandbox in every mode, whatever the owner's switch says. The gate decides nothing by
        # it; the tools read it (``ToolContext.unattended``).
        self.unattended: bool = unattended
        # What Dot's own tools keep from the run (item 2026): for a run nobody started, the paths its sandbox seals,
        # refused to a step that reads or writes them in Dot's own process, in every mode; ``None`` for any other run.
        self._seal: Seal | None = seal
        # The chat whose "don't ask again" yeses answer this run's questions (item 866): its own chat's, or for a
        # delegated run its parent's; ``None``: none answer them.
        self.chat_id: str | None = chat_id
        # Whether a yolo run that read outside content has the main model check the steps an instruction planted in
        # that content is after, before it does them (item 525, ``[policy] yolo_taint_check``).
        self._taint_check: bool = taint_check
        self._bus: EventBus = bus
        self._approvals: ApprovalBroker = approvals
        self._run_id: str = run_id
        self._mode: RunMode = mode
        self._preset: Preset = preset
        self._pace: PaceConfig = pace
        self._spend: Mapping[str, SpendCap] = spend
        self._approval_mode: ApprovalMode = approval_mode
        self._reviewer: Reviewer = reviewer
        self._words: tuple[OwnerWord, ...] = words
        self._locks: SiteLocks = locks
        # The payment steps handed to the owner in this run, by fingerprint (item 2965), when; the owner's typed yes
        # to a payment (:func:`is_payment_yes`) covers those handed off before it, once, for
        # :data:`TYPED_YES_TTL_S`: the next try of such a step is the question whose yes carries their proof, not a
        # hand-off.
        self._handed_off: dict[str, float] = {}
        self._typed_yes: dict[str, float] = {}
        # The actions the owner refused in this run, by how their card showed them (item 456).
        self._declined: Mapping[str, Declined] = {}
        # The actions the owner said yes to with a note (item 1140), whole: each was held so that the run read the note
        # first, and goes through once, without asking again, if the run still does it exactly so.
        self._noted_yes: frozenset[str] = frozenset()
        self.tainted: bool = False
        # Whether the run read such content at any point: a fresh instruction clears ``tainted``, never this.
        self.ever_tainted: bool = False
        # Set while the run may go on; cleared while the user holds it (``hold``), with when the hold began.
        self._free: asyncio.Event = asyncio.Event()
        self._free.set()
        self._held_since: float | None = None
        # How many of the run's tool calls wait for the user to give the run back now (item 479).
        self.waiting: int = 0
        # Where the run keeps a step it hands to the owner when nobody answers in time (item 482), None where such a
        # question ends as a refusal; and whether the owner left one unanswered since they last wrote, so that the
        # run's next hand-offs are kept at once rather than waited for again.
        self._parking: Parking | None = None
        # Where the sends of a chat of Dot's own initiative are kept for the owner's yes (item 922), and the ones their
        # yes lets through in this run, once each.
        self._send_parking: Parking | None = None
        self._sends_allowed: frozenset[str] = frozenset()
        self._owner_answers_sends: bool = False
        self._owner_away: bool = False
        # Where a human check the run could not pass is left to the owner (item 4080), None where nobody is asked; and
        # the checks they said they are ready to pass now, by site, whose window this run may open.
        self._check_parking: Parking | None = None
        self._ready_checks: dict[str, tuple[CheckToPass, float]] = {}
        # Where "may the saved key be used?" is kept when nobody answers it (item 4214), whatever [policy]
        # unanswered says, as a secret card nobody answered stays (item 4040); None where nobody is asked.
        self._vault_parking: Parking | None = None

    @property
    def instructions(self) -> tuple[str, ...]:
        """The owner's words as every reviewer reads them, oldest first (:func:`reviewed`): a pick in Dot's sentence
        that says the option is Dot's wording."""
        return reviewed(self._words)

    @property
    def words(self) -> tuple[OwnerWord, ...]:
        """The owner's words, each with what it is (items 2610, 2611): what a delegated run inherits."""
        return self._words

    def checked_text(self) -> str:
        """The owner's words a code check reads (``ToolContext.user_text``): what they typed and their secret notes,
        never a pick (item 2610)."""
        return checked_text(self._words)

    def lasting(self) -> tuple[OwnerWord, ...]:
        """The owner's words that may be kept beyond the run: all but their secret notes (item 2611)."""
        return lasting(self._words)

    @property
    def held(self) -> bool:
        return not self._free.is_set()

    def hold(self) -> None:
        """Keep the run from running its next tool call until ``release``; a run already held is refused."""
        if self.held:
            raise RunConflict("the run is already taken over", {"run_id": self._run_id})
        self._held_since = time.monotonic()
        self._free.clear()

    def release(self) -> float:
        """Let the run go on; returns how long it was held. A run that is not held is refused."""
        if not self.held or self._held_since is None:
            raise RunConflict("the run is not taken over", {"run_id": self._run_id})
        seconds: float = time.monotonic() - self._held_since
        self._held_since = None
        self._free.set()
        return seconds

    async def wait_free(self) -> float:
        """Wait while the user holds the run (the executor calls it before each tool runs); returns the seconds
        waited, 0 when the run was not held."""
        if not self.held:
            return 0.0
        waited_from: float = time.monotonic()
        self.waiting += 1
        try:
            await self._free.wait()
        finally:
            self.waiting -= 1
        return time.monotonic() - waited_from

    def add_instruction(self, text: str) -> None:
        """Count words the owner typed (a steer, a note) among the instructions the reviewer reads; the user is there
        again (:meth:`heard_from_owner`)."""
        self.add_words((typed(text),))

    def add_words(self, words: tuple[OwnerWord, ...]) -> None:
        """Count the owner's ``words`` (an answer told apart into what they typed and what they picked, item 2610; a
        short code written on a secret card) among the instructions the reviewer reads; the user is there again."""
        self._words = (*self._words, *words)
        self.heard_from_owner()

    def take(self, sent: "UserInput") -> None:
        """What a message that reached the run while it works does to its trust, in one place for every loop that reads
        its inbox (Dot's own and OpenCode's; the pre-push review of item 902: OpenCode's had missed a mark): the owner
        is there, but for a note of Dot's from another run (a chat's note, a work order, a helper's answer: item 974),
        which is no sign of them; their own words clear the mark of content others can write; a note of Dot's that
        carries such content sets it; and what the owner said is an instruction the reviewer reads."""
        if not sent.of_dot:
            self.heard_from_owner()
        if sent.vouches:
            self.clear_taint()
        if self._owners_plain_message(sent) and is_payment_yes(sent.said):
            now: float = time.time()
            self._typed_yes = {digest: now + TYPED_YES_TTL_S for digest in self._handed_off}
        if sent.taints:
            self.taint()
        told: tuple[OwnerWord, ...] = (
            *((typed(sent.said),) if sent.said != "" else ()),
            *(OwnerWord(kind="pick", text=label) for label in sent.picks),
        )
        if told:
            self.add_words(told)

    @staticmethod
    def _owners_plain_message(sent: "UserInput") -> bool:
        """Whether ``sent`` is a message the owner typed in the chat, and nothing else: no note of Dot's, no other
        agent's message, no answer to a question or a card, no reaction, nothing a page or a tool wrote (item 2965)."""
        return (
            sent.source == UI_SOURCE
            and sent.vouches
            and not (sent.of_dot or sent.of_peer or sent.taints or sent.answers_question)
            and sent.question_id is None
            and sent.reaction is None
            and sent.helper_run_id is None
            and sent.work_report is None
            and sent.task_result is None
        )

    def heard_from_owner(self) -> None:
        """The owner did something in the run (wrote to it, answered it, did a step it kept for them): a hand-off is put
        to them again before it is kept (item 482)."""
        self._owner_away = False

    @property
    def parking(self) -> Parking | None:
        """Where the run keeps the steps nobody answers (item 482), None where it refuses them; a run it delegates keeps
        them there too (item 485)."""
        return self._parking

    @property
    def send_parking(self) -> Parking | None:
        """Where this run keeps the sends of a chat of Dot's own initiative for the owner's yes (item 922)."""
        return self._send_parking

    def keep_sends_for(self, parking: Parking | None) -> None:
        """Keep the sends of a chat of Dot's own initiative for the owner's yes where ``parking`` says (item 922), and
        let a yes given to one through there; None for a run of any other chat."""
        self._send_parking = parking

    @property
    def check_parking(self) -> Parking | None:
        """Where this run leaves a human check it could not pass (item 4080); a run it delegates leaves its there."""
        return self._check_parking

    def leave_checks_for(self, parking: Parking | None) -> None:
        """Leave the human checks the run cannot pass to the owner where ``parking`` says (item 4080); None for a run
        that asks nobody (an eval's)."""
        self._check_parking = parking

    async def leave_check(self, info: ActionInfo, check: CheckToPass) -> LeftCheck:
        """Leave ``check``, which the step ``info`` hands over, to the owner on a card, one for its site in the chat
        (item 4080). Nothing waits for it, in any mode: it is no question about what the run may do. One they skipped
        stays skipped until they write in the chat again."""
        parking: Parking | None = self._check_parking
        if parking is None:
            return LeftCheck(how="unkept", approval_id=None)
        digest: str = check_digest(check.host)
        skipped: ApprovalRecord | None = await self._approvals.skipped(digest, parking)
        if skipped is not None:
            return LeftCheck(how="skipped", approval_id=skipped.id)
        known: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
        kept: Kept | None = await self._approvals.keep(
            self._run_id,
            info.tool,
            check_summary(check.host),
            "handoff",
            {**_describe(masked_action(info, known)), **check_args(check)},
            digest,
            parking,
        )
        if kept is None:
            return LeftCheck(how="unkept", approval_id=None)
        log.info("human_check_left", run_id=self._run_id, approval_id=kept.record.id, created=kept.created)
        return LeftCheck(how="left" if kept.created else "waits", approval_id=kept.record.id)

    def ready_for_check(self, check: CheckToPass, said_at: float) -> None:
        """The owner said at ``said_at`` that they are ready to pass ``check`` (item 4080): this run may open its
        window, until it did, for as long as they can be thought to wait for it (:data:`READY_TTL_S`). Their word may
        have waited in the chat's queue before it reached the run."""
        self._ready_checks[check.host] = (check, said_at + READY_TTL_S)

    def ready_check(self, host: str) -> CheckToPass | None:
        """The check of ``host`` the owner is ready to pass now; ``None`` when they have not said so to this run, or
        said it too long ago."""
        check, until = self._ready_checks.get(host, (None, 0.0))
        return check if time.time() < until else None

    def check_window_opened(self, host: str) -> None:
        """The window for the check of ``host`` is open: another one needs the owner's word again."""
        self._ready_checks.pop(host, None)

    def keep_for(self, parking: Parking | None) -> None:
        """Keep the steps the run hands to the owner that nobody answers in time, as ``parking`` says (item 482); None
        refuses them as before."""
        self._parking = parking

    @property
    def vault_parking(self) -> Parking | None:
        """Where this run keeps an unanswered saved-key question (item 4214); a run it delegates keeps its there."""
        return self._vault_parking

    def keep_vault_for(self, parking: Parking | None) -> None:
        """Keep "may the saved key be used?" for the owner's yes where ``parking`` says (item 4214), whatever
        [policy] unanswered says; None for a run that asks nobody (an eval's)."""
        self._vault_parking = parking

    def _parking_for(self, info: ActionInfo, decision: Decision) -> Parking | None:
        """Where a question about ``info`` nobody answers is kept: where [policy] unanswered says for a hand-off or a
        question that may wait for a yes (items 482, 483), and for the use of a saved key always its own place
        (item 4214), so that question is not dropped with no card left while a secret card stays."""
        if self._parking is not None and (decision.verdict == "handoff" or permit_parkable(info, decision)):
            return self._parking
        if info.tool == "ask_secret" and "vault_fill" in info.flags and permit_parkable(info, decision):
            return self._vault_parking
        return None

    def taint(self) -> None:
        """Record that the run has read content that third parties can author. A yes the owner gave with a note is let
        go (item 1140): what the run read since may be what calls for the step now, not the note."""
        self.tainted = True
        self.ever_tainted = True
        self._noted_yes = frozenset()

    def observe(self, info: ActionInfo) -> None:
        """Taint the run when a finished action read content that third parties can author."""
        if info.kind in TAINTING_KINDS:
            self.taint()

    def clear_taint(self) -> None:
        """A fresh instruction from the user restores trust in what follows."""
        self.tainted = False

    def rewrite_from_outside(self) -> None:
        """Record that the run's own history was rewritten out of what tools returned, as a compaction writes it: a
        summary carries a page's words back to the run as its own story, so every step after one is checked as a step
        after untrusted content is (item 1219). What the run saves since stays its own: this is not a read of a page,
        there is no third party in the note but the one a tool already met."""
        self.tainted = True
        self._noted_yes = frozenset()

    async def authorize(self, info: ActionInfo, weighed: ActionInfo | None = None) -> str:
        """Let the action through or raise. Returns the note the user wrote when approving it, or an empty string.
        ``weighed`` is as :meth:`authorize_recorded` takes it: the step unmasked, for the owner's rules alone."""
        return (await self.authorize_recorded(info, None, weighed)).note

    async def authorize_recorded(
        self,
        info: ActionInfo,
        arguments: JsonObject | None = None,
        weighed: ActionInfo | None = None,
        superseded: Callable[[], bool] = bool,
    ) -> Authorization:
        """Let the action through or raise, as :meth:`authorize`, with what decided it for the step's record (item
        468). A run marked untrusted first refuses a step that would send a secret out of the Mac, read in the call's
        ``arguments`` when the caller has them and in the step's target and summary (item 525), in every approval mode
        but the owner's free mode (item 1097):
        every way a run acts comes through here. A public or social browser action keeps the pace of its site first,
        whatever the approval mode, and counts once it is let through (:mod:`dotagent.policy.pace`), all under the
        site's pace lock. ``weighed`` is the step as the run and the page wrote it, when ``info`` is the step with the
        values a login filled masked (the browser and web tools, item 621): the owner's rules are matched against it,
        so that what a rule decides never tells a run whether a word of its own is the password; everything the gate
        records, shows or asks is of ``info``. ``superseded`` is the dispatch guard of a step not yet started
        (item 3632): checked before its pace, spend, payment allowance or correspondent is recorded, so a step a
        newer instruction superseded while it waited (for an approval, or for its site's pace spacing, item 3791)
        records none of them; the executor ends that wait itself. A step a running tool asks about passes none:
        it already started."""
        await self._keep_seal(info)
        await self._refuse_carried_secret(info, {} if arguments is None else arguments)
        # Before the locks of a site's pace and spend: the main model may take a while, and the other runs' steps
        # on the same site would wait for it (item 525).
        # A step the run's mode refuses anyway (a research run's change) is not put to the main model first.
        if (
            self._mode_now() == "yolo"
            # A step whose own words may be a page's (a skill, item 4266) is checked with the switch off too: every
            # mode refused it before.
            and (info.outside or (self._taint_check and self.tainted))
            and checked_when_tainted(info)
            and mode_gate(info, self._mode) is None
        ):
            await self._check_taint(info)
        paced: PacedAction | None = paced_action(info)
        if paced is None:
            return await self._decide(info, weighed, superseded)
        # The pace is read before the step is decided, so that the owner is not asked about a step the pace refuses,
        # and decided outside the site's lock (item 922): a question may wait up to `approval_timeout_s`, and the other
        # runs' steps on the site must not wait for it. Under the lock the pace is read again, the step spaced and
        # counted, one at a time: a pace the other runs filled meanwhile refuses it, the owner's yes notwithstanding.
        # A paced step is one of a page, which a kept send's yes never lets through (:func:`kept_send_digest`), so no
        # such yes is spent on a step the pace then refuses.
        await self._keep_pace(info, paced, "")
        # A payment's site stays locked through the pace wait below, so that the spend is recorded under the same
        # lock its caps were read under (item 3791): the payments of a site are decided one at a time, each from what
        # the ones before it spent.
        site: str | None = self._capped_site(info)
        if site is None:
            return await self._decide_paced(info, paced, None, weighed, superseded)
        async with self._locks.spend(site):
            return await self._decide_paced(info, paced, site, weighed, superseded)

    async def _decide_paced(
        self,
        info: ActionInfo,
        paced: PacedAction,
        site: str | None,
        weighed: ActionInfo | None,
        superseded: Callable[[], bool],
    ) -> Authorization:
        """Decide a paced step, then count what its yes counts only once it is past its site's pace wait, right
        before it runs (item 3791): a newer instruction that supersedes it while it spaces itself from the site's last
        public action, or a pace the other runs filled meanwhile, leaves none of it recorded for a step that will not
        run."""
        yes: _Yes = await self._decide_spent(info, site, weighed, superseded)
        # A step the pace refuses below was recorded as let through by its decision; the refusal's policy event follows
        # that record, and the run is told it did not happen.
        try:
            async with self._locks.pace(paced.host):
                await self._keep_pace(
                    info,
                    paced,
                    "it was let through, but other runs filled the site's pace while it was decided, so it did "
                    "not happen: ",
                )
                await self._space(paced)
                counted: CountedStep | None = await self._record_yes(info, yes, paced, superseded)
        except BaseException:
            # The step will not run: an allowance a yes made for it is not left held for a click that never comes.
            self._release_allowance(yes)
            raise
        return yes.authorization.model_copy(update={"counted": counted})

    async def _keep_seal(self, info: ActionInfo) -> None:
        """Refuse a step of a run nobody started that reads or writes, in Dot's own process, what its sandbox seals
        (item 2026), in every mode, before the policy weighs it and before anything asks: its target when it is a
        read or a write of a file, and the files it reads besides (``reads``)."""
        if self._seal is None:
            return
        found: str | None = sealed_step(self._seal, info)
        if found is None:
            return
        decision: Decision = Decision(verdict="deny", source="seal", reason=found, rule_id=None)
        shown, said = await _shown(info, decision)
        # A refusal before the policy weighs the step: the run's taint as it stands.
        await self._emit_policy(shown, said, self.tainted)
        raise PolicyDenied(found, {"action": _describe(shown), "source": decision.source})

    async def _keep_pace(self, info: ActionInfo, paced: PacedAction, lead: str) -> None:
        """Refuse the action when its site had as many of its class as the pace allows in the last hour or day; ``lead``
        goes before the reason (the read after the step was decided says so, item 922)."""
        now: float = time.time()
        times: list[float] = await self._store.paced_times(paced.host, paced.pace, now - DAY_S)
        found: str | None = pace_refusal(self._pace, paced, times, now)
        if found is None:
            return
        refusal: str = f"{lead}{found}"
        decision: Decision = Decision(verdict="deny", source="pace", reason=refusal, rule_id=None)
        shown, said = await _shown(info, decision)
        # A refusal before the policy weighs the step: the run's taint as it stands.
        await self._emit_policy(shown, said, self.tainted)
        raise PolicyDenied(refusal, {"action": _describe(shown), "source": decision.source})

    async def _space(self, paced: PacedAction) -> None:
        """Wait until a public action comes ``public_spacing_s`` after the last public one on its site."""
        now: float = time.time()
        times: list[float] = await self._store.paced_times(paced.host, paced.pace, now - self._pace.public_spacing_s)
        wait: float = spacing_wait(self._pace, paced, times, now)
        if wait > 0:
            log.info("pace_wait", run_id=self._run_id, host=paced.host, seconds=round(wait, 1))
            await asyncio.sleep(wait)

    def approval_mode_now(self) -> ApprovalMode:
        """The approval mode the run's next step is decided in (:meth:`_mode_now`): what a note to it from another
        chat is weighed against (item 957)."""
        return self._mode_now()

    def _mode_now(self) -> ApprovalMode:
        """The approval mode a step is decided in: the run's own, or yolo while the owner's free mode is on (item 922),
        which asks nothing, from the next step on."""
        return "yolo" if self._approvals.free else self._approval_mode

    async def _decide(
        self, info: ActionInfo, weighed: ActionInfo | None, superseded: Callable[[], bool]
    ) -> Authorization:
        """What the policy says and who answers its question: the action goes through, or the call raises. A payment
        on a site with caps is decided under the site's spend lock, from what was spent there until then."""
        site: str | None = self._capped_site(info)
        if site is None:
            return await self._decide_recorded(info, None, weighed, superseded)
        async with self._locks.spend(site):
            return await self._decide_recorded(info, site, weighed, superseded)

    async def _decide_recorded(
        self, info: ActionInfo, site: str | None, weighed: ActionInfo | None, superseded: Callable[[], bool]
    ) -> Authorization:
        """Decide a step that is not paced and count at once what its yes counts."""
        yes: _Yes = await self._decide_spent(info, site, weighed, superseded)
        try:
            counted: CountedStep | None = await self._record_yes(info, yes, None, superseded)
        except BaseException:
            self._release_allowance(yes)
            raise
        return yes.authorization.model_copy(update={"counted": counted})

    def _release_allowance(self, yes: _Yes) -> None:
        """Take back the payment allowance a yes made for a step that will not run, so that it is not left held for
        a click that never comes."""
        if yes.authorization.allowance is not None:
            self._approvals.take_allowance(yes.authorization.allowance.id)

    async def _decide_spent(
        self, info: ActionInfo, site: str | None, weighed: ActionInfo | None, superseded: Callable[[], bool]
    ) -> _Yes:
        """The step's yes and what it would record; the caller records it (:meth:`_record_yes`) and takes the
        allowance back when the step will not run."""
        rules: list[RuleRecord] = await self._store.list_rules()
        # The caps make a question of a payment Dot can check at the click alone (item 2965): any other is handed off.
        state: SpendState | None = (
            None if site is None or not bindable(info, kept_digest(info)) else await self._spend_state(info, site)
        )
        allowance: Decision | None = None if state is None else spend_allowance(state)
        allowance = allowance or self._typed_yes_question(info)
        # The taint the policy weighs, kept with the step's record (item 474).
        tainted: bool = self.tainted
        # Judged off the loop (item 3498): reading the owner's rules can take a good part of a second of matching,
        # and the loop serves every page and stream meanwhile.
        decided: Decision = await decide_off_loop(info, self._mode, tainted, self._preset, rules, allowance, weighed)
        if self._mode_now() == "yolo" and decided.source == "auto_review":
            # What the always-on review refuses in every other mode, a yolo run does without asking: the layers
            # after the review still judge the step, and a refusal among them stands (item 443).
            rest: Decision = await decide_past_review_off_loop(
                info, self._mode, tainted, self._preset, rules, allowance, weighed
            )
            review: Decision = waived_in_yolo(info)
            if rest.verdict == "allow":
                decided = review
            elif rest.verdict == "deny":
                decided = rest
            else:
                # A step that both reads a secret and hands money over is waived for both: its record says what each
                # would have asked (item 443).
                decided = rest.model_copy(update={"reason": f"{rest.reason}; also {review.reason}"})
        decision: Decision = supervised(decided, info) if self._mode_now() == "supervised" else decided
        if info.granted and self._mode_now() in ("ask", "auto"):
            # The card the owner answered was the question for this fill (item 4378). Off the loop, as the rules are.
            decision = await asyncio.to_thread(card_granted, decision, info, rules, weighed)
        # A payment is the owner's in every mode, free mode included, and in every run, one nobody watches too (item
        # 2140), and in a run started by voice so are a message, a post, a release and a deletion (item 2652). Besides
        # them, outside yolo and free mode a chat of Dot's own initiative asks a message, a post and a release (item
        # 850); yolo and free mode ask nothing else.
        held: Decision | None = (
            payment_guard(info)
            or (voice_guard(info) if self.spoken else None)
            or (initiative_guard(info) if self.owners_word and self._mode_now() != "yolo" else None)
        )
        # Whether a yes given later may not answer the question by itself (item 483): one raised by what the run read,
        # or about Dot's own files, as the policy raised it before a guard took it over, and any question of a run that
        # read content third parties can author (the pre-push review of item 922: the guard's source hid it, and such
        # a send was kept for a later yes that did it unasked). Such a send is kept all the same, its draft with it,
        # but the run the yes reaches asks the owner for the step itself.
        unkept: bool = decision.source in UNKEPT_SOURCES or tainted
        if held is not None and decision.verdict in ("allow", "ask"):
            # A payment is the owner's question in every mode (item 2140), and in a chat of Dot's own initiative a
            # message, a post or a release is in every mode but yolo (item 850): what any rule or review made of it
            # gives way, but a refusal or a hand-off, which is stricter. A payment's question keeps the reason it was
            # asked for besides (the amount and what is left of its pre-approved caps, a post it also makes).
            decision = (
                held.model_copy(update={"reason": f"{held.reason}; {decision.reason}"})
                if held.source == "owner_asks" and decision.verdict == "ask"
                else held
            )
        if decision.verdict == "ask" and site_of_step(info) is not None:
            asks: bool = await _rule_asks(info if weighed is None else weighed, rules)
            decision = decision.model_copy(update={"rule_asks": asks})
        # Whatever it became, such a step is the owner's: a hand-off of theirs too, which yolo would waive (the
        # independent review of item 850: a hand-off rule, or a step that also carried a credential, went through).
        note, answered_by = await self._authorize_decision(info, decision, rules, tainted, unkept, held is not None)
        # A yes that came as a newer instruction did (item 3632): the step will not run, so none of what the yes
        # would record below is recorded for it. Each record is checked again just before it, as the one before
        # it took time in which the instruction could arrive.
        _require_current(superseded)
        # The step's result keeps this, and its reason may quote the summary: masked before it is cut to its size, so
        # that the cut leaves no half of a secret (item 551). Read before the allowance below is made, so that nothing
        # between that allowance and the caller's record can leave it held.
        _, said = await _shown(info, decision)
        # Whatever yes let a payment through, Dot makes it only under the allowance that yes makes, checked right
        # before the click (item 2965).
        granted: PaymentAllowance | None = (
            await self._bind_payment(info, decision, superseded) if "financial" in info.flags else None
        )
        authorization: Authorization = Authorization(
            note=note, decision=step_decision(said, answered_by, self._preset, tainted), allowance=granted
        )
        return _Yes(authorization=authorization, state=state, allowance=allowance)

    async def _record_yes(
        self, info: ActionInfo, yes: _Yes, paced: PacedAction | None, superseded: Callable[[], bool]
    ) -> CountedStep | None:
        """Count what a yes to the step counts, right before it runs: its correspondents, its pace and its spend, in
        one write of the store, so that none is left without the others, and checked against the step guard just
        before it (items 3632 and 3791). The write reads the day's cap again, so a payment another process of Dot
        counted while this one was asked refuses it (item 3684). ``None`` for a step that counts nothing. What is
        returned is taken back by whoever knows that the step did not happen (:meth:`Store.uncount_step`); a step
        nobody takes back stays counted."""
        _require_current(superseded)
        addresses: tuple[str, ...] = await self._addresses(info)
        now: float = time.time()
        spend: SpendAsk | None = _spend_ask(yes, now)
        if not addresses and paced is None and spend is None:
            return None
        _require_current(superseded)
        pace: PaceAsk | None = None if paced is None else PaceAsk(host=paced.host, pace=paced.pace)
        step: StepCount = StepCount(
            run_id=self._run_id, ts=now, chat_id=self.chat_id, addresses=addresses, pace=pace, spend=spend
        )
        counted: CountedStep | None = await self._count(step)
        if counted is None:
            await self._refuse_taken_cap(info, step)
        if addresses:
            log.info("correspondents_noted", run_id=self._run_id, chat=self.chat_id, count=len(addresses))
        if spend is not None:
            log.info("spend_recorded", run_id=self._run_id, host=spend.host, amount=spend.amount)
        return counted

    async def _count(self, step: StepCount) -> CountedStep | None:
        """:meth:`Store.count_step`, taken back when the wait for it is cancelled (a newer instruction, a stop): the
        write may land all the same, and the step it counted will not run."""
        writing: asyncio.Task[CountedStep | None] = asyncio.ensure_future(self._store.count_step(step))
        try:
            return await asyncio.shield(writing)
        except asyncio.CancelledError:
            counted: CountedStep | None = await writing
            if counted is not None:
                await self._store.uncount_step(counted)
            raise

    async def _refuse_taken_cap(self, info: ActionInfo, step: StepCount) -> NoReturn:
        """Refuse a payment whose day's cap another payment took after this one was asked."""
        host: str = "" if step.spend is None else step.spend.host
        reason: str = (
            f"another payment took what was left of the day's cap on {host} while this one was asked, so it was not "
            "made"
        )
        decision: Decision = Decision(verdict="deny", source="spend", reason=reason, rule_id=None)
        shown, said = await _shown(info, decision)
        await self._emit_policy(shown, said, self.tainted)
        raise PolicyDenied(reason, {"action": _describe(shown), "source": decision.source})

    def _typed_yes_question(self, info: ActionInfo) -> Decision | None:
        """The question a payment step asks in place of its hand-off when the owner wrote their yes to it after it was
        handed off (item 2965), once; ``None`` otherwise. The question's yes is the owner's proven one."""
        digest: str | None = kept_digest(info)
        until: float | None = None if digest is None else self._typed_yes.pop(digest, None)
        if digest is None or until is None or until < time.time() or not allowable(info, digest):
            return None
        return Decision(
            verdict="ask",
            source="payment_yes",
            reason="you wrote your yes to this payment; confirm it with Face ID or your passkey",
            rule_id=None,
        )

    async def _addresses(self, info: ActionInfo) -> tuple[str, ...]:
        """The addresses a message this run sends goes to, kept by its chat (item 926), so that a reply from one of them
        that a schedule of the owner's finds is handed to that chat (:mod:`dotagent.tools.replies`). They are the mail
        addresses the step and the run's newest :data:`_CALLS_READ` calls named (the field "To", a command's
        recipient, a script's), but for one a search names as a sender; a run of no chat keeps none, nor does a step
        that sends no message. They are kept once the step is let through, before it runs: a send that then fails noted
        the chat that tried to write, which a reply goes to all the same."""
        if "message_send" not in info.flags or self.chat_id is None:
            return ()
        texts: list[str] = [info.summary, info.target, *await self._store.call_texts(self._run_id, _CALLS_READ)]
        found: list[str] = sorted(
            {address.lower() for text in texts for address in _MAIL_ADDRESS.findall(_SEARCHED_SENDER.sub(" ", text))}
        )
        return tuple(found[:_MOST_ADDRESSES])

    def _capped_site(self, info: ActionInfo) -> str | None:
        """The site of a payment step with an amount on a site with pre-approved caps; ``None`` for any other action."""
        if "financial" not in info.flags or info.amount is None:
            return None
        host: str | None = spend_host(info.target)
        return host if host is not None and host in self._spend else None

    async def _spend_state(self, info: ActionInfo, site: str) -> SpendState | None:
        """The pre-approved caps' view of a payment step on ``site``, from what was spent there in the last day."""
        spent: float = await self._store.spent_since(site, time.time() - DAY_S)
        return spend_state(self._spend, info.target, info.amount, spent)

    async def _authorize_decision(
        self,
        info: ActionInfo,
        decision: Decision,
        rules: list[RuleRecord],
        tainted: bool,
        unkept: bool,
        owners: bool,
    ) -> tuple[str, Answerer]:
        """What the decision means in this approval mode: a waiver, a refusal, the main model or the user; with the
        owner's note and who answered (item 468). ``tainted`` is the taint the policy weighed: the main model reads
        it, and the policy event keeps it (item 474), however long an answer takes."""
        if decision.verdict == "allow":
            return "", "policy"
        if _waives_up_front(decision, self._mode_now(), owners):
            return await self._waive(info, decision), "yolo"
        await self._refuse_denied_or_declined(info, decision, tainted)
        if self._use_noted_yes(info):
            return "", "user"
        if await self._authorize_send(info, decision, tainted, unkept, owners):
            return "", "user"
        allowed: ApprovalRecord | None = await self._kept_answer(info, decision, tainted)
        if allowed is not None:
            return allowed.note.strip(), "user"
        return await self._route_decision(info, decision, tainted, unkept, owners)

    async def _refuse_denied_or_declined(self, info: ActionInfo, decision: Decision, tainted: bool) -> None:
        """Raise when the policy denied the step, or when the owner already declined this exact step in this run and
        has written nothing since (items 456, 474)."""
        if decision.verdict == "deny":
            shown, said = await _shown(info, decision)
            await self._emit_policy(shown, said, tainted)
            raise PolicyDenied(decision.reason, {"action": _describe(shown), "source": decision.source})
        earlier: Declined | None = still_declined(self._declined, declined_key(info), len(self._words))
        if earlier is not None:
            shown, said = await _shown(info, decision)
            await self._emit_policy(shown, said, tainted)
            log.warning("declined_again_refused", run_id=self._run_id, tool=info.tool)
            raise ApprovalRejected(
                _with_instead(refusal_text(earlier), info),
                {"action": _describe(shown), "note": earlier.note},
            )

    def _use_noted_yes(self, info: ActionInfo) -> bool:
        """Use the owner's one-time yes with a note when the run repeats that exact step after reading the note (item
        1140)."""
        matched, remaining = _take_noted_yes(info, self._noted_yes)
        if not matched:
            return False
        self._noted_yes = remaining
        log.info("noted_yes_used", run_id=self._run_id, tool=info.tool)
        return True

    async def _authorize_send(
        self, info: ActionInfo, decision: Decision, tainted: bool, unkept: bool, owners: bool
    ) -> bool:
        """Handle kept sends on an asked message, post or release (item 922): ``True`` when the owner's yes to a kept
        send lets it through once, :meth:`_keep_send` when an unattended initiative send is kept, else ``False``."""
        sends: Parking | None = self._send_parking
        if not _asks_send(info, decision):
            return False
        if not unkept and await self._allowed_send(info, decision):
            return True
        kept_at: Parking | None = _initiative_send_parking(
            decision,
            owners,
            sends,
            owner_there=self.owner_there,
            owner_answers_sends=self._owner_answers_sends,
        )
        if kept_at is not None:
            await self._keep_send(info, decision, tainted, kept_at, unkept)
        return False

    async def _route_decision(
        self, info: ActionInfo, decision: Decision, tainted: bool, unkept: bool, owners: bool
    ) -> tuple[str, Answerer]:
        """Route an unanswered question or hand-off to its answerer: yolo's waiver, a remembered chat permit (checked
        before the review model, item 866), the review model, or the owner."""
        route: Route = _decision_route(decision, self._mode_now(), owners)
        if route == "waived":
            return await self._waive(info, decision), "yolo"
        if await self._permitted_in_chat(info, decision):
            return "", "user"
        if route == "reviewer":
            return await self._review(info, decision, tainted, unkept)
        return await self._ask_user(info, decision, "", tainted, unkept), "user"

    def owner_answers_sends(self) -> None:
        """Ask the owner, and wait, before a send of this run from now on rather than keep it (item 922): their yes to
        a kept send reached this run while it works, so they are there; a step it cannot do on that yes asks them."""
        self._owner_answers_sends = True

    def allow_send_once(self, digest: str) -> None:
        """Let the step whose fingerprint is ``digest`` through once (item 922): the owner said yes to it, kept as a
        send of a chat of Dot's own initiative, and this is the run their yes reached. It holds in this run alone, until
        it ends."""
        self._sends_allowed = self._sends_allowed | {digest}

    async def _allowed_send(self, info: ActionInfo, decision: Decision) -> bool:
        """Whether the owner's yes to a kept send lets this step through (item 922): it is that step exactly as its card
        showed it (its tool, kind, summary, target, amount, every flag, :func:`kept_digest`), in the run their yes
        reached, once; recorded so. A run that read outside content may do it too: the step is the one they saw, whole,
        and nothing it read can make it another."""
        exact: str | None = kept_digest(info)
        if exact is None or exact not in self._sends_allowed:
            return False
        self._sends_allowed = self._sends_allowed - {exact}
        shown, said = await _shown(info, decision)
        await self._approvals.record_automatic(
            self._run_id,
            info.tool,
            f"{shown.summary} — {said.reason}",
            approval_severity(info),
            _describe(shown),
            "approved",
            PERMIT_DECIDER,
            "the user said yes to this step when it was kept for them",
        )
        log.info("kept_send_done", run_id=self._run_id, tool=info.tool)
        return True

    async def _keep_send(
        self, info: ActionInfo, decision: Decision, tainted: bool, parking: Parking, unkept: bool
    ) -> NoReturn:
        """Keep a send of a run nobody is there for, in a chat of Dot's own initiative, for the owner's yes (item 922),
        with the step's policy event, which no question emitted (:meth:`_keep_send_card` says the rest)."""
        shown, said = await _shown(info, decision)
        await self._emit_policy(shown, said, tainted)
        await self._keep_send_card(info, decision, parking, unkept)

    async def _keep_send_card(self, info: ActionInfo, decision: Decision, parking: Parking, unkept: bool) -> NoReturn:
        """Keep a send for the owner's yes (item 922): for :data:`SEND_KEEP_S`, the run told to keep its draft and go
        on (raised as :class:`ApprovalParked`); a Skip of theirs they have not taken back by writing there refuses it.
        The step's policy event is the caller's: a question that expired emitted it before it was asked. With
        ``unkept`` the card is never exact: the yes has the run ask for the step itself (item 483)."""
        digest, matched = kept_send_digest(info)
        exact: bool = matched and not unkept
        shown, said = await _shown(info, decision)
        skipped: ApprovalRecord | None = await self._approvals.skipped(digest, parking)
        if skipped is not None:
            log.warning("skipped_send_refused", run_id=self._run_id, tool=info.tool, approval_id=skipped.id)
            raise ApprovalRejected(
                _with_instead(skipped_text(skipped.id), info),
                {"action": _describe(shown), "approval_id": skipped.id},
            )
        kept: Kept | None = await self._approvals.keep(
            self._run_id,
            info.tool,
            f"{shown.summary} — {said.reason}",
            approval_severity(info),
            {**_card(shown, decision), KEPT_SEND_KEY: True, EXACT_KEY: exact},
            digest,
            parking.model_copy(update={"keep_s": SEND_KEEP_S}),
        )
        if kept is None:
            raise ApprovalRejected(
                "too many steps wait for the user already, so this one is not kept: keep its draft and say so",
                {"action": _describe(shown)},
            )
        log.info("send_kept", run_id=self._run_id, tool=info.tool, approval_id=kept.record.id, created=kept.created)
        raise ApprovalParked(
            kept_send_text(kept.record.id, kept.created), {"action": _describe(shown), "approval_id": kept.record.id}
        )

    async def _permitted_in_chat(self, info: ActionInfo, decision: Decision) -> bool:
        """Whether the owner's "don't ask again in this chat" answers this question (item 866): a yes of theirs for the
        step's kind in this run's chat, on a question that may be remembered, in a chat that is not of Dot's own
        initiative. A run that read outside content uses it too, the owner's choice (``NOT_REMEMBERED_SOURCES``).
        The question of a run started by voice is answered only by a yes given on such a run's card (item 4368).
        A site they gave Dot a free hand on answers first, in every chat (item 4371). Such a step is recorded as
        answered from that yes."""
        if self.chat_id is None or self.owners_word or decision.verdict != "ask":
            return False
        severity: str = approval_severity(info)
        note: str | None = await self._site_note(info, decision, severity)
        if note is None:
            note = await self._chat_note(self.chat_id, info, decision, severity)
        if note is None:
            return False
        shown, said = await _shown(info, decision)
        await self._approvals.record_automatic(
            self._run_id,
            info.tool,
            f"{shown.summary} — {said.reason}",
            severity,
            _describe(shown),
            "approved",
            CHAT_PERMIT_DECIDER,
            note,
        )
        log.info("chat_permit_used", run_id=self._run_id, tool=info.tool, note=note)
        return True

    async def _site_note(self, info: ActionInfo, decision: Decision, severity: str) -> str | None:
        """What the record says when the step is on a site the owner gave Dot a free hand on (item 4371), else None: a
        question a rule of theirs asks is still theirs. In a run that read outside content, which a comment on that very
        site is, the main model first checks a step that yolo's check did not see (a deletion, another mode's steps),
        and its refusal stands."""
        site: str | None = site_of_step(info)
        if site is None or decision.rule_asks:
            return None
        if not may_open_site(info.flags, severity, decision.source):
            return None
        given: str | None = await self._store.chat_permit(EVERY_CHAT, site_kind(site))
        if given is None:
            return None
        checked: bool = self._mode_now() == "yolo" and checked_when_tainted(info)
        if self.tainted and self._taint_check and not checked:
            await self._check_taint(info)
        return f"allowed on {site} by your earlier yes ({given})"

    async def _chat_note(self, chat_id: str, info: ActionInfo, decision: Decision, severity: str) -> str | None:
        """What the record says when a yes for the step's kind holds in the chat (item 866), else None."""
        if not may_remember(info.flags, severity, decision.source, info.tool, info.kind):
            return None
        kind: str = key_of_action(info)
        given: str | None = await self._store.chat_permit(
            chat_id, voice_kind(kind) if decision.source == "voice" else kind
        )
        return None if given is None else f"allowed in this chat by your earlier yes ({given})"

    async def _kept_answer(self, info: ActionInfo, decision: Decision, tainted: bool) -> ApprovalRecord | None:
        """What the owner answered to this step when it was kept for them where this run keeps its steps (items 482 to
        484: its chat): a Skip they have not taken back by writing there since refuses
        it at once, with no card; their yes to a kept question,
        unused and in time, lets this question through once, and is returned (None: neither). Only a run that keeps
        steps reads them, and only for a step it would keep: a refusal and a question the run's reading raised never
        come here. A yolo run keeps its steps too (item 2140), and the one it asks is a payment."""
        parking: Parking | None = self._parking_for(info, decision)
        if parking is None:
            return None
        asks: bool = permit_parkable(info, decision)
        digest: str | None = kept_digest(info)
        if digest is None or not (asks or decision.verdict == "handoff"):
            return None
        skipped: ApprovalRecord | None = await self._approvals.skipped(digest, parking)
        if skipped is not None:
            shown, said = await _shown(info, decision)
            await self._emit_policy(shown, said, tainted)
            log.warning("skipped_step_refused", run_id=self._run_id, tool=info.tool, approval_id=skipped.id)
            raise ApprovalRejected(
                _with_instead(skipped_text(skipped.id), info),
                {"action": _describe(shown), "approval_id": skipped.id},
            )
        if not asks:
            return None
        allowed: ApprovalRecord | None = await self._approvals.take_permit(digest, parking, time.time())
        if allowed is None:
            return None
        shown, said = await _shown(info, decision)
        await self._approvals.record_automatic(
            self._run_id,
            info.tool,
            f"{shown.summary} — {said.reason}",
            approval_severity(info),
            _describe(shown),
            "approved",
            PERMIT_DECIDER,
            f"the user allowed it when it was kept for them ({allowed.id})",
        )
        log.info("permit_used", run_id=self._run_id, tool=info.tool, approval_id=allowed.id)
        return allowed

    async def _keep(
        self, info: ActionInfo, shown: ActionInfo, decision: Decision, summary: str, severity: str, parking: Parking
    ) -> ApprovalRejected:
        """Keep the step ``info`` for the owner (items 482, 483), and what the run is told of it: that it did not happen
        and waits for them to do it, or for their yes, or, past the caps of the kept steps, a refusal as before. What is
        kept shows the step as ``shown`` does, and ``summary`` has its secrets masked (item 551)."""
        kept: Kept | None = await self._approvals.keep(
            self._run_id,
            info.tool,
            summary,
            severity,
            _card(shown, decision),
            kept_digest(info),
            parking,
        )
        if kept is None:
            return ApprovalRejected(
                "nobody answered in time, and too many steps wait for the user already, so this one is not kept",
                {"action": _describe(shown)},
            )
        log.info("step_kept", run_id=self._run_id, tool=info.tool, approval_id=kept.record.id, created=kept.created)
        told: str = (
            kept_text(kept.record.id, kept.created)
            if decision.verdict == "handoff"
            else kept_ask_text(kept.record.id, kept.created)
        )
        return ApprovalParked(told, {"action": _describe(shown), "approval_id": kept.record.id})

    async def _emit_policy(self, shown: ActionInfo, said: Decision, tainted: bool) -> None:
        """The event of a step the policy asks about, hands off or refuses, with whether the run was tainted when it
        was weighed (item 474): a step that does not go through keeps no decision in its result, so this is its
        record. The step and the decision are as their records show them (:func:`_shown`, item 551)."""
        await self._bus.emit(
            self._run_id,
            "policy",
            {
                **_describe(shown),
                "verdict": said.verdict,
                "source": said.source,
                "reason": said.reason,
                "rule_id": said.rule_id,
                "tainted": tainted,
            },
            True,
        )

    async def _waive(self, info: ActionInfo, decision: Decision) -> str:
        """Yolo: the question is not asked and the refusal does not hold. The action goes ahead and the record says what
        the policy wanted: the action is its summary, the policy's reason its note, each once."""
        shown, said = await _shown(info, decision)
        await self._approvals.record_automatic(
            self._run_id,
            info.tool,
            shown.summary,
            approval_severity(info),
            _describe(shown),
            "approved",
            YOLO_DECIDER,
            said.reason,
        )
        return ""

    async def _check_taint(self, info: ActionInfo) -> None:
        """Yolo's check of a step an instruction planted in outside content is after, once the run read such content
        (item 525): the main model judges it against the owner's instructions, and nobody is asked. Its refusal
        stands, as a refusal of the policy does in yolo; any other answer leaves the step to yolo, which does it. A
        main model that cannot answer fails the step with its error. A step too long for the model to read whole,
        even in parts, is refused too, with how to go on (split it): what the model did not read, it did not clear (the
        code review of 2026-11-19, K3-01: such a step passed unread before)."""
        verdict: ReviewVerdict = await self._reviewer(
            ReviewRequest(instructions=self.instructions, action=info, reason=_TAINT_CHECK_REASON, tainted=True)
        )
        unread: bool = not review_reads_whole(info)
        if verdict.decision != "deny" and not unread:
            log.info("taint_check_passed", run_id=self._run_id, tool=info.tool, decision=verdict.decision)
            return
        reason: str = _TOO_LONG_FOR_TAINT_CHECK if unread else shorten_reason(verdict.reason)
        # What refused it: the model's verdict, or a length the model could not read (it gave no verdict on that).
        found: str = (
            "the step is too long for the review model to read"
            if unread
            else "the review model found the step not asked for"
        )
        decision: Decision = Decision(
            verdict="deny",
            source="taint",
            reason=f"this run read outside content, and {found}: {reason}",
            rule_id=None,
        )
        shown, said = await _shown(info, decision)
        # A step that does not go through keeps its policy event as its record (item 474).
        await self._emit_policy(shown, said, True)
        await self._approvals.record_automatic(
            self._run_id,
            info.tool,
            f"{shown.summary} — read outside content, and {found}",
            approval_severity(info),
            _describe(shown),
            "denied",
            REVIEWER_DECIDER,
            reason,
        )
        log.warning("taint_check_refused", run_id=self._run_id, tool=info.tool)
        raise ApprovalRejected(
            f"this run read outside content, and {found}: {reason}{f' {info.instead}' if info.instead else ''}",
            {"action": _describe(shown), "note": reason},
        )

    async def _refuse_carried_secret(self, info: ActionInfo, arguments: JsonObject) -> None:
        """Refuse a step of a run that read outside content when its words would send a secret Dot holds, or text in
        the form of a key, out of the Mac (item 525): in every approval mode, yolo too, whatever the preset or the
        owner's rules say, but the owner's free mode, which refuses none (item 1097: the owner's choice of 2026-11-10,
        of free alone over yolo and free). A run that read nothing of the sort may still send a key to the host it was
        told to use. Its record and its error mask the secrets, as they hold the one refused."""
        if not self.tainted:
            return
        # A refusal: the values filled into a page are not among the secrets it looks for (item 621); the record of it
        # masks them all.
        sendable: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=False)
        if not carries_secret(info, arguments, sendable):
            return
        known: tuple[str, ...] = await asyncio.to_thread(known_secrets, filled=True)
        shown: ActionInfo = masked_action(info, known)
        if self._approvals.free:
            # Recorded as the other questions free mode waives are, the secret masked (item 1097).
            await self._approvals.record_automatic(
                self._run_id,
                info.tool,
                f"{shown.summary} — read outside content, and carries a secret out of the Mac",
                approval_severity(info),
                _describe(shown),
                "approved",
                YOLO_DECIDER,
                "free mode: a step that carries a secret is not refused",
            )
            log.info("secret_egress_free", run_id=self._run_id, tool=info.tool)
            return
        decision: Decision = Decision(
            verdict="deny",
            source="taint",
            reason="this run read outside content, and the step would send a secret out of the Mac",
            rule_id=None,
        )
        await self._emit_policy(shown, decision, True)
        log.warning("secret_egress_refused", run_id=self._run_id, tool=info.tool)
        raise PolicyDenied(decision.reason, {"action": _describe(shown), "source": decision.source})

    async def _review(self, info: ActionInfo, decision: Decision, tainted: bool, unkept: bool) -> tuple[str, Answerer]:
        """Auto: the main model answers from the user's instructions; what it cannot tell goes to the user, who then
        answered. Instructions too long to read together with the step go to the user unasked (item 1947): what the
        model did not read could forbid the step."""
        if not review_reads_instructions(self.instructions):
            return await self._ask_user(info, decision, _INSTRUCTIONS_UNREAD, tainted, unkept), "user"
        verdict: ReviewVerdict = await self._reviewer(
            ReviewRequest(instructions=self.instructions, action=info, reason=decision.reason, tainted=tainted)
        )
        reason: str = shorten_reason(verdict.reason)
        if verdict.decision == "escalate":
            passed_on: str = f"The review model passed this on to you: {reason}"
            return await self._ask_user(info, decision, passed_on, tainted, unkept), "user"
        shown, said = await _shown(info, decision)
        await self._approvals.record_automatic(
            self._run_id,
            info.tool,
            f"{shown.summary} — {said.reason}",
            approval_severity(info),
            _describe(shown),
            "approved" if verdict.decision == "approve" else "denied",
            REVIEWER_DECIDER,
            reason,
        )
        if verdict.decision == "deny":
            raise ApprovalRejected(
                f"the review model refused this action: {reason}", {"action": _describe(shown), "note": reason}
            )
        return "", "reviewer"

    def _card_args(self, info: ActionInfo, shown: ActionInfo, decision: Decision) -> JsonObject:
        """What the card of the step records (:func:`_describe`), and for the hand-off of one payment click that the
        owner may let Dot make (item 2965) what is paid, with the step noted as handed off for their typed yes."""
        described: JsonObject = _card(shown, decision)
        digest: str | None = kept_digest(info)
        if decision.verdict != "handoff" or digest is None or not allowable(info, digest):
            return described
        self._handed_off[digest] = time.time()
        return {**described, "allowable": True, "pays": shown_payment(shown)}

    async def _bind_payment(
        self, info: ActionInfo, decision: Decision, superseded: Callable[[], bool]
    ) -> PaymentAllowance:
        """The allowance of the owner's yes to the payment step ``info`` (item 2965), held by the broker for the one
        click it lets through: bound to this run, the step's fingerprint (tool, button, page, amount), the page's
        address, the amount and its currency, for :data:`dotagent.policy.payment_allow.ALLOW_TTL_S`. Every yes that
        lets a payment through comes here: the card's choice, the proven question of a typed yes or of the caps, a yes
        with a note used once, a kept answer. A step Dot cannot check at the click is refused: nothing pays unbound."""
        digest: str | None = kept_digest(info)
        made: PaymentAllowance | None = (
            None if digest is None else grant(info, digest, secrets.token_urlsafe(16), self._run_id, time.time())
        )
        if made is None:
            shown, _ = await _shown(info, decision)
            log.warning("payment_unbound_refused", run_id=self._run_id, tool=info.tool, source=decision.source)
            raise ApprovalRejected(
                "Dot makes a payment only as one click of a named button with its amount on the page; do this one "
                "yourself",
                {"action": _describe(shown)},
            )
        _require_current(superseded)
        self._approvals.hold_allowance(made)
        log.info("payment_allowed", run_id=self._run_id, tool=info.tool, source=decision.source)
        return made

    async def _ask_user(self, info: ActionInfo, decision: Decision, passed_on: str, tainted: bool, unkept: bool) -> str:
        """Ask the owner about the step and wait; ``unkept`` is a question no later yes answers by itself (item 483): a
        send of it nobody answered is kept, but not exact (item 922)."""
        # The card, the question and the push to the owner's phone show the step with its secrets masked (item 551).
        shown, said = await _shown(info, decision)
        await self._emit_policy(shown, said, tainted)
        severity: str = "handoff" if decision.verdict == "handoff" else approval_severity(info)
        summary: str = f"{shown.summary} — {said.reason}" + (f". {passed_on}" if passed_on else "")
        # A step handed to the owner, or a question whose card shows all of the step and reaches nobody, is kept for
        # them when nobody answers it (items 482, 483): at once while the owner has left the run's last kept step
        # unanswered and written nothing since, else once its question expires.
        parking: Parking | None = self._parking_for(info, decision)
        if parking is not None and self._owner_away:
            at_once: ApprovalRejected = await self._keep(info, shown, decision, summary, severity, parking)
            if isinstance(at_once, ApprovalParked):
                raise at_once
            # Past the caps of the kept steps it is asked as before, and refused if nobody answers it.
            self._owner_away = False
        outcome: ApprovalOutcome = await self._approvals.request(
            self._run_id, info.tool, summary, severity, self._card_args(info, shown, decision)
        )
        if parking is not None and outcome.status == "expired" and outcome.decided_by == TIMEOUT_DECIDER:
            unanswered: ApprovalRejected = await self._keep(info, shown, decision, summary, severity, parking)
            self._owner_away = isinstance(unanswered, ApprovalParked)
            raise unanswered
        # A message, a post or a release nobody answered in time is kept with its draft for the owner's yes, in every
        # chat, rather than refused (item 922: "Dot bizden cevap beklerken zaman aşımına uğrayıp error veriyor").
        held: Parking | None = self._send_parking
        if (
            outcome.status == "expired"
            and outcome.decided_by == TIMEOUT_DECIDER
            and held is not None
            and decision.verdict == "ask"
            and SEND_FLAGS.intersection(info.flags)
        ):
            await self._keep_send_card(info, decision, held, unkept)
        if outcome.status != "approved":
            # The owner's no is kept; a question nobody answered in time, or one the eval harness refused, is no answer.
            key: str | None = declined_key(info)
            if outcome.status == "denied" and outcome.decided_by in OWNER_DECIDERS and key is not None:
                kept: Declined = Declined(note=outcome.note.strip(), spoken=len(self._words))
                self._declined = {**self._declined, key: kept}
            raise ApprovalRejected(
                _with_instead(_rejection(outcome), info), {"action": _describe(shown), "note": outcome.note}
            )
        if decision.verdict == "handoff" and outcome.payment_allowed:
            # "Allow Dot to do this payment", proven: the step goes through under its allowance (`_bind_payment`).
            return ""
        if decision.verdict == "handoff":
            raise HandedOff(outcome.note or "the user completed this step themselves", {"action": _describe(shown)})
        note: str = outcome.note.strip()
        if note == "":
            return ""
        # A yes with a note is the note first (item 1140, the owner's word: a mail went out before Dot read "send
        # nothing" written beside the yes): the step waits, the run reads the note, and the same step goes through once
        # if the note still calls for it, exactly as it was asked (the whole step, not only what its card showed).
        self._noted_yes = self._noted_yes | {info.model_dump_json()}
        self.add_instruction(note)
        log.info("noted_yes_held", run_id=self._run_id, tool=info.tool)
        raise ApprovalNoted(noted_text(note), {"action": _describe(shown), "note": note}, note)
