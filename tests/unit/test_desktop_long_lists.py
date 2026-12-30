"""A long table of a Mac app is walked by the rows that can be in the window (item 4432): the same elements as a walk of
every row, without asking the app about the thousands that are scrolled away. The application is a made-up tree."""

import random
from dataclasses import dataclass, field

import pytest

from dotagent.desktop import ax
from dotagent.desktop.ax import ElementState, Root, WalkLimits
from dotagent.desktop.types import Rect, Snapshot

_WINDOW: Rect = Rect(0, 0, 400, 300)
_UNSUPPORTED: int = -25205
_LIMITS: WalkLimits = WalkLimits(max_nodes=1500, max_depth=40, budget_s=30.0)


@dataclass(eq=False)
class _Element:
    role: str
    label: str
    frame: Rect | None
    children: tuple["_Element", ...] = ()
    lists: dict[str, tuple["_Element", ...]] = field(default_factory=dict)


class _App:
    """Answers the accessibility reads of a walk, and keeps which elements were asked about."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.asked: list[_Element] = []
        monkeypatch.setattr(ax, "_read_core", self._core)
        monkeypatch.setattr(ax, "_read", self._read)

    def _core(self, element: _Element) -> tuple[ax._Core, int]:
        self.asked.append(element)
        state = ElementState(
            role=element.role,
            subrole="",
            label=element.label,
            frame=element.frame,
            enabled=True,
            focused=False,
            selected=False,
        )
        return ax._Core(state=state, children=element.children), 0

    def _read(self, element: _Element, attribute: str) -> tuple[int, object | None]:
        found = element.lists.get(attribute)
        return (_UNSUPPORTED, None) if found is None else (0, found)


def _table(count: int, first_top: float, in_sight: range, role: str) -> _Element:
    """A table whose rows are 20 points high, the first at ``first_top``; its list shows the rows of ``in_sight``."""
    rows = tuple(_Element("AXRow", f"row {n}", Rect(0, first_top + n * 20, 400, 20)) for n in range(count))
    column = _Element("AXColumn", "Name", Rect(0, first_top, 400, count * 20))
    header = _Element("AXGroup", "header", Rect(0, 100, 400, 20))
    note = _Element("AXButton", "Load more", Rect(0, 280, 100, 20))
    lists = {"AXRows": rows, "AXVisibleRows": tuple(rows[n] for n in in_sight)}
    return _Element(role, "Files", Rect(0, first_top, 400, count * 20), (*rows, column, header, note), lists)


def _labels(snapshot: Snapshot) -> list[str]:
    return [node.label for node in snapshot.nodes]


def _walk(table: _Element, clip: Rect | None) -> Snapshot:
    return ax.snapshot(None, (Root(table, clip),), 700, 1, _LIMITS)


@pytest.mark.parametrize("role", ["AXTable", "AXOutline"])
def test_only_rows_near_the_window_are_read_and_none_in_it_is_lost(monkeypatch: pytest.MonkeyPatch, role: str) -> None:
    app = _App(monkeypatch)
    table = _table(10_000, -100_000, range(5005, 5010), role)  # the list shows five rows, the window has room for 15
    found = _walk(table, _WINDOW)

    in_window = [f"row {n}" for n in range(5000, 5015)]
    assert _labels(found) == ["Files", *in_window, "Name", "header", "Load more"]
    assert not found.truncated
    assert len(app.asked) < 60


def test_a_group_row_that_floats_away_from_its_place_keeps_the_rows_in_sight(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _App(monkeypatch)
    table = _table(10_000, -100_000, range(5005, 5010), "AXTable")
    group = table.lists["AXRows"][4000]
    group.frame = Rect(0, 100, 400, 20)
    table.lists["AXVisibleRows"] = (group, *table.lists["AXVisibleRows"])

    found = _walk(table, _WINDOW)

    assert _labels(found)[1:17] == ["row 4000", *(f"row {n}" for n in range(5000, 5015))]
    assert len(app.asked) < 60


@pytest.mark.parametrize(
    "visible", ["none", "empty", "strangers", "one beside them has no place", "one is folded away"]
)
def test_a_list_that_cannot_say_its_rows_in_sight_is_walked_whole(
    monkeypatch: pytest.MonkeyPatch, visible: str
) -> None:
    app = _App(monkeypatch)
    table = _table(40, -200, range(12, 15), "AXTable")
    match visible:
        case "none":
            del table.lists["AXVisibleRows"]
        case "empty":
            table.lists["AXVisibleRows"] = ()
        case "one beside them has no place":
            table.lists["AXRows"][15].frame = None
        case "one is folded away":
            table.lists["AXRows"][15].frame = Rect(0, 0, 0, 0)
        case _:
            table.lists["AXVisibleRows"] = (_Element("AXRow", "elsewhere", _WINDOW),)

    found = _walk(table, _WINDOW)

    in_window = [f"row {n}" for n in range(10, 25) if visible != "one is folded away" or n != 15]
    assert _labels(found) == ["Files", *in_window, "Name", "header", "Load more"]
    assert set(app.asked) >= set(table.children)


@pytest.mark.parametrize("order", ["reversed", "shuffled", "two changed places", "one far from its place", "in pairs"])
def test_a_list_whose_rows_are_in_another_order_loses_none(monkeypatch: pytest.MonkeyPatch, order: str) -> None:
    _App(monkeypatch)
    table = _table(400, -4000, range(0), "AXTable")
    rows = table.lists["AXRows"]
    places = list(range(400))
    match order:
        case "reversed":
            places.reverse()
        case "shuffled":
            random.Random(4432).shuffle(places)
        case "two changed places":
            places[199], places[200] = places[200], places[199]  # the window ends between them
        case "one far from its place":
            places.insert(203, places.pop(20))
        case _:
            for n, row in enumerate(rows):  # two rows beside each other, the right one at the list's far end
                row.frame = Rect(0 if n < 200 else 200, -2000 + n % 200 * 20, 200, 20)
    if order != "in pairs":
        for place, n in enumerate(places):
            rows[n].frame = Rect(0, -4000 + place * 20, 400, 20)
    in_sight = Rect(0, 100, 400, 100)
    table.lists["AXVisibleRows"] = tuple(
        row for row in rows if row.frame is not None and row.frame.intersects(in_sight) and row.frame.x == 0
    )

    found = _walk(table, _WINDOW)
    del table.lists["AXVisibleRows"]
    whole = _walk(table, _WINDOW)

    assert found.nodes == whole.nodes
    assert found.elements == whole.elements


def test_a_look_at_one_list_by_its_ref_still_has_every_row(monkeypatch: pytest.MonkeyPatch) -> None:
    _App(monkeypatch)
    assert _labels(_walk(_table(40, -200, range(12, 15), "AXTable"), None))[1:41] == [f"row {n}" for n in range(40)]


def test_a_table_in_a_sheet_still_has_every_row(monkeypatch: pytest.MonkeyPatch) -> None:
    _App(monkeypatch)
    sheet = _Element("AXSheet", "Open", _WINDOW, (_table(40, -200, range(12, 15), "AXTable"),))
    assert _labels(_walk(sheet, _WINDOW))[2:42] == [f"row {n}" for n in range(40)]
