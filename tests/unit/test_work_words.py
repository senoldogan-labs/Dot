"""The pure parts of the live line's words (item 2555): which runs have them, what of a call and a step the fast model
is shown and in which fences, and what of its answer is a phrase."""

from dotagent.agent.work_words import (
    PHRASE_MOST_CHARS,
    WorkCall,
    WorkSoFar,
    step_said,
    tells_work_words,
    work_call,
    work_phrase,
    work_question,
)
from dotagent.core.types import JsonObject
from dotagent.server import UI_SOURCE, VOICE_SOURCE
from dotagent.store.models import EventRecord

KEY: str = "sk-live-0123456789abcdef"


def _event(kind: str, data: JsonObject) -> EventRecord:
    return EventRecord(id=1, run_id="run_1", ts=1.0, kind=kind, data=data)


def test_only_a_run_the_owner_started_in_a_chat_has_the_words() -> None:
    assert tells_work_words(UI_SOURCE, None, True)
    assert not tells_work_words(UI_SOURCE, None, False)
    assert not tells_work_words(UI_SOURCE, "run_0", True)
    assert not tells_work_words("schedule", None, True)
    # A message the owner speaks in a Talk session is theirs as a typed one is (item 2675).
    assert tells_work_words(VOICE_SOURCE, None, True)
    assert not tells_work_words(VOICE_SOURCE, "run_0", True)


def test_a_call_is_shown_by_its_tool_and_what_it_is_about_masked_and_never_a_command() -> None:
    search: EventRecord = _event("tool_call", {"tool": "web_search", "args": {"query": "Gistsmith YouTube channels"}})
    assert work_call(search, ()) == WorkCall(tool="web_search", about="Gistsmith YouTube channels")
    page: EventRecord = _event("tool_call", {"tool": "web_fetch", "args": {"url": "https://example.com/a?token=x"}})
    assert work_call(page, ()) == WorkCall(tool="web_fetch", about="https://example.com")
    shell: EventRecord = _event("tool_call", {"tool": "shell", "args": {"command": f"curl -H 'Bearer {KEY}'"}})
    assert work_call(shell, ()) == WorkCall(tool="shell", about="")
    secret: EventRecord = _event("tool_call", {"tool": "web_search", "args": {"query": f"what is {KEY}"}})
    shown: WorkCall | None = work_call(secret, (KEY,))
    assert shown is not None and KEY not in shown.about


def test_the_answer_and_other_events_are_no_change_of_step() -> None:
    assert work_call(_event("tool_call", {"tool": "finish", "args": {"answer": "Done."}}), ()) is None
    assert work_call(_event("narration", {"tool": "web_search", "args": {}}), ()) is None


def test_a_step_is_shown_by_its_first_line_on_one_line() -> None:
    said: EventRecord = _event("assistant", {"text": "\n  Gistsmith için   kanalları arıyorum.\nSonra bakarım."})
    assert step_said(said) == "Gistsmith için kanalları arıyorum."
    assert step_said(_event("assistant", {"text": "", "tool_calls": ["web_search"]})) == ""


def test_the_request_the_words_and_the_steps_each_stand_in_a_fence_of_the_calls_nonce() -> None:
    work: WorkSoFar = WorkSoFar(
        goal="Find channels for Gistsmith",
        said="Searching first.",
        calls=(WorkCall(tool="web_search", about="Gistsmith channels"), WorkCall(tool="shell", about="")),
    )
    question: str = work_question(work, "n0nce")
    for name in ("REQUEST", "SAID", "STEPS"):
        assert f"<<{name} n0nce>>" in question and f"<<end {name} n0nce>>" in question
    assert "- web_search: Gistsmith channels\n- shell\n" in question
    assert "SAID" not in work_question(work.model_copy(update={"said": ""}), "n0nce")


def test_a_phrase_is_one_printable_line_with_no_marks_around_it() -> None:
    assert work_phrase('"Gistsmith için kanal araştırıyor."\n', "stop", ()) == "Gistsmith için kanal araştırıyor"
    assert work_phrase("**Reading the notes**…\nMore words", "stop", ()) == "Reading the notes"
    # Control, format and bidi characters print nothing a reader sees: they go.
    hidden: str = f"Kanal{chr(0x202E)} araş{chr(0x07)}tırıyor{chr(0x200B)}"
    assert work_phrase(hidden, "stop", ()) == "Kanal araş tırıyor"
    masked: str | None = work_phrase(f"Using the key {KEY}", "stop", (KEY,))
    assert masked is not None and KEY not in masked and masked.startswith("Using the key")


def test_an_answer_cut_short_long_empty_or_a_question_is_no_phrase() -> None:
    assert work_phrase("Kanal araştırıyor", "length", ()) is None
    assert work_phrase("x" * (PHRASE_MOST_CHARS + 1), "stop", ()) is None
    assert work_phrase("x" * PHRASE_MOST_CHARS, "stop", ()) == "x" * PHRASE_MOST_CHARS
    assert work_phrase("  \n ", "stop", ()) is None
    assert work_phrase("Which channel?", "stop", ()) is None
