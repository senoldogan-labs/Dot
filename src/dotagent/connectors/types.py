"""What the mail and the calendars of an account read as, whichever provider holds them (item 424)."""

import datetime as dt

from pydantic import BaseModel, ConfigDict

from dotagent.core.types import FrozenModel


class ProviderAnswer(BaseModel):
    """The base of a provider's answer as Dot reads it: what Dot does not read is left out."""

    model_config = ConfigDict(extra="ignore", frozen=True)


class MailSummary(FrozenModel):
    """A message as a list of them shows it; ``received`` None when the provider gave no time, ``to`` None when the list
    does not say to whom it went."""

    id: str
    sender: str
    to: tuple[str, ...] | None
    subject: str
    received: dt.datetime | None
    snippet: str
    unread: bool


class MailList(FrozenModel):
    """The messages a search found, and whether more matched than are listed."""

    messages: tuple[MailSummary, ...]
    more: bool


class Attachment(FrozenModel):
    name: str
    media_type: str
    size: int


class MailMessage(FrozenModel):
    """A message read whole: its summary, who else it went to, its text and the files it carries."""

    summary: MailSummary
    cc: tuple[str, ...]
    text: str
    attachments: tuple[Attachment, ...]


class Attendee(FrozenModel):
    address: str
    name: str
    # The attendee's answer in the provider's words (accepted, declined, tentative, needsAction, none…).
    answer: str


class CalendarEvent(FrozenModel):
    """An event: timed, with aware ``start`` and ``end``, or all day, with dates, ``end`` the day after its last;
    ``your_answer`` is the owner's answer to it in the provider's words (``organizer`` for their own), empty when the
    provider says none."""

    id: str
    title: str
    start: dt.datetime | dt.date
    end: dt.datetime | dt.date
    location: str
    organizer: str
    attendees: tuple[Attendee, ...]
    your_answer: str
    notes: str
    link: str
    cancelled: bool


class EventList(FrozenModel):
    """The events of a time, and whether the time may hold more than are listed."""

    events: tuple[CalendarEvent, ...]
    more: bool


class OutgoingMail(FrozenModel):
    """The recipients and the words of a draft in the owner's mailbox (item 2047); the provider fills in the sender."""

    to: tuple[str, ...]
    cc: tuple[str, ...]
    subject: str
    body: str


class MailboxDraft(FrozenModel):
    """A draft in the owner's mailbox: the provider's id of it, its version (Gmail's message id, which every save of a
    draft changes; Graph's ``changeKey``), and the address that opens it in the provider's own web app, where the owner
    may change and send it too."""

    remote_id: str
    version: str
    link: str
