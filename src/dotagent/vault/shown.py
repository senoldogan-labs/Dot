"""When a secret of Dot's vault may be on the owner's screen (item 621).

Dot's own window shows a saved password or card number when the eye of Settings › Vault is pressed, and what the owner
types into a form there. A screenshot of the Mac that a run takes (``desktop_screenshot``) already leaves out the
windows of password managers; for as long as a secret may be on the screen it leaves out Dot's own windows too.

Two things note it (:func:`note_shown`): the daemon, as it answers the eye, and the page, for as long as a box of it
shows a value (item 3772, ``POST /api/vault/shown``). Each note covers :data:`COVERED_FOR_S` and nothing takes one back,
as another window may still show a value: a page that is closed, reloaded or cut off stops noting, and the mark lapses
by itself. A daemon that starts marks the screen too, as a page may have shown a value when the last one ended. The
daemon holds its answer to a note for up to :data:`NOTE_HELD_MOST_S` and the page sends the next one as
it arrives, so that the network paces the renewals and not a timer a browser slows down in a window that is out of view.
A page whose note fails hides what it shows. A browser that stops a page altogether without telling it stops the notes
too, and the mark lapses while the window may still hold the value."""

import time

# How long the page shows a secret the eye brought (``SHOWN_FOR_MS`` of ``static/js/vaultforms.js`` says the same), and
# how long after a note Dot's windows are left out of a screenshot of the Mac: the page's time and a margin for what a
# request and a timer take. The longest the daemon holds the answer to a page's note is far under it.
SHOWN_FOR_S: float = 20.0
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
