"""A read that lists or shows only part of what there is says so (item 3718), and one that shows all reads as before."""

from dotagent.browser.extract import ExtractedRecords, render_records
from dotagent.browser.render import render_cut_view, render_find, render_links, render_text_view
from dotagent.browser.types import TextView, first_matches

_URL: str = "https://shop.example/list"
_NONCE: str = "0123456789abcdef"
_HITS: tuple[str, ...] = ("e1 one", "e2 two", "e3 three")


def test_a_listing_counts_every_match_and_says_when_older_entries_are_gone() -> None:
    all_found = first_matches(_URL, _HITS, 3, False)
    assert render_find(all_found, _NONCE).splitlines()[0] == "3 matching elements (refs usable right away)"
    assert render_links(all_found, _NONCE).splitlines()[0] == "3 links (ref  text -> target; refs usable right away)"
    some = first_matches(_URL, _HITS, 2, False)
    assert render_find(some, _NONCE).splitlines()[0] == "2 of 3 matching elements (refs usable right away)"
    assert render_links(some, _NONCE).startswith("2 of 3 links (ref")
    assert "e3 three" not in render_links(some, _NONCE)
    dropped = first_matches(_URL, _HITS, 2, True)
    assert render_find(dropped, _NONCE).startswith("2 of at least 3 matching elements (older ones not kept) (refs")


def test_records_and_a_text_with_no_offset_say_what_is_shown_and_promise_no_next_part() -> None:
    assert render_records(_URL, ExtractedRecords(total=1, records=[{"a": "b"}])).startswith("1 record(s) from ")
    assert render_records(_URL, ExtractedRecords(total=137, records=[{"a": "b"}])).startswith(
        "1 of 137 record(s) from "
    )
    view: TextView = TextView(url=_URL, text="x" * 300, offset=0, total_chars=300)
    assert render_cut_view(view, 300, "ask for less", _NONCE) == render_text_view(view, (), _NONCE)
    cut: str = render_cut_view(view, 200, "ask for less", _NONCE)
    assert cut.startswith("Page text: characters 0–200 of 300 · the rest is cut and has no offset: ask for less\n")
    assert "next offset" not in cut and "x" * 200 in cut and "x" * 201 not in cut
