"""The title a phone shows of what Dot tells on its own (``owner_told``, item 3930). An alert goes through Apple, which
reads its words, so it carries one of the fixed titles here and never a watcher's name or a line of Dot's: the words
themselves are in Dot. Each title is a key of the phone's string catalogue (``title-loc-key``), which says it in the
phone's language; ``tests/unit/test_phone_titles.py`` holds the two together."""

from typing import Final

from dotagent.notify.tellkinds import TellKind

# What a tell with no fixed title of its own is shown as.
TOLD_TITLE: Final = "Dot has a message for you"
# The kinds whose own title may hold words of the owner's: a watcher's name, a schedule's task.
_OF_KIND: dict[TellKind, str] = {
    "brief": "Your morning brief",
    "checkin": "Your evening check-in",
    "watcher": "A watcher has news for you",
}
# The titles of Dot's own words that say what happened, shown as they are.
_AS_SAID: frozenset[str] = frozenset(
    {
        "A connected app was changed from a phone",
        "A helper did not read your message",
        "A model cannot answer: payment needed",
        "A new device asks to approve payments",
        "A plugin's server waits for you",
        "A program could not be updated",
        "A schedule's task was not tried again",
        "A task makes no progress",
        "A work order needs you",
        "Agents are handing work to each other",
        "An AI service key was changed from a phone",
        "Dot let go of a thing",
        "Dot let go of a thing you said not to do",
        "Dot noticed a problem of its own",
        "Dot stopped a chain of its own work",
        "Dot updated a program",
        "Dot's restart is waiting",
        "Memory is on word search",
        "Owner instructions changed",
        "The plugin scout cannot read GitHub: renew the token",
        "The plugin scout's night failed",
        "Wrong sign-in codes were tried",
        "Your Mac is going to sleep",
        "Your Mac's disk is nearly full",
    }
)
# Titles that need the line below them to be read, or are written in one language.
_REWORDED: dict[str, str] = {
    "Dot did on its own": "Dot did something on its own",
    "Dot now comes to you": "Dot now comes to you",
    "Dot artık sana kendisi de gelecek": "Dot now comes to you",
    "Dot'un gece sağlık raporu": "Dot's nightly health report",
    "Görev devam edemedi": "A task could not go on",
    "Güncellemeden sonra Dot'ta sorun var": "Dot has a problem after its update",
    "Günlük kontrolde Dot'ta sorun var": "The daily check found a problem in Dot",
}
TOLD_TITLES: frozenset[str] = frozenset({TOLD_TITLE, *_OF_KIND.values(), *_AS_SAID, *_REWORDED.values()})
# What each fixed title is of, as Dot's code writes it: the test looks each up there.
TOLD_SOURCES: frozenset[str] = frozenset({*_AS_SAID, *_REWORDED})


def told_phone_title(title: str, kind: TellKind) -> str:
    """The fixed title a phone shows for a tell of ``kind`` with ``title``."""
    of_kind: str | None = _OF_KIND.get(kind)
    if of_kind is not None:
        return of_kind
    return title if title in _AS_SAID else _REWORDED.get(title, TOLD_TITLE)
