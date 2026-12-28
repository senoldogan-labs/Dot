"""What the page script of the owner's Safari answers (item 1959), as models: the page is untrusted, so its answer is
validated here before Dot reads a field of it."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

# The longest a name, the whole of a control's words, a value or an option the page gives is kept: past it, the rest is
# the page's to say again.
_NAME_CHARS: int = 200
_SAID_CHARS: int = 4000
_VALUE_CHARS: int = 2000


class _PageModel(BaseModel):
    """A part of the page's answer: extra keys a page could slip in are ignored, and nothing of it is changed."""

    model_config = ConfigDict(extra="ignore", frozen=True)


class Called(_PageModel):
    """What the page calls a control: its ``name``, both ends of a long one, and the whole of that (``said``); its
    label and what stands on it where the two say different things (``parts``); what the page's own code calls one that
    shows no word (``hint``). ``veiled``: a secret stands among the words and is not told. ``partly``: there are more
    words than the script reads."""

    name: str = Field(max_length=_NAME_CHARS)
    said: str | None = Field(default=None, max_length=_SAID_CHARS)
    parts: tuple[str, ...] = Field(default=(), max_length=2)
    hint: str | None = Field(default=None, max_length=_NAME_CHARS)
    veiled: bool = False
    partly: bool = False

    def words(self) -> tuple[str, ...]:
        """Every text the control is judged by, the whole of its words first."""
        return (self.said or self.name or self.hint or "", *self.parts)


class NearButton(Called):
    """A button beside a field, which Enter in the field may press, as the page names it. ``beyond``: it stands outside
    the field's form, which has buttons of its own, or it is no button but takes a click."""

    role: str = Field(max_length=40)
    beyond: bool = False


class PageElement(Called):
    """One element of a page the run can act on, or a heading: its ref, its role and what it is called as the page
    states them, the tag it is, what marks a field as a secret one (``password`` for a password input, else its
    autocomplete tokens), and its state."""

    ref: str = Field(pattern=r"^s\d{1,9}$")
    role: str = Field(max_length=40)
    tag: str = Field(max_length=40)
    mark: str = Field(max_length=200)
    value: str | None = Field(default=None, max_length=_VALUE_CHARS)
    checked: bool | None = None
    disabled: bool = False
    focused: bool = False
    level: int | None = None
    options: tuple[Annotated[str, Field(max_length=_NAME_CHARS)], ...] = Field(default=(), max_length=30)
    # The buttons Enter in this field may press: its form's, else those of its nearest small ancestors. ``None`` for an
    # element that is no field.
    near: tuple[NearButton, ...] | None = None


class PageRead(_PageModel):
    """A read of the tab: its address and title, whether it finished loading, its elements in document order
    (``more`` past the read's limit), and the start of its visible text with the length of the whole."""

    url: str
    title: str
    ready: str
    elements: tuple[PageElement, ...]
    more: int = Field(ge=0)
    text: str
    text_chars: int = Field(ge=0)


class StepAnswer(_PageModel):
    """What one step did in the page: done (sent), verified when the page shows its effect (the value is in the field,
    the box is ticked), and what happened in a few words. ``near``: the buttons beside the field now, when Enter was not
    sent because they are not those of the read."""

    done: bool
    verified: bool | None = None
    detail: str = Field(max_length=400)
    near: tuple[NearButton, ...] | None = None


class PageReply(_PageModel):
    """The start of every answer of the page script: whether it did what was asked, and ``other`` when the tab it ran
    in is not the chat's. Nothing of that page is in the answer then."""

    ok: bool
    other: bool = False


class ReadReply(_PageModel):
    ok: bool
    page: PageRead | None = None
    error: str | None = None


class StepReply(_PageModel):
    ok: bool
    step: StepAnswer | None = None
    url: str | None = None
    error: str | None = None


class PlaceReply(_PageModel):
    """Where the tab is: its address, whether its document finished loading, the start of its visible text, and whether
    the whole of that text shows the words that were asked for (``shows``)."""

    ok: bool
    url: str = ""
    ready: str = ""
    text: str = ""
    shows: bool = False
    error: str | None = None


class GuardReply(_PageModel):
    """What came of putting the payment guard into the document at ``url`` for a script: nothing was put in and no
    script runs where ``reached`` (another page opened the tab, and a script there could reach it, unguarded) or
    ``secret`` (a field there takes a password, a code or a card); else the cookies a script there can read."""

    ok: bool
    url: str = ""
    reached: bool = False
    secret: bool = False
    cookies: tuple[str, ...] = ()
    error: str | None = None


class ScriptReport(_PageModel):
    """A script's run in the page so far (item 4377): still running, or ended with ``text``, the JSON of its value or
    the message of its error (``cut`` when the page held more), the presses on a control that pays the guard stopped
    since it began and how many of them were in a window the script opened, and the cookies a script there can read."""

    state: Literal["running", "value", "error"]
    text: str = ""
    cut: bool = False
    stopped: int = Field(default=0, ge=0)
    opened: int = Field(default=0, ge=0)
    cookies: tuple[str, ...] = ()


class PollReply(_PageModel):
    """The script's run as the page has it now; ``None`` when the document that ran it is gone. ``secret``: the page
    holds a field for a password, a code or a card now, so the script's value is not given."""

    ok: bool
    run: ScriptReport | None = None
    secret: bool = False
    error: str | None = None


class TabPin(_PageModel):
    """The tab a chat's Safari steps go to: Safari's id of its window, its place among the window's ``tabs`` and the
    address Dot last saw in it. Safari gives a tab no id, and its place shifts when a tab beside it closes, so the
    address says where to look for it, and the ``mark`` Dot left in its page whether it is the one
    (:meth:`dotagent.safari.desk.SafariDesk._page`)."""

    window: int
    tab: int = Field(ge=1)
    url: str
    tabs: int = Field(default=1, ge=1)
    # Whether Dot opened the tab for the chat (safari_open), in a window of its own, and may load another page in it;
    # the owner's own tab, where a read started, is never loaded over.
    opened: bool = False
    # What the page script leaves in the tab's document, and in what its site keeps for that tab alone; ``marked`` once
    # it is there.
    mark: str = ""
    marked: bool = False


def clipped(text: str, limit: int) -> str:
    """``text`` on one line, at most ``limit`` characters: what a page gave is shown so, never as lines of its own."""
    flat: str = " ".join(text.split())
    return flat if len(flat) <= limit else f"{flat[: limit - 1]}…"
