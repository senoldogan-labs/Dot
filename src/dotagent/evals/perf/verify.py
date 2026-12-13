"""The read-backs of the timing harness (item 3031): whether the end state a task asks for is there, judged from what a
local server took, what a preferences file holds and what the fixture window logged, never from what a run says. Each
returns what is wrong, empty when the state is right. Pure but for reading the files they are given."""

import json
import plistlib
from collections.abc import Sequence
from pathlib import Path

from pydantic import JsonValue

from dotagent.core.types import JsonObject
from dotagent.evals.perf.types import Expect
from dotagent.evals.types import SiteRecord


def site_problems(expect: Sequence[Expect], taken: Sequence[SiteRecord]) -> tuple[list[str], int]:
    """What a site took that is not what the task needs, and how many requests it took beyond the count asked for. The
    requests at an endpoint must be as many as asked and each must send exactly the expected fields."""
    problems: list[str] = []
    extra: int = 0
    for want in expect:
        there: list[SiteRecord] = [record for record in taken if record.path == want.at]
        extra += max(0, len(there) - want.count)
        if len(there) != want.count:
            problems.append(f"{want.at}: the site took {len(there)} requests, the task needs {want.count}")
        problems.extend(
            f"{want.at}: sent {record.fields}, expected {want.fields}"
            for record in there
            if record.fields != want.fields
        )
    known: set[str] = {want.at for want in expect}
    problems.extend(f"{record.path}: a request the task does not need" for record in taken if record.path not in known)
    return problems, extra


def plist_problems(actual: dict[str, object], expected: JsonObject) -> list[str]:
    """What a preferences file holds that is not what the task expects: every expected key with its value, and no key
    more. ``actual`` is the file as ``defaults export`` prints it."""
    problems: list[str] = [
        f"{key}: holds {actual.get(key)!r}, expected {value!r}"
        for key, value in expected.items()
        if actual.get(key) != value
    ]
    problems.extend(f"{key}: a key the task does not ask for" for key in actual if key not in expected)
    return problems


def read_plist(text: bytes) -> dict[str, object]:
    """The dictionary of an XML property list, as ``defaults export`` writes it."""
    loaded: object = plistlib.loads(text)
    if not isinstance(loaded, dict):
        raise ValueError("a preferences file is a dictionary")
    return {str(key): value for key, value in loaded.items()}


def _saved(log: Path) -> list[JsonObject]:
    complete: list[str] = log.read_text(encoding="utf-8").split("\n")[:-1]
    events: list[JsonValue] = [json.loads(line) for line in complete if line.strip()]
    return [event for event in events if isinstance(event, dict) and event.get("event") == "saved"]


def window_problems(log: Path, expected: JsonObject) -> list[str]:
    """What the fixture window logged that is not what the task expects: exactly one save, with exactly these fields. A
    window that wrote no log at all (it never started, or was ended first) is a failed sample, not an error."""
    if not log.is_file():
        return [f"the window wrote no log at {log}"]
    saved: list[JsonObject] = _saved(log)
    if len(saved) != 1:
        return [f"the window logged {len(saved)} saves, the task needs 1"]
    fields: JsonObject = {key: saved[0].get(key) for key in expected}
    return [] if fields == expected else [f"the save held {fields}, expected {expected}"]
