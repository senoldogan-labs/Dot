"""How a stored run is told to have ended: the texts the harness writes, and the ones it does not."""

import re
from pathlib import Path
from typing import get_args

import pytest

from dotagent.claude_code.stream import limit_message
from dotagent.store.endings import (
    _FAILURE_LINES,
    ENDING_LABELS,
    FAILURE_UNRECORDED,
    GOAL_CHECK_MARK,
    GOAL_CHECK_UNAVAILABLE,
    PREFIX_CUT_SHORT,
    PREFIX_EMERGENCY_STOP,
    PREFIX_INTERNAL_ERROR,
    PREFIX_LIMIT,
    PREFIX_MODEL_REFUSED,
    RESULT_EMPTY_REPLIES,
    RESULT_RESTARTED,
    RESULT_SHUTDOWN,
    RESULT_STALLED,
    RESULT_STOPPED,
    Ending,
    _service_line,
    classify_ending,
    ended_as,
    failure_reason,
    queue_moves_on,
)
from dotagent.store.models import RunRecord, RunStatus


@pytest.mark.parametrize(
    ("status", "result", "ending"),
    [
        ("done", "all files are written", "finished"),
        ("done", RESULT_STOPPED, "finished"),
        ("failed", "the file does not exist, so nothing was written", "failed"),
        ("failed", RESULT_STALLED, "stalled"),
        ("failed", f"{PREFIX_LIMIT} (61.2 of 60 minutes) and did not finish when it was told to.", "limit"),
        ("failed", RESULT_EMPTY_REPLIES, "empty_replies"),
        ("failed", f"{PREFIX_CUT_SHORT} and the run did not finish (the last one ended with 'length').", "cut_short"),
        ("failed", RESULT_RESTARTED, "daemon_restarted"),
        ("failed", f"{PREFIX_MODEL_REFUSED} (ollama:m). Its words:\n\nI can't help with that.", "model_refused"),
        ("failed", f"{PREFIX_INTERNAL_ERROR}KeyError: 'x'", "internal_error"),
        ("failed", f"the answer{GOAL_CHECK_MARK}the goal is still not reached", "goal_check_refused"),
        # A refusal that happens to say a step "could not run" is the check's own word, not its absence (item 1402).
        (
            "failed",
            f"the answer{GOAL_CHECK_MARK}the step could not run, so the goal is not reached",
            "goal_check_refused",
        ),
        (
            "failed",
            f"the answer{GOAL_CHECK_MARK}{GOAL_CHECK_UNAVAILABLE} (HTTP 429); this answer is not verified.",
            "unavailable",
        ),
        ("cancelled", RESULT_STOPPED, "stopped"),
        ("cancelled", RESULT_SHUTDOWN, "daemon_shutdown"),
        ("cancelled", f"{PREFIX_EMERGENCY_STOP}the desktop was taken over", "emergency_stop"),
        ("cancelled", "", "stopped"),
        ("running", "", "active"),
        ("queued", "", "active"),
        ("blocked", "", "active"),
        ("ending", "", "active"),
    ],
)
def test_a_run_is_classified_by_its_status_and_the_text_it_was_closed_with(
    status: RunStatus, result: str, ending: Ending
) -> None:
    assert classify_ending(status, result) == ending


def test_every_ending_has_its_words() -> None:
    assert set(get_args(Ending.__value__)) == set(ENDING_LABELS)
    assert ENDING_LABELS["goal_check_refused"] == "refused by the goal check"
    assert "could not run" in ENDING_LABELS["goal_check_unavailable"]


def test_a_run_stored_as_refused_before_the_check_that_could_not_run_had_an_ending_of_its_own_is_read_again() -> None:
    """Item 1402: until then both were stored as ``goal_check_refused``, so five runs of the owner's were never judged
    and said they were refused. The note under the mark says which; a stored refusal that is one stays one, and so does
    every other stored ending."""
    unavailable: str = (
        f"the work{GOAL_CHECK_MARK}{GOAL_CHECK_UNAVAILABLE} (missing API key); this answer is not verified."
    )
    refused: str = f"the work{GOAL_CHECK_MARK}the goal is not reached."
    assert classify_ending("failed", unavailable, "goal_check_refused") == "unavailable"
    assert classify_ending("failed", unavailable, "goal_check_unavailable") == "goal_check_unavailable"
    assert classify_ending("failed", refused, "goal_check_refused") == "goal_check_refused"
    assert classify_ending("failed", "no mark at all", "goal_check_refused") == "goal_check_refused"
    assert classify_ending("failed", unavailable, "failed") == "failed"


