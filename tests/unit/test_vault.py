"""The owner's 1Password (item 493): which pages a login is filled on, what the browser tools' results mask (a value as
typed, as an address writes it and inside a JSON string), and what
the policy makes of a fill: asked in every mode but yolo whatever the rules say, a rule's hand-off alone stricter, and
answered by the owner, not the review model; the shell never runs 1Password's command line."""

import asyncio
import time
from pathlib import Path

import pytest
from playwright.async_api import Error as PlaywrightError

from dotagent.browser.pages import Tab, ThreadTabs
from dotagent.browser.session import BrowserSession, no_runs_at_work, sending_document, sending_tab
from dotagent.browser.types import HeldValue
from dotagent.config import load_config, load_default_config
from dotagent.core.errors import BrowserError, ForbiddenUrlError
from dotagent.policy.engine import decide, route_for
from dotagent.policy.shell import assess_shell
from dotagent.policy.types import ActionInfo, Decision, Flag
from dotagent.store.models import Behavior, RuleRecord
from dotagent.vault.hosts import SameOrigin, elsewhere_advice, fills_on, same_site, website_hosts
from dotagent.vault.masking import MASK, in_address, mask_error, masked


@pytest.mark.parametrize(
    ("url", "websites", "fills"),
    [
        ("https://github.com/login", ("https://github.com",), True),
        ("https://gist.github.com/auth", ("github.com",), True),
        ("https://www.github.com/login", ("https://github.com/login",), True),
        ("https://github.com.evil.example/login", ("https://github.com",), False),
        ("https://evilgithub.com/login", ("https://github.com",), False),
        ("http://github.com/login", ("https://github.com",), False),
        ("http://127.0.0.1:8000/login", ("http://127.0.0.1:8000/login",), True),
        ("http://127.0.0.1:9000/login", ("http://127.0.0.1:8000/login",), False),
        ("http://localhost:3000/", ("http://localhost",), False),
        ("https://github.com:8443/login", ("https://github.com",), False),
        ("https://example.com:8443/a", ("example.com:8443",), True),
        ("https://example.com/login", ("http://example.com",), True),
        ("https://example.com/login", ("https://example.com:port",), False),
        ("https://example.com", ("com",), False),
        ("about:blank", ("https://github.com",), False),
        ("https://github.com", (), False),
        # A website saved in Unicode is the page Chrome is on in its ASCII form (item 786).
        ("https://xn--bcher-kva.de/login", ("https://bücher.de",), True),
        ("https://xn--bcher-kva.de/login", ("https://bucher.de",), False),
        # IDNA 2003 maps ß to ss: straße.de is never read as strasse.de, another site, and matches no page instead.
        ("https://strasse.de/login", ("https://straße.de",), False),
        ("https://xn--strae-oqa.de/login", ("https://straße.de",), False),
        # Another host of the login's domain by the Public Suffix List (item 2318): Apple signs App Store Connect in on
        # idmsa.apple.com. Two sites of a domain anyone may have a name under (GitHub Pages, Heroku) are two domains.
        ("https://idmsa.apple.com/appleauth", ("https://appstoreconnect.apple.com",), True),
        ("https://accounts.google.com/signin", ("mail.google.com",), True),
        ("https://login.example.co.uk/", ("mail.example.co.uk",), True),
        ("https://shop.example.co.uk/login", ("mail.example.co.uk",), False),
        # Only a sign-in host of the domain: the list misses domains that host anyone's pages (the security review of
        # item 2318), and a blog, a tenant or a Google Site is not where the provider signs in.
        ("https://evil.wordpress.com/", ("login.wordpress.com",), False),
        ("https://evil.zendesk.com/", ("support.zendesk.com",), False),
        ("https://sites.google.com/view/x", ("accounts.google.com",), False),
        ("https://developer.apple.com/account", ("appstoreconnect.apple.com",), False),
        ("https://login.evil.my.salesforce.com/", ("login.salesforce.com",), False),
        ("https://login.evil.wordpress.com/", ("login.wordpress.com",), False),
        ("https://other.co.uk/login", ("example.co.uk",), False),
        ("https://bob.github.io/login", ("https://alice.github.io",), False),
        # Item 3465: a website that is itself a public suffix names no site of its own, so a host under it is
        # somebody else's site and never fills; a host under a real site still does.
        ("https://alice.github.io/login", ("github.io",), False),
        ("https://example.co.uk/login", ("co.uk",), False),
        ("https://login.alice.github.io/", ("alice.github.io",), True),
        ("https://evil.herokuapp.com/", ("myapp.herokuapp.com",), False),
        ("https://github.io/", ("alice.github.io",), False),
        ("http://idmsa.apple.com/", ("appstoreconnect.apple.com",), False),
        ("https://idmsa.apple.com:8443/", ("appstoreconnect.apple.com",), False),
        ("https://10.0.0.2/", ("10.0.0.1",), False),
        # A wildcard rule (*.ck) and its exception (!www.ck).
        ("https://a.b.ck/", ("c.b.ck",), False),
        ("https://login.www.ck/", ("y.www.ck",), True),
    ],
)
def test_a_login_is_filled_on_its_own_sites_alone(url: str, websites: tuple[str, ...], fills: bool) -> None:
    assert fills_on(url, websites) == fills


