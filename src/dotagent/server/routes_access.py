"""Access (items 2622 and 2623): ``GET /api/access`` says where every row of the page that says what Dot can reach
stands; ``PUT /api/phone/access`` is where Dot Next tells what iOS lets it reach. Only
a paired phone's own key tells (:func:`dotagent.server.routes_phone.asking_phone`), and only for itself. The answer of
the read is states and counts: no account, address, contact or phone id. :mod:`dotagent.phone.access` holds the rules.
"""

import time

from fastapi import APIRouter, Request, Response

from dotagent.memory.service import notes_to_check
from dotagent.oauth.accounts import ProviderView
from dotagent.phone.access import (
    AccessFacts,
    AccessReport,
    AccessReports,
    AccessView,
    KeptReport,
    access_view,
    newest_report,
)
from dotagent.server.context import ServerContext
from dotagent.server.phones import PairedPhones
from dotagent.server.routes_phone import asking_phone


def access_router(ctx: ServerContext, phones: PairedPhones, reports: AccessReports) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")

    @router.get("/access")
    async def access(response: Response) -> AccessView:
        """Every row of Access, in the page's order; never cached, since a permission changes on the phone."""
        response.headers["Cache-Control"] = "no-store"
        providers: tuple[ProviderView, ...] = tuple(await ctx.runtime.accounts.providers())
        paired: dict[str, str] = {phone.id: phone.name for phone in phones.listed()}
        newest: tuple[KeptReport, str] | None = newest_report(reports.kept(), paired)
        facts = AccessFacts(
            plugins=len(ctx.runtime.plugins.plugins),
            notes=await ctx.runtime.memory.store.count_memories(),
            to_check=await notes_to_check(ctx.runtime.memory.store),
            approvals=ctx.runtime.config.policy.approvals,
            free=ctx.runtime.approvals.free,
            accounts=sum(len(provider.accounts) for provider in providers),
            logins=(await ctx.runtime.store.vault_counts())["login"],
            phones=len(paired),
            browser_enabled=ctx.runtime.browser.config.enabled,
            browser_mode=ctx.runtime.browser.mode,
            report=None if newest is None else newest[0],
            reported_by=None if newest is None else newest[1],
        )
        return access_view(facts, time.time())

    @router.put("/phone/access", status_code=204)
    async def tell(report: AccessReport, http: Request) -> None:
        """What iOS lets the calling phone's Dot Next reach now; kept as that phone's newest. The Mac's token is
        refused: a report is one phone's."""
        phone_id: str = asking_phone(http)
        await reports.tell(phone_id, report, time.time(), frozenset(phone.id for phone in phones.listed()))

    return router
