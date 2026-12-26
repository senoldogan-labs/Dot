"""A search of a window that finds nothing says that a list holds only the rows in sight (item 4321)."""

from dotagent.desktop.types import AppView, Node, Snapshot, SnapshotScope
from dotagent.desktop.views import ViewRequest, build_view

_LIST: AppView = AppView(pid=7, name="Finder", bundle_id=None, frontmost=True, windows=())


def _notes(query: str, scope: SnapshotScope) -> tuple[str, ...]:
    row: Node = Node(1, "AXRow", "", "f001.txt", "", None, True, False, False, 0)
    held: Snapshot = Snapshot(7, (row,), {}, 2, False, 0.0, {})
    asked: ViewRequest = ViewRequest(scope=scope, ref=None, query=query, full=True, max_chars=2000)
    return build_view(_LIST, "window", held, asked, None, 1.0, ()).view.notes


def test_a_row_out_of_sight_is_not_called_missing() -> None:
    assert _notes("f001", "window") == ()
    (note,) = _notes("f300", "window")
    assert "scroll its list" in note
    assert _notes("f300", "menu_bar") == ()
