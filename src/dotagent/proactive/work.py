"""The work orders that wait, as the runs that read Dot's record of itself get them (item 907): the look for work on
Dot's own initiative (:mod:`dotagent.proactive.initiative`) and the morning brief (:mod:`dotagent.proactive.brief`).
What a run wrote after it read content third parties can author is counted and not quoted, as a thing on Dot's list
is (``initiative._listed``): the title of an order is a model's words, and a page could have put its own into them."""

import time
from collections.abc import Sequence

from dotagent.agent.orders import waiting_too_long
from dotagent.proactive.text import quoted
from dotagent.store.db import Store
from dotagent.store.models import WorkOrderRecord

_READ: int = 50
_SHOWN: int = 8
_TITLE_CHARS: int = 120
_STATE_WORDS: dict[str, str] = {
    "assigned": "being handed out",
    "working": "at work",
    "in_review": "waiting for review",
    "returned": "sent back",
    "escalated": "waiting for the owner",
}


def _order_line(order: WorkOrderRecord, names: dict[str, str]) -> str:
    agent: str = quoted(names.get(order.agent_id, "an agent that is gone"), 60)
    return f"  - {_STATE_WORDS.get(order.status, order.status)}: {quoted(order.title, _TITLE_CHARS)} ({agent})"


async def order_lines(store: Store, now: float | None = None) -> list[str]:
    """The work orders that wait: for the lead's review (those for more than a day first), and for the owner
    (escalated). One a run wrote after reading outside content is counted, not quoted."""
    moment: float = time.time() if now is None else now
    orders: list[WorkOrderRecord] = await store.list_work_orders(("in_review", "escalated"), _READ)
    if not orders:
        return ["Work orders waiting for review or for the owner: none."]
    names: dict[str, str] = {agent.id: agent.name for agent in await store.list_agents()}
    late: list[WorkOrderRecord] = [order for order in orders if waiting_too_long(order, moment)]
    lines: list[str] = [
        f"Work orders waiting for review or for the owner ({len(orders)}; {len(late)} for review for more than a day):"
    ]
    ranked: Sequence[WorkOrderRecord] = [
        *late,
        *(order for order in orders if order not in late and order.status == "escalated"),
        *(order for order in orders if order not in late and order.status != "escalated"),
    ]
    shown: list[WorkOrderRecord] = [order for order in ranked if not order.tainted][:_SHOWN]
    lines.extend(_order_line(order, names).removeprefix("  ") for order in shown)
    unquoted: int = sum(1 for order in orders if order.tainted)
    if unquoted:
        lines.append(f"- and {unquoted} more, not quoted: they came of content third parties wrote")
    return lines
