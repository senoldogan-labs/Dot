"""The owner's own messages a wait gives way to (item 1685): in Dot's own loop the run's inbox counts them until the
loop takes them, on the Claude plan the run counts them until the program says it took them in. Only the owner's own
words count, and a wait gives way to a message once."""

import asyncio

import pytest

from dotagent.agent.attachments import RunInbox, UserInput
from dotagent.claude_code.run import OwnerUnread


def _owner(text: str) -> UserInput:
    return UserInput(text=text, files=(), question_id=None, vouches=True, said=text)


def _reaction(text: str) -> UserInput:
    return UserInput(text=text, files=(), question_id=None, vouches=False, said="", reaction="quiet")


def _dots_note(text: str) -> UserInput:
    return UserInput(text=text, files=(), question_id=None, vouches=False, said="", reaction="note", of_dot=True)


def _sent_on(text: str) -> UserInput:
    """The owner's press that sends a queued message on to the run (``RunManager.tell`` with no reaction)."""
    return UserInput(text=text, files=(), question_id=None, vouches=False, said="", owner_text=text)


def test_the_inbox_counts_the_owners_message_until_a_wait_gives_way_to_it_or_the_loop_takes_it() -> None:
    inbox: RunInbox = RunInbox()
    inbox.put_nowait(_reaction("👍"))
    inbox.put_nowait(_dots_note("a work order"))
    assert not inbox.owner_unread()
    inbox.put_nowait(_owner("stop waiting"))
    assert inbox.owner_unread() and inbox.owner_messages() == 1
    inbox.heed_owner()
    assert not inbox.owner_unread()
    inbox.put_nowait(_sent_on("and look at the log"))
    assert inbox.owner_unread()
    for _ in range(3):
        inbox.get_nowait()
    # The two notes and the first message are read; the queued message sent on is not, and no wait gave way to it.
    assert inbox.owner_unread()
    inbox.get_nowait()
    assert not inbox.owner_unread()


def test_the_program_holds_the_owners_message_until_it_says_it_took_it_in() -> None:
    owner: OwnerUnread = OwnerUnread()
    assert not owner.owner_unread()
    owner.sent("owner", True)
    assert owner.owner_unread() and owner.owner_messages() == 1
    owner.heed_owner()
    assert not owner.owner_unread()
    owner.sent("owner", False)
    assert owner.owner_messages() == 1
    owner.taken("owner")
    assert owner.owner_unread()
    owner.taken("owner")
    assert not owner.owner_unread()


@pytest.mark.asyncio
async def test_a_wait_is_woken_by_the_owners_message_and_not_by_a_note() -> None:
    inbox: RunInbox = RunInbox()
    woken: asyncio.Task[None] = asyncio.create_task(inbox.owner_arrival())
    inbox.put_nowait(_reaction("👍"))
    await asyncio.sleep(0.05)
    assert not woken.done()
    inbox.put_nowait(_owner("stop"))
    async with asyncio.timeout(1):
        await woken


def _report(text: str) -> UserInput:
    return _dots_note(text).model_copy(update={"helper_run_id": "run_h"})


def test_a_helpers_report_ends_one_wait_on_either_loop_and_is_no_word_of_the_owners() -> None:
    """Item 4406: each counter keeps the reports apart from the owner's words, and other notes count as neither."""
    inbox: RunInbox = RunInbox()
    inbox.put_nowait(_dots_note("a work order"))
    assert not inbox.report_unread()
    inbox.put_nowait(_report("one"))
    assert inbox.report_unread() and not inbox.owner_unread()
    inbox.heed_reports()
    assert not inbox.report_unread()
    inbox.put_nowait(_report("two"))
    assert inbox.report_unread()
    for _ in range(3):
        inbox.get_nowait()
    assert not inbox.report_unread()
    program: OwnerUnread = OwnerUnread()
    program.sent("dot", False)
    assert not program.report_unread()
    program.sent("report", False)
    assert program.report_unread() and not program.owner_unread()
    program.heed_reports()
    assert not program.report_unread()
    program.sent("report", False)
    program.taken("report")
    assert program.report_unread()
    program.taken("report")
    assert not program.report_unread()


@pytest.mark.asyncio
async def test_a_wait_is_woken_by_a_report_and_a_hand_over_is_not() -> None:
    inbox: RunInbox = RunInbox()
    wait: asyncio.Task[None] = asyncio.create_task(inbox.news_arrival())
    handed_over: asyncio.Task[None] = asyncio.create_task(inbox.owner_arrival())
    inbox.put_nowait(_dots_note("a work order"))
    await asyncio.sleep(0.05)
    assert not wait.done()
    inbox.put_nowait(_report("done"))
    async with asyncio.timeout(1):
        await wait
    assert not handed_over.done()
    handed_over.cancel()


def test_only_the_owners_own_words_or_the_hold_taken_back_end_a_hold() -> None:
    acts = [UserInput(text=a, files=(), question_id=None, vouches=False, said="", reaction=a)
            for a in ("release", "hold")]  # fmt: skip
    assert all(one.ends_hold() for one in (_owner("go on"), _sent_on("go on"), acts[0]))
    assert not any(one.ends_hold() for one in (_dots_note("done"), _reaction("👍"), acts[1]))
