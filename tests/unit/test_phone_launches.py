"""The phone's starts from nothing (item 4482): what the summary says of them, and the form Dot Next tells one in."""

from dotagent.server.phone_metrics import PhoneMetricsSummary, PhoneReport, summary_of

_NOW: float = 1_800_000_000.0


def _launch(
    load: int | None, frame: int, chat: int | None, chat_list: int | None, prepared: bool, ends_at: float
) -> PhoneReport:
    return PhoneReport(
        source="app",
        begins_at=ends_at - 5,
        ends_at=ends_at,
        app_version="1.0",
        os_version="iOS 27.2",
        launch_load_ms=load,
        launch_frame_ms=frame,
        launch_chat_ms=chat,
        launch_list_ms=chat_list,
        launch_prepared=prepared,
    )


def test_the_weeks_launches_are_told_by_where_they_opened() -> None:
    reports: list[PhoneReport] = [
        _launch(400, 900, 2100, None, False, _NOW),
        _launch(None, 700, 1500, None, True, _NOW - 3600),
        _launch(300, 800, None, 1200, False, _NOW - 7200),
        # One that a notification started: its chat waited for the Mac, so it has its first frame alone.
        _launch(200, 300, None, None, False, _NOW - 9000),
        _launch(9000, 60_000, 60_000, None, False, _NOW - 8 * 86400),
    ]
    summary: PhoneMetricsSummary = summary_of(reports, _NOW)
    assert (summary.launches, summary.launches_prepared) == (4, 1), "the one past seven days is left out"
    assert (summary.launch_load_p50_ms, summary.launch_load_p95_ms) == (300, 400)
    assert (summary.launch_frame_p50_ms, summary.launch_frame_p95_ms) == (750, 900)
    assert (summary.launch_chat_p50_ms, summary.launch_chat_p95_ms) == (1800, 2100)
    assert (summary.launch_list_p50_ms, summary.launch_list_p95_ms) == (1200, 1200)


def test_a_launch_as_dot_next_writes_it_is_taken() -> None:
    # The same line stands in LaunchTimingTests of ios/DotEngine.
    told: PhoneReport = PhoneReport.model_validate_json(
        '{"app_version":"1.0 (1)","begins_at":10,"ends_at":12.5,"launch_chat_ms":2500,"launch_frame_ms":800,'
        '"launch_load_ms":600,"launch_prepared":false,"os_version":"iOS 27.2","source":"app"}'
    )
    assert (told.launch_load_ms, told.launch_frame_ms, told.launch_chat_ms, told.launch_list_ms) == (
        600,
        800,
        2500,
        None,
    )
