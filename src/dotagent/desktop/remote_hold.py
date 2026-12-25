"""Who holds the Mac from a phone (items 3499 and 4027): the signed-enable allowlist, one-use challenges, the single
lease and its end. In memory only, so a restart forgets all of it.

It posts no input itself: :meth:`RemoteHold.post` runs the caller's post under the lock while the lease is live, so
that an end is a fence, and the end has the lease's own hand let go of what it pressed (``Lease.let_go``).
"""

import asyncio
import hashlib
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
from secrets import token_hex
from typing import Concatenate, Literal

from dotagent.core.errors import ToolExecutionError, ToolSteer
from dotagent.core.logs import get_logger
from dotagent.desktop.call_stop import WorkerStop
from dotagent.desktop.control_events import Lateness

log = get_logger(__name__)

InputClass = Literal["pointer", "keyboard"]
EndReason = Literal[
    "drop", "expiry", "idle", "revoke", "setting_off", "unpair", "locked", "display_changed", "physical", "unwatched"
]

TTL_S = CHALLENGE_WINDOW_S = 60.0
_DRAIN_WINDOW_S = 120.0  # one request; covers the 110 s script cap plus cleanup
_WORKER_HANDOVER_S = 5.0  # from the first verified busy take, regardless of worker age
_worker_now = time.monotonic  # time awake: a worker gets none of its five seconds while the Mac sleeps
HARD_CAP_S = 60 * 60.0
# How long a lease goes on without a press, a scroll, a key or text that was posted: a phone put down with the picture
# open gives the Mac back.
IDLE_S = 5 * 60.0
_NONCE_BYTES: int = 16  # 128 bits
_LOCKED_APPS: frozenset[str] = frozenset({"loginwindow", "securityagent"})

Verify = Callable[[str, bytes, str], bool]


class HoldRefused(Exception):
    def __init__(self, status: int, reason: str) -> None:
        super().__init__(reason)
        self.status: int = status
        self.reason: str = reason


class _StillDraining(HoldRefused):
    """The signed take is waiting, not refused: the same request is to be sent again."""


def hold_clock() -> float:
    """What a lease, a challenge and a drain are measured on: never the wall clock, which may be set at any time. On
    macOS this one goes on while the Mac sleeps (``time.monotonic`` does not), so a span that ran out during a sleep is
    over at the wake and none lasts longer than the phone was told."""
    return time.clock_gettime(time.CLOCK_MONOTONIC_RAW)


def told_at(deadline: float, now: float, wall: float) -> int:
    """``deadline``, a reading of :func:`hold_clock`, as the wall time the phone is told."""
    return int(wall + deadline - now)


@contextmanager
def _refusals_logged(phone_id: str) -> Iterator[None]:
    try:
        yield
    except _StillDraining:
        raise
    except HoldRefused as error:
        log.info("desktop_hold_refused", phone=phone_id, reason=error.reason)
        raise


@dataclass(frozen=True)
class Scope:
    display: str
    input_classes: frozenset[InputClass]
    max_duration_s: int

    def __post_init__(self) -> None:
        if not self.display or not self.input_classes or not 0 < self.max_duration_s <= HARD_CAP_S:
            raise ValueError("a scope names a display, an input class, and a duration within the hard cap")

    @property
    def hash(self) -> str:
        return hashlib.sha256(
            f"{self.display}:{','.join(sorted(self.input_classes))}:{self.max_duration_s}".encode()
        ).hexdigest()


@dataclass(frozen=True)
class TargetFacts:
    screen_state: str
    frontmost_name: str
    frontmost_bundle: str | None
    tcc_or_admin_prompt: bool


def _at_the_login(facts: TargetFacts) -> bool:
    """Whether the login window is in front. SecurityAgent draws it, and an administrator's password prompt too: with
    one of its windows seen as a prompt, it is that (item 3825)."""
    front: str = facts.frontmost_name.strip().casefold()
    return front in _LOCKED_APPS and not (front == "securityagent" and facts.tcc_or_admin_prompt)


def refused_reason(facts: TargetFacts) -> str | None:
    """Why no hold starts: only a Mac that cannot be used at all. What stands in front, a prompt or a password field
    is judged for each event, by what it would reach (:mod:`dotagent.desktop.control_target`)."""
    if facts.screen_state != "ready":
        return f"the screen is {facts.screen_state}"
    return "the login window is frontmost" if _at_the_login(facts) else None