@pytest.mark.parametrize(
    ("status", "result", "stored", "line"),
    [
        # The agent's own report, or an error of the model service: its first line, on one line.
        ("failed", "The file does not exist.\nNothing was written.", None, "The file does not exist."),
        ("failed", "\n\n  The   service  answered 429.  \nRetry later.", None, "The service answered 429."),
        ("failed", "", None, "The run failed without a recorded reason."),
        # Ends the daemon wrote itself keep their own first line, numbers and all.
        (
            "failed",
            f"{PREFIX_LIMIT} (61.2 of 60 minutes) and did not finish when it was told to.",
            None,
            "Stopped: the run reached its limit (61.2 of 60 minutes) and did not finish when it was told to.",
        ),
        ("failed", f"{PREFIX_INTERNAL_ERROR}KeyError: 'x'\nTraceback follows.", None, "Internal error: KeyError: 'x'"),
        ("failed", RESULT_EMPTY_REPLIES, None, RESULT_EMPTY_REPLIES),
        ("failed", RESULT_RESTARTED, None, "Dot restarted while this task worked."),
        # Item 3588: a model service's raw code and a connection's host never stand in the written chat; the plain
        # cause and next step do, in the web chat's own words.
        (
            "failed",
            "provider answered HTTP 529: Overloaded",
            None,
            "The service had a fault of its own. Send a message here in a while to go on.",
        ),
        (
            "failed",
            "provider answered HTTP 429: rate limited",
            None,
            "The account reached its limit for now. Send a message here later to go on, or choose another model.",
        ),
        (
            "failed",
            "provider answered HTTP 402: credits are held by in-flight requests",
            None,
            "The account reached its limit for now. Send a message here later to go on, or choose another model.",
        ),
        (
            "failed",
            "cannot connect to api.example.invalid: connection refused",
            None,
            "Dot could not connect to the AI service. Check the connection, then send a message here to go on.",
        ),
        # The model's own words and the answer stand in the result; the line is the stable cause alone.
        (
            "failed",
            f"{PREFIX_MODEL_REFUSED} (ollama:m). Its words:\n\nI can't help with that.",
            None,
            "The model declined this task.",
        ),
        (
            "failed",
            f"the answer{GOAL_CHECK_MARK}the goal is still not reached",
            None,
            "Not verified: Dot could not confirm all of it.",
        ),
        ("failed", "the answer", "unmet_evidence", "Not verified: the evidence is not enough."),
        ("failed", "the answer", "unverified", "Not verified: Dot could not confirm all of it."),
        ("failed", "the answer", "partial", "Partly done: an outcome the request asked for was not delivered."),
        # Only a run shown failed carries the line: the goal check's own trouble is shown done (item 2981), and a
        # run that ended any other way, or still works, has no failure to name.
        ("failed", f"the answer{GOAL_CHECK_MARK}{GOAL_CHECK_UNAVAILABLE} (HTTP 429).", None, None),
        ("failed", "the answer", "provider_refusal", None),
        ("done", "all files are written", None, None),
        ("cancelled", RESULT_SHUTDOWN, None, None),
        ("running", "", None, None),
    ],
)
def test_a_failed_run_names_its_reason_in_one_stable_line(
    status: RunStatus, result: str, stored: str | None, line: str | None
) -> None:
    assert failure_reason(status, result, stored) == line


def test_a_long_first_line_is_cut_to_one_short_line() -> None:
    line: str | None = failure_reason("failed", "word " * 100)
    assert line is not None
    assert "\n" not in line
    assert len(line) <= 160
    assert line.endswith("…")


def _record(status: RunStatus, result: str, stored: str | None = None) -> RunRecord:
    return RunRecord(
        id="run-1",
        thread_id="thr-1",
        goal="Write the report",
        mode="task",
        model="scripted",
        status=status,
        created_at=1_700_000_000.0,
        finished_at=1_700_000_060.0,
        result=result,
        steps=1,
        input_tokens=0,
        output_tokens=0,
        parent_run_id=None,
        source="test",
        effort=None,
        speed="standard",
        once=None,
        approvals="ask",
        goal_mode=False,
        agent_id=None,
        rewindable=False,
        end_reason=stored,
    )


def test_a_part_that_is_only_not_verified_is_not_told_as_a_plain_failure() -> None:
    """Item 4406: an act no later call was seen to hold read as "ended as failed" to the run that asked, which then
    sent the part again; a part that failed of its own still reads so."""
    answered: str = "The page is up.\n\nNot verified: browser_act on the page."
    assert ended_as(_record("failed", answered, "unverified")) == (
        "not verified (its work may stand: check the acts listed under its answer before you send it again)"
    )
    assert ended_as(_record("failed", "The site is down.")) == "failed"


