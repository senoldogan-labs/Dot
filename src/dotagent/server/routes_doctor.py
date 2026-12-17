"""``POST /api/doctor/full`` and its readback (item 3402): the phone asks the Mac for the full check
``dotx doctor`` runs (:func:`dotagent.doctor.run_checks`, the same list, browser launch and all), one at a
time, and ``GET`` reads the last result afterwards without running it again. The last result is kept in
memory only: a daemon restart forgets it, and the readback then says ``never`` until the phone asks again.
Nothing here changes the Mac beyond what ``dotx doctor`` already does: the one check that starts something
is its throwaway headless browser, closed again, and no check writes."""

import asyncio
import time
from typing import Literal

from fastapi import APIRouter

from dotagent.config import AppConfig, JudgeConfig
from dotagent.core.errors import RunConflict
from dotagent.core.types import FrozenModel
from dotagent.doctor import CheckResult, full_check_timeout_s, left_out_checks, run_checks
from dotagent.server.context import ServerContext


class FullDoctorView(FrozenModel):
    """The full check as the phone reads it (item 3402): ``never`` before the first ask, ``running`` while
    one is under way (the rows of the last finished check, if any, still shown), ``done`` with the rows and
    when they ran, or ``timed_out`` with a typed ``problem`` and the last finished rows standing."""

    state: Literal["never", "running", "done", "timed_out"]
    ran_at: float | None
    started_at: float | None
    checks: list[CheckResult]
    problem: str | None


_NEVER: FullDoctorView = FullDoctorView(state="never", ran_at=None, started_at=None, checks=[], problem=None)


class _FullDoctor:
    """The one full check at a time and its last result, in memory (item 3402)."""

    def __init__(self) -> None:
        self._view: FullDoctorView = _NEVER
        self._running_since: float | None = None

    def read(self) -> FullDoctorView:
        """The last result, or that one is running now over the last finished rows."""
        if self._running_since is None:
            return self._view
        return self._view.model_copy(update={"state": "running", "started_at": self._running_since, "problem": None})

    async def run(self, ctx: ServerContext) -> FullDoctorView:
        """Run the full check once; a second ask while one runs is a clear 409, so two phones (or a phone
        and a retry) never start the browser launch twice, and the second reads the result back instead."""
        if self._running_since is not None:
            raise RunConflict(
                "a full doctor check is already running on the Mac; read its result back when it finishes",
                {"started_at": self._running_since},
            )
        # Read before the flag is set: a failure here answers 500 and leaves no check marked running.
        config: AppConfig = _config_now(ctx)
        limit: float = full_check_timeout_s(config)
        started_at: float = time.time()
        self._running_since = started_at
        try:
            async with asyncio.timeout(limit) as deadline:
                checks: list[CheckResult] = await run_checks(config)
        except TimeoutError:
            if not deadline.expired():
                raise  # a check's own TimeoutError, not this limit
            self._view = self._view.model_copy(
                update={
                    "state": "timed_out",
                    "started_at": started_at,
                    "problem": (
                        f"the full check did not finish within {limit:g}s on the Mac; "
                        + (
                            "the rows shown are from the last finished check"
                            if self._view.ran_at is not None
                            else "no finished check stands yet, ask again"
                        )
                    ),
                }
            )
            return self._view
        finally:
            self._running_since = None
        # The tools the hub left out: the same warn rows the quick doctor and dotx doctor add.
        self._view = FullDoctorView(
            state="done",
            ran_at=time.time(),
            started_at=started_at,
            checks=[*checks, *left_out_checks(ctx.runtime.mcp.omitted)],
            problem=None,
        )
        return self._view


def _config_now(ctx: ServerContext) -> AppConfig:
    """The configuration as it stands now, as the quick doctor reads it: the default model the owner last
    chose and the judge provider as it is now, not as the config file said at start."""
    config: AppConfig = ctx.runtime.config
    judge: JudgeConfig = config.judge.model_copy(update={"provider": ctx.runtime.judge.provider})
    models = config.models.model_copy(update={"main": ctx.manager.main_model()})
    return config.model_copy(update={"models": models, "judge": judge})


def doctor_router(ctx: ServerContext) -> APIRouter:
    """The full check's two routes; the quick check stays ``GET /api/doctor`` in ``routes_system``."""
    router: APIRouter = APIRouter(prefix="/api")
    full: _FullDoctor = _FullDoctor()

    @router.post("/doctor/full")
    async def run_full_doctor() -> FullDoctorView:
        """Run the full check on the Mac now and answer its rows; 409 while one is already running."""
        return await full.run(ctx)

    @router.get("/doctor/full")
    async def read_full_doctor() -> FullDoctorView:
        """The last full result, without running anything again; ``never`` when none stands."""
        return full.read()

    return router