@dataclass(frozen=True)
class Challenge:
    hold_id: str
    nonce: str
    expires_at: int  # wall time: what the phone is told and signs
    deadline: float  # the hold's clock: what the take is judged by
    scope_hash: str

    def message(self, phone_id: str) -> bytes:
        return (
            f"dot-desktop-hold:v1:{phone_id}:{self.hold_id}:{self.nonce}:{self.expires_at}:{self.scope_hash}".encode()
        )


@dataclass(frozen=True)
class _EnableChallenge:
    nonce: str
    expires_at: int
    deadline: float


@dataclass
class Lease:
    phone_id: str
    hold_id: str
    scope: Scope
    started_at: float
    expires_at: float
    acted_at: float
    counts: Counter[InputClass] = field(default_factory=Counter)
    # The last message begun, kept across a broken connection, so that one sent again is not done again; and how late
    # messages come, by the phone's one clock, so that old ones are old on a new connection too.
    applied_seq: int = 0
    lateness: Lateness = field(default_factory=Lateness)
    # The hand that posts for this lease now, and what lets go of the buttons it pressed.
    hand: object | None = None
    let_go: Callable[[], None] | None = None
    ended: EndReason | None = None
    # A refused typing/correction cannot be followed into an unintended field, even by a replacement connection.
    typing_blocked: bool = False

    @property
    def hard_end(self) -> float:
        return self.started_at + min(self.scope.max_duration_s, HARD_CAP_S)

    @property
    def over_at(self) -> float:
        return min(self.expires_at, self.hard_end, self.acted_at + IDLE_S)


@dataclass(frozen=True)
class PendingHold:
    phone_id: str
    hold_id: str
    deadline: float
    worker_deadline: float


@dataclass
class _Plan:
    """The epoch a call was prepared in, until the call ends. A task the call starts keeps a copy of its context, and
    one that outlives it (the browser driver's own) must not stay bound to that epoch."""

    epoch: int | None


@dataclass
class _WorkerAdmission:
    stop: WorkerStop
    quarantined: bool = False


class DesktopInputPaused(ToolSteer):
    """Nothing new goes to the Mac. Do not retry the old target or miscount this as a failed tool."""

    def __init__(self, reason: str = "for owner control") -> None:
        super().__init__(f"Desktop input paused {reason}. Observe the Mac before planning a fresh action.", {})


def _serialized[**P, T](fn: Callable[Concatenate["RemoteHold", P], T]) -> Callable[Concatenate["RemoteHold", P], T]:
    @wraps(fn)
    def run(self: "RemoteHold", /, *args: P.args, **kwargs: P.kwargs) -> T:
        with self.mutex:
            return fn(self, *args, **kwargs)

    return run