def test_the_hosts_of_a_login_are_named_once_without_www() -> None:
    assert website_hosts(("https://www.GitHub.com/login", "github.com", "https://gist.github.com")) == (
        "github.com",
        "gist.github.com",
    )


def test_the_values_filled_are_masked_the_longest_first_and_a_short_one_too() -> None:
    """A value of two characters is the page's as a password is (item 2194): masking it may hide an ordinary word of the
    same spelling, which is the only cost of holding it back."""
    text: str = "user ada@example.com pass S3cret and S3cret-Passw0rd code 482913 at 12"
    assert masked(text, ["S3cret", "S3cret-Passw0rd", "482913", "12"]) == (
        f"user ada@example.com pass {MASK} and {MASK} code {MASK} at {MASK}"
    )


def test_a_short_pin_is_masked_as_a_password_is() -> None:
    """A three-digit PIN was left in clear in every result of the browser tools before item 2194."""
    assert masked("pin 123", ["123"]) == f"pin {MASK}"
    assert masked("the code is 123456", ["123456"]) == f"the code is {MASK}"


def _fill() -> ActionInfo:
    return ActionInfo(
        tool="browser_fill_login",
        kind="browser_input",
        risk="high",
        summary="Fill your login GitHub from 1Password into this page: password",
        target="https://github.com/login",
        flags=("vault_fill",),
    )


def _rule(behavior: Behavior) -> RuleRecord:
    return RuleRecord(
        id="rule-1",
        position=1,
        enabled=True,
        behavior=behavior,
        tool_glob="browser_fill_login",
        match_regex=".*",
        description="logins",
        created_at=0.0,
    )


def test_a_fill_is_asked_whatever_the_rules_say_and_answered_by_the_owner() -> None:
    asked = decide(_fill(), "task", False, "aggressive", [], None)
    assert (asked.verdict, asked.source) == ("ask", "vault")
    allowed = decide(_fill(), "task", False, "aggressive", [_rule("allow")], None)
    assert (allowed.verdict, allowed.source) == ("ask", "vault")
    handed = decide(_fill(), "task", False, "aggressive", [_rule("handoff")], None)
    assert handed.verdict == "handoff"
    assert route_for(asked, "auto") == "user"
    assert route_for(asked, "ask") == "user"
    assert route_for(asked, "yolo") == "waived"


def test_an_owners_rule_fits_a_step_as_it_was_written_and_the_decision_is_recorded_as_the_step_is_shown() -> None:
    """The browser tools give the gate a step with the values a login filled masked, for every record that shows it, and
    the step as written for the policy. A rule that fits a word and not a mask (`a long value in an address`) must fit
    the password's step as it fits a guess's, or what it asks tells a run whether its guess is right; what the decision
    says and records (its reason) is of the masked step."""
    rule: RuleRecord = RuleRecord(
        id="rule-9",
        position=1,
        enabled=True,
        behavior="ask",
        tool_glob="browser_open",
        match_regex=r"[?&]\w+=\S{12,}",
        description="ask before an address with a long value in its query",
        created_at=0.0,
    )

    def written(word: str, *flags: Flag) -> ActionInfo:
        address: str = f"https://shop.test/probe?c={word}"
        return ActionInfo(
            tool="browser_open",
            kind="browser_navigate",
            risk="low",
            summary=f"Open {address}",
            target=address,
            flags=flags,
        )

    password, guess = written("Summer2024!xyz"), written("Summer2025!xyz")
    shown: ActionInfo = password.model_copy(
        update={
            "summary": password.summary.replace("Summer2024!xyz", MASK),
            "target": password.target.replace("Summer2024!xyz", MASK),
        }
    )
    # Matched against what is shown, the rule fits the guess and misses the password: the decisions differ.
    assert decide(guess, "task", False, "aggressive", [rule], None).source == "rule"
    assert decide(shown, "task", False, "aggressive", [rule], None).source == "preset"
    # Matched against what was written, they are one decision.
    right: Decision = decide(shown, "task", False, "aggressive", [rule], None, password)
    wrong: Decision = decide(guess, "task", False, "aggressive", [rule], None, guess)
    assert (right.verdict, right.source, right.rule_id) == (wrong.verdict, wrong.source, wrong.rule_id)
    assert (right.verdict, right.source, right.rule_id) == ("ask", "rule", "rule-9")
    # What the decision says is of the step as it is shown: a hand-off quotes the summary, and it is the masked one.
    handed: Decision = decide(
        shown.model_copy(update={"flags": ("credential",)}),
        "task",
        False,
        "aggressive",
        [rule],
        None,
        written("Summer2024!xyz", "credential"),
    )
    assert handed.verdict == "handoff" and MASK in handed.reason and "Summer2024" not in handed.reason


