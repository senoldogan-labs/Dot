"""Pure helpers extracted from ``dotagent.agent.gate.RunGate._authorize_decision`` (item 3386)."""

from dotagent.agent.gate import (
    _asks_send,
    _decision_route,
    _initiative_send_parking,
    _take_noted_yes,
    _waives_up_front,
)
from dotagent.agent.parking import Parking
from dotagent.policy.types import ActionInfo, Decision

_SEND: ActionInfo = ActionInfo(
    tool="mail_send",
    kind="message",
    risk="high",
    summary="Send reply to owner@example.invalid",
    target="owner@example.invalid",
    flags=("external_send", "message_send"),
)
_READ: ActionInfo = ActionInfo(
    tool="read_file",
    kind="read",
    risk="safe",
    summary="Read notes.txt",
    target="notes.txt",
    flags=(),
)
_PARKING: Parking = Parking(thread_id="thr-1", campaign_id=None, schedule_id=None, keep_s=3600.0)


def test_waives_up_front_and_decision_route_keep_denials_allows_and_owners_held() -> None:
    allow = Decision(verdict="allow", source="preset", reason="allowed", rule_id=None)
    ask = Decision(verdict="ask", source="preset", reason="asks", rule_id=None)
    handoff = Decision(verdict="handoff", source="guard", reason="credentials", rule_id=None)
    deny = Decision(verdict="deny", source="mode", reason="research run", rule_id=None)
    assert not _waives_up_front(allow, "yolo", False)
    assert not _waives_up_front(deny, "yolo", False)
    assert _waives_up_front(ask, "yolo", False)
    assert _waives_up_front(handoff, "yolo", False)
    assert not _waives_up_front(ask, "yolo", True)
    assert not _waives_up_front(handoff, "yolo", True)
    assert not _waives_up_front(ask, "auto", False)
    assert _decision_route(ask, "yolo", False) == "waived"
    assert _decision_route(ask, "yolo", True) == "user"
    assert _decision_route(ask, "auto", False) == "reviewer"
    assert _decision_route(ask, "auto", True) == "user"
    assert _decision_route(handoff, "auto", False) == "user"


def test_take_noted_yes_consumes_only_the_exact_serialized_action() -> None:
    held: frozenset[str] = frozenset({_SEND.model_dump_json(), _READ.model_dump_json()})
    other = _SEND.model_copy(update={"summary": "Send reply to bob@example.invalid"})
    assert _take_noted_yes(other, held) == (False, held)
    matched, remaining = _take_noted_yes(_SEND, held)
    assert matched and remaining == frozenset({_READ.model_dump_json()})
    assert _take_noted_yes(_SEND, remaining) == (False, remaining)


def test_asks_send_and_initiative_send_parking_require_every_guard_condition() -> None:
    initiative = Decision(verdict="ask", source="initiative", reason="initiative send", rule_id=None)
    handoff = Decision(verdict="handoff", source="initiative", reason="handoff", rule_id=None)
    preset = Decision(verdict="ask", source="preset", reason="preset", rule_id=None)
    assert _asks_send(_SEND, initiative)
    assert not _asks_send(_SEND, handoff)
    assert not _asks_send(_READ, initiative)
    kept = _initiative_send_parking(initiative, True, _PARKING, owner_there=False, owner_answers_sends=False)
    assert kept == _PARKING
    assert _initiative_send_parking(initiative, False, _PARKING, owner_there=False, owner_answers_sends=False) is None
    assert _initiative_send_parking(preset, True, _PARKING, owner_there=False, owner_answers_sends=False) is None
    assert _initiative_send_parking(initiative, True, None, owner_there=False, owner_answers_sends=False) is None
    assert _initiative_send_parking(initiative, True, _PARKING, owner_there=True, owner_answers_sends=False) is None
    assert _initiative_send_parking(initiative, True, _PARKING, owner_there=False, owner_answers_sends=True) is None
