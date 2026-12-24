"""Who holds the Mac from a phone (items 3499 and 4027): challenges, the one lease, its hand and its end."""

import time
from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from dotagent.desktop.remote_hold import (
    HARD_CAP_S,
    IDLE_S,
    Challenge,
    HoldRefused,
    Lease,
    PendingHold,
    RemoteHold,
    Scope,
    TargetFacts,
    refused_reason,
)

NOW = 1_000.0
SCOPE = Scope("main", frozenset({"pointer", "keyboard"}), 900)
READY = TargetFacts("ready", "Finder", "com.apple.finder", False)


def _hold() -> RemoteHold:
    return RemoteHold(lambda phone, message, signature: signature == f"sig:{phone}:{message.decode()}")


def _enabled(hold: RemoteHold, phone: str = "phone-a") -> None:
    nonce, expires, message = hold.enable_challenge(phone, NOW)
    hold.enable(phone, nonce, expires, f"sig:{phone}:{message.decode()}", NOW)


def _started(hold: RemoteHold, phone: str = "phone-a", now: float = NOW):
    challenge: Challenge = hold.challenge(phone, SCOPE, now)
    return hold.start(phone, challenge.hold_id, SCOPE, f"sig:{phone}:{challenge.message(phone).decode()}", READY, now)


class _Hand:
    """A connection's hand as the hold sees it: it says when it was made to let go."""

    def __init__(self) -> None:
        self.let_gos: int = 0

    def let_go(self) -> None:
        self.let_gos += 1


def _handed(hold: RemoteHold, lease: Lease, now: float = NOW) -> _Hand:
    hand = _Hand()
    assert hold.attach(lease.phone_id, lease.hold_id, hand, hand.let_go, now) is lease
    return hand


def _posted(hold: RemoteHold, lease: Lease, hand: _Hand, *, acts: bool = True) -> bool:
    """Whether the hold lets ``hand`` post one event; the post runs exactly when it says so."""
    sent: list[int] = []
    allowed = hold.post(lease, hand, "pointer", acts, lambda: sent.append(1))
    assert len(sent) == int(allowed)
    return allowed