@pytest.mark.macos
def test_the_shell_never_runs_1passwords_command_line() -> None:
    home: Path = Path.home()
    for command in ("op read op://Shared/GitHub/password", "/opt/homebrew/bin/op item list", "sh -c 'op vault list'"):
        assert "secret_access" in assess_shell(command, home, home, (), ()).flags, command


def test_a_value_is_masked_with_the_word_it_is_given_and_an_error_names_it_in_every_place_it_says_it() -> None:
    """The cookies a script ran with are hidden as the password manager's values are, under their own word (item 533):
    in the text of an error, in its context and in the address a refused one names."""
    assert masked("session=tok/en+value==12345", ["tok/en+value==12345"], "[hidden]") == "session=[hidden]"
    refused: ForbiddenUrlError = ForbiddenUrlError(
        "the address may not be opened", "http://localhost:1/?c=tok%2Fen%2Bvalue%3D%3D12345", "blocked", "document"
    )
    mask_error(refused, ((["tok/en+value==12345"], "[hidden]"),))
    assert "tok" not in refused.message and refused.url == "http://localhost:1/?c=[hidden]"
    assert refused.context["url"] == "http://localhost:1/?c=[hidden]" and "12345" not in str(refused)
    plain: BrowserError = BrowserError("it said tok/en+value==12345", {"nested": {"list": ["tok/en+value==12345"]}})
    mask_error(plain, ((["tok/en+value==12345"], MASK),))
    assert str(plain) == f'it said {MASK} | context={{"nested": {{"list": ["{MASK}"]}}}}'


def _session(tmp_path: Path) -> BrowserSession:
    """A session that starts nothing: Chrome is launched when a tool first needs it."""
    settings: Path = tmp_path / "config.toml"
    settings.write_text("[browser]\nheadless = true\n", encoding="utf-8")
    return BrowserSession(
        load_config(settings).browser,
        load_default_config().server,
        tmp_path / "p",
        tmp_path / "d",
        no_runs_at_work,
    )


def test_what_a_chat_holds_back_is_taken_out_of_every_text_error_and_address_the_session_gives(tmp_path: Path) -> None:
    """One place masks the password manager's values and the cookies a script ran with (items 493 and 533), under their
    own words: a result, an error, the address a log line or a refusal names, and what a judge reads."""
    session: BrowserSession = _session(tmp_path)
    session._vault_values["chat"] = {"S3cret-Passw0rd": float("inf")}
    session._cookie_values["chat"] = {"abcdef0123456789"}
    assert session.holds_back("chat") and not session.holds_back("other")
    assert session.held_back("chat", "pass S3cret-Passw0rd, session abcdef0123456789") == (
        f"pass {MASK}, session [hidden]"
    )
    assert session.held_back("other", "session abcdef0123456789") == "session abcdef0123456789"
    error: BrowserError = BrowserError("saw abcdef0123456789", {"url": "https://x.test/?c=abcdef0123456789"})
    session.mask_held("chat", error)
    assert str(error) == 'saw [hidden] | context={"url": "https://x.test/?c=[hidden]"}'
    # The log names an address without the cookies of any chat.
    assert session._shown("https://x.test/?c=abcdef0123456789") == "https://x.test/?c=[hidden]"


def test_a_filled_value_inside_a_cookie_leaves_no_part_of_the_cookie(tmp_path: Path) -> None:
    """A short code the owner's vault filled may stand inside a session cookie by chance (item 3842)."""
    session: BrowserSession = _session(tmp_path)
    cookie: str = "abc12xyz-session-token-999"
    session._vault_values["chat"] = {"12": float("inf")}
    session._cookie_values["chat"] = {cookie}
    assert session.held_back("chat", f"code 12, session {cookie}") == f"code {MASK}, session [hidden]"
    error: BrowserError = BrowserError(f"saw {cookie}", {"url": f"https://x.test/?c={cookie}"})
    session.mask_held("chat", error)
    assert str(error) == 'saw [hidden] | context={"url": "https://x.test/?c=[hidden]"}'
    assert session._words_of(f"https://x.test/?c={cookie}", ("12",), (cookie,)) == "https://x.test/?c=[hidden]"
    kept: str = session._held_back_cut("chat", "a" * 200_000 + cookie[:20], 1_000_000)
    assert set(kept) == {"a"}


