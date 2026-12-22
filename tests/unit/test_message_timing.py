"""The time of the phone's messages (item 3890): what the summary says of the times reports carry, and which requests
start the Mac's timing trace."""

import pytest
from pydantic import ValidationError
from starlette.types import Message, Receive, Scope, Send
from structlog.testing import capture_logs

from dotagent.core import first_word
from dotagent.core.first_word import begin_request, bind_run, mark_steered
from dotagent.server.app import _FirstWordRequest
from dotagent.server.phone_metrics import MOST_TIMES, PhoneMetricsSummary, PhoneReport, summary_of

_NOW: float = 1_800_000_000.0


def _report(answer_ms: list[int], early_line_ms: list[int], untimed: int, ends_at: float) -> PhoneReport:
    return PhoneReport(
        source="app",
        begins_at=ends_at - 60,
        ends_at=ends_at,
        app_version="1.0",
        os_version="iOS 26.1",
        answer_ms=answer_ms,
        early_line_ms=early_line_ms,
        untimed_messages=untimed,
    )


def test_no_timed_message_has_no_percentile() -> None:
    summary: PhoneMetricsSummary = summary_of([_report([], [], 2, _NOW)], _NOW)
    assert (summary.messages_timed, summary.messages_untimed) == (0, 2)
    assert summary.answer_p50_ms is None and summary.answer_p95_ms is None
    assert summary.early_line_p50_ms is None and summary.early_line_p95_ms is None


def test_one_time_is_its_own_median_and_slow_end() -> None:
    summary: PhoneMetricsSummary = summary_of([_report([1500], [200], 0, _NOW)], _NOW)
    assert (summary.messages_timed, summary.answer_p50_ms, summary.answer_p95_ms) == (1, 1500, 1500)
    assert (summary.early_line_p50_ms, summary.early_line_p95_ms) == (200, 200)


def test_percentiles_are_over_the_single_times_of_every_report_of_the_week() -> None:
    twenty: list[int] = [100 * number for number in range(1, 21)]
    reports: list[PhoneReport] = [
        _report(twenty[10:], [], 1, _NOW),
        _report(twenty[:10], [], 2, _NOW - 3600),
        _report([60_000], [], 3, _NOW - 8 * 86400),
    ]
    summary: PhoneMetricsSummary = summary_of(reports, _NOW)
    assert (summary.messages_timed, summary.messages_untimed) == (20, 3), "the report past seven days is left out"
    assert summary.answer_p50_ms == 1050
    assert summary.answer_p95_ms == 1900


def test_a_report_from_an_older_phone_is_read_and_says_nothing_of_messages() -> None:
    older: PhoneReport = PhoneReport.model_validate_json(
        '{"source":"app","begins_at":1.0,"ends_at":2.0,"app_version":"1","os_version":"iOS 26","open_s":1.0}'
    )
    assert summary_of([older], 3.0).messages_timed == 0


def test_a_report_holds_a_bounded_number_of_times() -> None:
    assert len(_report([1] * MOST_TIMES, [], 0, _NOW).answer_ms or []) == MOST_TIMES
    with pytest.raises(ValidationError):
        _report([1] * (MOST_TIMES + 1), [], 0, _NOW)
    with pytest.raises(ValidationError):
        _report([-1], [], 0, _NOW)


async def _traced(method: str, path: str) -> bool:
    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        return None

    async def receive() -> Message:
        return {"type": "http.request"}

    async def send(message: Message) -> None:
        return None

    with capture_logs() as logs:
        await _FirstWordRequest(app)({"type": "http", "method": method, "path": path}, receive, send)
    return any(entry["event"] == first_word.EVENT for entry in logs)


@pytest.mark.parametrize(
    "path",
    [
        "/api/runs",
        "/api/runs/run_1/steer",
        "/api/threads/thr_1/queue",
        "/api/threads/thr_1/queue/resume",
        "/api/queue/msg_1/steer",
        "/api/queue/msg_1/now",
    ],
)
async def test_every_route_that_begins_or_steers_a_run_with_a_message_is_timed(path: str) -> None:
    assert await _traced("POST", path)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/threads/thr_1/queue"),
        ("PUT", "/api/threads/thr_1/queue"),
        ("POST", "/api/runs/run_1/cancel"),
        ("POST", "/api/phone/metrics"),
    ],
)
async def test_other_requests_are_not_timed(method: str, path: str) -> None:
    assert not await _traced(method, path)


def test_a_steered_message_is_marked_once_and_takes_no_run_marks() -> None:
    with capture_logs() as logs:
        trace = begin_request()
        mark_steered("run_busy", "thr_1")
        bind_run("run_other", "thr_1", "ui", "chat")
    steered = [entry for entry in logs if entry["event"] == first_word.EVENT and entry["mark"] == first_word.STEERED]
    assert [(entry["run_id"], entry["thread_id"]) for entry in steered] == [("run_busy", "thr_1")]
    assert trace.run_id == "run_busy"
    assert first_word._TRACES.get("run_busy") is None
