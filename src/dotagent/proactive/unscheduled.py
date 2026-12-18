"""What Dot keeps for the owner that has no trigger (item 2850, the second slice of standing orders, issue 1959's
finding F4): Dot's own list (the things it means to do while the Mac is idle), each with who wrote it. Read-only:
nothing here sets a time or an event off, and nothing in this list can be given one.

Nothing here reads a store or a clock; the caller reads the records."""

from collections.abc import Sequence
from typing import Literal

from dotagent.core.types import FrozenModel
from dotagent.proactive.todos import OWNER_SOURCE
from dotagent.store.models import TodoRecord

type UnscheduledKind = Literal["todo"]
type WrittenBy = Literal["owner", "dot"]


class UnscheduledItem(FrozenModel):
    """A thing with no trigger as its row shows it: ``kind`` says which list it is on, ``status`` where it stands
    (``open`` or ``doing`` for a thing on Dot's list), and ``written_by`` who wrote it: the owner, or Dot."""

    id: str
    kind: UnscheduledKind
    title: str
    why: str
    status: str
    written_by: WrittenBy
    updated_at: float


def unscheduled(todos: Sequence[TodoRecord]) -> tuple[UnscheduledItem, ...]:
    """The things on Dot's list that are to do or being done, the one being done first, then the oldest first. A thing
    is the owner's when they put it on the list (``source``), and Dot's otherwise."""
    return tuple(
        UnscheduledItem(
            id=todo.id,
            kind="todo",
            title=todo.title,
            why=todo.why,
            status=todo.status,
            written_by="owner" if todo.source == OWNER_SOURCE else "dot",
            updated_at=todo.updated_at,
        )
        for todo in sorted(todos, key=lambda todo: (todo.status != "doing", todo.created_at))
        if todo.status in ("open", "doing")
    )
