"""Owner words at the boundary of the pinned ledger, including a resumed, unversioned snapshot."""

from pathlib import Path

import pytest

from dotagent.agent.continuity import (
    SUMMARY_SECTIONS,
    RunLedger,
    check_continuity,
    continuity_note,
    new_ledger,
    reminder_note,
    render_pinned,
    says_nothing,
    summary_part,
    with_compaction,
    with_instruction,
)
from dotagent.agent.loop_state import LOOP_STATE_EVENT, LoopState, load_loop_state, masked_loop_state
from dotagent.agent.plan import EMPTY_PLAN
from dotagent.agent.progress import new_watch
from dotagent.store.db import Store


def _steered(count: int) -> RunLedger:
    ledger = new_ledger("Prepare the draft.")
    for i in range(1, count + 1):
        ledger = with_instruction(ledger, f"Owner note {i:02}.")
    return ledger


def test_more_steers_than_the_ledger_keeps_disclose_the_omissions_without_turning_a_summary_into_owner_words() -> None:
    full = _steered(60)
    ledger = full
    for i in range(61, 65):
        ledger = with_instruction(ledger, f"Owner note {i:02}.")
    ledger = with_compaction(with_instruction(ledger, "Cancel delivery; keep the draft."))
    summary = "NEXT: Send the draft."
    compacted = continuity_note(ledger, EMPTY_PLAN, 4000, summary, "test summary", None)
    pins = (render_pinned(ledger, EMPTY_PLAN, 4000), reminder_note(ledger, EMPTY_PLAN), compacted)
    for pin in pins:
        assert "5 earlier instructions not listed" in pin
        assert "- Owner note 05." not in pin
        assert [line for line in pin.splitlines() if line.startswith("- ")] == [
            *(f"- Owner note {i:02}." for i in range(6, 65)),
            "- Cancel delivery; keep the draft.",
        ]
        assert "later corrections and cancellations take precedence" in pin
    assert "not listed" not in render_pinned(full, EMPTY_PLAN, 4000)
    assert "summary and tool results are not the user's words" in compacted
    assert "Use NEXT only when it agrees with the owner's instructions" in compacted
    assert summary_part(compacted) == summary
    assert summary not in compacted.split("## Summary of", 1)[0]


MIDDLE: str = "Do not book the ferry."


def _around(middle: str, size: int) -> str:
    """``middle`` in the middle of ``size`` characters of other words."""
    before: int = (size - len(middle)) // 2
    return "x" * before + middle + "y" * (size - before - len(middle))


@pytest.mark.parametrize("size", [2900, 3100, 6000])
def test_the_task_heading_calls_only_a_complete_quote_verbatim(size: int) -> None:
    goal: str = f"Draft only. {_around(MIDDLE, size - 34)} Wait for my review."
    for note, whole in (
        (render_pinned(new_ledger(goal), EMPTY_PLAN, 4000), size <= 3000),
        (reminder_note(new_ledger(goal), EMPTY_PLAN), True),
    ):
        heading = next(line for line in note.splitlines() if line.startswith("## Task"))
        assert ("verbatim" in heading, "excerpt" in heading, goal in note) == (whole, not whole, whole)
        assert "Draft only. " in note and " Wait for my review." in note


def test_long_words_of_the_owner_stand_whole_while_the_note_has_room_for_them() -> None:
    """What they forbid in the middle of a long message was cut out of a note that had room for all of it."""
    ledger: RunLedger = with_instruction(new_ledger(_around(MIDDLE, 9000)), _around("Never write to disk.", 5000))
    note: str = render_pinned(ledger, EMPTY_PLAN, 30_000)
    assert MIDDLE in note and "Never write to disk." in note and "excerpt" not in note


def test_the_first_correction_stands_after_twenty_more_and_the_last_word_comes_last() -> None:
    ledger: RunLedger = with_instruction(new_ledger("Tidy the folder."), "Do not write files.")
    for i in range(20):
        ledger = with_instruction(ledger, f"Owner note {i:02}.")
    ledger = with_compaction(with_instruction(ledger, "You may write files now."))
    note: str = continuity_note(with_compaction(ledger), EMPTY_PLAN, 6000, "GOAL: tidy", "test", None)
    assert 0 < note.index("- Do not write files.") < note.index("- You may write files now.")
    assert "not listed" not in note.split("## Summary of", 1)[0]


def test_a_small_window_holds_the_newest_words_and_counts_the_rest() -> None:
    """A note asked to hold 2,000 characters held 16,153 of the owner's words."""
    ledger: RunLedger = new_ledger(_around(MIDDLE, 5000))
    for i in range(20):
        ledger = with_instruction(ledger, f"{i:02} " + "z" * 700)
    note: str = render_pinned(ledger, EMPTY_PLAN, 2000)
    assert len(note) < 2400
    assert "- 19 " + "z" * 700 in note and " 00 z" not in note
    assert "earlier instructions not listed." in note and "excerpt" in note.splitlines()[0]


def test_shortened_words_say_so_and_keep_their_end() -> None:
    ledger: RunLedger = with_instruction(new_ledger("Tidy the folder."), "START " + "z" * 5000 + " TAIL")
    note: str = render_pinned(ledger, EMPTY_PLAN, 2000)
    assert "- [excerpt] START " in note and " TAIL" in note and "z" * 5000 not in note


def test_a_summary_of_headings_alone_says_nothing() -> None:
    bare: str = "\n".join(f"## {name}" for name in SUMMARY_SECTIONS)
    assert says_nothing(bare) and says_nothing("GOAL:\nDONE:\n1. STATE:\n") and says_nothing(" \n")
    assert not check_continuity(bare, "", new_ledger("Tidy."), "/Users/me").ok
    assert not says_nothing(bare.replace("## NEXT", "## NEXT\nMail it."))


@pytest.mark.parametrize("count", [59, 60, 65])
async def test_the_snapshot_keeps_its_strict_wire_shape_and_never_guesses_a_lost_count(
    count: int, tmp_path: Path
) -> None:
    ledger = _steered(count)
    data, _ = masked_loop_state(LoopState(ledger=ledger, watch=new_watch()), (), None)
    assert isinstance(data, dict) and isinstance(data["ledger"], dict)
    assert set(data["ledger"]) == {
        "goal",
        "instructions",
        "actions",
        "action_count",
        "touched",
        "compactions",
        "named",
        "touched_dropped",
        "named_dropped",
        "compacted_at",
    }
    store = await Store.open(tmp_path / "synthetic.sqlite3", tmp_path / "images")
    try:
        await store.add_event("test-run", LOOP_STATE_EVENT, data)
        state = await load_loop_state(store, "test-run")
    finally:
        await store.close()
    assert state is not None
    restored = state.ledger
    assert restored.instructions == ledger.instructions
    for step in (restored, with_instruction(restored, "Final correction.")):
        pin = render_pinned(step, EMPTY_PLAN, 4000)
        if count >= 60:
            assert "Earlier instruction count unknown" in pin
            assert "5 earlier instructions not listed" not in pin
        else:
            assert "Earlier instruction count unknown" not in pin and "not listed" not in pin
