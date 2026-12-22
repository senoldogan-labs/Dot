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
        "".join(f"&#{ord(character)};" for character in _MARKED),
        "".join(f"&#x{ord(character):X};" for character in _MARKED),
    ],
)
def test_a_value_written_in_mixed_escapes_is_masked_whole(written: str) -> None:
    text: str = f"a &amp; b &#33; {written} &lt;c&gt; %C5%9f"
    assert mask_values(text, (_MARKED,), "***", 3) == "a &amp; b &#33; *** &lt;c&gt; %C5%9f"


def test_a_text_without_the_value_is_left_as_it_was_written() -> None:
    for text in ("100%25 &#33; &nbsp; &copy; &#0; &#9999999; &", "%c5%9F \\u00F6 &amp;"):
        assert mask_values(text, (_MARKED,), "***", 3) == text


def test_the_mask_is_the_longest_values_though_a_run_of_shorter_ones_is_longer() -> None:
    assert _masked("<aaaaaab>", ("aa",), ("aaab",)) == "<[hidden]>"
