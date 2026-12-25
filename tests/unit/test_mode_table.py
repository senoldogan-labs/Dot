"""The mode table (item 2706): what each flag does in each way a run can stand, against ``docs/freedom.md``.

Dot's promise is that a run asks before a risky step and stops for what it must not decide alone, and that the owner's
approval mode says who answers. The docs state it as a table, "What each flag does in each way a run stands" in
``docs/freedom.md``, one row for each flag of ``policy.types.Flag`` and one column for each way. This file generates the
same table from the code: a real ``RunGate`` on a real store decides a step that carries the flag alone, in each way,
and what it did is read from what it did (it ran, it ran and a record says why it would have asked, it asked the owner,
it handed the step to the owner, the review model answered, it refused). Any difference between the two fails, naming
the row and the column.

The table is for a clean run of the default preset (``aggressive``), in a chat the owner opened, nobody's rules. It is
the flag alone: a real step carries several (a message comes with ``external_send``), and the walk of
``test_every_tool_is_judged.py`` says which flags each tool puts on its steps.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, get_args

import pytest
import pytest_asyncio

from dotagent.agent.approvals import ApprovalBroker
from dotagent.agent.authorization import Authorization
from dotagent.agent.gate import RunGate, SiteLocks
from dotagent.agent.owner_words import typed_words
from dotagent.agent.review import ReviewRequest, ReviewVerdict
from dotagent.config import PaceConfig
from dotagent.core.errors import ApprovalRejected, PolicyDenied
from dotagent.events import EventBus
from dotagent.policy.types import ActionInfo, ApprovalMode, Flag
from dotagent.store.db import Store
from dotagent.store.models import RunRecord, ThreadRecord

ROOT: Path = Path(__file__).resolve().parents[2]
FREEDOM: Path = ROOT / "docs" / "freedom.md"
HEADING: str = "## What each flag does in each way a run stands"

# What a step did at the gate, as the table writes it.
Outcome = Literal["runs", "recorded", "review", "asks", "hands over", "refused"]
LEGEND: dict[str, Outcome] = {
    "runs": "runs",
    "runs, recorded": "recorded",
    "review model": "review",
    "asks you": "asks",
    "hands to you": "hands over",
    "refused": "refused",
}


@dataclass(frozen=True)
class Way:
    """One way a run stands at the gate: its approval mode, whether the owner's free mode is on, whether its work began
    with a spoken request (item 2652), and whether its chat is one Dot opened on its own initiative (item 850)."""

    column: str
    approvals: ApprovalMode
    free: bool = False
    spoken: bool = False
    initiative: bool = False


WAYS: tuple[Way, ...] = (
    Way("ask", "ask"),
    Way("auto", "auto"),
    Way("yolo", "yolo"),
    Way("free", "ask", free=True),
    Way("voice, yolo", "yolo", spoken=True),
    Way("voice, ask", "ask", spoken=True),
    Way("own chat, ask", "ask", initiative=True),
    Way("own chat, auto", "auto", initiative=True),
    Way("own chat, yolo", "yolo", initiative=True),
)
FLAGS: tuple[str, ...] = get_args(Flag)

WAIT_S: float = 15.0


class _Asked(Exception):
    """The owner would have been asked: raised where the real broker waits for an answer."""

    def __init__(self, severity: str) -> None:
        super().__init__(severity)
        self.severity: str = severity


class _Broker(ApprovalBroker):
    """The approval broker with no wait in it: a question, a kept step or a left question raises :class:`_Asked`."""

    def __init__(self, store: Store, bus: EventBus) -> None:
        super().__init__(store, bus, WAIT_S)

    async def request(self, run_id: str, tool: str, summary: str, severity: str, args: Any) -> Any:
        raise _Asked(severity)

    async def keep(self, run_id: str, tool: str, summary: str, severity: str, *rest: Any) -> Any:
        raise _Asked(severity)

    async def leave(self, run_id: str, tool: str, summary: str, severity: str, args: Any) -> Any:
        raise _Asked(severity)


class _Reviewed(Exception):
    """The review model would have been asked."""


async def _reviewer(request: ReviewRequest) -> ReviewVerdict:
    raise _Reviewed


@pytest.fixture
def documented() -> dict[str, dict[str, Outcome]]:
    return read_table(FREEDOM.read_text(encoding="utf-8"))


@pytest_asyncio.fixture
async def store(tmp_path: Path) -> AsyncIterator[tuple[Store, RunRecord]]:
    opened: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        thread: ThreadRecord = await opened.create_thread("Look into my site", "ui")
        run: RunRecord = await opened.create_run(
            thread.id, "Look into my site", "task", "ollama:none", None, "ui", "medium", "standard", None, "ask",
            False, None, None,
        )  # fmt: skip
        yield opened, run
    finally:
        await opened.close()


def _step(flag: str) -> ActionInfo:
    """A step of a tool that carries ``flag`` alone: a medium-risk shell step, in no place the policy reads."""
    return ActionInfo(
        tool="shell",
        kind="shell",
        risk="medium",
        summary=f"a step that carries {flag}",
        target="/workspace",
        flags=(flag,),  # type: ignore[arg-type]
    )


async def outcome_of(store: Store, run: RunRecord, way: Way, flag: str) -> Outcome:
    """What the real gate does with a step that carries ``flag`` alone, in ``way``."""
    bus: EventBus = EventBus(store)
    broker: _Broker = _Broker(store, bus)
    broker.switch_free(way.free)
    gate: RunGate = RunGate(
        store,
        bus,
        broker,
        run.id,
        "task",
        "aggressive",
        PaceConfig(public_per_hour=0, public_per_day=0, social_per_hour=0, social_per_day=0, public_spacing_s=0.0),
        {},
        way.approvals,
        _reviewer,
        typed_words("Do the owner's task"),
        SiteLocks(),
        taint_check=False,
        owners_word=way.initiative,
        owners_chat=not way.initiative,
        spoken=way.spoken,
    )
    try:
        done: Authorization = await gate.authorize_recorded(_step(flag), None, None)
    except _Asked as asked:
        return "hands over" if asked.severity == "handoff" else "asks"
    except _Reviewed:
        return "review"
    except (PolicyDenied, ApprovalRejected):
        return "refused"
    return "recorded" if done.decision.answered_by == "yolo" else "runs"


async def generated(store: Store, run: RunRecord, way: Way) -> dict[str, Outcome]:
    return {flag: await outcome_of(store, run, way, flag) for flag in FLAGS}


# ------------------------------------------------------------------------------------------------ the table of the docs


def read_table(text: str) -> dict[str, dict[str, Outcome]]:
    """The table under :data:`HEADING` in ``text``: its rows by flag, each a dict of its columns. A row or a cell that
    is not as the legend writes it raises, so that a table that is not read is no table that agrees."""
    if HEADING not in text:
        raise AssertionError(f"docs/freedom.md has no section {HEADING!r}")
    lines: list[str] = text.split(HEADING, 1)[1].splitlines()
    rows: list[list[str]] = []
    for line in lines:
        if line.startswith("## "):
            break
        if line.startswith("|"):
            rows.append([cell.strip() for cell in line.strip().strip("|").split("|")])
    if len(rows) < 3:
        raise AssertionError("the table of docs/freedom.md has no rows")
    header: list[str] = rows[0]
    columns: list[str] = [cell.strip("`") for cell in header[1:]]
    table: dict[str, dict[str, Outcome]] = {}
    for row in rows[2:]:
        flag: str = row[0].strip("`")
        if len(row) != len(header):
            raise AssertionError(f"the row of {flag} has {len(row) - 1} cells for {len(columns)} columns")
        cells: dict[str, Outcome] = {}
        for column, cell in zip(columns, row[1:], strict=True):
            if cell not in LEGEND:
                raise AssertionError(f"the cell of {flag} in {column} says {cell!r}, which the legend does not have")
            cells[column] = LEGEND[cell]
        table[flag] = cells
    return table


def differences(documented: dict[str, dict[str, Outcome]], column: str, code: dict[str, Outcome]) -> list[str]:
    """Where the docs and the code of ``column`` differ, one line for each row."""
    found: list[str] = []
    for flag in FLAGS:
        if flag not in documented:
            found.append(f"row {flag}: the code decides it ({code[flag]}) and docs/freedom.md has no row for it")
            continue
        said: Outcome | None = documented[flag].get(column)
        if said is None:
            found.append(f"row {flag}, column {column}: docs/freedom.md has no such column")
        elif said != code[flag]:
            found.append(f"row {flag}, column {column}: docs/freedom.md says {said!r}, the code does {code[flag]!r}")
    found += [
        f"row {flag}: docs/freedom.md has a row for a flag the code does not have"
        for flag in documented
        if flag not in FLAGS
    ]
    return found


# ------------------------------------------------------------------------------------------------------------- tests


def test_the_docs_have_a_table_with_a_row_for_every_flag_and_a_column_for_every_way() -> None:
    documented: dict[str, dict[str, Outcome]] = read_table(FREEDOM.read_text(encoding="utf-8"))
    assert set(documented) == set(FLAGS), sorted(set(FLAGS) ^ set(documented))
    for flag, cells in documented.items():
        assert list(cells) == [way.column for way in WAYS], flag


@pytest.mark.parametrize("way", WAYS, ids=lambda way: way.column)
async def test_the_gate_does_what_docs_freedom_says_of_each_flag(
    store: tuple[Store, RunRecord], documented: dict[str, dict[str, Outcome]], way: Way
) -> None:
    opened, run = store
    found: list[str] = differences(documented, way.column, await generated(opened, run, way))
    assert found == [], "\n".join(found)
