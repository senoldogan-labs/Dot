"""The guard's gate on a held phone's writes (items 2338, 2393, 2499): what a phone may still do while held."""

from dotagent.server.guard import held_phone_refusal


def test_a_held_phones_writes_are_refused_but_its_reads_and_the_take_back() -> None:
    """Item 2338, the owner's yes of 2026-12-01."""
    for method, path in (("POST", "/api/approvals/a1/decision"), ("PUT", "/api/policy/free"), ("DELETE", "/api/x")):
        refusal = held_phone_refusal(method, path, True)
        assert refusal is not None and refusal.status == 403
        assert held_phone_refusal(method, path, False) is None
    assert held_phone_refusal("GET", "/api/runs", True) is None
    assert held_phone_refusal("delete", "/api/phone/lease", True) is None
    # Item 2499: the take back alone, by its method and its whole path; an answer to a handover question is a write.
    for method, path in (
        ("POST", "/api/phone/lease/ask_1"),
        ("POST", "/api/phone/lease"),
        ("DELETE", "/api/phone/lease/ask_1"),
        ("POST", "/api/phone/leases"),
    ):
        assert held_phone_refusal(method, path, True) is not None, (method, path)


def test_a_held_phone_still_keeps_its_alert_tokens_and_answers_dots_asks_but_not_the_owners_choices() -> None:
    """Item 2393, the owner's yes of 2026-12-01: Dot Next's plumbing (its APNs and Live Activity tokens, the answer to
    an ask Dot put to the phone) goes on while a run holds the phone; its notification choices, a pairing and a payment
    key are the owner's and stay refused, as does any path past the plumbing's."""
    for method, path in (
        ("POST", "/api/phone/apns"),
        ("POST", "/api/phone/apns/activity"),
        ("DELETE", "/api/phone/apns/activity"),
        ("DELETE", "/api/phone/apns"),
        ("POST", "/api/phone/live-start-token"),
        ("DELETE", "/api/phone/live-start-token"),
        ("POST", "/api/phone/asks/ask_1a2b"),
    ):
        assert held_phone_refusal(method, path, True) is None, (method, path)
    for method, path in (
        ("PUT", "/api/phone/push-settings"),
        ("POST", "/api/phone/pairing"),
        ("POST", "/api/phone/payment-key"),
        ("POST", "/api/phone/asks/ask_1/../../approvals/a1/decision"),
        ("PUT", "/api/phone/apns"),
        ("POST", "/api/phone/apns/activity/x"),
    ):
        refusal = held_phone_refusal(method, path, True)
        assert refusal is not None and refusal.status == 403, (method, path)
