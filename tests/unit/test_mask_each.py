"""Values held back under more than one mask are masked in one pass (item 3842)."""

import pytest

from dotagent.core.secret_forms import mask_each, mask_values

_PIN: str = "12"
_COOKIE: str = "abc12xyz-session-token-999"


def _masked(text: str, first: tuple[str, ...], second: tuple[str, ...]) -> str:
    return mask_each(text, ((first, "[vault]"), (second, "[hidden]")), 2)


@pytest.mark.parametrize("written", [_COOKIE, f"%22{_COOKIE}%22", "YWJjMTJ4eXotc2Vzc2lvbi10b2tlbi05OTk="])
def test_a_value_inside_a_longer_one_does_not_break_it(written: str) -> None:
    for first, second, mask in (((_PIN,), (_COOKIE,), "[hidden]"), ((_COOKIE,), (_PIN,), "[vault]")):
        shown: str = _masked(f"before {written} after", first, second)
        assert shown.replace("%22", "") == f"before {mask} after"


def test_values_that_overlap_are_masked_as_one_under_the_longest() -> None:
    assert _masked("<abcdefgh>", ("abcd",), ("cdefgh",)) == "<[hidden]>"
    assert _masked("<aaaaa>", ("aa",), ()) == "<[vault]>"


def test_values_apart_keep_their_own_masks_and_the_text_between_them() -> None:
    assert _masked(f"{_PIN} and {_COOKIE}, {_PIN}.", (_PIN,), (_COOKIE,)) == "[vault] and [hidden], [vault]."
    assert _masked(f"{_PIN}{_PIN}", (_PIN,), ()) == "[vault][vault]"
    assert _masked("nothing here", (_PIN,), (_COOKIE,)) == "nothing here"


_MARKED: str = "pa=ss/wörd'9+şifre"


@pytest.mark.parametrize(
    "written",
    [
        "pa%3Dss%2fw%C3%b6rd%279%2B%c5%9Fifre",
        "pa=ss/w\\u00F6rd'9+\\u015Fifre",
        "pa&#x3D;ss&#x2F;wörd&#39;9&#43;şifre",
        "pa&#61;ss/w&#246;rd&apos;9+&#351;ifre",
        "&#112;a=ss/w\\u00F6rd'9+\\u015Fifre",
        "&#112;a%3dss%2Fw%C3%b6rd%279%2B%c5%9Fifre",
        "pa&#37;3dss%2fw%C3%b6rd%279%2B%c5%9Fifre",
        "pa&#61;ss%2Fw%C3%B6rd%279%2B%C5%9Fifre",
        "pa&#61;ss\\u002fw\\u00f6rd\\u00279\\u002B\\u015Fifre",
        "p%61=ss/w&ouml;rd'9+\\u015f%69fre",
        "".join(f"%{byte:02x}" for byte in _MARKED.encode()),
        "".join(f"\\u{ord(character):04X}" for character in _MARKED),
        "".join(f"&#{ord(character)};" for character in _MARKED),
        "".join(f"&#x{ord(character):X};" for character in _MARKED),
    ],
)
def test_a_value_written_in_mixed_escapes_is_masked_whole(written: str) -> None:
    text: str = f"a &amp; b &#33; {written} &lt;c&gt; %C5%9f"
    assert mask_values(text, (_MARKED,), "***", 3) == "a &amp; b &#33; *** &lt;c&gt; %C5%9f"


def test_a_value_with_blanks_quotes_and_signs_of_an_escape_is_found_in_mixed_escapes() -> None:
    held: str = 'a "b" %41&amp;c=ö'
    for written in (
        held,
        "a+%22b%22+%2541%26amp%3bc%3d%c3%b6",
        'a \\"b\\" %41&amp;c=\\u00F6',
        "a &quot;b&quot; %2541&amp;amp;c&#61;%C3%B6",
    ):
        assert mask_values(f"<{written}>", (held,), "***", 3) == "<***>", written


def test_a_text_without_the_value_is_left_as_it_was_written() -> None:
    for text in ("100%25 &#33; &nbsp; &copy; &#0; &#9999999; &", "%c5%9F \\u00F6 &amp;"):
        assert mask_values(text, (_MARKED,), "***", 3) == text


def test_the_mask_is_the_longest_values_though_a_run_of_shorter_ones_is_longer() -> None:
    assert _masked("<aaaaaab>", ("aa",), ("aaab",)) == "<[hidden]>"


def test_a_value_that_stands_inside_its_own_mask_does_not_grow_the_text_for_good() -> None:
    assert mask_values("vault", ("vault",), "[filled from your vault]", 2) == "[filled from your vault]"
    assert mask_values("a ** b", ("**",), "***", 1) == "a *** b"


def test_a_mask_that_makes_a_later_value_with_the_text_beside_it_masks_that_value_too() -> None:
    assert mask_values("keysuffix", ("***suffix", "key"), "***", 3) == "***"