def test_a_filled_value_inside_another_secret_leaves_no_part_of_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The secrets Dot holds are masked in every tool's result after the browser's own pass, which would find no more
    of one that a short filled code had broken (item 3850)."""
    key: str = "key_live_abc12xyzDEF34567890"
    monkeypatch.setattr("dotagent.browser.session.known_secrets", lambda *, filled: (key, "12", "1234567"))
    session: BrowserSession = _session(tmp_path)
    session._vault_values["chat"] = {"12": float("inf")}
    assert session.held_back("chat", f"code 12, key {key}") == f"code {MASK}, key ***"
    error: BrowserError = BrowserError(f"saw {key}", {})
    session.mask_held("chat", error)
    assert error.message == "saw ***"


def test_a_batch_of_lines_reads_the_secrets_dot_holds_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3988: the secrets Dot holds are read once for a batch of lines, and once for a cut text, not once a line;
    what is masked, and with what, is unchanged."""
    key: str = "key_live_abc12xyzDEF34567890"
    reads: list[bool] = []

    def known(*, filled: bool) -> tuple[str, ...]:
        reads.append(filled)
        return (key,)

    monkeypatch.setattr("dotagent.browser.session.known_secrets", known)
    session: BrowserSession = _session(tmp_path)
    held = session._held("chat")
    lines: list[str] = [session.held_back("chat", f"line {n} key {key}", held=held) for n in range(5)]
    assert lines == [f"line {n} key ***" for n in range(5)]
    assert reads == [True]
    cut: str = session._held_back_cut("chat", f"key {key} " + "a" * 20_000, 1_000)
    assert cut.startswith("key *** ") and key not in cut
    assert reads == [True, True]


def test_a_value_is_masked_as_an_address_and_a_json_string_write_it_too() -> None:
    value: str = 'S3cret Passw0rd!"'
    text: str = 'at /home?pass=S3cret+Passw0rd%21%22 and /x/S3cret%20Passw0rd%21%22 and {"v": "S3cret Passw0rd!\\""}'
    assert masked(text, [value]) == f'at /home?pass={MASK} and /x/{MASK} and {{"v": "{MASK}"}}'
    # A browser writes a form's field with "*" kept and "~" encoded; a script's encodeURIComponent keeps both.
    starred: str = "S3cret*Pass~w0rd!"
    assert (
        masked("/home?pass=S3cret*Pass%7Ew0rd%21 /s?q=S3cret*Pass~w0rd!", [starred]) == f"/home?pass={MASK} /s?q={MASK}"
    )


@pytest.mark.parametrize(
    ("address", "carries"),
    [
        ("https://example.com/login?p=P%E4sswort1", True),
        ("https://example.com/login?p=P%C3%A4sswort1", True),
        ("https://example.com/x?p=pa%s%20word", True),
        ("https://example.com/x?p=pa%25s+word", True),
        ("https://example.com/x?p=pa%2525s%2520word", True),
        ("https://example.com/x?p=482913", True),
        ("https://example.com/x?p=%2561%2562%2563%2564", True),
        ("https://example.com/x?p=48291", False),
    ],
)
def test_an_address_carries_a_value_however_its_escapes_write_it(address: str, carries: bool) -> None:
    assert in_address(address, ["Pässwort1", "pa%s word", "482913", "abcd"]) == carries


def test_a_value_of_one_character_is_left_in_the_text_and_in_the_masks() -> None:
    """Masking one character would rewrite that letter wherever it stands, the masks' own words too (item 2194)."""
    assert masked("a pin of 12 and a", ["a", "12"]) == f"a pin of {MASK} and a"
    assert not in_address("https://shop.example/a/report", ["a"])


@pytest.mark.parametrize(
    ("address", "carries"),
    [
        ("https://shop.example/pin?code=123", True),
        ("https://shop.example/123/next", True),
        ("https://shop.example/x?code=%31%32%33", True),
        ("https://shop.example/static/app.123f9a.js", False),
        ("https://shop.example/cart?page=1234", False),
    ],
)
def test_a_short_value_is_carried_only_as_a_whole_part_of_an_address(address: str, carries: bool) -> None:
    """A three-digit PIN refuses a request that sends it, and not every request whose address holds its digits inside
    a longer word (item 2194)."""
    assert in_address(address, ["123"]) == carries


def test_an_address_that_carries_a_value_is_named_by_its_host_its_scheme_or_alone(tmp_path: Path) -> None:
    live: tuple[str, ...] = ("secret-value",)
    assert BrowserSession._named("https://example.com/x?p=secret-value", live) == (
        "https://example.com/[an address that carries a filled value]"
    )
    assert BrowserSession._named("https://secret-value.example/x", live) == (
        "https://[a host that carries a filled value]"
    )
    assert BrowserSession._named("http://[secret-value/x", live) == "[an address that carries a filled value]"
    assert _session(tmp_path)._words_of("https://example.com/x", live, ()) == "https://example.com/x"


