"""The phone reads the Mac's service status (item 3377): one read-only typed route in its own module, so
``system_router`` does not grow. It answers the same reading ``dotx service status`` prints, shaped by
:mod:`dotagent.service_summary`; names and states only."""

import os
from pathlib import Path

from fastapi import APIRouter

from dotagent.core.errors import ServiceError
from dotagent.core.logs import get_logger
from dotagent.launchd import launch_agent_path
from dotagent.server.views import ServiceStatusView
from dotagent.service_summary import read_service_status, unknown_service_status

log = get_logger(__name__)


def service_router() -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")

    @router.get("/system/service")
    async def service() -> ServiceStatusView:
        try:
            reading = await read_service_status(
                launch_agent_path(Path.home()), os.getuid(), (os.getpid(), os.getppid())
            )
        except ServiceError as error:
            log.warning("launchd_unanswered", error=error.message, context=error.context)
            return unknown_service_status(error.message)
        return reading.view

    return router
