"""``POST /api/reports`` (item 3138): a problem report from Dot Next, kept on the Mac with its pictures
(:mod:`dotagent.problem_reports`)."""

import asyncio
from datetime import UTC, datetime

from fastapi import APIRouter

from dotagent.core.logs import get_logger
from dotagent.core.paths import problem_reports_dir
from dotagent.problem_reports import ProblemReportRequest, ProblemReportView, keep_report
from dotagent.server.context import ServerContext

log = get_logger(__name__)


def reports_router(ctx: ServerContext) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")

    @router.post("/reports", status_code=201)
    async def send_report(request: ProblemReportRequest) -> ProblemReportView:
        """Keep the owner's report: the words, the app it came from and the pictures uploaded before it. The words
        are not logged; the report's id and its count of pictures are."""
        kept: ProblemReportView = await asyncio.to_thread(
            keep_report, problem_reports_dir(), ctx.runtime.workspace, request, datetime.now(UTC)
        )
        log.info("problem_report_kept", report=kept.id, pictures=kept.pictures, screen=request.screen)
        return kept

    return router