class _Shown:
    """A frame as a request names it: the address it shows now, the frame it lies in and the page it belongs to."""

    def __init__(self, url: str, parent: "_Shown | None" = None, page: object | None = None) -> None:
        self.url: str = url
        self.parent_frame: _Shown | None = parent
        self.page: object | None = page


class _Sent:
    """A request, whose frame is the browser's to name: a service worker's has none, and nor has the first request of a
    popup (Playwright raises for both)."""

    def __init__(self, frame: _Shown | None) -> None:
        self._frame: _Shown | None = frame

    @property
    def frame(self) -> _Shown:
        if self._frame is None:
            raise PlaywrightError("Frame for this navigation request is not available")
        return self._frame


def test_the_document_that_sent_a_request_is_the_one_its_frame_shows_and_none_for_a_request_of_no_frame() -> None:
    shop: _Shown = _Shown("https://shop.test/pay")
    assert sending_document(_Sent(shop)) == "https://shop.test/pay"  # type: ignore[arg-type]
    assert sending_document(_Sent(_Shown("about:blank", shop))) == "https://shop.test/pay"  # type: ignore[arg-type]
    assert sending_document(_Sent(_Shown("about:blank"))) is None  # type: ignore[arg-type]
    assert sending_document(_Sent(None)) is None  # type: ignore[arg-type]


def test_the_page_a_request_comes_from_is_the_page_of_its_frame_and_none_for_a_request_of_no_frame() -> None:
    tab: object = object()
    assert sending_tab(_Sent(_Shown("https://shop.test/pay", page=tab))) is tab  # type: ignore[arg-type]
    assert sending_tab(_Sent(_Shown("about:blank", _Shown("https://shop.test/pay", page=tab), tab))) is tab  # type: ignore[arg-type]
    assert sending_tab(_Sent(None)) is None  # type: ignore[arg-type]


def test_what_no_request_may_carry_is_looked_for_in_the_tab_and_the_origin_the_value_was_typed_into(
    tmp_path: Path,
) -> None:
    """A page that tried addresses and saw which were refused would learn a weak password: it is the run's own script
    (``browser_eval``) in a tab where none ran when the value was typed, of another chat or of this one after it closed
    the tab, even when its origin is the login's. So only the tab the value was typed into, where no script of a run
    runs, is held to it, and there only the documents of its origin. A request that no document or no tab can be named
    for is not either, and every request is under the rules of the URLs whoever sent it."""
    session: BrowserSession = _session(tmp_path)
    forever: float = float("inf")
    shop: SameOrigin | None = SameOrigin.of("https://shop.test/signin")
    github: SameOrigin | None = SameOrigin.of("https://github.com/login")
    assert shop is not None and github is not None
    filled: object = object()  # the tab the values were typed into
    elsewhere: object = object()  # a tab of the same chat, or of another, that nothing was typed into
    session._kept_out[filled] = {  # type: ignore[index]
        HeldValue("Summer2024!", shop): forever,
        HeldValue("Wint3r-Passw0rd", github): forever,
        HeldValue("482913", shop): time.monotonic() - 1,
    }

    def judged(address: str, sender: str | None, tab: object | None = filled, navigation: bool = False) -> bool:
        page = object() if navigation else None
        return session._judge(address, navigation, "document" if navigation else "fetch", page, sender, tab).allowed  # type: ignore[arg-type]

    signin: str = "https://shop.test/signin"
    assert not judged("https://x.test/p?w=Summer2024%21", signin)
    assert not judged("https://x.test/p?w=Summer2024%21", "https://shop.test/other?id=1")
    assert not judged("https://x.test/p?w=Wint3r-Passw0rd", "https://github.com/settings")
    for sender in (
        "https://evil.test/a",
        "https://shop.test:8443/pay",
        "http://shop.test/pay",
        "https://sub.shop.test/pay",
        "about:blank",
        "data:text/html,x",
        "chrome-error://chromewebdata/",
        None,
    ):
        assert judged("https://x.test/p?w=Summer2024%21", sender), sender
        assert judged("https://x.test/p?w=Wint3r-Passw0rd", sender), sender
    # Each value is the business of the documents of its own origin.
    assert judged("https://x.test/p?w=Summer2024%21", "https://github.com/settings")
    assert judged("https://x.test/p?w=Wint3r-Passw0rd", signin)
    # A value whose minutes are over is kept out of no address.
    assert judged("https://x.test/p?c=482913", signin)
    # The same documents of the same origins, in any tab the values were not typed into, are held to nothing: the
    # request that carries the password goes out, and so does one that carries a word of its shape.
    for sender in (signin, "https://shop.test/other?id=1", "https://github.com/settings"):
        for tab in (elsewhere, None):
            assert judged("https://x.test/p?w=Summer2024%21", sender, tab), (sender, tab)
            assert judged("https://x.test/p?w=Wint3r-Passw0rd", sender, tab), (sender, tab)
    # The rules on addresses hold for every sender: Dot's own port is no one's to reach.
    own: str = f"http://127.0.0.1:{session._server.port}/x"
    assert not judged(own, None) and not judged(own, "https://evil.test/a") and not judged(own, signin, elsewhere)
    # Dot's words for an address name it without the value of any origin or tab: they are read by no page.
    session._vault_secrets["Summer2024!"] = forever
    assert (
        session._shown("https://x.test/p?w=Summer2024%21") == "https://x.test/[an address that carries a filled value]"
    )


