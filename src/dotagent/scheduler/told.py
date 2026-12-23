"""Telling the open pages that a schedule was made, changed, switched or deleted."""

from dotagent.events import SYSTEM_RUN_ID, EventBus

# The live event, of Dot itself, of a schedule the owner or a run made, changed, switched or deleted (item 3662), the
# morning brief's and the check-in's too: every list of schedules reads them again. It names none, as the list is read
# whole. A firing sends none: the run it starts is told by its own events.
SCHEDULES_CHANGED_EVENT: str = "schedules_changed"


async def tell_schedules_changed(bus: EventBus) -> None:
    """Tell the open pages to read the schedules again. Called once the change is stored."""
    await bus.emit(SYSTEM_RUN_ID, SCHEDULES_CHANGED_EVENT, {}, False)
