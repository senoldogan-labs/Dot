"""When a secret of Dot's vault may be on the owner's screen (item 621).

Dot Pair shows a saved password for a short while when the owner asks for it. A screenshot of the Mac that a run takes
(``desktop_screenshot``) already leaves out the windows of password managers; for as long as a secret may be on the
screen it leaves out Dot's own windows too.

Two things note it (:func:`note_shown`): the daemon, as it answers with the secret, and Dot Pair, again and again for as
long as its window shows it (item 3772, ``POST /api/vault/shown``). Each note covers :data:`COVERED_FOR_S` and nothing
takes one back: a window that is closed stops noting, and the mark lapses by itself. A daemon that starts marks the
screen too, as a window may have shown a value when the last one ended. The daemon holds its answer to a note for up to
:data:`NOTE_HELD_MOST_S`. A window whose note fails hides what it shows."""

import time

# How long after a note Dot's windows are left out of a screenshot of the Mac: well past the time between two notes. The
# longest the daemon holds the answer to a note is far under it.
COVERED_FOR_S: float = 30.0
NOTE_HELD_MOST_S: float = 3.0

_until: float = 0.0


def note_shown() -> None:
    """A secret may be on the owner's screen from now on, for :data:`COVERED_FOR_S`."""
    global _until
    _until = time.monotonic() + COVERED_FOR_S


def on_screen() -> bool:
    """Whether a secret of the vault may be on the owner's screen now."""
    return on_screen_since(time.monotonic())


def on_screen_since(started: float) -> bool:
    """Whether one may have been on it at any moment since ``started`` (of ``time.monotonic``): what a look or a capture
    asks once it has read the screen, as the mark may have come and lapsed meanwhile."""
    return started < _until