def test_a_filled_value_is_let_go_of_after_its_time_unless_a_tab_it_was_typed_into_is_open(tmp_path: Path) -> None:
    """Item 3829: the session forgets a value when the masks of the process do, a password's name in Dot's words with
    it. A page that is still open may show it, however long it stands."""
    session: BrowserSession = _session(tmp_path)
    over, later = time.monotonic() - 1, time.monotonic() + 60
    tab: Tab = Tab(page=object(), vault_held=True)  # type: ignore[arg-type]
    session._threads["open"] = ThreadTabs(tabs=[Tab(page=object()), tab])  # type: ignore[arg-type]
    session._threads["other tab"] = ThreadTabs(tabs=[Tab(page=object())])  # type: ignore[arg-type]
    session._vault_values = {
        "open": {"Open-Passw0rd": over},
        "other tab": {"Old-Passw0rd": over, "New-Passw0rd": later},
        "released": {"Gone-Passw0rd": over},
    }
    session._vault_secrets = dict.fromkeys(
        ("Open-Passw0rd", "Old-Passw0rd", "New-Passw0rd", "Gone-Passw0rd"), float("inf")
    )
    session._let_go_of_values()
    assert session._vault_values == {"open": {"Open-Passw0rd": over}, "other tab": {"New-Passw0rd": later}}
    assert session._vault_secrets.keys() == {"Open-Passw0rd", "New-Passw0rd"}
    assert session.held_back("open", "it shows Open-Passw0rd") == f"it shows {MASK}"
    assert not session.holds_back("released")
    # The tab closed, its values go too.
    session._threads["open"].tabs.remove(tab)
    session._let_go_of_values()
    assert not session.holds_back("open") and session._vault_secrets.keys() == {"New-Passw0rd"}


def test_the_words_a_run_reads_of_a_refused_address_are_made_from_the_values_of_its_own_chat(tmp_path: Path) -> None:
    """The refusal of an address the run's page was sent to names it by its host alone when it carries a password: made
    from every chat's, the words tell a run in a chat that filled nothing whether a word of its own is the password of
    another chat. The log, which no run reads, is made from all of them."""
    session: BrowserSession = _session(tmp_path)
    forever: float = float("inf")
    first, second, stranger = object(), object(), object()
    session._threads["thr_1"] = ThreadTabs(tabs=[Tab(page=first)])  # type: ignore[arg-type]
    session._threads["thr_2"] = ThreadTabs(tabs=[Tab(page=second)])  # type: ignore[arg-type]
    session._vault_values = {"thr_1": {"Summer2024!": forever, "482913": forever}, "thr_2": {"Winter1990!": forever}}
    session._cookie_values = {"thr_1": {"cookie-of-the-first"}}
    session._vault_secrets = {"Summer2024!": forever, "Winter1990!": forever, "482913": time.monotonic() - 1}
    held: str = "http://127.0.0.1:8765/x?c=Summer2024%21"
    named: str = "http://127.0.0.1/[an address that carries a filled value]"
    assert session._shown_to(first, held) == named  # type: ignore[arg-type]
    assert session._shown_to(second, held) == held  # type: ignore[arg-type]
    assert session._shown_to(stranger, held) == held  # type: ignore[arg-type]
    assert session._shown(held) == named
    assert session._shown("http://127.0.0.1:8765/x?c=Winter1990%21") == named
    assert session._shown_to(second, "http://127.0.0.1:8765/x?c=Winter1990%21") == named  # type: ignore[arg-type]
    # The cookies a chat's scripts ran with are its own to see hidden, and a code whose minutes are over is no secret.
    cookie: str = "http://shop.test/p?s=cookie-of-the-first"
    assert session._shown_to(first, cookie) == "http://shop.test/p?s=[hidden]"  # type: ignore[arg-type]
    assert session._shown_to(second, cookie) == cookie  # type: ignore[arg-type]
    assert session._shown_to(first, "http://shop.test/p?c=482913") == "http://shop.test/p?c=482913"  # type: ignore[arg-type]


