"""Whether a captured frame is black, and why the screen may show nothing (item 3779). Pure, so it is unit-tested on
Linux; ``live.py`` feeds it the luma plane of real frames. The capture is ``420v``: limited-range luma, black is 16.
Black is at least 99% of sampled luma at most 20 and no sample over 32 — not a dark scene, whose menu bar or text is
far over 32 somewhere in the grid. One black frame says nothing (a fade), so a notice needs ``SUSTAINED``."""

from typing import Literal

type BlackReason = Literal["locked", "display_asleep", "screensaver", "permission", "hidden", "black_unknown"]

SUSTAINED: int = 3
_DARK: int = 20
_BRIGHTEST: int = 32
_SAMPLES_ACROSS: int = 64  # about a 64-wide grid whatever the frame's size: catches any real content, cheap


def is_black(luma: bytes | memoryview, width: int, height: int, stride: int) -> bool:
    """Whether the luma plane (``width`` x ``height``, rows ``stride`` bytes apart) is a black picture."""
    if width <= 0 or height <= 0 or stride < width or len(luma) < stride * (height - 1) + width:
        return False
    step_x: int = max(1, width // _SAMPLES_ACROSS)
    step_y: int = max(1, height // _SAMPLES_ACROSS)
    dark: int = 0
    total: int = 0
    for y in range(0, height, step_y):
        row: int = y * stride
        for x in range(0, width, step_x):
            value: int = luma[row + x]
            if value > _BRIGHTEST:
                return False
            total += 1
            dark += value <= _DARK
    return total > 0 and dark * 100 >= total * 99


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
