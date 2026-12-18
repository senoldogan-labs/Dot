"""``GET /api/standing-orders/unscheduled`` (item 2850): Dot's own list, read-only, each thing with who wrote it
(:mod:`dotagent.proactive.unscheduled`). Dot's list has its own routes to put a thing on it or take one off (the
initiative card); this one changes nothing."""

from fastapi import APIRouter

from dotagent.proactive.unscheduled import UnscheduledItem, unscheduled
from dotagent.server.context import ServerContext
from dotagent.store.db import Store
from dotagent.store.models import TodoRecord

# The most of the list read: far more than Dot or the owner keep on it.
_MOST: int = 200


def unscheduled_router(ctx: ServerContext) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")
    store: Store = ctx.runtime.store

    @router.get("/standing-orders/unscheduled")
    async def get_unscheduled() -> tuple[UnscheduledItem, ...]:
        """What is on Dot's list to do or being done; each says whether the owner or Dot wrote it. Nothing here has
        a trigger, and none can be added."""
        # The one being done is read on its own, so that the cap, which keeps the oldest, never leaves it out.
        todos: tuple[TodoRecord, ...] = (
            *await store.list_todos(("doing",), _MOST),
            *await store.list_todos(("open",), _MOST),
        )
        return unscheduled(todos)

    return router