def test_a_navigation_of_a_tabs_main_frame_is_the_runs_own_and_is_judged_by_no_value_filled(tmp_path: Path) -> None:
    """The run opens an address, clicks a link, types into the form a page then sends: a refusal by a value of its
    navigation would tell it whether a guess is the password (22 calls from a list of 1,640 words found one). What it
    asks for is judged by the rules on addresses alone; the fetches and the frames of a page are judged by the value."""
    session: BrowserSession = _session(tmp_path)
    shop: SameOrigin | None = SameOrigin.of("https://shop.test/signin")
    assert shop is not None
    filled: object = object()
    session._kept_out[filled] = {HeldValue("Summer2024!", shop): float("inf")}  # type: ignore[index]
    signin: str = "https://shop.test/signin"
    address: str = "https://shop.test/search?q=Winter1990;Summer2024!;Autumn1999"
    # A navigation of the main frame, from the page the password was typed into: the run's own.
    assert session._judge(address, True, "document", object(), signin, filled).allowed  # type: ignore[arg-type]
    assert session._judge(address, True, "document", object(), None, filled).allowed  # type: ignore[arg-type]
    # The same address as a fetch or a frame of that page is refused, the page's own doing.
    assert not session._judge(address, False, "fetch", None, signin, filled).allowed  # type: ignore[arg-type]
    assert not session._judge(address, True, "document", None, signin, filled).allowed, "a frame of the page"  # type: ignore[arg-type]
    # The rules on addresses still judge it.
    own: str = f"http://127.0.0.1:{session._server.port}/x"
    assert not session._judge(own, True, "document", object(), signin, filled).allowed  # type: ignore[arg-type]


async def test_the_session_files_of_the_profile_a_login_was_filled_in_are_cleared_from_that_profile_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Chrome keeps the body of a form it sent by POST in the session files of its profile. That a login was filled is a
    fact of the profile: a switch to another profile, made while the Chrome of the first had not yet exited, cleaned the
    other and never the first."""
    session: BrowserSession = _session(tmp_path)
    first, second = tmp_path / "first", tmp_path / "second"
    cleared: list[Path] = []
    running: set[Path] = {first}  # whose Chrome has not exited
    monkeypatch.setattr("dotagent.browser.session.clear_session_files", cleared.append)
    monkeypatch.setattr(
        "dotagent.browser.session.profile_holder_pid", lambda profile: 4242 if profile in running else None
    )
    monkeypatch.setattr("dotagent.browser.session._CHROME_EXIT_WAIT_S", 0.2)
    monkeypatch.setattr("dotagent.browser.session._CHROME_EXIT_POLL_S", 0.01)
    session._profile = first
    session._filled_profiles.add(first)
    await session._clear_session_files()  # Chrome still holds the profile: its files wait for its next start
    assert cleared == [] and session._filled_profiles == {first}
    session._profile = second  # a switch of profile
    await session._clear_session_files()  # nothing was filled in the second profile: nothing is cleared
    assert cleared == [] and session._filled_profiles == {first}
    running.clear()
    session._profile = first  # back to the first, whose Chrome has exited
    await session._clear_session_files()
    assert cleared == [first] and session._filled_profiles == set()


def test_what_was_kept_out_of_addresses_goes_with_the_tab_it_was_typed_into(tmp_path: Path) -> None:
    """A tab that closes, or a browser that is let go of, takes its values with it: the next tab at the same origin,
    which may run a script of the run's, is held to none."""
    session: BrowserSession = _session(tmp_path)
    shop: SameOrigin | None = SameOrigin.of("https://shop.test/signin")
    assert shop is not None

    class _Page:
        pass

    class _Tab:
        def __init__(self) -> None:
            self.page: _Page = _Page()
            self.target_id: str = ""
            self.born: set[str] = set()
            self.born_changed: asyncio.Event = asyncio.Event()

    tab, other = _Tab(), _Tab()
    for each in (tab, other):
        session._kept_out[each.page] = {HeldValue("Summer2024!", shop): float("inf")}  # type: ignore[index]
    session._on_page_closed(tab, tab.page)  # type: ignore[arg-type]
    assert tab.page not in session._kept_out and other.page in session._kept_out
    session._forget_tabs()
    assert session._kept_out == {}


