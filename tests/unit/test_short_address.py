"""An address in a browser result (item 4455): a signed sign-in's thousands of characters stood in every one. Its long
values are left out and told, what a run goes by stays, and what is left opens nothing."""

from pathlib import Path

import pytest

from dotagent.browser.render import render_cut_view, render_find, render_links, render_text_view
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.browser.types import FindResult, TextView, first_matches
from dotagent.config import load_default_config
from dotagent.core.errors import BrowserError, ToolInputError
from dotagent.core.text import short_address
from dotagent.tools.browser import checked_url

_MOST: int = 1000


@pytest.mark.parametrize(
    ("address", "shown"),
    [
        (
            f"https://sso.example/in/saml?SAMLRequest={'fZJN' * 600}&RelayState=inbox&Signature={'q9%2Bw' * 68}",
            "https://sso.example/in/saml?SAMLRequest=[shortened: 2400 characters]&RelayState=inbox"
            "&Signature=[shortened: 408 characters]",
        ),
        # What a site puts behind the hash, and a value with no name, whose own padding is no name's end.
        (
            f"https://app.example/#id_token={'eyJh' * 200}&state=7",
            "https://app.example/#id_token=[shortened: 800 characters]&state=7",
        ),
        (f"https://a.example/?{'QUJD' * 90}==", "https://a.example/?[shortened: 360 characters]=="),
        # The longest value that stays whole, and one more character.
        (f"https://a.example/f?tfs={'C' * 200}&hl=fi", f"https://a.example/f?tfs={'C' * 200}&hl=fi"),
        (f"https://a.example/f?tfs={'C' * 201}", "https://a.example/f?tfs=[shortened: 201 characters]"),
    ],
)
def test_long_values_are_told_by_their_length_and_the_rest_stays(address: str, shown: str) -> None:
    assert short_address(address, _MOST) == shown


def test_an_address_of_many_parts_ends_after_a_whole_one() -> None:
    """A part of a value would pass every mask that looks for the whole of it."""
    many: str = "https://a.example/list?" + "&".join(f"key{n}=secret-value-{n}" for n in range(100))
    shown: str = short_address(many, 120)
    kept, _, told = shown.partition("[")
    assert many.startswith(kept) and kept.endswith("=") and told == f"shortened: {len(many)} characters]"
    long_path: str = f"https://a.example/verify/{'x' * 3000}"
    assert short_address(long_path, 300) == "https://a.example/verify/[shortened: 3025 characters]"


def test_a_shortened_address_is_not_opened() -> None:
    config = load_default_config()
    whole: str = f"https://a.example/letter?signed={'k' * 300}"
    assert checked_url(whole, config) == whole
    with pytest.raises(ToolInputError, match="browser_links"):
        checked_url(short_address(whole, _MOST), config)


def test_every_result_heads_with_the_short_address_but_the_one_that_has_the_whole() -> None:
    address: str = f"https://a.example/inbox?SAMLResponse={'Zk1T' * 500}&page=2"
    found: FindResult = first_matches(address, ("e1 one", "e2 two"), 2, False)
    text: TextView = TextView(url=address, text="words", offset=0, total_chars=5)
    for shown in (render_find(found, "n"), render_text_view(text, (), "n"), render_cut_view(text, 3, "less", "n")):
        assert "SAMLResponse=[shortened: 2000 characters]&page=2" in shown and "Zk1TZk1T" not in shown
    assert address in render_links(found, "n")


def test_an_error_names_the_short_address(tmp_path: Path) -> None:
    config = load_default_config()
    browser: BrowserSession = BrowserSession(config.browser, config.server, tmp_path, tmp_path, no_runs_at_work)
    error: BrowserError = BrowserError(
        "navigation failed", {"target": f"https://a.example/in?ticket={'k' * 900}", "attempts": "2"}
    )
    browser.mask_held("chat", error)
    assert error.context == {"target": "https://a.example/in?ticket=[shortened: 900 characters]", "attempts": "2"}
