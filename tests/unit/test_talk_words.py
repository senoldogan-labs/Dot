"""What a Talk session tells the voice about Dot's work (item 2652): a step is its kind's fixed phrase with nothing of
its arguments, and a run's answer is said without its code, tables or links, cut at a sentence's end."""

from dotagent.voice.talk_words import (
    ENGLISH,
    SPOKEN_CHARS,
    TURKISH,
    answer_line,
    result_cause,
    speakable,
    step_kind,
    step_line,
    tool_cause,
)


def test_a_step_is_told_by_its_kind_alone() -> None:
    assert step_kind("web_search") == "web"
    assert step_kind("browser_act") == "browser"
    assert step_kind("mail_read") == "mail"
    assert step_kind("phone_calendar_events") == "calendar"
    assert step_kind("shell") == "command"
    assert step_kind("mcp__tavily__search") == "other"
    assert step_kind("finish") is None
    assert step_line("read_file", TURKISH) == "Dot dosyalarla çalışıyor"
    assert step_line("update_plan", ENGLISH) is None


def test_code_tables_and_links_stay_in_the_chat() -> None:
    answer: str = (
        "## Found it\n\nThe build failed on **two** tests. See https://ci.example.invalid/run/42 and "
        "[the log](https://ci.example.invalid/log).\n\n```python\nassert 1 == 2\n```\n\n| test | result |\n"
        "| --- | --- |\n| a | failed |\n\n- Fix the import.\n- Run it again."
    )
    said: str = speakable(answer, ENGLISH, SPOKEN_CHARS)
    assert said == (
        "Found it The build failed on two tests. See and the log. Fix the import. Run it again. "
        "The code is in the chat. The table is in the chat. The links are in the chat."
    )


def test_a_long_answer_is_cut_at_a_sentence_end() -> None:
    sentence: str = "Yarın saat onda Ayşe ile toplantın var ve gündemde bütçe konuşulacak. "
    long: str = sentence * 45
    assert len(long) > 3000
    said: str = speakable(long, TURKISH, SPOKEN_CHARS)
    assert said.endswith(f" {TURKISH.left_in_chat}")
    body: str = said.removesuffix(f" {TURKISH.left_in_chat}")
    assert len(body) <= SPOKEN_CHARS
    assert body.endswith("konuşulacak.")


def test_a_run_that_did_not_end_done_says_its_end_and_nothing_of_its_error() -> None:
    assert answer_line("failed", "Traceback: token=abc", TURKISH, SPOKEN_CHARS) == TURKISH.ends["failed"]
    assert answer_line("cancelled", None, ENGLISH, SPOKEN_CHARS) == ENGLISH.ends["stopped"]
    assert answer_line("blocked", None, ENGLISH, SPOKEN_CHARS) == ENGLISH.ends["waiting"]
    assert answer_line("done", "Two new mails.", ENGLISH, SPOKEN_CHARS) == ENGLISH.answer.format(text="Two new mails.")


def test_a_known_failure_cause_is_told_with_its_next_step() -> None:
    """Item 3588: the three causes of the owner's review, each from Dot's own fixed opening, and an unknown one."""
    assert tool_cause("phone_calendar_events", "the iPhone refused: the owner has not allowed it. Only...") == (
        "calendar_permission"
    )
    assert tool_cause("phone_calendar_events", "the owner has not connected the iPhone's Calendars to Dot yet.") == (
        "calendar_permission"
    )
    assert tool_cause("phone_calendar_events", "the iPhone cannot be reached now: Dot Next answers...") == (
        "connection_lost"
    )
    assert tool_cause("read_file", 'file does not exist | context={"path": "/Users/owner/secret.txt"}') == (
        "file_missing"
    )
    # The phone took it and did not answer: whether it was done is not known, never a plain retry.
    assert tool_cause("phone_calendar_events", "the iPhone took the request but did not answer in 30 s: ...") == (
        "unverified"
    )
    # Anything else is unknown and is not guessed at, a shell's own words and the agent's report among them.
    assert tool_cause("shell", "file does not exist") is None
    assert tool_cause("read_file", "permission denied for /Users/owner/secret.txt") is None
    assert result_cause("provider answered HTTP 529: Overloaded") == "service_down"
    assert result_cause("cannot connect to api.example.invalid: connection refused") == "connection_lost"
    assert result_cause("I could not finish because the calendar was closed.") is None
    for words in (TURKISH, ENGLISH):
        for cause, line in words.causes.items():
            assert (
                answer_line("failed", "raw error /Users/owner/secret.txt token=abc", words, SPOKEN_CHARS, cause) == line
            )
            assert "secret" not in line and "token" not in line
    assert "Calendar" in ENGLISH.causes["calendar_permission"] and "same dates" in ENGLISH.causes["calendar_permission"]
    assert "not a success" in ENGLISH.causes["unverified"]
    # An unknown cause keeps the generic line, and a cause never turns a done run's answer into a failure line.
    assert answer_line("failed", "something broke", ENGLISH, SPOKEN_CHARS, None) == ENGLISH.ends["failed"]
    assert answer_line("done", "Booked.", ENGLISH, SPOKEN_CHARS, "unverified") == ENGLISH.answer.format(text="Booked.")
