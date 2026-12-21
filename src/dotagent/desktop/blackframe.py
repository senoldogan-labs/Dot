"""Whether a captured frame is black, and why the screen may show nothing (item 3779). Pure, so it is unit-tested on
Linux; ``live.py`` feeds it the luma plane of real frames. The capture is ``420v``: limited-range luma, black is 16.
Black is every pixel's luma at most 20: a dark scene, a flat dark theme or a cursor on black has some pixel over it.
Every row is read whole, so the smallest lit thing counts; a 1920x1080 plane takes about 1 ms (``bytes.translate``
runs in C). One black frame says nothing (a fade), so a notice needs ``SUSTAINED``."""

from typing import Literal

type BlackReason = Literal["locked", "display_asleep", "screensaver", "permission", "hidden", "black_unknown"]

SUSTAINED: int = 3
_DARK: int = 20
_UP_TO_DARK: bytes = bytes(range(_DARK + 1))  # the luma values a black pixel may have


def is_black(luma: bytes | memoryview, width: int, height: int, stride: int) -> bool:
    """Whether the luma plane (``width`` x ``height``, rows ``stride`` bytes apart) is a black picture: no pixel of
    it over ``_DARK``. The padding past ``width`` in each row is not picture and is not read."""
    if width <= 0 or height <= 0 or stride < width or len(luma) < stride * (height - 1) + width:
        return False
    view: memoryview = memoryview(luma)
    for y in range(height):
        row: int = y * stride
        # Deleting every dark value leaves the lit pixels of the row; any at all is a picture.
        if bytes(view[row : row + width]).translate(None, _UP_TO_DARK):
            return False
    return True


class BlackWatch:
    """Sustained black, told once: True only on the sample that crosses into it (again after a real frame cleared
    it). ``blank()`` is a frame the capture marked no-picture: sustained at once."""

    def __init__(self) -> None:
        self._black_in_a_row: int = 0
        self.told: bool = False

    def see(self, black: bool) -> bool:
        if not black:
            self._black_in_a_row = 0
            self.told = False
            return False
        self._black_in_a_row += 1
        if self._black_in_a_row >= SUSTAINED and not self.told:
            self.told = True
            return True
        return False

    def blank(self) -> bool:
        self._black_in_a_row = SUSTAINED
        told, self.told = self.told, True
        return not told


def reason_of(state: str, permitted: bool) -> BlackReason:
    """Why a black picture is black, from the screen's state and a fresh preflight; ready and permitted is unknown."""
    if not permitted:
        return "permission"
    if state in ("locked", "display_asleep", "screensaver"):
        return state  # type: ignore[return-value]  # the three states are BlackReasons of the same names
    return "black_unknown"