class RemoteHold:
    """Every ``now``, and every time kept here but a challenge's ``expires_at``, is a reading of :func:`hold_clock`."""

    def __init__(self, verify: Verify) -> None:
        self.mutex = threading.RLock()
        self._pending: PendingHold | None = None
        self._shell_restart: object | None = None
        self.shell_recovery_again = False
        self.shell_recovery_ready: asyncio.Future[None] | None = None
        self.shell_recovery_task: asyncio.Task[None] | None = None
        self.shell_recovery_closed = False
        self._writers = 0  # scripts and page actions: admissions without a worker handover deadline
        self._shells: dict[threading.Event, threading.Event] = {}
        self._workers: dict[object, _WorkerAdmission] = {}
        self._script_quarantine: dict[int, Callable[[], bool]] = {}
        self._epoch = 0
        self._planned: ContextVar[_Plan | None] = ContextVar("desktop_input_plan", default=None)
        self._verify: Verify = verify
        self._enabled: set[str] = set()
        self._spent: dict[str, float] = {}  # nonce -> until when it is remembered
        self._enable_challenges: dict[str, _EnableChallenge] = {}
        self._challenges: dict[str, Challenge] = {}
        self.lease: Lease | None = None
        self.facts: Callable[[], TargetFacts] | None = None  # a caller's own reader (tests); None reads the Mac
        self.watch: Callable[[Lease], None] | None = None  # a caller's own watch (tests); None watches the Mac's hand

    @_serialized
    def ticket(self) -> int:
        if (reason := self._agent_pause_reason()) is not None:
            raise DesktopInputPaused(reason)
        if (plan := self._planned.get()) is not None and plan.epoch not in (None, self._epoch):
            raise DesktopInputPaused("because this action was prepared before control changed")
        return self._epoch

    @contextmanager
    def plan(self, epoch: int) -> Iterator[None]:
        plan = _Plan(epoch)
        token = self._planned.set(plan)
        try:
            self.ticket()
            yield
        finally:
            plan.epoch = None
            self._planned.reset(token)

    @contextmanager
    def admit(self, epoch: int) -> Iterator[None]:
        # Never hold the mutex while the admitted operation runs. The caller owns its real lifetime.
        with self.mutex:
            if self.ticket() != epoch:
                raise DesktopInputPaused()
            self._writers += 1
        try:
            yield
        finally:
            with self.mutex:
                self._writers -= 1

    @_serialized
    def refuse_while_unfinished(self) -> None:
        """Refuse while earlier work of the agent's may still act on the Mac, but not for the owner's own hold: for what
        opens at their word and for their hand (the window of a human check, item 4080)."""
        if (reason := self._unfinished_reason()) is not None:
            raise DesktopInputPaused(reason)

    def refuse_while_held(self) -> None:
        """Refuse what must not even begin under a live hold and may take minutes before it changes anything (a Chrome
        that waits for the owner's Allow): no admission is taken, so a hold asked for meanwhile is given at once."""
        with self.mutex:
            self._expire(hold_clock())
            if self.lease is not None:
                raise DesktopInputPaused()

    @contextmanager
    def unless_held(self) -> Iterator[None]:
        """Refuse only what would be done under a live hold, and keep a hold from being given until it is done. For what
        a rule of Dot's own does to a page, which is no action of a call and goes on while a hold waits."""
        with self.mutex:
            self.refuse_while_held()
            self._writers += 1
        try:
            yield
        finally:
            with self.mutex:
                self._writers -= 1

    @contextmanager
    def set_aside(self) -> Iterator[None]:
        """The admission of :meth:`admit` given back while its call waits for the owner's answer, which may take
        minutes: a hold asked for meanwhile is given. The call goes on only if none was."""
        with self.mutex:
            epoch: int = self.ticket()
            assert self._writers > 0, "only an admitted call has an admission to set aside"
            self._writers -= 1
        try:
            yield
        finally:
            with self.mutex:
                self._writers += 1
        if self.ticket() != epoch:
            raise DesktopInputPaused("because control changed while this action waited for an answer")

    @_serialized
    def admit_shell(self, epoch: int, stop: threading.Event, quarantine: threading.Event) -> None:
        if self.ticket() != epoch:
            raise DesktopInputPaused("because this command was prepared before control changed")
        if len(self._shells) >= 64:
            raise ToolExecutionError("too many managed shell groups; finish background jobs on the Mac", {})
        self._shells[stop] = quarantine

    @_serialized
    def finish_shell(self, stop: threading.Event) -> None:
        self._shells.pop(stop, None)

    @_serialized
    def quarantine_shell(self, stop: threading.Event) -> None:
        # A late observation cannot recreate a finished claim or invalidate newer plans.
        flag = self._shells.get(stop)
        if flag is not None and not flag.is_set():
            flag.set()
            self._epoch += 1
            log.warning("desktop_hold_quarantined", reason="shell_group_unconfirmed")

    @contextmanager
    def working(self, epoch: int, stop: WorkerStop) -> Iterator[None]:
        """One action on the Mac, or a script in a page, while it runs: a take waits for it, five seconds at most."""
        identity = object()
        with self.mutex:
            if self.ticket() != epoch:
                raise DesktopInputPaused("because this action was prepared before control changed")
            self._workers[identity] = _WorkerAdmission(stop)
        try:
            yield
        finally:
            with self.mutex:
                worker = self._workers.pop(identity)
                if worker.quarantined:
                    log.info("desktop_worker_quarantine_cleared")

    def send[T](self, epoch: int, work: Callable[[], T], *, stop: WorkerStop | None = None) -> T:
        signal = stop if stop is not None else WorkerStop()
        with self.working(epoch, signal):
            if signal.is_set():
                raise DesktopInputPaused("because this call stopped before it could run")
            return work()

    def _workers_still_draining(self) -> bool:
        active = [worker for worker in self._workers.values() if not worker.quarantined]
        if self._pending is None or _worker_now() < self._pending.worker_deadline:
            return bool(active) or not all(q.is_set() for q in self._shells.values())
        shells: list[threading.Event] = [q for q in self._shells.values() if not q.is_set()]
        for quarantine in shells:
            quarantine.set()
        for worker in active:
            worker.quarantined = True
            self._epoch += 1
            if (retire := worker.stop.retire_driver) is not None:
                threading.Thread(target=self._close_driver, args=(retire(),), daemon=True).start()
        if active or shells:
            log.warning("desktop_hold_quarantined", reason="handover_deadline", workers=len(active), shells=len(shells))
        return False

    def _close_driver(self, close: Callable[[], None]) -> None:
        with self.mutex:
            pass  # The worker is retired; let the handover release the lock before waiting on its driver.
        close()

    @_serialized
    def quarantine_script(self, group_id: int, is_gone: Callable[[], bool]) -> None:
        self._script_quarantine[group_id] = is_gone
        self._epoch += 1  # Managed plans become stale; the owner's already-authenticated pending proof is unchanged.
        log.warning("desktop_hold_quarantined", reason="script_group_unconfirmed")

    def _script_may_be_live(self) -> bool:
        for group_id, is_gone in tuple(self._script_quarantine.items()):
            if is_gone():
                del self._script_quarantine[group_id]
        return bool(self._script_quarantine)

    def set_verify(self, verify: Verify) -> None:
        self._verify = verify

    def now(self) -> float:
        return hold_clock()

    # Enable: only a phone's own signed enable creates its allowlist entry (H6).
    @_serialized
    def enable_challenge(self, phone_id: str, now: float) -> tuple[str, int, bytes]:
        self._prune(now)
        nonce: str = token_hex(_NONCE_BYTES)
        expires_at: int = int(time.time() + CHALLENGE_WINDOW_S)
        self._enable_challenges[phone_id] = _EnableChallenge(nonce, expires_at, now + CHALLENGE_WINDOW_S)
        return nonce, expires_at, f"dot-desktop-enable:v1:{phone_id}:{nonce}:{expires_at}".encode()

    @_serialized
    def enable(self, phone_id: str, nonce: str, expires_at: int, signature: str, now: float) -> None:
        with _refusals_logged(phone_id):
            issued: _EnableChallenge | None = self._enable_challenges.pop(phone_id, None)
            if (
                issued is None
                or (issued.nonce, issued.expires_at) != (nonce, expires_at)
                or now > issued.deadline
                or nonce in self._spent
            ):
                raise HoldRefused(403, "the enable challenge is stale or spent")
            self._spend(nonce, now)  # claimed before the signature is judged, as the take rule claims
            message: bytes = f"dot-desktop-enable:v1:{phone_id}:{nonce}:{expires_at}".encode()
            if not self._verify(phone_id, message, signature):
                raise HoldRefused(403, "the enable signature does not hold")
            self._enabled.add(phone_id)

    def _spend(self, nonce: str, now: float) -> None:
        # No challenge and no waiting hold can still be taken one drain window from now.
        self._spent[nonce] = now + _DRAIN_WINDOW_S

    def _prune(self, now: float) -> None:
        """Drop what no request can use any more, so that a long uptime does not pile it up. The waiting hold's
        challenge stays for as long as the hold waits."""
        waiting: str | None = None if self._pending is None else self._pending.hold_id
        self._challenges = {k: c for k, c in self._challenges.items() if k == waiting or now <= c.deadline}
        self._enable_challenges = {k: e for k, e in self._enable_challenges.items() if now <= e.deadline}
        self._spent = {nonce: until for nonce, until in self._spent.items() if now <= until}

    def disable(self, phone_id: str) -> None:
        self._forget(phone_id, "setting_off")  # switching off ends any live hold

    def unpair(self, phone_id: str) -> None:
        self._forget(phone_id, "unpair")

    @_serialized
    def _forget(self, phone_id: str, reason: EndReason) -> None:
        self._enabled.discard(phone_id)
        if self.lease is not None and self.lease.phone_id == phone_id:
            self._end(reason)
        if self._pending is not None and self._pending.phone_id == phone_id:
            self._release_pending(reason)

    @_serialized
    def challenge(self, phone_id: str, scope: Scope, now: float) -> Challenge:
        with _refusals_logged(phone_id):
            if phone_id not in self._enabled:
                raise HoldRefused(403, "remote input is not enabled for this phone")
        self._prune(now)
        challenge = Challenge(
            token_hex(8),
            token_hex(_NONCE_BYTES),
            int(time.time() + CHALLENGE_WINDOW_S),
            now + CHALLENGE_WINDOW_S,
            scope.hash,
        )
        self._challenges[challenge.hold_id] = challenge
        return challenge

    def _take_challenge(self, phone_id: str, hold_id: str, now: float) -> Challenge:
        pending = self._pending
        if pending is not None and (pending.phone_id, pending.hold_id) != (phone_id, hold_id):
            raise HoldRefused(409, "a signed hold request is already waiting")
        challenge = self._challenges.get(hold_id) if pending is not None else self._challenges.pop(hold_id, None)
        if challenge is None or challenge.nonce in self._spent or (pending is None and now > challenge.deadline):
            raise HoldRefused(403, "the hold challenge is stale or spent")
        return challenge

    def _refused_proof(self, phone_id: str, challenge: Challenge, scope: Scope, signature: str) -> str | None:
        if challenge.scope_hash != scope.hash:
            return "the scope does not match the challenge"
        if not self._verify(phone_id, challenge.message(phone_id), signature):
            return "the hold signature does not hold"
        return None

    def _check_take(
        self, phone_id: str, challenge: Challenge, scope: Scope, signature: str, facts: TargetFacts, now: float
    ) -> None:
        if (reason := self._refused_proof(phone_id, challenge, scope, signature)) is not None:
            if self._pending is None:  # First attempts remain one-use. A rejected retry never owns the reservation.
                self._spend(challenge.nonce, now)
            raise HoldRefused(403, reason)
        if (reason := refused_reason(facts)) is not None:
            self._spend(challenge.nonce, now)
            self._clear_pending()
            raise HoldRefused(409, reason)

    @_serialized
    def start(self, phone_id: str, hold_id: str, scope: Scope, signature: str, facts: TargetFacts, now: float) -> Lease:
        with _refusals_logged(phone_id):
            return self._take(phone_id, hold_id, scope, signature, facts, now)

    def _take(self, phone_id: str, hold_id: str, scope: Scope, signature: str, facts: TargetFacts, now: float) -> Lease:
        self._expire(now)
        if self.lease is not None:
            raise HoldRefused(409, "a hold is already live")
        if phone_id not in self._enabled:
            raise HoldRefused(403, "remote input is not enabled for this phone")
        challenge = self._take_challenge(phone_id, hold_id, now)
        self._check_take(phone_id, challenge, scope, signature, facts, now)
        if self._workers_still_draining() or self._writers:
            if self._pending is None:
                self._pending = PendingHold(
                    phone_id, hold_id, now + _DRAIN_WINDOW_S, _worker_now() + _WORKER_HANDOVER_S
                )
                self._epoch += 1
                for shell in self._shells:
                    shell.set()
                for worker in self._workers.values():
                    worker.stop.set()
                log.info("desktop_hold_pending", phone=phone_id, reason="desktop_work_still_running")
            self._challenges[hold_id] = challenge
            raise _StillDraining(
                409,
                "desktop work is finishing; check Mac jobs, then retry this signed hold within two minutes",
            )
        self._spend(challenge.nonce, now)
        self._epoch += 1
        # The lease stands before the wait for it ends: held_by_another reads without the mutex, the wait first, and
        # would else see nobody between the two (item 3988).
        self.lease = Lease(phone_id, hold_id, scope, now, min(now + TTL_S, now + scope.max_duration_s), now)
        self._clear_pending()
        log.info("desktop_hold_granted", phone=phone_id, reason="signed_take")
        return self.lease

    def _live(self, phone_id: str, hold_id: str, now: float) -> Lease:
        self._expire(now)
        if self.lease is None or self.lease.hold_id != hold_id:
            raise HoldRefused(404, "no such hold is live")
        if self.lease.phone_id != phone_id:
            raise HoldRefused(403, "another phone holds the Mac")
        return self.lease

    @_serialized
    def heartbeat(self, phone_id: str, hold_id: str, now: float) -> Lease:
        lease = self._live(phone_id, hold_id, now)
        lease.expires_at = min(now + TTL_S, lease.hard_end)
        return lease

    @_serialized
    def attach(self, phone_id: str, hold_id: str, hand: object, let_go: Callable[[], None], now: float) -> Lease:
        """Give the live lease the hand that posts for it. A later one takes the place of an earlier, whose connection
        is then the broken one: what that pressed is let go first, and nothing more of it is posted."""
        lease: Lease = self._live(phone_id, hold_id, now)
        _release(lease)
        lease.hand, lease.let_go = hand, let_go
        lease.expires_at = min(now + TTL_S, lease.hard_end)
        return lease

    @_serialized
    def detach(self, lease: Lease, hand: object) -> None:
        """The hand's connection is gone: what it pressed is let go; the lease stays for its time to live."""
        if lease.hand is hand:
            _release(lease)
            lease.hand = lease.let_go = None

    @_serialized
    def begin(self, lease: Lease, hand: object, seq: int, now: float) -> bool:
        """Whether ``hand`` is to do the messages up to ``seq``: it is still the lease's own and they are not begun yet.
        They count as done from here, so that a connection that takes over never does one a second time."""
        self._expire(now)
        if self.lease is not lease or lease.hand is not hand or seq <= lease.applied_seq:
            return False
        lease.applied_seq = seq
        lease.expires_at = min(now + TTL_S, lease.hard_end)
        return True

    @_serialized
    def post(self, lease: Lease, hand: object, kind: InputClass, acts: bool, send: Callable[[], None]) -> bool:
        """Run ``send``, which posts one event of ``hand``, if ``lease`` is still live and that hand still its own;
        ``acts`` says whether it counts as the owner doing something, which a plain move does not. ``send`` runs under
        the lock and must not wait."""
        now: float = hold_clock()
        self._expire(now)
        if self.lease is not lease or lease.hand is not hand or kind not in lease.scope.input_classes:
            return False
        send()
        lease.counts[kind] += 1
        if acts:
            lease.acted_at = now
        return True

    @_serialized
    def end_lease(self, lease: Lease, reason: EndReason) -> None:
        """End ``lease``, if it is still the live one, for what its hand found."""
        if self.lease is lease:
            self._end(reason)

    def signed(self, phone_id: str, hold_id: str, scope: Scope, signature: str, now: float) -> bool:
        """Whether this take carries its phone's own signature, without spending it: asked before the display is woken
        for it (item 4027), so that a phone's key alone lights no screen."""
        with self.mutex:
            challenge: Challenge | None = self._challenges.get(hold_id)
            return (
                phone_id in self._enabled
                and challenge is not None
                and now <= challenge.deadline
                and self._refused_proof(phone_id, challenge, scope, signature) is None
            )

    @_serialized
    def end(self, phone_id: str, hold_id: str, now: float, reason: EndReason) -> Lease | None:
        self._expire(now)
        if self._pending is not None and self._pending.hold_id == hold_id:
            if self._pending.phone_id != phone_id:
                raise HoldRefused(403, "another phone requested this hold")
            self._release_pending(reason)
            return None
        lease = self._live(phone_id, hold_id, now)
        self._end(reason)
        return lease

    def revoke(self) -> None:
        self._end("revoke")

    @_serialized
    def physical_input(self, lease: Lease) -> None:
        """The owner's own mouse or keyboard at the Mac (:mod:`dotagent.desktop.hand`) ends ``lease``, if it is still
        live: a watch that outlives its lease for a moment ends no later one."""
        if self.lease is lease:
            self._end("physical")

    @_serialized
    def holds(self, lease: Lease) -> bool:
        """Whether ``lease`` is still the live one; a lease past its time ends here."""
        self._expire(hold_clock())
        return self.lease is lease

    @_serialized
    def unwatched(self, lease: Lease) -> None:
        """End ``lease``, if it is still live: the owner's own input can no longer be seen, so it may not go on."""
        if self.lease is lease:
            self._end("unwatched")

    def held_by_another(self, phone_id: str) -> bool:
        """Whether a phone other than ``phone_id`` holds the Mac, or has a signed hold waiting for it (item 3770).

        Read without the mutex (item 3988): the live screen asks on the event loop for every frame, and every writer
        rebinds ``lease`` and ``_pending`` under the mutex to a holder whose phone never changes. The wait is read
        before the lease, and a take writes them in the other order, so a hold that is being taken is always seen. A
        holder past its time counts as none, as :meth:`_expire` would make it; ending it is left to the next locked
        call."""
        now: float = hold_clock()
        pending: PendingHold | None = self._pending
        lease: Lease | None = self.lease
        if lease is not None:
            return lease.ended is None and now < lease.over_at and lease.phone_id != phone_id
        return pending is not None and now < pending.deadline and pending.phone_id != phone_id

    @property
    @_serialized
    def agent_may_send_input(self) -> bool:
        return self._agent_pause_reason() is None

    @property
    @_serialized
    def shell_restart_warning(self) -> str | None:
        return "Managed shell work could not be confirmed clear after restart." if self._shell_restart else None

    @_serialized
    def fence_shell_restart(self) -> object:
        if self._shell_restart is None:
            self._epoch += 1
        self._shell_restart = object()
        return self._shell_restart

    @_serialized
    def confirm_shell_restart(self, original: object) -> None:
        if self._shell_restart is not None and self._shell_restart is original:
            self._shell_restart = None
            self._epoch += 1

    def forget_shell_recovery(self, task: asyncio.Task[None]) -> None:
        if self.shell_recovery_task is task:
            self.shell_recovery_task = self.shell_recovery_ready = None
            self.shell_recovery_again = False

    async def close_shell_recovery(self) -> None:
        """For good: no watcher starts after this, as nothing would own it."""
        self.shell_recovery_closed = True
        if (task := self.shell_recovery_task) is not None:
            if not task.cancelling():
                task.cancel()
            task.add_done_callback(self.forget_shell_recovery)
            await asyncio.shield(asyncio.gather(task, return_exceptions=True))

    def _agent_pause_reason(self) -> str | None:
        self._expire(hold_clock())
        if self._shell_restart is None and (self.lease is not None or self._pending is not None):
            return "for owner control"
        return self._unfinished_reason()

    def _unfinished_reason(self) -> str | None:
        """Which earlier work of the agent's may still act on the Mac, and pauses it whoever holds the Mac."""
        if self._shell_restart is not None:
            return "until managed shell clearance after restart is confirmed"
        if any(stop.is_set() or q.is_set() for stop, q in self._shells.items()):
            return "until a managed shell group is confirmed stopped; check its processes on the Mac"
        if any(worker.quarantined for worker in self._workers.values()):
            return "because an earlier desktop call has not returned"
        if self._script_may_be_live():
            return "because an earlier script group has not been confirmed stopped"
        return None

    def _clear_pending(self) -> None:
        if self._pending is not None:
            self._challenges.pop(self._pending.hold_id, None)
            self._pending = None

    def _release_pending(self, reason: EndReason) -> None:
        if self._pending is not None:
            log.info("desktop_hold_ended", phone=self._pending.phone_id, reason=reason, stage="pending")
            self._clear_pending()

    def _expire(self, now: float) -> None:
        if self._pending is not None and now >= self._pending.deadline:
            self._release_pending("expiry")
        if self.lease is not None and now >= self.lease.over_at:
            self._end("idle" if now >= self.lease.acted_at + IDLE_S else "expiry")

    @_serialized
    def _end(self, reason: EndReason) -> None:
        self._release_pending(reason)
        lease: Lease | None = self.lease
        if lease is None or lease.ended is not None:
            return
        lease.ended, self.lease = reason, None
        # The audit line: who held, how much of each class, how long, why it ended; never what was pressed.
        log.info("desktop_hold_ended", phone=lease.phone_id, reason=reason, duration_s=hold_clock() - lease.started_at,
                 stage="live", pointer=lease.counts["pointer"], keyboard=lease.counts["keyboard"])  # fmt: skip
        _release(lease)


def _release(lease: Lease) -> None:
    """Have the lease's hand let go of what it pressed, once."""
    let_go, lease.let_go = lease.let_go, None
    if let_go is not None:
        let_go()
