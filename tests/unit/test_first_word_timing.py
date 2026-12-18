"""The first-word timing marks (item 3257): one structured line per mark, from the request to the first delta."""

from structlog.testing import capture_logs

from dotagent.core import first_word
from dotagent.core.first_word import begin_request, bind_run, mark_run


def test_marks_are_logged_once_from_the_request_to_the_first_delta() -> None:
    with capture_logs() as logs:
        trace = begin_request()
        bind_run("run_1", "thr_1", "ui", "chat")
        mark_run("run_1", "run_started")
        mark_run("run_1", "prompt_built")
        mark_run("run_1", "provider_first_token", model="anthropic:claude")
        mark_run("run_1", "first_delta_sent")
        mark_run("run_1", "first_delta_sent")
    marks = [entry for entry in logs if entry["event"] == first_word.EVENT]
    assert [entry["mark"] for entry in marks] == list(first_word.MARKS)
    assert marks[0]["request_id"] == trace.request_id and marks[0]["run_id"] is None
    assert all(entry["run_id"] == "run_1" for entry in marks[1:])
    assert all(entry["request_id"] == trace.request_id for entry in marks)
    assert marks[1]["thread_id"] == "thr_1" and marks[1]["source"] == "ui" and marks[1]["mode"] == "chat"
    assert marks[3]["model"] == "anthropic:claude"
    assert [entry["ms"] for entry in marks] == sorted(entry["ms"] for entry in marks)
    assert first_word._TRACES.get("run_1") is None


def test_a_run_started_by_the_first_run_never_takes_its_trace_over() -> None:
    """Found by the pre-push review of item 3257: a sub-run stored in the parent run's context rebound the trace."""
    with capture_logs() as logs:
        trace = begin_request()
        bind_run("run_parent", "thr_parent", "ui", "task")
        bind_run("run_child", "thr_child", "agent", "chat")
        mark_run("run_child", "first_delta_sent")
        mark_run("run_parent", "first_delta_sent")
    marks = [entry for entry in logs if entry["event"] == first_word.EVENT and entry["mark"] == "first_delta_sent"]
    assert [(entry["run_id"], entry["thread_id"]) for entry in marks] == [("run_parent", "thr_parent")]
    assert trace.run_id == "run_parent"
    assert first_word._TRACES.get("run_child") is None and first_word._TRACES.get("run_parent") is None
