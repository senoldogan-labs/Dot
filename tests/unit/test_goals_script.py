"""Item 4404: the week's numbers of docs/goals.md, from tasks as the store holds them."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from goals import Task, report  # scripts/ is no package


def test_a_stopped_task_counts_for_no_share_and_a_failed_one_for_no_end() -> None:
    tasks: tuple[Task, ...] = (
        Task("done", 0.0, 21.0, 4.0, 20.0),
        Task("done", 0.0, 13.0, 6.0, 10.0),
        Task("failed", 0.0, 900.0, 8.0, 10.0),
        Task("cancelled", 0.0, 50.0, None, None),
    )
    start, end, done = report(tasks)
    assert start.startswith("Start: median 6.0 s") and "(3 tasks)" in start
    assert end.startswith("End: median 2.0 s") and "(2 tasks)" in end
    assert done == "Done: 67 % (2 done, 1 failed, 1 stopped by the owner)"
