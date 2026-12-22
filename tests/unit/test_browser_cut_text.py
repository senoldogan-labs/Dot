"""The end of a text that was cut short in a page goes with the part of a held value it may hold (item 3841)."""

import pytest

from dotagent.browser.driver import CUT_MARGIN_CHARS, cut_masked
from dotagent.vault.masking import longest_form, masked

_WORD: str = "correct-horse"
# A value that holds the short one over and over: each mask in the start left of it is longer than what it hides.
_NESTED: str = f"{_WORD}/" * 2000


@pytest.mark.parametrize("left", [1, 9000, len(_NESTED) - 1])
@pytest.mark.parametrize("closing", ["", '"]}'])
def test_no_part_of_a_value_is_left_where_a_text_was_cut(left: int, closing: str) -> None:
    held: tuple[str, ...] = (_WORD, _NESTED)
    text: str = "a" * 200_000 + _NESTED[:left] + closing
    kept: str = cut_masked(text, lambda part: masked(part, held), longest_form(held), 1_000_000)
    assert set(kept) == {"a"}


def test_a_cut_text_with_nothing_held_loses_the_margin_and_keeps_the_bound() -> None:
    text: str = "a" * 100_000
    assert len(cut_masked(text, str, longest_form(()), 1_000_000)) == 100_000 - CUT_MARGIN_CHARS
    assert len(cut_masked(text, str, longest_form(()), 50_000)) == 50_000
