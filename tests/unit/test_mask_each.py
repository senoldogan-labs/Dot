"""Values held back under more than one mask are masked in one pass (item 3842)."""

import pytest

from dotagent.core.secret_forms import mask_each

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
