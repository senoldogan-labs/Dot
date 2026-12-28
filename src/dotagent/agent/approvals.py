"""Human-in-the-loop requests: approvals, hand-offs and questions, resolved by the UI or CLI."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Literal

from dotagent.agent.declined import OWNER_DECIDERS
from dotagent.agent.held_secrets import SECRET_SEVERITY
from dotagent.agent.parking import KEPT_HERE, KEPT_OVERALL, Parking
from dotagent.agent.question_cards import CardEnd, is_open
from dotagent.core.cancel import uncancelled
from dotagent.core.errors import PaymentKeyWaits, PaymentNotProven, RunConflict
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.events import EventBus
from dotagent.payments.keys import FACE_ID_NOT_TRUSTED, FACE_ID_NOT_TRUSTED_WORDS, is_payment
from dotagent.payments.proof import PaymentProof
from dotagent.policy.payment_allow import PaymentAllowance
from dotagent.store.db import Store
from dotagent.store.models import ApprovalRecord, EventRecord

log = get_logger(__name__)

# The event of a question a run left for the user and went on without; it is decided later with ``approval_decided``.
QUESTION_LEFT_EVENT: str = "question_left"
# Who decides a question that nobody answered before its deadline.
TIMEOUT_DECIDER: str = "timeout"
# Who ends the wait for a card because the owner wrote in the chat instead (item 4382): the card stays on the chat, and
# what they wrote is no answer to it.
OWNER_WROTE_DECIDER: str = "owner_wrote"
# Marks the ``question_left`` of a card the run waited for until then (item 4382): the owner was told of it already.
STAYS_KEY: str = "stays"
# The cards that hold a question of the run's and no step of its, by severity: they can be answered with the run over.
QUESTION_SEVERITIES: frozenset[str] = frozenset({"question", SECRET_SEVERITY})
# Whether a proof answers a payment's card (``dotagent.payments.keys.proves`` over the keys the owner registered).
type PaymentProven = Callable[[ApprovalRecord, PaymentProof], Awaitable[bool]]
# Whether Dot does not trust the Face ID key of the phone with this id yet (``dotagent.payments.keys.phone_key_waits``).
type KeyWaits = Callable[[str], Awaitable[bool]]
# Who decides what a code review asks (item 2761): nobody is asked, as no review ever reaches the owner.
REVIEW_DECIDER: str = "review"
# What a code review is told of each approval or question it asks (item 2761).
REVIEW_ASKS_NOBODY: str = (
    "a code review asks nobody and waits for no one: decide from the code, and end with your findings and the VERDICT "
    "line"
)
_UNPROVEN: str = (
    "a payment is approved only with your own proof, Face ID in Dot Next; a tap, a click, a key or a token alone never "
    "approves one"
)


class ApprovalOutcome(FrozenModel):
    approval_id: str
    status: Literal["approved", "denied", "expired"]
    decided_by: str
    note: str
    # The owner chose "Allow Dot to do this payment" on a hand-off's card, with their proof (item 2965): held in memory
    # by the process whose run waits, never read from the store.
    payment_allowed: bool = False


class Kept(FrozenModel):
    """A step kept for the owner (item 482): its record, and whether it was kept now or waited already."""

    record: ApprovalRecord
    created: bool


def _abandoned(approval_id: str, run_id: str) -> ApprovalOutcome:
    """How a question ends when its run stops waiting for it: the wait was cancelled, or the run is over."""
    return ApprovalOutcome(
        approval_id=approval_id, status="expired", decided_by="system", note=f"run {run_id} stopped waiting"
    )


def ends_wait(event: EventRecord) -> bool:
    """Whether no run waits for the card of ``event`` any more: it was decided, or it stays on the chat and its run went
    on (item 4382). Pure."""
    return event.kind == "approval_decided" or (event.kind == QUESTION_LEFT_EVENT and event.data.get(STAYS_KEY) is True)


def left_again(card: ApprovalRecord) -> JsonObject:
    """The ``question_left`` of ``card``, which its run waited for until now (item 4382)."""
    return {
        "approval_id": card.id,
        "tool": card.tool,
        "summary": card.summary,
        "severity": card.severity,
        "args": card.args,
        STAYS_KEY: True,
    }


class ApprovalBroker:
    """Creates approval records, waits for a decision, and wakes the waiting run when one arrives.

    Every record a run waits for ends up decided, whatever ends the wait: a person (through ``resolve``), the deadline,
    or the run itself. ``approval_requested`` is always followed by ``approval_decided``, so no UI keeps offering a
    question that nobody can answer any more. A question a run left (``leave``) holds nothing up: it stays open, after
    the run too, until the user answers or skips it. A question or a secret's card a run waited for becomes one of
    those, with ``question_left`` in place of ``approval_decided``, when the daemon stops or the owner writes in the
    chat instead (item 4382).

    ``timeout_s`` is how long a question waits for its answer. ``free`` is the owner's free mode (item 922, ``[policy]
    free``), which every run's gate reads as it decides a step: on, no run asks anything.
    """

    def __init__(self, store: Store, bus: EventBus, timeout_s: float) -> None:
        self._store: Store = store
        self._bus: EventBus = bus
        self._timeout_s: float = timeout_s
        self._free: bool = False
        self._waiting: dict[str, asyncio.Future[ApprovalOutcome]] = {}
        self._run_of: dict[str, str] = {}
        # Held while an open question card is answered or ended (item 2720): the manager holds it as an answer is
        # handed to its run and the card decided, and the run's own tools hold it as they close or replace a card, so
        # that a card is ended once, by whichever came first.
        self._answering: asyncio.Lock = asyncio.Lock()
        # How a payment's proof is judged (item 2339); ``None`` until the runtime sets it, and then no payment is
        # approved at all.
        self._proven: PaymentProven | None = None
        # Whose refused yes is told that the phone's key waits (item 3947); ``None`` until the runtime sets it.
        self._key_waits: KeyWaits | None = None
        # The allowances of the payments the owner said yes to (item 2965), by id, until the click takes them: each is
        # taken once, so one yes makes one click at most.
        self._allowances: dict[str, PaymentAllowance] = {}
        self._daemon_stops: bool = False
        self._card_refusals: dict[str, str] = {}  # item 3782: why a secret card refused a value, by approval id

    @property
    def answering(self) -> asyncio.Lock:
        """The lock every move that ends an open question card holds (item 2720)."""
        return self._answering

    def prove_payments_with(self, proven: PaymentProven) -> None:
        """Judge the proof of a payment's yes with ``proven`` from now on (item 2339)."""
        self._proven = proven

    def name_waiting_keys_with(self, waits: KeyWaits) -> None:
        """Word the refusal of a phone whose key ``waits`` by where the owner trusts it (item 3947). It only words a
        refusal: no yes is taken or refused by it."""
        self._key_waits = waits

    def hold_allowance(self, allowance: PaymentAllowance) -> None:
        """Hold ``allowance``, made from the owner's yes to one payment, for the click it lets through (item 2965); the
        ones that lapsed untaken are let go."""
        now: float = time.time()
        self._allowances = {key: held for key, held in self._allowances.items() if held.expires_at > now} | {
            allowance.id: allowance
        }

    def take_allowance(self, allowance_id: str) -> PaymentAllowance | None:
        """The allowance of ``allowance_id``, taken: a second take, or one of an id never held, finds nothing."""
        return self._allowances.pop(allowance_id, None)

    def note_card_refusal(self, approval_id: str, reason: str) -> None:
        """Remember why a secret card refused a value (item 3782): the run's ``ask_secret`` names it if the card ends
        without one. ``reason`` is the refusal's message, which never holds the value."""
        self._card_refusals[approval_id] = reason

    def forget_card_refusal(self, approval_id: str) -> None:
        """Forget a secret card's last refusal (item 3782): a value given after it was held."""
        self._card_refusals.pop(approval_id, None)

    def card_refusal(self, approval_id: str) -> str:
        """The last reason the card refused a value, taken once (item 3782); empty when it refused none."""
        return self._card_refusals.pop(approval_id, "")

    @property
    def free(self) -> bool:
        """Whether the owner's free mode is on (item 922): no run's gate asks anything."""
        return self._free

    def switch_free(self, on: bool) -> None:
        """Switch the owner's free mode, for every run's next step (item 922)."""
        self._free = on
        log.info("free_mode_switched", on=on)

    async def _asks_nobody(self, run_id: str) -> bool:
        """Whether ``run_id`` is a code review's (``dotx run --review``, item 2761), or a helper's it started: what it
        asks is denied at once, with :data:`REVIEW_ASKS_NOBODY`, and never waits for the owner, nor reaches their lists
        or notifications."""
        return await self._store.of_a_review(await self._store.get_run(run_id))

    def keep_questions(self) -> None:
        """The daemon stops (item 4382): the questions and secret cards its runs wait for stay on their chats, as the
        cards a run left, in place of expiring with the runs."""
        self._daemon_stops = True

    async def request(
        self,
        run_id: str,
        tool: str,
        summary: str,
        severity: str,
        args: JsonObject,
        written: Callable[[], Awaitable[None]] | None = None,
    ) -> ApprovalOutcome:
        """Ask the owner and wait for what they decide. ``written`` returns once they wrote in the chat instead (item
        4382): the wait ends then, undecided (:data:`OWNER_WROTE_DECIDER`), and the card stays on the chat."""
        if await self._asks_nobody(run_id):
            return await self.record_automatic(
                run_id, tool, summary, severity, args, "denied", REVIEW_DECIDER, REVIEW_ASKS_NOBODY
            )
        # Shielded: a wait cut short as its card is being made (a steer superseding the step, item 3632) must not
        # leave the card pending with nobody waiting for it. Creation is waited out and what it made is closed.
        creating: asyncio.Task[ApprovalRecord] = asyncio.ensure_future(
            self._store.create_approval(run_id, tool, summary, severity, args)
        )
        try:
            record: ApprovalRecord = await asyncio.shield(creating)
        except BaseException:
            await uncancelled(self._close_unwaited(run_id, creating))
            raise
        future: asyncio.Future[ApprovalOutcome] = asyncio.get_running_loop().create_future()
        self._waiting[record.id] = future
        self._run_of[record.id] = run_id
        # What the question comes to when the wait is cut short from outside, which only a cancellation does; one that
        # comes while the run is being marked blocked is decided too, so the record never stays open (item 116).
        outcome: ApprovalOutcome = _abandoned(record.id, run_id)
        try:
            await self._store.set_run_status(run_id, "blocked")
            await self._bus.emit(
                run_id,
                "approval_requested",
                {"approval_id": record.id, "tool": tool, "summary": summary, "severity": severity, "args": args},
                True,
            )
            # Only the wait for the answer is the deadline: a store that timed out marking the run blocked, or
            # emitting the question, is that failure and not "no decision before the deadline" (item 1313).
            outcome = await self._answer(record.id, future, written)
        finally:
            self._waiting.pop(record.id, None)
            self._run_of.pop(record.id, None)
            # To its end also when the run is cancelled again (item 3659): a card left pending is one of a run that
            # ended, which nobody can answer. The store's own lock retries bound it.
            outcome = await uncancelled(self._end_wait(run_id, record, outcome))
        return outcome

    async def _answer(
        self, approval_id: str, future: asyncio.Future[ApprovalOutcome], written: Callable[[], Awaitable[None]] | None
    ) -> ApprovalOutcome:
        """What the wait for ``future`` comes to: the decision, also one that came with the other two; else that the
        owner wrote instead (``written``), or that the deadline passed."""
        writing: asyncio.Future[None] | None = None if written is None else asyncio.ensure_future(written())
        waits: set[asyncio.Future[ApprovalOutcome] | asyncio.Future[None]] = {future}
        if writing is not None:
            waits.add(writing)
        try:
            await asyncio.wait(waits, timeout=self._timeout_s, return_when=asyncio.FIRST_COMPLETED)
            if future.done():
                return future.result()
            if writing is not None and writing.done():
                writing.result()
                return ApprovalOutcome(
                    approval_id=approval_id,
                    status="expired",
                    decided_by=OWNER_WROTE_DECIDER,
                    note="the owner wrote in the chat instead",
                )
            return ApprovalOutcome(
                approval_id=approval_id,
                status="expired",
                decided_by=TIMEOUT_DECIDER,
                note="no decision before the deadline",
            )
        finally:
            if writing is not None:
                writing.cancel()
            # Whoever waits for the card to be settled (:meth:`settled`) goes on, however the wait ended.
            future.cancel()

    async def _stays(self, record: ApprovalRecord, outcome: ApprovalOutcome) -> bool:
        """Whether the card ``record`` stays on its chat past the wait that ended as ``outcome`` (item 4382): a
        question or a secret's card, never an approval, whose step goes with its run; when the owner wrote instead, or
        when the daemon stops under a run that no other run waits for."""
        if outcome.status != "expired" or record.severity not in QUESTION_SEVERITIES:
            return False
        if outcome.decided_by == OWNER_WROTE_DECIDER:
            return True
        return self._daemon_stops and (await self._store.get_run(record.run_id)).parent_run_id is None

    async def _close_unwaited(self, run_id: str, creating: asyncio.Task[ApprovalRecord]) -> None:
        """Close the card of a wait that was cut as the card was being made: it is waited for, expired and told."""
        await asyncio.wait({creating})
        if creating.cancelled() or creating.exception() is not None:
            return
        made: ApprovalRecord = creating.result()
        abandoned: ApprovalOutcome = _abandoned(made.id, run_id)
        await self._store.decide_approval(made.id, abandoned.status, abandoned.decided_by, abandoned.note)
        await self._bus.emit(
            run_id,
            "approval_decided",
            {"approval_id": made.id, "status": abandoned.status, "note": abandoned.note},
            True,
        )

    async def _end_wait(self, run_id: str, record: ApprovalRecord, outcome: ApprovalOutcome) -> ApprovalOutcome:
        """Store how the wait for ``record`` ended, unblock its run and close the card on the pages; returns what the
        run acts on. Each step runs whatever the one before it did (item 1313): a store that fails to keep the decision
        still unblocks the run and tells the screens the question is closed, and the failure goes on to the caller after
        them. A card that outlives its wait (:meth:`_stays`) is left on the chat instead, with ``question_left``."""
        left: bool = False
        try:
            if await self._stays(record, outcome):
                # Under the lock an answer holds: one that comes as the wait ends is stored first, and is this run's, or
                # finds the card left on the chat and carries the work on. None is stored and told to nobody.
                async with self._answering:
                    left = (await self._store.leave_pending(record.id)).status == "left"
            if left:
                return outcome
            # A decision made through ``resolve`` is stored already and stays as it is; the other endings are stored
            # here. The run acts on what is stored, also when the deadline passed while a person's decision was being
            # stored.
            stored: ApprovalRecord = await self._store.decide_approval(
                record.id, outcome.status, outcome.decided_by, outcome.note
            )
            if stored.status in ("approved", "denied") and stored.status != outcome.status:
                outcome = ApprovalOutcome(
                    approval_id=record.id,
                    status="approved" if stored.status == "approved" else "denied",
                    decided_by=stored.decided_by or "",
                    note=stored.note,
                )
            # A payment's yes is used only with the owner's proof kept with it, judged again here (item 2342): one
            # decided in another process, or a row written into the database, comes this way too.
            if outcome.status == "approved" and not (
                await self._allowed_with_proof(stored) if outcome.payment_allowed else await self.still_proven(stored)
            ):
                log.error("payment_yes_without_proof_refused", approval_id=record.id, decided_by=outcome.decided_by)
                outcome = ApprovalOutcome(
                    approval_id=record.id, status="denied", decided_by=outcome.decided_by, note=_UNPROVEN
                )
        finally:
            try:
                # Another question of the run that is still open keeps it blocked (item 1050).
                await self._store.unblock_run(run_id)
            finally:
                await self._bus.emit(
                    run_id,
                    QUESTION_LEFT_EVENT if left else "approval_decided",
                    left_again(record)
                    if left
                    else {"approval_id": record.id, "status": outcome.status, "note": outcome.note},
                    True,
                )
        return outcome

    async def record_automatic(
        self,
        run_id: str,
        tool: str,
        summary: str,
        severity: str,
        args: JsonObject,
        status: Literal["approved", "denied"],
        decided_by: str,
        note: str,
    ) -> ApprovalOutcome:
        """Keep the record of a question that was answered without a person (yolo, the main model, or a code review's
        own question, item 2761).

        Nobody waits for it: the run keeps its status and no ``approval_requested`` is sent, so no screen offers it as a
        question. ``approval_auto`` is the one event, so that what was decided for the user can always be listed.
        """
        record: ApprovalRecord = await self._decided(run_id, tool, summary, severity, args, status, decided_by, note)
        return ApprovalOutcome(approval_id=record.id, status=status, decided_by=decided_by, note=note)

    async def _decided(
        self,
        run_id: str,
        tool: str,
        summary: str,
        severity: str,
        args: JsonObject,
        status: Literal["approved", "denied"],
        decided_by: str,
        note: str,
    ) -> ApprovalRecord:
        """The record of :meth:`record_automatic`, with its ``approval_auto``."""
        record: ApprovalRecord = await self._store.create_decided_approval(
            run_id, tool, summary, severity, args, status, decided_by, note
        )
        await self._bus.emit(
            run_id,
            "approval_auto",
            {
                "approval_id": record.id,
                "tool": tool,
                "summary": summary,
                "severity": severity,
                "args": args,
                "status": status,
                "decided_by": decided_by,
                "note": note,
            },
            True,
        )
        return record

    async def leave(self, run_id: str, tool: str, summary: str, severity: str, args: JsonObject) -> ApprovalRecord:
        """Keep a question that nobody answers during the run: the record stays ``left`` until the user answers or skips
        it, the run keeps its status and goes on, and ``question_left`` is the one event until then. A code review's
        (item 2761) is denied at once instead, as :meth:`request` denies it: its record is not ``left``, and the caller
        tells nobody of it."""
        if await self._asks_nobody(run_id):
            return await self._decided(
                run_id, tool, summary, severity, args, "denied", REVIEW_DECIDER, REVIEW_ASKS_NOBODY
            )
        record: ApprovalRecord = await self._store.create_left_approval(run_id, tool, summary, severity, args)
        await self._bus.emit(
            run_id,
            QUESTION_LEFT_EVENT,
            {"approval_id": record.id, "tool": tool, "summary": summary, "severity": severity, "args": args},
            True,
        )
        return record

    async def keep(
        self,
        run_id: str,
        tool: str,
        summary: str,
        severity: str,
        args: JsonObject,
        digest: str | None,
        parking: Parking,
    ) -> Kept | None:
        """Keep a step that nobody answered in time for the owner (item 482) where ``parking`` says (its conversation,
        and its campaign for a session, item 484): ``left`` until they answer it, skip it or its time passes, the run
        going on without it; ``question_left`` is its one event until then. The same step (``digest``) kept already
        there is that one again, and a step of no digest is kept anew; past the caps (:data:`KEPT_HERE` there or in the
        schedule's chats, :data:`KEPT_OVERALL` in all) it is not kept, and None says so; nor is a code review's step
        (item 2761), which asks nobody."""
        if await self._asks_nobody(run_id):
            log.info("review_step_not_kept", run_id=run_id, tool=tool)
            return None
        waiting: ApprovalRecord | None = (
            None if digest is None else await self._store.open_kept(digest, parking.thread_id, parking.campaign_id)
        )
        if waiting is not None:
            return Kept(record=waiting, created=False)
        here, overall = await self._store.count_open_kept(parking.thread_id, parking.campaign_id, parking.schedule_id)
        if here >= KEPT_HERE or overall >= KEPT_OVERALL:
            log.warning("step_not_kept", run_id=run_id, tool=tool, here=here, overall=overall)
            return None
        record: ApprovalRecord = await self._store.create_kept_approval(
            run_id,
            tool,
            summary,
            severity,
            args,
            digest,
            time.time() + parking.keep_s,
            parking.thread_id,
            parking.campaign_id,
        )
        await self._bus.emit(
            run_id,
            QUESTION_LEFT_EVENT,
            {
                "approval_id": record.id,
                "tool": tool,
                "summary": summary,
                "severity": severity,
                "args": args,
                "kept_until": record.kept_until,
            },
            True,
        )
        return Kept(record=record, created=True)

    async def expire_card(self, card: ApprovalRecord, note: str) -> None:
        """Expire the open card ``card`` of a run that another went on from (item 4382), which the owner stopped."""
        async with self._answering:
            if is_open(current := await self._store.get_approval(card.id)):
                await self.end_card(current, CardEnd(status="expired", decided_by="system", note=note))

    async def end_card(self, record: ApprovalRecord, end: CardEnd) -> bool:
        """End the open question card ``record`` as ``end`` says (item 2683: answered in the chat, asked again, closed
        by its run), with the ``approval_decided`` that folds it on the pages, which carries who decided so that they
        tell the ends apart. A card decided meanwhile keeps its decision. Returns whether ``end`` was stored."""
        if not is_open(record):
            raise RunConflict("the card is not an open question", {"approval_id": record.id, "status": record.status})
        ended: ApprovalRecord = await self._store.decide_approval(record.id, end.status, end.decided_by, end.note)
        if (ended.status, ended.decided_by, ended.note) != (end.status, end.decided_by, end.note):
            return False
        await self._bus.emit(
            record.run_id,
            "approval_decided",
            {"approval_id": record.id, "status": end.status, "note": end.note, "decided_by": end.decided_by},
            True,
        )
        log.info("question_card_ended", approval_id=record.id, run_id=record.run_id, decided_by=end.decided_by)
        return True

    async def lapse(self, record: ApprovalRecord) -> ApprovalRecord:
        """End a step kept for the owner whose time is over (item 482): expired, with ``approval_decided`` so that no
        page offers it any more; one decided meanwhile keeps its decision."""
        lapsed: ApprovalRecord = await self._store.decide_approval(
            record.id, "expired", TIMEOUT_DECIDER, "kept past its time"
        )
        if lapsed.status == "expired" and lapsed.decided_by == TIMEOUT_DECIDER:
            await self._bus.emit(
                record.run_id,
                "approval_decided",
                {"approval_id": record.id, "status": "expired", "note": lapsed.note},
                True,
            )
        return lapsed

    async def _proven_if_paid(self, record: ApprovalRecord, decided_by: str, proof: PaymentProof | None) -> str | None:
        """Raise :class:`PaymentNotProven` for a yes to the payment card ``record`` that ``proof`` does not prove (item
        2339). The proof as :meth:`_prove` returns it; None for any other card."""
        return await self._prove(record, decided_by, proof) if is_payment(record) else None

    async def _prove(self, record: ApprovalRecord, decided_by: str, proof: PaymentProof | None) -> str:
        """Raise :class:`PaymentNotProven` unless ``proof`` is the owner's own over the card ``record``. The proof to
        store with the yes, in the one write that decides the card: wherever the yes is used it is judged again (item
        2342), and a yes that comes too late leaves none (item 3823)."""
        if proof is not None and self._proven is not None and await self._proven(record, proof):
            log.info("payment_yes_proven", approval_id=record.id, kind=proof.kind)
            return proof.model_dump_json()
        log.warning("payment_yes_unproven", approval_id=record.id, decided_by=decided_by, proof=proof is not None)
        if (
            proof is not None
            and proof.kind == "phone"
            and self._key_waits is not None
            and await self._key_waits(proof.key_id)
        ):
            context: JsonObject = {"approval_id": record.id, "code": FACE_ID_NOT_TRUSTED}
            raise PaymentKeyWaits(FACE_ID_NOT_TRUSTED_WORDS, context)
        raise PaymentNotProven(_UNPROVEN, {"approval_id": record.id})

    async def still_proven(self, record: ApprovalRecord) -> bool:
        """Whether a yes stored for the card ``record`` may be used (item 2342): any card that is no payment; a
        payment's only with the proof kept with it, judged again now. A yes stored by anything but :meth:`resolve` or
        :meth:`grant` (a row written into the database) carries none, unless the keys were forged too."""
        if not is_payment(record):
            return True
        kept: str | None = await self._store.payment_proof(record.id)
        if kept is None or self._proven is None:
            return False
        return await self._proven(record, PaymentProof.model_validate_json(kept))

    async def grant(
        self, record: ApprovalRecord, decided_by: str, note: str, permit_until: float, proof: PaymentProof | None
    ) -> ApprovalRecord:
        """Store the owner's yes to an ask kept for them (item 483), holding until ``permit_until`` and unused, and tell
        no page yet: they are told once the yes reached the conversation (:meth:`announce`), or it is taken back
        (:meth:`reopen`). Raises when the step was decided meanwhile, and for a payment's yes without its proof (item
        2339)."""
        proven: str | None = await self._proven_if_paid(record, decided_by, proof)
        granted: ApprovalRecord = await self._store.grant_permit(record.id, decided_by, note, permit_until, proven)
        if (granted.status, granted.decided_by, granted.permit_until) != ("approved", decided_by, permit_until):
            raise RunConflict("approval was decided meanwhile", {"approval_id": record.id, "status": granted.status})
        return granted

    async def approve_kept_payment(
        self, record: ApprovalRecord, decided_by: str, note: str, proof: PaymentProof | None
    ) -> ApprovalRecord:
        """Store the owner's yes to a payment kept for them that leaves no permit to spend, its delivery being all it
        does, and tell no page yet: they are told once it reached the conversation (:meth:`announce`), or it is taken
        back (:meth:`reopen`). Raises for a yes without the owner's proof, and when the step was decided meanwhile, by
        the same answer too: only the one that stored it goes on to its delivery (item 3819)."""
        proven: str = await self._prove(record, decided_by, proof)
        stored: bool = await self._store.approve_kept(record.id, decided_by, note, proven)
        return await self._stored_here(record.id, stored)

    async def take_answer(
        self, record: ApprovalRecord, approve: bool, decided_by: str, note: str, proof: PaymentProof | None
    ) -> ApprovalRecord:
        """Store the owner's answer to the ``left`` card ``record``, whose answer is carried on, and tell no page yet:
        they are told once it was (:meth:`announce`), or it is taken back (:meth:`reopen`). Raises for a payment's yes
        without its proof, and when the card was decided meanwhile, by the same answer too: only the call that stored
        it carries it on (item 3730)."""
        proven: str | None = await self._proven_if_paid(record, decided_by, proof) if approve else None
        status: Literal["approved", "denied"] = "approved" if approve else "denied"
        stored: bool = await self._store.answer_left(record.id, status, decided_by, note, proven)
        return await self._stored_here(record.id, stored)

    async def _stored_here(self, approval_id: str, stored: bool) -> ApprovalRecord:
        """The card ``approval_id`` as it is now, when this caller's write ``stored`` it; else it raises."""
        record: ApprovalRecord = await self._store.get_approval(approval_id)
        if not stored:
            raise RunConflict("approval was decided meanwhile", {"approval_id": approval_id, "status": record.status})
        return record

    async def reopen(self, decided: ApprovalRecord) -> ApprovalRecord:
        """Take back an answer that could not reach the conversation (items 483, 3724, 3730): the card waits again, as
        it still shows on the pages, which were told nothing otherwise."""
        return await self._store.reopen_card(decided.id)

    async def announce(self, decided: ApprovalRecord) -> None:
        """Tell the pages the owner's answer to a card left for them (items 483, 3724, 3730), once it reached the
        conversation."""
        await self._bus.emit(
            decided.run_id,
            "approval_decided",
            {"approval_id": decided.id, "status": decided.status, "note": decided.note},
            True,
        )

    async def take_permit(self, digest: str, parking: Parking, now: float) -> ApprovalRecord | None:
        """Spend the owner's yes to the step ``digest`` kept where ``parking`` says, once (items 483, 484); a payment's
        yes only while its proof still holds (item 2342), else none is spent and the step asks again."""
        taken: ApprovalRecord | None = await self._store.take_permit(
            digest, parking.thread_id, parking.campaign_id, now
        )
        if taken is not None and not await self.still_proven(taken):
            log.error("payment_permit_unproven", approval_id=taken.id)
            return None
        return taken

    async def skipped(self, digest: str, parking: Parking) -> ApprovalRecord | None:
        """The step ``digest`` kept where ``parking`` says that the owner skipped and has not taken back by writing
        there since (items 483, 484), if any."""
        return await self._store.skipped_kept(
            digest, parking.thread_id, parking.campaign_id, tuple(sorted(OWNER_DECIDERS))
        )

    async def _check_allow(self, record: ApprovalRecord, note: str, decided_by: str, proof: PaymentProof | None) -> str:
        """Raise unless the choice "Allow Dot to do this payment" may be taken on ``record`` (item 2965): an
        open hand-off
        card that offered it, whose run waits for it here, answered with no note and the owner's own proof, which it
        returns to be stored. The yes of a kept hand-off says the owner did the step, so it never allows one."""
        future: asyncio.Future[ApprovalOutcome] | None = self._waiting.get(record.id)
        if (
            record.status != "pending"
            or record.severity != "handoff"
            or record.args.get("allowable") is not True
            or future is None
            or future.done()
            or note.strip() != ""
        ):
            raise RunConflict(
                "this payment cannot be allowed from here: do it yourself, or let Dot ask again",
                {"approval_id": record.id, "status": record.status},
            )
        return await self._prove(record, decided_by, proof)

    async def _allowed_with_proof(self, record: ApprovalRecord) -> bool:
        """Whether the proof kept with the yes of ``record`` still holds, judged again where it is used."""
        kept: str | None = await self._store.payment_proof(record.id)
        if kept is None or self._proven is None:
            return False
        return await self._proven(record, PaymentProof.model_validate_json(kept))

    async def resolve(
        self,
        approval_id: str,
        approve: bool,
        decided_by: str,
        note: str,
        proof: PaymentProof | None,
        allow_payment: bool = False,
    ) -> ApprovalRecord:
        """Record a decision. Raises if the approval does not exist or was already decided. A question a run left has
        no waiter, so its ``approval_decided`` is sent here; one a run of another process waits for is taken from the
        store by that process (:meth:`take_stored_decisions`).

        A yes to a payment (item 2339, the owner's yes of 2026-12-01) is taken only with ``proof`` the owner's body
        gave, judged here, under every route that decides and in every mode: a :class:`PaymentNotProven` otherwise,
        and the card stays open. A no needs none."""
        record: ApprovalRecord = await self._store.get_approval(approval_id)
        if record.status not in ("pending", "left"):
            raise RunConflict("approval is not open", {"approval_id": approval_id, "status": record.status})
        if allow_payment and not approve:
            raise RunConflict("a payment is allowed or not, never both", {"approval_id": approval_id})
        proven: str | None = None
        if allow_payment:
            proven = await self._check_allow(record, note, decided_by, proof)
        elif approve:
            proven = await self._proven_if_paid(record, decided_by, proof)
        status: Literal["approved", "denied"] = "approved" if approve else "denied"
        decided: ApprovalRecord = (
            await self._store.decide_approval(approval_id, status, decided_by, note)
            if proven is None
            else await self._store.approve_payment(approval_id, decided_by, note, proven)
        )
        if (decided.status, decided.decided_by, decided.note) != (status, decided_by, note):
            # Another decision was stored between the check above and this one (two tabs, the deadline, the run).
            raise RunConflict("approval was decided meanwhile", {"approval_id": approval_id, "status": decided.status})
        future: asyncio.Future[ApprovalOutcome] | None = self._waiting.get(approval_id)
        if future is not None and not future.done():
            future.set_result(
                ApprovalOutcome(
                    approval_id=approval_id,
                    status=status,
                    decided_by=decided_by,
                    note=note,
                    payment_allowed=allow_payment,
                )
            )
        elif record.status == "left":
            await self._bus.emit(
                record.run_id, "approval_decided", {"approval_id": approval_id, "status": status, "note": note}, True
            )
        else:
            log.info("approval_decided_for_another_process", approval_id=approval_id, run_id=record.run_id)
        return decided

    async def settled(self, approval_id: str) -> None:
        """Return once this process no longer waits for the approval ``approval_id``: it was decided here, through
        another process (:meth:`take_stored_decisions`) or by the deadline; at once for one it does not wait for."""
        future: asyncio.Future[ApprovalOutcome] | None = self._waiting.get(approval_id)
        if future is not None:
            await asyncio.wait({future})

    async def take_stored_decisions(self) -> None:
        """Wake the waits whose question a person decided through another process (the pages of the daemon, for a run
        of a ``dotx`` command), which stored the decision with no wait of its own to wake."""
        for approval_id, future in tuple(self._waiting.items()):
            if future.done():
                continue
            record: ApprovalRecord = await self._store.get_approval(approval_id)
            if record.status in ("approved", "denied") and record.decided_by is not None and not future.done():
                future.set_result(
                    ApprovalOutcome(
                        approval_id=approval_id,
                        status="approved" if record.status == "approved" else "denied",
                        decided_by=record.decided_by,
                        note=record.note,
                    )
                )

    def release_run(self, run_id: str) -> None:
        """Wake waiters of a run that is over so they unwind instead of waiting for the deadline."""
        for approval_id, owner in tuple(self._run_of.items()):
            future: asyncio.Future[ApprovalOutcome] | None = self._waiting.get(approval_id)
            if owner == run_id and future is not None and not future.done():
                future.set_result(_abandoned(approval_id, run_id))

    async def leave_cut_cards(self) -> None:
        """Leave on their chats the questions and secret cards that runs cut off with their daemon waited for (item
        4382), and tell the pages."""
        for card in await self._store.cut_cards(QUESTION_SEVERITIES):
            if (await self._store.leave_pending(card.id)).status == "left":
                await self._bus.emit(card.run_id, QUESTION_LEFT_EVENT, left_again(card), True)

    async def expire_left(self, run_id: str) -> None:
        """Expire the questions a stopped run left for the owner and tell their pages (item 3580): a stopped run waits
        for nobody, so its open cards fold and leave the dock, and Continue or Retry starts without them."""
        note: str = f"run {run_id} stopped waiting"
        events: list[EventRecord] = await self._store.expire_left_approvals(run_id, note)
        for event in events:
            self._bus.publish(event)
        if events:
            log.info("run_left_asks_expired", run_id=run_id, count=len(events), note=note)
