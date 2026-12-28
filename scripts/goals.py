"""The numbers of docs/goals.md (item 4404), read from the store of a Dot: how soon its owner's tasks start, how soon
they end once the work is done, and how many end done. Counts and seconds alone; no text of a chat is read.

Usage: uv run python scripts/goals.py [days]   (7 days when omitted; the home is DOT_HOME's, else the owner's)
"""

import sqlite3
import statistics
import sys
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from dotagent.core.paths import db_path
from dotagent.evals.prompt_surface import registry_tools

_DAY_S: float = 86_400.0
# A task the owner gave in the app, with when it first acted or spoke and when its last step or call ended.
_TASKS: str = """
SELECT runs.status, runs.created_at, runs.finished_at,
  (SELECT MIN(ts) FROM events WHERE run_id = runs.id AND kind IN ('first_text', 'assistant', 'tool_call')),
  (SELECT MAX(ts) FROM events WHERE run_id = runs.id AND kind IN ('assistant', 'tool_result'))
FROM runs WHERE source = 'ui' AND parent_run_id IS NULL AND finished_at IS NOT NULL AND created_at > ?
"""


@dataclass(frozen=True)
class Task:
    status: str
    created_at: float
    finished_at: float
    first: float | None
    last: float | None


def read_tasks(database: Path, since: float) -> tuple[Task, ...]:
    with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as connection:
        return tuple(Task(*row) for row in connection.execute(_TASKS, (since,)))


def spread(name: str, seconds: list[float]) -> str:
    if len(seconds) < 2:
        return f"{name}: too few tasks to say ({len(seconds)})"
    tenth: float = statistics.quantiles(seconds, n=10)[-1]
    return f"{name}: median {statistics.median(seconds):.1f} s, one in ten over {tenth:.1f} s ({len(seconds)} tasks)"


def report(tasks: tuple[Task, ...]) -> list[str]:
    done: int = sum(task.status == "done" for task in tasks)
    failed: int = sum(task.status == "failed" for task in tasks)
    share: str = f"{100 * done / (done + failed):.0f} %" if done + failed else "no task"
    return [
        spread("Start", [task.first - task.created_at for task in tasks if task.first is not None]),
        spread(
            "End", [task.finished_at - task.last for task in tasks if task.last is not None and task.status == "done"]
        ),
        f"Done: {share} ({done} done, {failed} failed, {len(tasks) - done - failed} stopped by the owner)",
    ]


def size(source: Path) -> str:
    lines: int = sum(len(file.read_text(encoding="utf-8").splitlines()) for file in source.rglob("*.py"))
    return f"Size: {len(registry_tools())} tools, {lines:,} lines under src"


def main() -> int:
    days: float = float(sys.argv[1]) if len(sys.argv) > 1 else 7.0
    print(f"The last {days:g} days")
    print("\n".join(report(read_tasks(db_path(), time.time() - days * _DAY_S))))
    print(size(Path(__file__).resolve().parent.parent / "src"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
