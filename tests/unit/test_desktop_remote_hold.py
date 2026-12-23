"""Item 3499 slice 1: the inert guard layer for live Mac control from the phone."""

import time
from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from dotagent.desktop.remote_hold import (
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
READY = TargetFacts("ready", "Finder", "com.apple.finder", False, False)


def _hold() -> RemoteHold:
    return RemoteHold(lambda phone, message, signature: signature == f"sig:{phone}:{message.decode()}")


def _enabled(hold: RemoteHold, phone: str = "phone-a") -> None:
    nonce, expires, message = hold.enable_challenge(phone, NOW)
    hold.enable(phone, nonce, expires, f"sig:{phone}:{message.decode()}", NOW)


def _started(hold: RemoteHold, phone: str = "phone-a", now: float = NOW):
    challenge: Challenge = hold.challenge(phone, SCOPE, now)
    return hold.start(phone, challenge.hold_id, SCOPE, f"sig:{phone}:{challenge.message(phone).decode()}", READY, now)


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
        Scope("main", SCOPE.input_classes, 901)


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
    hold.lease = Lease("phone-b", "hold-1", SCOPE, NOW - 10, NOW + 60)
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


def test_only_the_holding_phone_inputs_or_ends_and_receipts_are_inert() -> None:
    hold = _hold()
    _enabled(hold)
    _enabled(hold, "phone-b")
    lease = _started(hold)
    receipt = hold.record_input("phone-a", lease.hold_id, "pointer", 3, 7, ("mouse-left", "shift"), READY, NOW + 30)
    assert (receipt.action_class, receipt.count, receipt.frame_generation) == ("pointer", 3, 7)
    assert lease.expires_at == NOW + 90  # a batch renews the 60 s TTL
    with pytest.raises(HoldRefused) as refused:
        hold.record_input("phone-b", lease.hold_id, "pointer", 1, 8, (), READY, NOW + 31)
    assert refused.value.status == 403
    with pytest.raises(HoldRefused):
        hold.end("phone-b", lease.hold_id, NOW + 31, "drop")
    hold.end("phone-a", lease.hold_id, NOW + 32, "drop")
    releases = [r.pressed for r in lease.receipts if r.action_class == "release"]
    assert releases == ["shift", "mouse-left"]  # reverse order, only what this session pressed
    assert lease.ended == "drop" and hold.agent_may_send_input


def test_ttl_renewal_never_passes_the_hard_cap_and_expiry_releases_once() -> None:
    hold = _hold()
    _enabled(hold)
    lease = _started(hold)
    for step in range(1, 16):
        hold.heartbeat("phone-a", lease.hold_id, NOW + step * 59)
    assert lease.expires_at == NOW + 900
    hold.record_input("phone-a", lease.hold_id, "keyboard", 1, None, ("a",), READY, NOW + 899)
    with pytest.raises(HoldRefused):
        hold.heartbeat("phone-a", lease.hold_id, NOW + 900)
    assert lease.ended == "expiry"
    assert [r.pressed for r in lease.receipts if r.action_class == "release"] == ["a"]


@pytest.mark.parametrize(
    "facts",
    [
        TargetFacts("locked", "Finder", None, False, False),
        TargetFacts("ready", "loginwindow", None, False, False),
        TargetFacts("ready", "SecurityAgent", None, False, False),
        TargetFacts("ready", "Finder", None, True, False),
        TargetFacts("ready", "Finder", None, False, True),
        TargetFacts("ready", "Dot", "dev.dot.desktop", False, False),
        TargetFacts("ready", "1Password", "com.1password.1password", False, False),
    ],
)
def test_refused_targets(facts: TargetFacts) -> None:
    assert refused_reason(facts) is not None


def test_an_administrators_prompt_pauses_a_hold_and_the_login_window_ends_it() -> None:
    """Item 3825: SecurityAgent draws both; one of its windows seen as a prompt tells them apart."""
    hold = _hold()
    _enabled(hold)
    lease = _started(hold)
    prompt = TargetFacts("ready", "SecurityAgent", None, False, True)
    with pytest.raises(HoldRefused, match="system permission prompt"):
        hold.record_input("phone-a", lease.hold_id, "pointer", 1, 1, (), prompt, NOW + 1)
    assert lease.ended is None
    hold.record_input("phone-a", lease.hold_id, "pointer", 1, 1, (), READY, NOW + 2)
    login = TargetFacts("ready", "SecurityAgent", None, False, False)
    with pytest.raises(HoldRefused, match="login window"):
        hold.record_input("phone-a", lease.hold_id, "pointer", 1, 1, (), login, NOW + 3)
    assert lease.ended == "locked"


def test_locked_start_is_409_and_a_lock_during_a_hold_ends_it() -> None:
    hold = _hold()
    _enabled(hold)
    challenge = hold.challenge("phone-a", SCOPE, NOW)
    locked = TargetFacts("locked", "loginwindow", None, False, False)
    with pytest.raises(HoldRefused) as refused:
        hold.start(
            "phone-a", challenge.hold_id, SCOPE, f"sig:phone-a:{challenge.message('phone-a').decode()}", locked, NOW
        )
    assert refused.value.status == 409
    lease = _started(hold)
    with pytest.raises(HoldRefused):
        hold.record_input("phone-a", lease.hold_id, "pointer", 1, 1, (), locked, NOW + 1)
    assert lease.ended == "locked" and hold.lease is None


@pytest.mark.parametrize(
    "facts",
    [
        TargetFacts("ready", "loginwindow", None, False, False),
        TargetFacts("ready", "Finder", None, True, False),
    ],
)
def test_the_login_window_or_secure_input_during_a_hold_ends_it(facts: TargetFacts) -> None:
    hold = _hold()
    _enabled(hold)
    lease = _started(hold)
    hold.record_input("phone-a", lease.hold_id, "keyboard", 1, None, ("shift",), READY, NOW)
    with pytest.raises(HoldRefused):
        hold.record_input("phone-a", lease.hold_id, "keyboard", 1, None, (), facts, NOW + 1)
    assert lease.ended == "locked" and hold.lease is None
    assert [r.pressed for r in lease.receipts if r.action_class == "release"] == ["shift"]


def test_disable_unpair_and_physical_input_end_the_hold() -> None:
    for end in ("disable", "unpair", "physical"):
        hold = _hold()
        _enabled(hold)
        lease = _started(hold)
        hold.record_input("phone-a", lease.hold_id, "keyboard", 1, None, ("cmd",), READY, NOW)
        if end == "physical":
            hold.physical_input(replace(lease))  # a watch of an earlier lease ends nothing
            assert hold.lease is lease
            hold.physical_input(lease)
        else:
            getattr(hold, end)("phone-a")
        assert hold.lease is None
        assert [r.pressed for r in lease.receipts if r.action_class == "release"] == ["cmd"]
        if end != "physical":
            with pytest.raises(HoldRefused):
                hold.challenge("phone-a", SCOPE, NOW)
