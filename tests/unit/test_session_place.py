"""Item 4060: where another program's session of a chat stands in it, found again after the stored chat was
rewritten."""

import pytest

from dotagent.agent.compact import drop_old_images, shrink_old_tool_results
from dotagent.agent.handover import ChatSession, SessionSummary, marked, placed
from dotagent.llm.types import ImageData, Message, ToolCall, assistant_message, tool_message, user_message

_CALL: ToolCall = ToolCall(id="call_1", name="read_file", arguments={"path": "notes.txt"})
_PICTURE: ImageData = ImageData(media_type="image/png", data_b64="aGk=")


def _chat() -> list[Message]:
    return [
        user_message("Read the notes.", ()),
        assistant_message("", None, (_CALL,)),
        tool_message(_CALL, "line\n" * 2000, (_PICTURE,)),
        assistant_message("They say to water the plants.", None, ()),
        user_message("And here is the picture.", (_PICTURE,)),
    ]


def _session(seen: int, covers: int) -> ChatSession:
    note: SessionSummary = SessionSummary(text="note", covers=covers, tainted=False, model="m")
    return marked(ChatSession(session_id="s", seen=seen, summary=note), _chat())


def test_old_results_shortened_and_pictures_dropped_lose_no_place() -> None:
    chat: list[Message] = _chat()
    rewritten: list[Message] = shrink_old_tool_results(drop_old_images(chat, 0), 0)
    assert rewritten[2].content != chat[2].content and rewritten[4].content != chat[4].content
    for seen in (3, 5):
        session: ChatSession = _session(seen, 2)
        found: ChatSession | None = placed(session, rewritten)
        assert found is not None and (found.seen, found.summary) == (seen, session.summary)


def test_a_place_moves_with_the_chat_when_its_older_part_is_replaced_by_a_note() -> None:
    compacted: list[Message] = [user_message("Summary.", ()), *_chat()[1:], assistant_message("Later.", None, ())]
    chat: list[Message] = [user_message("Old.", ()), *_chat()]
    session: ChatSession = marked(
        ChatSession(session_id="s", seen=6, summary=SessionSummary(text="n", covers=5, tainted=False, model="m")),
        chat,
    )
    found: ChatSession | None = placed(session, compacted)
    assert found is not None and found.seen == 5
    assert found.summary is not None and found.summary.covers == 4


def test_a_place_that_is_gone_is_no_place_and_a_note_whose_end_is_gone_is_dropped() -> None:
    assert placed(_session(5, 2), [user_message("Summary.", ())]) is None
    found: ChatSession | None = placed(_session(5, 2), [user_message("Summary.", ()), *_chat()[2:]])
    assert found is not None and (found.seen, found.summary) == (4, None)


def test_a_file_written_before_marks_keeps_its_counts() -> None:
    old: ChatSession = ChatSession.model_validate_json(
        '{"session_id": "s", "seen": 7, "summary": {"text": "n", "covers": 3, "tainted": false, "model": "m"}}'
    )
    assert placed(old, _chat()) == old


def test_the_same_words_said_again_later_do_not_move_the_place_forward() -> None:
    chat: list[Message] = [assistant_message("Done.", None, ()), user_message("Again.", ())]
    session: ChatSession = marked(ChatSession(session_id="s", seen=1), chat)
    found: ChatSession | None = placed(session, [*chat, assistant_message("Done.", None, ())])
    assert found is not None and found.seen == 1


def test_a_later_message_with_the_same_words_is_not_taken_for_the_one_the_session_heard() -> None:
    """A recurring answer: a compaction moves the heard one down and a later one stands where it was."""
    heard: list[Message] = [
        user_message("q1", ()),
        assistant_message("a1", None, ()),
        user_message("q2", ()),
        assistant_message("a2", None, ()),
        user_message("check mail", ()),
        assistant_message("Done.", None, ()),
    ]
    session: ChatSession = marked(ChatSession(session_id="s", seen=6), heard)
    since: list[Message] = [
        user_message("delete nothing from now on", ()),
        assistant_message("ok", None, ()),
        user_message("check mail", ()),
        assistant_message("Done.", None, ()),
    ]
    found: ChatSession | None = placed(session, [user_message("Summary.", ()), *heard[3:], *since])
    assert found is not None and found.seen == 4


@pytest.mark.parametrize("folded", [1, 6])
def test_the_same_three_messages_said_twice_count_as_seen_once(folded: int) -> None:
    """Item 4113: a compaction moved the place down, the same words came again, and the later ones, nearer to where the
    place had been, were taken for those the session heard."""
    said: list[Message] = [
        user_message("Status?", ()),
        assistant_message("Ready.", None, ()),
        user_message("Go on.", ()),
    ]
    older: list[Message] = [
        message
        for number in range(folded)
        for message in (user_message(f"q{number}", ()), assistant_message("a", None, ()))
    ]
    seen: int = len(older) + len(said)
    session: ChatSession = marked(ChatSession(session_id="s", seen=seen), [*older, *said])
    found: ChatSession | None = placed(session, [user_message("Summary.", ()), *said, *said])
    assert found is not None and found.seen == 4
