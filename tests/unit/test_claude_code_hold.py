"""Item 4188: only a note of Dot's waits under a hold, unsent and unheard; the owner's word goes at once."""

import asyncio
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from dotagent.agent.attachments import UserInput
from dotagent.claude_code.run import _Follow, _Pending, _Quiet, kept_session
from dotagent.tools.meta import FinishArgs

pytestmark = pytest.mark.asyncio


class _Stdin:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def write(self, data: bytes) -> None:
        self.lines.append(data.decode())

    async def drain(self) -> None:
        return None


def _follow() -> Any:
    follow: Any = object.__new__(_Follow)
    runtime = SimpleNamespace(store=SimpleNamespace(append_messages=AsyncMock()), bus=SimpleNamespace(emit=AsyncMock()))
    gate = SimpleNamespace(tainted=False, take=lambda s: None)
    agent = SimpleNamespace(runtime=runtime, run=SimpleNamespace(id="run_1", thread_id="thr_1"),
                            inbox=SimpleNamespace(holding=False), gate=gate)  # fmt: skip
    follow.__dict__.update(agent=agent, stdin=_Stdin(), vision=False, inited=True,
                           dropped=False, begun_midrun=False, quiet=_Quiet(heard=0.0, queue=asyncio.Queue()),
                           calls=SimpleNamespace(rows=0), sent=1, added=0, steps=0,
                           pending=[], waiting=[], heard=4, opened=4, unstored=None, record=None,
                           session_id="ses-1", last_input=900)  # fmt: skip
    follow.quiet.finished = FinishArgs(success=True, answer="done")
    return follow


def _input(text: str, **fields: Any) -> UserInput:
    return UserInput(**{"text": text, "files": (), "question_id": None, "vouches": False, "said": "", **fields})


async def _held(follow: Any, *notes: str) -> None:
    """The ✋ itself reaches the program; a note of Dot's under the hold does not (item 4188)."""
    await follow.steer(_input("hold on", reaction="hold"))
    assert len(follow.stdin.lines) == 1 and "hold on" in follow.stdin.lines[0]
    for note in notes:
        await follow.steer(_input(note, of_dot=True))
    assert len(follow.stdin.lines) == 1 and follow.quiet.held_since is not None and follow.agent.inbox.holding
    assert [one.text for one in follow.waiting] == list(notes)


async def test_waiting_notes_are_not_heard_and_do_not_drop_the_finish() -> None:
    """Stop, lapse or limit: the session stays short of waiting notes for the next run; the finish stands."""
    follow = _follow()
    await _held(follow, "helper one", "helper two")
    assert follow.length == 7
    assert follow.heard == follow.heard_now == 4 and follow.quiet.finished is not None and follow.quiet.steered == 0
    session = kept_session(follow, shares_session=True, resumed=None, summary=None, tainted=False, stopped=True,
                           answered=False, run_id="run_1")  # fmt: skip
    assert session is not None and session.seen == 4


async def test_the_owners_word_goes_at_once_and_takes_the_waiting_notes_with_it_in_order() -> None:
    """A second ✋ waits with the notes (item 4288); the owner's word flushes them first, in order."""
    follow = _follow()
    await _held(follow, "helper one")
    await follow.steer(_input("hold on again", reaction="hold"))
    assert len(follow.stdin.lines) == 1 and follow.quiet.held_since is not None
    assert [one.text for one in follow.waiting] == ["helper one", "hold on again"]
    follow.heard = follow.length
    assert follow.heard_now == 5
    await follow.steer(_input("go on", vouches=True, said="go on"))
    sent: str = "".join(follow.stdin.lines)
    assert sent.index("helper one") < sent.index("hold on again") < sent.index("go on") and follow.waiting == []
    assert follow.quiet.held_since is None and follow.quiet.finished is None and follow.quiet.steered == 1

    unheld = _follow()
    await unheld.steer(_input("helper one", of_dot=True))
    assert len(unheld.stdin.lines) == 1 and unheld.waiting == [] and unheld.quiet.finished is None


async def test_a_continuation_or_a_seed_does_not_go_past_the_hold() -> None:
    """First messages wait while held and go in order on release; a brief absorbs waiting notes."""
    follow = _follow()
    await _held(follow, "helper one")
    for note in ("continuation one", "continuation two"):
        await follow.send_outgoing([*follow.take_waiting(), _Pending(note, (), False, False, 0)])
    assert len(follow.stdin.lines) == 1 and follow.quiet.resting_since is not None
    assert [one.text for one in follow.waiting] == ["helper one", "continuation one", "continuation two"]
    await follow.steer(_input("go on as you were", reaction="release"))
    sent: str = "".join(follow.stdin.lines)
    assert sent.index("hold on") < sent.index("helper one") < sent.index("continuation one")
    assert sent.index("continuation one") < sent.index("continuation two") < sent.index("go on as you were")
    assert follow.waiting == [] and follow.quiet.finished is not None and follow.quiet.steered == 0
    held = _follow()
    await _held(held, "helper one")
    held.absorb_waiting()
    await held.send_outgoing([_Pending("the brief, helper one in it", (), False, False, 6)])
    assert held.quiet.finished is not None  # absorbed, not yet delivered: no reopening yet
    await held.steer(_input("go on", vouches=True, said="go on"))
    assert "".join(held.stdin.lines).count("helper one") == 1 and held.waiting == []
    assert held.quiet.finished is None and held.quiet.steered == 1  # the owner's word alone


