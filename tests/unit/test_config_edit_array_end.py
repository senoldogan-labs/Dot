"""Unit tests for the pure array-scanning helpers of :mod:`dotagent.config_edit` (item 3362)."""

from dotagent.config_edit import _array_end, _array_line, _string_end


def test_string_end_respects_double_quote_escapes_literal_single_quotes_and_unclosed_lines() -> None:
    assert _string_end('"a\\"b\\\\]" rest', 0) == 9
    assert _string_end("'a\\\\' rest", 0) == 5
    assert _string_end('"unclosed', 0) == 9
    assert _string_end('"trailing\\', 0) == 10


def test_array_line_tracks_nested_brackets_and_skips_escaped_quotes_and_comments() -> None:
    assert _array_line('reach = [["a\\"]"], # ] in comment', 8, 0) == (1, None)
    assert _array_line('  ["b"] ]  # tail', 0, 1) == (0, 9)
    assert _array_end(['x = [["a\\"]"],', '  ["b"]] # tail'], 0, 4) == (1, 8)
