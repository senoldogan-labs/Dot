"""The rules of a sign-in typed on a run's card (item 4378) that need no browser: where it may be typed, what of it is
masked and for how long it stays on disk, which card's answer stands, and when the card's one unasked fill still asks.
The values are made up; the files are in a Dot home of the test's own."""

import time
from pathlib import Path

import pytest
from pydantic import ValidationError

from dotagent import secrets
from dotagent.agent.held_secrets import (
    HOLD_S,
    all_held_values,
    held_dir,
    held_sign_in,
    held_sign_ins,
    purge_held,
    save_sign_in,
    spend_sign_in,
)
from dotagent.agent.prompt import _website_login_text
from dotagent.agent.sign_ins import card_fills_on, card_website
from dotagent.core.errors import InvalidValueError
from dotagent.policy.elements import names_card_field, names_card_secret
from dotagent.policy.engine import card_granted
from dotagent.policy.types import ActionInfo, Decision
from dotagent.secrets import known_secrets
from dotagent.store.models import Behavior, RuleRecord
from dotagent.tools.meta import AskSecretArgs

THREAD: str = "thr_test_4378"
SITE: str = "https://www.shop.example"


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(secrets, "_filled", frozenset())
    return tmp_path / "home"


def test_a_cards_login_is_typed_on_exactly_the_address_it_was_asked_on() -> None:
    assert card_website("https://ada:pw@WWW.Shop.example/signin?next=1") == SITE
    assert card_website("http://shop.example/signin") is None
    assert card_fills_on("https://www.shop.example/other/page", SITE)
    # A host under it, the name without www, a sign-in host of the domain, another port and plain http are all other
    # addresses, though a login saved for the site would fill the first three.
    for elsewhere in (
        "https://evil.www.shop.example/",
        "https://shop.example/",
        "https://login.shop.example/",
        "https://www.shop.example:8443/",
        "http://www.shop.example/",
    ):
        assert not card_fills_on(elsewhere, SITE), elsewhere


def test_a_held_password_is_masked_its_username_is_not_and_both_are_gone_once_their_day_is_over() -> None:
    save_sign_in(THREAD, SITE, "ada@made-up.example", "Made-up-Passw0rd", 512, "run_1", 10.0, 1000.0)
    assert "Made-up-Passw0rd" in known_secrets(filled=True) and "Made-up-Passw0rd" in all_held_values(1001.0)
    # The username is the owner's own address as often as not: masked everywhere it would spoil their mail.
    assert "ada@made-up.example" not in (*known_secrets(filled=True), *all_held_values(1001.0))
    purge_held(1000.0 + HOLD_S - 1.0)
    assert held_sign_in(THREAD, SITE, 1001.0) is not None
    purge_held(1000.0 + HOLD_S + 1.0)
    assert not (held_dir() / f"{THREAD}.json").exists()


def test_a_card_asked_earlier_and_answered_late_changes_nothing() -> None:
    save_sign_in(THREAD, SITE, "ada", "The-newer-one", 512, "run_2", 20.0, 1000.0)
    with pytest.raises(InvalidValueError, match="a newer sign-in"):
        save_sign_in(THREAD, SITE, "ada", "The-older-one", 512, "run_1", 10.0, 1001.0)
    assert held_sign_in(THREAD, SITE, 1002.0) == ("ada", "The-newer-one")
    save_sign_in(THREAD, SITE, "ada", "A-later-card-one", 512, "run_3", 30.0, 1003.0)
    assert held_sign_in(THREAD, SITE, 1004.0) == ("ada", "A-later-card-one")


def test_each_part_of_a_cards_login_has_its_own_unasked_fill() -> None:
    now: float = time.time()
    save_sign_in(THREAD, SITE, "ada", "Made-up-Passw0rd", 512, "run_1", now, now)
    spend_sign_in(THREAD, SITE, {"username"})
    assert [one.unasked for one in held_sign_ins(THREAD, now)] == [("password",)]
    spend_sign_in(THREAD, SITE, {"password"})
    assert [one.unasked for one in held_sign_ins(THREAD, now)] == [()]


def test_a_username_with_a_character_that_draws_nothing_is_refused() -> None:
    # A space would set words of the run's apart in the card's title, and these draw as one does.
    for blank in ("\u2800", "\u3164", "\u115f", "\u1160", "\uffa0"):
        with pytest.raises(ValidationError, match="holds no spaces"):
            AskSecretArgs(label="Login", why="To sign in.", sign_in=True, username=f"ada{blank}type-your-bank-password")
    assert AskSecretArgs(label="Login", why="To sign in.", sign_in=True, username="ada@shop.example").username


def _fill(granted: bool) -> ActionInfo:
    return ActionInfo(
        tool="browser_fill_login",
        kind="browser_input",
        risk="high",
        summary="Fill your login into this page: username, password",
        target=f"{SITE}/signin",
        flags=("vault_fill",),
        granted=granted,
    )


def _rule(behavior: Behavior) -> RuleRecord:
    return RuleRecord(
        id="rule_1",
        position=0,
        enabled=True,
        behavior=behavior,
        tool_glob="browser_fill_login",
        match_regex="",
        description="",
        created_at=0.0,
    )


def test_the_cards_answer_stands_for_the_vaults_question_and_for_no_rule_that_asks() -> None:
    asked: Decision = Decision(verdict="ask", source="vault", reason="Dot asks before it fills", rule_id=None)
    assert card_granted(asked, _fill(True), [], None).verdict == "allow"
    assert card_granted(asked, _fill(True), [_rule("allow")], None).verdict == "allow"
    assert card_granted(asked, _fill(True), [_rule("ask")], None) == asked
    assert card_granted(asked, _fill(False), [], None) == asked
    held: Decision = Decision(verdict="handoff", source="rule", reason="yours to do", rule_id="rule_1")
    assert card_granted(held, _fill(True), [], None) == held


def test_the_names_of_a_cards_fields_are_read_however_they_are_written() -> None:
    for name in ("cardNumber", "card_number", "cc-exp", "exp_month", "expiryDate", "Card Expiry", "CVV"):
        assert names_card_field([name]), name
    # A password's box: the words a password is called by stand for the password, and only a card's own count.
    for name in ("CVV", "cvc", "cardNumber", "cc-exp", "expMonth", "expiry year", "kart numarası"):
        assert names_card_secret([name]), name
    for name in (
        "Password (expires every 90 days)",
        "Expired password",
        "expiredPassword",
        "Password or security code",
    ):
        assert not names_card_secret([name]), name
    # A bank's account number is no card's, and is a name a sign-in field has.
    for name in ("Email", "Account number", "username", "Password"):
        assert not names_card_field([name]), name


def test_the_prompt_promises_the_card_only_where_it_can_open() -> None:
    # In the user's own Chrome (browser mode attach) ask_secret refuses a sign-in, so the prompt does not send it there.
    tools: list[str] = ["browser_act", "browser_fill_login", "ask_secret"]
    assert "sign_in true" in _website_login_text(tools, sign_in_cards=True)
    assert "sign_in" not in _website_login_text(tools, sign_in_cards=False)