async def test_a_flush_that_fails_gives_back_what_it_did_not_attempt() -> None:
    """The program stops reading as the waiting notes go out ahead of the owner's word: the attempted note is
    given back as not taken in (it stands in ``pending``, a cut's lost), and what was never attempted — the
    second note and the owner's word itself — waits again, in order, so a continuation sends it and, with no
    continuation, the session's ``seen`` stays short of it and the next run reads the owner's word."""
    follow = _follow()
    await _held(follow, "helper one", "helper two")

    async def broken() -> None:
        raise BrokenPipeError("gone")

    follow.stdin.drain = broken
    with pytest.raises(Exception, match="stopped reading"):
        await follow.steer(_input("go on", vouches=True, said="go on"))
    assert [one.text for one in follow.pending if one.keep][-1] == "helper one"
    assert [one.text.partition("\n\n[system note]")[0] for one in follow.waiting] == ["helper two", "go on"]
    assert follow.heard_now < follow.length
    session = kept_session(follow, shares_session=True, resumed=None, summary=None, tainted=False, stopped=False,
                           answered=False, run_id="run_1")  # fmt: skip
    assert session is not None and session.seen < follow.length


@pytest.mark.parametrize("first", ["the brief", "the seed", "the whole chat"])
async def test_a_reaction_note_waits_behind_a_new_programs_first_message(first: str) -> None:
    """A cut, a refused resume or a move while held: the new program's first message waits, and a second ✋ or a
    👍 after it waits behind it too, not out alone on a bare reaction (item 4188). Stopped there, the session is
    not kept as partly heard, and what waits is what the next run is sent, in order."""
    follow = _follow()
    await _held(follow)
    # The new program: nothing sent to it yet, its session has heard nothing.
    follow.stdin, follow.sent, follow.heard, follow.session_id = _Stdin(), 0, 0, "ses-2"
    chat: int = follow.opened if first == "the whole chat" else follow.length
    await follow.send_outgoing([_Pending(first, (), True, False, chat)])
    await follow.steer(_input("hold on again", reaction="hold"))
    await follow.steer(_input("👍", reaction="quiet"))
    assert follow.stdin.lines == [] and follow.quiet.held_since is not None
    assert [one.text for one in follow.waiting] == [first, "hold on again", "👍"]
    assert follow.heard_now == 0
    session = kept_session(follow, shares_session=True, resumed=None, summary=None, tainted=False, stopped=True,
                           answered=False, run_id="run_1")  # fmt: skip
    assert session is None
    # The owner's word ends the hold: the first message goes first, then what waited behind it, then their word.
    await follow.steer(_input("go on", vouches=True, said="go on"))
    sent: str = "".join(follow.stdin.lines)
    assert sent.index(first) < sent.index("hold on again") < sent.index("👍") < sent.index("go on")
    assert follow.waiting == []


async def test_an_asking_reaction_waiting_behind_the_brief_still_reopens_the_work() -> None:
    """A 👎 is the owner asking for a redo: it waits behind the brief, and the finish it reopened does not
    stand over the turn that reads it (item 4188)."""
    follow = _follow()
    await _held(follow)
    follow.stdin, follow.sent, follow.heard, follow.session_id = _Stdin(), 0, 0, "ses-2"
    await follow.send_outgoing([_Pending("the brief", (), True, False, follow.length)])
    await follow.steer(_input("👎 do it again", reaction="note"))
    assert follow.stdin.lines == [] and follow.quiet.finished is None and follow.quiet.steered == 1
    await follow.steer(_input("go on as you were", reaction="release"))
    sent: str = "".join(follow.stdin.lines)
    assert sent.index("the brief") < sent.index("do it again") < sent.index("go on as you were")
    assert follow.quiet.finished is None


async def test_a_reaction_while_held_waits_and_is_read_when_the_work_goes_on() -> None:
    """Item 4288: a 👍 or a 👎 under a ✋ starts no turn; it waits with a note of Dot's and goes, in order,
    when the owner lets the work go on."""
    follow = _follow()
    await _held(follow, "helper one")
    await follow.steer(_input("👍 keep going", reaction="quiet"))
    await follow.steer(_input("👎 not right", reaction="note"))
    assert len(follow.stdin.lines) == 1 and follow.quiet.held_since is not None
    assert [one.text for one in follow.waiting] == ["helper one", "👍 keep going", "👎 not right"]
    await follow.steer(_input("go on as you were", reaction="release"))
    sent: str = "".join(follow.stdin.lines)
    assert sent.index("helper one") < sent.index("keep going") < sent.index("not right")
    assert sent.index("not right") < sent.index("go on as you were") and follow.waiting == []