def test_the_run_a_page_reads_carries_its_failure_reason() -> None:
    """Item 3250: the run as the phone and the API read it holds the one line, derived from the stored end, so an
    older daemon's run without the field gains it on read and a sent line is never taken over the stored end."""
    failed: RunRecord = _record("failed", "The file does not exist.\nNothing was written.")
    assert failed.failure_reason == "The file does not exist."
    assert _record("done", "written").failure_reason is None
    assert RunRecord.model_validate_json(failed.model_dump_json()) == failed
    older: dict[str, object] = failed.model_dump(mode="json")
    del older["failure_reason"]
    assert RunRecord.model_validate(older).failure_reason == "The file does not exist."
    older["failure_reason"] = "words a sender made up"
    assert RunRecord.model_validate(older).failure_reason == "The file does not exist."


# Item 3129: which ends start a chat's next queued message, and which hold the queue for the owner. Every ending
# is named, so a new one cannot slip in undecided.
_QUEUE_MOVES_ON: dict[Ending, bool] = {
    "active": False,
    "finished": True,
    "owner_wait": True,
    "handed_back": True,
    "failed": True,
    "goal_check_refused": True,
    "goal_check_unavailable": True,
    "unmet_evidence": True,
    "provider_refusal": True,
    "malformed_verdict": True,
    "unavailable": True,
    "unverified": True,
    "partial": True,
    "stalled": False,
    "limit": False,
    "empty_replies": True,
    "cut_short": True,
    "model_refused": False,
    "internal_error": True,
    "daemon_restarted": False,
    "stopped": False,
    "daemon_shutdown": False,
    "process_ended": False,
    "process_died": False,
    "emergency_stop": False,
}


def test_every_ending_says_whether_it_starts_the_next_queued_message() -> None:
    assert set(_QUEUE_MOVES_ON) == set(ENDING_LABELS)
    for ending, moves in _QUEUE_MOVES_ON.items():
        assert queue_moves_on(ending) is moves, ending
    # A run the Claude plan's usage limit stopped ends ``failed``, and holds the queue as a limit does.
    assert queue_moves_on("failed", "plan_limit") is False
    assert queue_moves_on("failed", "passing") is True
    assert queue_moves_on("failed", "lasting") is True


def test_the_phone_translates_every_fixed_line_of_a_failure() -> None:
    """Dot Next shows these sentences in the phone's language (item 3806): each stands as a case of its
    ``failureReasonWords``, so a line added or reworded here reaches a Turkish phone in Turkish."""
    phone: str = (Path(__file__).resolve().parents[2] / "ios" / "Next" / "Components" / "RunEndWords.swift").read_text(
        encoding="utf-8"
    )
    services: list[str | None] = [
        _service_line(f"provider answered HTTP {code}: x") for code in (400, 401, 402, 403, 429, 500, 529)
    ]
    lines: list[str | None] = [
        *_FAILURE_LINES.values(),
        FAILURE_UNRECORDED,
        _service_line("cannot connect to x: y"),
        _service_line(limit_message(None, None)),
        *services,
    ]
    missing: list[str | None] = [line for line in lines if line is None or f'case "{line}":' not in phone]
    assert missing == []


def test_the_phone_offers_another_model_where_the_failure_says_to_choose_one() -> None:
    """Item 4048: Dot Next finds these failures by their whole sentence (``anotherModelFailureReasons``), so a line that
    tells the owner to choose another model and is not in that set would leave its card without the button."""
    actions: str = (
        Path(__file__).resolve().parents[2]
        / "ios"
        / "DotEngine"
        / "Sources"
        / "DotEngine"
        / "Sync"
        / "MessageActions.swift"
    ).read_text(encoding="utf-8")
    known: str = actions.partition("anotherModelFailureReasons: Set<String> = [")[2].partition("\n]")[0]
    held: set[str] = set(re.findall(r'^ +"(.+)",$', known, re.MULTILINE))
    told: set[str] = {
        line
        for line in (
            *_FAILURE_LINES.values(),
            _service_line("cannot connect to x: y"),
            _service_line(limit_message(None, None)),
            *(_service_line(f"provider answered HTTP {code}: x") for code in (400, 401, 402, 403, 429, 500, 529)),
        )
        if line is not None and "choose another model" in line.lower()
    }
    assert told
    assert held == told