async def test_connect_without_the_1password_app_says_so_and_that_the_vault_keeps_the_logins(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Item 791: op alone, as Homebrew installs it, signs in to no account; Connect said to turn on a setting of an app
    the Mac does not have. Without the app it says the app is missing; with it, the setting as before."""
    from dotagent.vault import onepassword

    client = onepassword.OnePassword(tmp_path / "op")

    async def no_accounts(args: tuple[str, ...], token: str | None, timeout_s: float) -> str:
        return "[]"

    monkeypatch.setattr(client, "_op", no_accounts)
    monkeypatch.setattr(onepassword, "_APP_PLACES", (tmp_path / "1Password.app",))
    with pytest.raises(onepassword.VaultError, match="app is not installed on this Mac") as missing:
        await client.connect()
    assert "Settings › Vault" in missing.value.message
    await asyncio.to_thread((tmp_path / "1Password.app").mkdir)
    with pytest.raises(onepassword.VaultError, match="Integrate with 1Password CLI"):
        await client.connect()


def test_a_login_refused_on_another_page_sends_the_run_to_its_own_site_and_proposes_no_wider_one() -> None:
    """Item 1208: a site that signs in on another domain (the Azure portal on login.microsoftonline.com) is not filled
    on; the run is sent to the login's own site, and told to tell the owner, never which site to widen it to. Apple's
    sign-in host is of the login's own domain and fills (item 2318)."""
    websites: tuple[str, ...] = ("https://appstoreconnect.apple.com/login?x=1",)
    assert fills_on("https://account.apple.com/sign-in", websites)
    portal: tuple[str, ...] = ("https://portal.azure.com/signin?x=1",)
    assert not fills_on("https://login.microsoftonline.com/common", portal)
    azure: str = elsewhere_advice("https://login.microsoftonline.com/common", portal, "Dot's vault")
    assert "browser_open https://portal.azure.com and" in azure
    assert "sends you back to login.microsoftonline.com" in azure and "tell the owner" in azure
    # What the owner does once, by where the login is kept (item 1958): the run that met another sign-in told them
    # nothing they could act on.
    assert "add a login for that host in Settings › Vault, with the same user name and password" in azure
    assert "signs in on login.microsoftonline.com" in azure
    assert "microsoftonline.com (" not in azure and "should be" not in azure
    bank: str = elsewhere_advice("https://mybank-signin.co.uk/login", ("mybank.co.uk",), "1Password")
    assert "add that host to the item's websites in 1Password" in bank
    assert "co.uk " not in bank.replace("mybank-signin.co.uk", "").replace("mybank.co.uk", "")
    plain: str = elsewhere_advice("http://appstoreconnect.apple.com/login", websites, "Dot's vault")
    assert plain.startswith("This page is on the login's own host but not over https")
    assert "browser_open http://localhost:3000 " in elsewhere_advice("about:blank", ("http://localhost:3000",), "x")
    assert "names no website" in elsewhere_advice("https://a.example", (), "Dot's vault")


def test_the_probe_chrome_sends_of_every_page_is_refused_without_a_line_in_the_log_and_any_other_refusal_has_one(
    tmp_path: Path,
) -> None:
    """``chrome-extension://invalid/`` was 57% of two days of the log (24,600 lines), and the seven days it keeps were
    two: it is refused all the same, at the debug level, and a refusal of any other address stays a line."""
    from structlog.testing import capture_logs

    session: BrowserSession = _session(tmp_path)
    with capture_logs() as logs:
        probe = session._judge("chrome-extension://invalid/", False, "script", None, None, None)
        other = session._judge("file:///etc/passwd", True, "document", None, None, None)
    assert not probe.allowed and not other.allowed
    refused: dict[str, object] = {
        str(entry["url"]): entry["log_level"] for entry in logs if entry["event"] == "browser_request_refused"
    }
    assert refused.get("chrome-extension://invalid/") in (None, "debug")
    assert refused["file:///etc/passwd"] == "info"


@pytest.mark.parametrize(
    ("first", "second", "same"),
    [
        ("github.com", "https://github.com", True),
        ("GitHub.com", "https://www.github.com/login?x=1", True),
        ("https://github.com:443", "github.com", True),
        ("shop.example.localhost:8443", "https://shop.example.localhost:8443", True),
        ("HTTPS://SHOP.example.localhost:8443/a", "http://shop.example.localhost:8443", True),
        ("localhost", "http://localhost", True),
        ("shop.example.localhost:8443", "https://shop.example.localhost:8444", False),
        ("shop.example.localhost:8443", "https://shop.example.localhost", False),
        ("github.com", "https://gist.github.com", False),
        ("github.com", "https://github.org", False),
        ("not an address", "https://github.com", False),
        ("github.com:notaport", "https://github.com", False),
    ],
)
def test_two_websites_are_one_site_by_host_and_port_however_they_are_written(
    first: str, second: str, same: bool
) -> None:
    """Item 1294: the vault keeps the website as its owner typed it; a login is found by its site, not its spelling."""
    assert same_site(first, second) is same
    assert same_site(second, first) is same
