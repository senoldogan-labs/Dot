"""Pairing a phone (item 267): a code of eight characters of Crockford's base32, read back as a person types it, good
for ten minutes and once; wrong tries leave it good; a code typed in other letters matches nothing; a try's source is
the last forwarded hop."""

from dotagent.server.pairing import (
    ALPHABET,
    CODE_TRIES,
    CODE_TTL_S,
    PairingCode,
    Redeemed,
    new_code,
    redeem,
    shown_code,
    try_source,
    typed_code,
)

NOW: float = 1_000_000.0
GOOD: PairingCode = PairingCode(code="7KQ2M9XD", expires_at=NOW + CODE_TTL_S)


def test_a_code_is_eight_characters_of_the_alphabet_shown_in_two_groups() -> None:
    code: PairingCode = new_code(NOW)
    assert len(code.code) == 8 and set(code.code) <= set(ALPHABET)
    assert code.expires_at == NOW + CODE_TTL_S
    assert shown_code(code) == f"{code.code[:4]}-{code.code[4:]}"
    assert len({new_code(NOW).code for _ in range(50)}) == 50


def test_a_code_is_read_as_a_person_types_it() -> None:
    assert typed_code(" 7kq2-m9xd ") == "7KQ2M9XD"
    assert typed_code("o1l0-IOLO") == "01101010"


def test_a_code_matches_once_and_only_while_it_is_good() -> None:
    assert redeem(GOOD, "7kq2 m9xd", NOW) == Redeemed(matched=True, left=None)
    assert redeem(None, "7KQ2-M9XD", NOW) == Redeemed(matched=False, left=None)
    assert redeem(GOOD, "7KQ2-M9XD", NOW + CODE_TTL_S) == Redeemed(matched=False, left=None)


def test_wrong_tries_leave_the_code_good_until_it_is_used_or_expires() -> None:
    left: PairingCode | None = GOOD
    for _ in range(CODE_TRIES * 2):
        outcome: Redeemed = redeem(left, "AAAA-AAAA", NOW)
        assert outcome == Redeemed(matched=False, left=GOOD)
        left = outcome.left
    assert redeem(left, "7KQ2-M9XD", NOW) == Redeemed(matched=True, left=None)


def test_a_code_typed_in_other_letters_matches_nothing() -> None:
    assert redeem(GOOD, "7KQ2-M9XĐ", NOW) == Redeemed(matched=False, left=GOOD)
    assert redeem(GOOD, "çöğü-şıİ1", NOW) == Redeemed(matched=False, left=GOOD)


def test_a_try_comes_from_the_last_forwarded_hop_else_the_peer() -> None:
    # tailscale serve appends the tailnet client to whatever the client sent: only the last hop is the proxy's word.
    assert try_source("198.51.100.1, 100.101.102.103", "127.0.0.1") == "100.101.102.103"
    assert try_source(" 100.101.102.103 ", "127.0.0.1") == "100.101.102.103"
    assert try_source(None, "192.0.2.9") == try_source("", "192.0.2.9") == "192.0.2.9"
    assert try_source("198.51.100.1, ", "127.0.0.1") == try_source(None, None) == "unknown"
    assert try_source("x" * 100, None) == "x" * 64