def test_enable_and_challenge_message_and_scope_hash_are_exact(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(time, "time", lambda: NOW)
    hold = _hold()
    nonce, expires, message = hold.enable_challenge("phone-a", NOW)
    with pytest.raises(HoldRefused) as refused:
        hold.enable("phone-a", nonce, expires, "forged", NOW)
    assert refused.value.status == 403
    with pytest.raises(HoldRefused):  # the nonce was claimed before the signature was judged
        hold.enable("phone-a", nonce, expires, f"sig:phone-a:{message.decode()}", NOW)
    with pytest.raises(HoldRefused):  # not enabled: no challenge either
        hold.challenge("phone-a", SCOPE, NOW)
    _enabled(hold)
    challenge = hold.challenge("phone-a", SCOPE, NOW)
    assert challenge.expires_at == int(NOW) + 60
    assert len(bytes.fromhex(challenge.nonce)) >= 16
    expected = f"dot-desktop-hold:v1:phone-a:{challenge.hold_id}:{challenge.nonce}:{challenge.expires_at}:{SCOPE.hash}"
    assert challenge.message("phone-a") == expected.encode()
    assert SCOPE.hash != Scope("main", frozenset({"pointer"}), 900).hash
    assert SCOPE.hash != Scope("side", SCOPE.input_classes, 900).hash
    with pytest.raises(ValueError):
        Scope("main", SCOPE.input_classes, int(HARD_CAP_S) + 1)


def test_enable_and_challenge_share_the_hold_mutex(monkeypatch: pytest.MonkeyPatch) -> None:
    hold = _hold()
    mutex = MagicMock()
    monkeypatch.setattr(hold, "mutex", mutex)
    _enabled(hold)
    hold.challenge("phone-a", SCOPE, NOW)
    assert mutex.__enter__.call_count == mutex.__exit__.call_count == 3


def test_held_by_another_reads_without_the_mutex_and_judges_expiry_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3988: the live screen asks on the event loop for every frame, so who holds the Mac is read without the
    mutex; a holder past its time, or ended, counts as none, as the locked expiry would make it."""
    monkeypatch.setattr("dotagent.desktop.remote_hold.hold_clock", lambda: NOW)
    hold = _hold()
    mutex = MagicMock()
    monkeypatch.setattr(hold, "mutex", mutex)
    assert not hold.held_by_another("phone-a")
    hold._pending = PendingHold("phone-b", "hold-1", NOW + 60, NOW + 60)
    assert hold.held_by_another("phone-a") and not hold.held_by_another("phone-b")
    hold._pending = PendingHold("phone-b", "hold-1", NOW, NOW)
    assert not hold.held_by_another("phone-a")
    hold._pending = None
    hold.lease = Lease("phone-b", "hold-1", SCOPE, NOW - 10, NOW + 60, NOW - 10)
    assert hold.held_by_another("phone-a") and not hold.held_by_another("phone-b")
    hold.lease.expires_at = NOW
    assert not hold.held_by_another("phone-a")
    hold.lease.expires_at = NOW + 60
    hold.lease.ended = "expiry"
    assert not hold.held_by_another("phone-a")
    mutex.__enter__.assert_not_called()


def test_a_hold_being_taken_is_never_seen_as_nobodys(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3988: the wait of a hold ends only once its lease stands, as another phone's watch reads both unlocked."""
    monkeypatch.setattr("dotagent.desktop.remote_hold.hold_clock", lambda: NOW)
    hold = _hold()
    _enabled(hold, "phone-b")
    seen: list[bool] = []
    clear = hold._clear_pending

    def cleared() -> None:
        clear()
        seen.append(hold.held_by_another("phone-a"))

    monkeypatch.setattr(hold, "_clear_pending", cleared)
    _started(hold, "phone-b")
    assert seen == [True]


def test_start_refuses_replay_scope_mismatch_and_a_second_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dotagent.desktop.remote_hold.hold_clock", lambda: NOW)
    hold = _hold()
    _enabled(hold)
    _enabled(hold, "phone-b")
    challenge = hold.challenge("phone-a", SCOPE, NOW)
    signature = f"sig:phone-a:{challenge.message('phone-a').decode()}"
    with pytest.raises(HoldRefused):
        hold.start("phone-a", challenge.hold_id, Scope("main", frozenset({"pointer"}), 900), signature, READY, NOW)
    with pytest.raises(HoldRefused):  # spent even though the scope check refused it
        hold.start("phone-a", challenge.hold_id, SCOPE, signature, READY, NOW)
    lease = _started(hold)
    assert lease.expires_at == NOW + 60
    assert not hold.agent_may_send_input
    with pytest.raises(HoldRefused) as refused:
        _started(hold, "phone-b")
    assert refused.value.status == 409


def test_only_the_holding_phones_hand_posts_and_only_that_phone_ends(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dotagent.desktop.remote_hold.hold_clock", lambda: NOW + 30)
    hold = _hold()
    _enabled(hold)
    _enabled(hold, "phone-b")
    lease = _started(hold)
    hand = _handed(hold, lease, NOW + 30)
    assert lease.expires_at == NOW + 90  # a new connection renews the 60 s it has to live
    assert _posted(hold, lease, hand) and lease.counts["pointer"] == 1
    assert hold.begin(lease, hand, 1, NOW + 45) and lease.expires_at == NOW + 105  # and so does each message
    assert not hold.begin(lease, hand, 1, NOW + 50) and lease.expires_at == NOW + 105  # but not one sent again
    assert not _posted(hold, lease, _Hand())  # a hand the lease never took
    for call in (lambda: hold.attach("phone-b", lease.hold_id, _Hand(), lambda: None, NOW + 31),
                 lambda: hold.end("phone-b", lease.hold_id, NOW + 31, "drop")):  # fmt: skip
        with pytest.raises(HoldRefused) as refused:
            call()
        assert refused.value.status == 403
    assert hand.let_gos == 0
    hold.end("phone-a", lease.hold_id, NOW + 32, "drop")
    assert lease.ended == "drop" and hand.let_gos == 1 and hold.agent_may_send_input
    assert not _posted(hold, lease, hand)  # the end is a fence


def test_a_scope_without_a_class_posts_none_of_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dotagent.desktop.remote_hold.hold_clock", lambda: NOW)
    hold = _hold()
    _enabled(hold)
    typing_only = Scope("main", frozenset({"keyboard"}), 900)
    challenge = hold.challenge("phone-a", typing_only, NOW)
    signature = f"sig:phone-a:{challenge.message('phone-a').decode()}"
    lease = hold.start("phone-a", challenge.hold_id, typing_only, signature, READY, NOW)
    assert not _posted(hold, lease, _handed(hold, lease))


def test_a_new_connection_takes_the_place_of_the_broken_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dotagent.desktop.remote_hold.hold_clock", lambda: NOW)
    hold = _hold()
    _enabled(hold)
    lease = _started(hold)
    first = _handed(hold, lease)
    second = _handed(hold, lease)
    assert first.let_gos == 1 and not _posted(hold, lease, first) and _posted(hold, lease, second)
    hold.detach(lease, first)  # the broken one is noticed late, and takes nothing from the newer
    assert second.let_gos == 0 and _posted(hold, lease, second)
    hold.detach(lease, second)
    assert second.let_gos == 1 and hold.lease is lease  # the hold itself lives on for its minute
    assert not _posted(hold, lease, second)


def test_ttl_renewal_never_passes_the_scopes_end_and_expiry_lets_go_once(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [NOW]
    monkeypatch.setattr("dotagent.desktop.remote_hold.hold_clock", lambda: clock[0])
    hold = _hold()
    _enabled(hold)
    lease = _started(hold)
    hand = _handed(hold, lease)
    for step in range(1, 16):
        clock[0] = NOW + step * 59
        hold.heartbeat("phone-a", lease.hold_id, clock[0])
        assert _posted(hold, lease, hand)
    assert lease.expires_at == NOW + 900
    with pytest.raises(HoldRefused):
        hold.heartbeat("phone-a", lease.hold_id, NOW + 900)
    assert lease.ended == "expiry" and hand.let_gos == 1


def test_a_phone_that_does_nothing_gives_the_mac_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 4027: the open picture keeps the connection, but only a press, a scroll or a key counts as use."""
    clock = [NOW]
    monkeypatch.setattr("dotagent.desktop.remote_hold.hold_clock", lambda: clock[0])
    hold = _hold()
    _enabled(hold)
    lease = _started(hold)
    hand = _handed(hold, lease)
    clock[0] = NOW + 50
    hold.heartbeat("phone-a", lease.hold_id, clock[0])
    assert _posted(hold, lease, hand)
    while clock[0] < NOW + 50 + IDLE_S - 50:
        clock[0] += 50
        hold.heartbeat("phone-a", lease.hold_id, clock[0])
        assert _posted(hold, lease, hand, acts=False)  # a pointer that only moves
    clock[0] = NOW + 50 + IDLE_S
    assert not hold.holds(lease)
    assert lease.ended == "idle" and hand.let_gos == 1 and hold.agent_may_send_input


@pytest.mark.parametrize(
    ("facts", "said"),
    [
        (TargetFacts("locked", "Finder", None, False), "the screen is locked"),
        (TargetFacts("ready", "loginwindow", None, False), "the login window is frontmost"),
        (TargetFacts("ready", "SecurityAgent", None, False), "the login window is frontmost"),
        # What stands on a usable screen is judged for each event, by what that event would reach (item 4027).
        (TargetFacts("ready", "SecurityAgent", None, True), None),
        (TargetFacts("ready", "Finder", None, True), None),
        (TargetFacts("ready", "Dot", "dev.dot.desktop", False), None),
        (TargetFacts("ready", "1Password", "com.1password.1password", False), None),
    ],
)
def test_only_a_mac_that_cannot_be_used_refuses_a_start(facts: TargetFacts, said: str | None) -> None:
    assert refused_reason(facts) == said


def test_a_locked_start_is_409() -> None:
    hold = _hold()
    _enabled(hold)
    challenge = hold.challenge("phone-a", SCOPE, NOW)
    locked = TargetFacts("locked", "loginwindow", None, False)
    signature = f"sig:phone-a:{challenge.message('phone-a').decode()}"
    with pytest.raises(HoldRefused) as refused:
        hold.start("phone-a", challenge.hold_id, SCOPE, signature, locked, NOW)
    assert refused.value.status == 409 and hold.lease is None


def test_only_the_phones_own_signature_may_wake_the_display() -> None:
    """Item 4027: the look at the signature spends nothing, so the take that follows still counts."""
    hold = _hold()
    _enabled(hold)
    challenge = hold.challenge("phone-a", SCOPE, NOW)
    signature = f"sig:phone-a:{challenge.message('phone-a').decode()}"
    assert not hold.signed("phone-a", challenge.hold_id, SCOPE, "forged", NOW)
    assert not hold.signed("phone-b", challenge.hold_id, SCOPE, signature, NOW)
    assert not hold.signed("phone-a", challenge.hold_id, SCOPE, signature, NOW + 61)
    assert hold.signed("phone-a", challenge.hold_id, SCOPE, signature, NOW)
    assert hold.start("phone-a", challenge.hold_id, SCOPE, signature, READY, NOW) is hold.lease
    assert not hold.signed("phone-a", challenge.hold_id, SCOPE, signature, NOW)


def test_disable_unpair_physical_input_and_what_the_hand_found_end_the_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dotagent.desktop.remote_hold.hold_clock", lambda: NOW)
    for end in ("disable", "unpair", "physical", "locked"):
        hold = _hold()
        _enabled(hold)
        lease = _started(hold)
        hand = _handed(hold, lease)
        if end == "physical":
            hold.physical_input(replace(lease))  # a watch of an earlier lease ends nothing
            assert hold.lease is lease
            hold.physical_input(lease)
        elif end == "locked":
            hold.end_lease(replace(lease), "locked")
            assert hold.lease is lease
            hold.end_lease(lease, "locked")
        else:
            getattr(hold, end)("phone-a")
        assert hold.lease is None and hand.let_gos == 1 and not _posted(hold, lease, hand)
        if end in ("disable", "unpair"):
            with pytest.raises(HoldRefused):
                hold.challenge("phone-a", SCOPE, NOW)
