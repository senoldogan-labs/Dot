"""The ASGI application: the JSON API, the live streams and the browser UI, behind the local guard."""

import asyncio
import functools
import mimetypes
import os
import traceback
from contextlib import suppress
from functools import partial
from pathlib import Path, PurePath

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import JsonValue, TypeAdapter
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from dotagent import __version__
from dotagent.core.errors import (
    BrowserError,
    ChannelError,
    ConfigError,
    DesktopPermissionError,
    DiskSpaceError,
    DotError,
    ElsewhereError,
    GalleryError,
    InvalidValueError,
    McpError,
    NotFoundError,
    PairingPaused,
    PairingRefused,
    PaymentNotProven,
    PhoneOnly,
    PhoneRefused,
    PhoneSetupError,
    PluginError,
    PrecheckError,
    PreviewError,
    ProviderError,
    PushSubscriptionHeld,
    RegistrationOutrun,
    RunConflict,
    SavedOutputConflict,
    SignInError,
    SkillError,
    TalkError,
    ToolExecutionError,
    ToolInputError,
    TooManyRequests,
    UndoError,
    VaultRefused,
    VoiceError,
)
from dotagent.core.first_word import begin_request
from dotagent.core.logs import get_logger
from dotagent.core.paths import looks_dir, phone_access_path, phones_path
from dotagent.core.text import redact_json, truncate_middle
from dotagent.core.types import JsonObject
from dotagent.mcp.masking import masked_context
from dotagent.phone.access import AccessReports
from dotagent.phone.desk import PhoneDesk
from dotagent.previews.quicklook import QuickLook, open_quick_look
from dotagent.secrets import diagnostic_mask
from dotagent.server.bodylimit import BODY_DEADLINE_S, BODY_FLOOR_BYTES_PER_S, BodyLimit
from dotagent.server.bodylimit import MOST as BODY_MOST
from dotagent.server.bodylimit import PUBLIC_MOST as PUBLIC_BODY_MOST
from dotagent.server.compress import GzipExceptEventStreams
from dotagent.server.context import ServerContext
from dotagent.server.gallery import chat_gallery_router
from dotagent.server.guard import LocalGuard, needs_token
from dotagent.server.kept_pages import KeptPage, KeptPages, ServedPages, keep_pages
from dotagent.server.phones import PairedPhones
from dotagent.server.routes_about import about_router
from dotagent.server.routes_access import access_router
from dotagent.server.routes_accounts import accounts_router
from dotagent.server.routes_agenda import agenda_router
from dotagent.server.routes_agents import agents_router
from dotagent.server.routes_assistant import assistant_router
from dotagent.server.routes_backups import backups_router
from dotagent.server.routes_branch import branch_router
from dotagent.server.routes_browser import browser_router
from dotagent.server.routes_channels import channels_router
from dotagent.server.routes_connections import connections_router
from dotagent.server.routes_data import memories_router, rules_router, schedules_router
from dotagent.server.routes_desktop_app import desktop_app_router
from dotagent.server.routes_desktop_hold import desktop_hold_router
from dotagent.server.routes_doctor import doctor_router
from dotagent.server.routes_drafts import drafts_router
from dotagent.server.routes_files import files_router, looks_router
from dotagent.server.routes_gallery import gallery_router
from dotagent.server.routes_iphone import iphone_router
from dotagent.server.routes_keys import keys_router
from dotagent.server.routes_macstats import mac_stats_router
from dotagent.server.routes_mcp import mcp_router
from dotagent.server.routes_pages import pages_router
from dotagent.server.routes_payments import payments_router
from dotagent.server.routes_phone import phone_router
from dotagent.server.routes_phone_asks import phone_asks_router
from dotagent.server.routes_phone_lease import phone_lease_router
from dotagent.server.routes_phone_metrics import phone_metrics_router
from dotagent.server.routes_proactive import proactive_router, standing_orders_router
from dotagent.server.routes_prompt import prompt_router
from dotagent.server.routes_providers import providers_router
from dotagent.server.routes_queue import queue_router
from dotagent.server.routes_reactions import reactions_router
from dotagent.server.routes_repair import repair_router
from dotagent.server.routes_reports import reports_router
from dotagent.server.routes_restart import restart_router
from dotagent.server.routes_runs import rewind_router, runs_router
from dotagent.server.routes_saved import saved_router
from dotagent.server.routes_service import service_router
from dotagent.server.routes_snapshots import snapshots_router
from dotagent.server.routes_system import (
    awake_state,
    capabilities_router,
    health_router,
    proof_router,
    system_router,
)
from dotagent.server.routes_talk import talk_router
from dotagent.server.routes_teach import teach_router
from dotagent.server.routes_teams import team_hiding_router, teams_router
from dotagent.server.routes_tells import tells_router
from dotagent.server.routes_themes import themes_router
from dotagent.server.routes_threads import threads_router
from dotagent.server.routes_unscheduled import unscheduled_router
from dotagent.server.routes_updates import updates_router
from dotagent.server.routes_vault import vault_router
from dotagent.server.routes_vaultitems import vault_items_router
from dotagent.server.routes_voice import voice_router
from dotagent.server.routes_watch import watch_router
from dotagent.server.routes_websearch import websearch_router
from dotagent.server.shared_assets import asset_routes, keep_assets
from dotagent.server.views import ErrorView
from dotagent.voice.talk_session import cadence_importable, cadence_static, read_cadence_control

log = get_logger(__name__)

STATIC_DIR: Path = Path(__file__).parent / "static"
_JSON_LIST: TypeAdapter[list[JsonValue]] = TypeAdapter(list[JsonValue])
_SERVER_FAULT: int = 500
# The words of an error that is not one of Dot's own, as a response carries them; the log keeps them whole.
_FAULT_CHARS: int = 500

# Errors the caller can fix or must wait out map to 4xx (a change that cannot be taken back, as the files stand now, is
# a conflict), a failing model service to 502; every other error is a fault of Dot itself: it is answered with 500 and
# logged.
_STATUS_BY_ERROR: tuple[tuple[type[DotError], int], ...] = (
    (PairingRefused, 403),
    (PairingPaused, 423),
    (PhoneRefused, 403),
    (PaymentNotProven, 403),
    (PhoneOnly, 403),
    (VaultRefused, 403),
    # A macOS grant the owner has not given (item 3799): asking again answers the same until they give it.
    (DesktopPermissionError, 403),
    (TooManyRequests, 429),
    (NotFoundError, 404),
    (RunConflict, 409),
    (SavedOutputConflict, 409),
    (UndoError, 409),
    (ElsewhereError, 409),
    (GalleryError, 409),
    (PushSubscriptionHeld, 409),
    (RegistrationOutrun, 409),
    (InvalidValueError, 422),
    (ConfigError, 422),
    (ToolInputError, 422),
    (ToolExecutionError, 422),
    (BrowserError, 422),
    (PreviewError, 422),
    (PhoneSetupError, 422),
    (ChannelError, 422),
    (SignInError, 422),
    (VoiceError, 422),
    (TalkError, 422),
    # An app's server that is gone, a sign-in to do again, a skill or plugin file that is not one (item 879): the
    # owner reads why, and none is Dot's own fault to log as one.
    (McpError, 422),
    (SkillError, 422),
    (PluginError, 422),
    # A check that failed when the owner started its schedule by hand: they read why.
    (PrecheckError, 422),
    (ProviderError, 502),
    # A large write refused on a disk nearly full (item 1938): the owner frees space; no fault of Dot's to log as one.
    (DiskSpaceError, 507),
)


def status_for(error: DotError) -> int:
    for kind, status in _STATUS_BY_ERROR:
        if isinstance(error, kind):
            return status
    return _SERVER_FAULT


def _error_response(status: int, message: str, context: dict[str, JsonValue]) -> JSONResponse:
    mac_only: bool = context.get("code") == "mac_only"
    where: JsonValue = context.get("where")
    view = ErrorView(
        message=message,
        context=context,
        detail=message if mac_only else None,
        code="mac_only" if mac_only else None,
        where=where if mac_only and isinstance(where, str) else None,
    )
    return JSONResponse(view.model_dump(mode="json", exclude_none=True), status_code=status)


def _masked_error_context(context: JsonObject) -> JsonObject:
    """``context`` of a :class:`DotError` with the secrets in it masked: an address's key and an argument's
    (:func:`dotagent.mcp.masking.masked_context`), the secrets Dot holds, the keys of a known form and the value of a
    field that names a secret. Blocking."""
    masked: JsonValue = redact_json(masked_context(context))
    return masked if isinstance(masked, dict) else {}


def _fault_response(exc: Exception, method: str, path: str) -> JSONResponse:
    """Format and mask once off the event loop: no raw exception reaches a logger or the phone."""
    message = "Dot failed on an error it did not expect"
    try:
        mask = diagnostic_mask()
        error = truncate_middle(mask(f"{type(exc).__name__}: {exc}"), _FAULT_CHARS)
        response = _error_response(_SERVER_FAULT, message, {"error": error})
        log.error(
            "request_crashed",
            method=mask(method),
            path=mask(path),
            exception=mask("".join(traceback.format_exception(exc))),
        )
        return response
    except Exception as secondary:  # noqa: BLE001 - handling an existing fault; no second traceback.
        withheld = "diagnostic details withheld: could not safely mask or format the error"
        # Even if the sink itself failed, send a safe response without passing either exception to an outer logger.
        # The class names are code, not data or a held value: they say what failed and what broke the masking.
        with suppress(Exception):
            log.error(
                "request_crashed",
                error=withheld,
                error_type=type(exc).__name__,
                masking_error_type=type(secondary).__name__,
            )
        return JSONResponse({"message": message, "context": {"error": withheld}}, status_code=_SERVER_FAULT)


class _AnswerFaults:
    """Answers an error that is not one of Dot's own from inside the guard (item 558). Starlette moves the handler of
    ``Exception`` out to the layer outside every middleware, the guard's included, so that its answer went out without
    the security headers and ``Cache-Control: no-store`` of every other answer of the API, and was raised again for
    uvicorn to log a second time, whole and unmasked. Here the guard's own ``send`` carries the answer, nothing is
    raised again, and the log has the one ``request_crashed`` entry. An answer already begun (a stream) cannot be
    taken back: that error goes on."""

    def __init__(self, app: ASGIApp) -> None:
        self._app: ASGIApp = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        started: bool = False

        async def watching(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self._app(scope, receive, watching)
        except Exception as exc:
            if started:
                raise
            response = await asyncio.to_thread(_fault_response, exc, scope["method"], scope["path"])
            await response(scope, receive, send)


# The files of Cadence's static folder a call with Dot loads (items 2652 and 2744): its page client and its audio
# worklets, and its listening sounds (``acks/<voice>/<sound>.pcm``) and the list of them (``acks/<voice>/index.json``,
# which the client reads first: without it no sound ever loads, item 2704).
_CADENCE_CLIENT: frozenset[str] = frozenset({"cadence-voice.js", "worklets.js"})
_ACKS_LIST: str = "index.json"


class _CadenceFiles(StaticFiles):
    """Cadence's page client, its audio worklets and its listening sounds (item 2652), and nothing else of its folder:
    never its demo page (``index.html``), which a call does not use, by any spelling (APFS matches names
    without case: the security review)."""

    def lookup_path(self, path: str) -> tuple[str, os.stat_result | None]:
        parts: tuple[str, ...] = PurePath(path).parts
        sound: bool = len(parts) == 3 and parts[0] == "acks" and (parts[2].endswith(".pcm") or parts[2] == _ACKS_LIST)
        if path not in _CADENCE_CLIENT and not sound:
            return "", None
        return super().lookup_path(path)


def _phone_held(ctx: ServerContext, phone_id: str) -> bool:
    """Whether a run holds the paired phone ``phone_id`` now (item 2338), for the guard."""
    desk: PhoneDesk | None = ctx.runtime.phone
    return desk is not None and desk.handover.leased_phone(phone_id)


class _FirstWordRequest:
    """Start the first-word timing trace of a run request (item 3257)."""

    def __init__(self, app: ASGIApp) -> None:
        self._app: ASGIApp = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] == "POST" and scope["path"] == "/api/runs":
            begin_request()
        await self._app(scope, receive, send)


def create_app(ctx: ServerContext) -> FastAPI:
    """Build the application for one running Dot; the guard wraps everything, the UI files answer last, as they were
    when it was built (item 309, :mod:`dotagent.server.kept_pages`)."""
    assets: dict[str, KeptPage] = keep_assets()
    pages: KeptPages = keep_pages(STATIC_DIR, source=os.environ.get("DOT_WEB_SOURCE") == "1", assets=assets)
    app: FastAPI = FastAPI(title="Dot", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(
        health_router(ctx.notifications, functools.partial(awake_state, ctx.runtime.config, ctx.runtime.work_awake))
    )
    phones: PairedPhones = ctx.phones if ctx.phones is not None else PairedPhones.load(phones_path())
    app.include_router(proof_router(ctx.token, phones))
    app.include_router(system_router(ctx, pages.build, phones))
    app.include_router(restart_router())
    app.include_router(service_router())
    app.include_router(capabilities_router())
    app.include_router(about_router(ctx))
    app.include_router(mac_stats_router())
    app.include_router(backups_router(ctx))
    app.include_router(updates_router(ctx))
    app.include_router(doctor_router(ctx))
    app.include_router(desktop_app_router(ctx))
    app.include_router(runs_router(ctx))
    app.include_router(rewind_router(ctx))
    app.include_router(queue_router(ctx))
    app.include_router(reactions_router(ctx))
    app.include_router(tells_router(ctx))
    app.include_router(unscheduled_router(ctx))
    app.include_router(branch_router(ctx))
    app.include_router(agenda_router(ctx))
    app.include_router(iphone_router(ctx))
    app.include_router(phone_asks_router(ctx))
    app.include_router(access_router(ctx, phones, AccessReports.load(phone_access_path())))
    app.include_router(phone_lease_router(ctx))
    app.include_router(desktop_hold_router(ctx))
    app.include_router(payments_router(ctx))
    app.include_router(threads_router(ctx))
    app.include_router(rules_router(ctx))
    app.include_router(memories_router(ctx))
    app.include_router(drafts_router(ctx))
    app.include_router(schedules_router(ctx))
    app.include_router(proactive_router(ctx))
    app.include_router(standing_orders_router(ctx))
    app.include_router(agents_router(ctx))
    app.include_router(teams_router(ctx))
    app.include_router(team_hiding_router(ctx))
    app.include_router(teach_router(ctx))
    app.include_router(browser_router(ctx))
    app.include_router(connections_router(ctx))
    app.include_router(mcp_router(ctx))
    app.include_router(gallery_router(ctx))
    app.include_router(keys_router(ctx, phones))
    app.include_router(prompt_router(ctx))
    app.include_router(providers_router(ctx))
    app.include_router(websearch_router(ctx))
    app.include_router(themes_router())
    app.include_router(pages_router(ctx))
    app.include_router(saved_router(ctx))
    app.include_router(chat_gallery_router(ctx))
    looks: QuickLook = open_quick_look(looks_dir())
    app.include_router(files_router(ctx, looks))
    app.include_router(looks_router(looks))
    app.include_router(phone_router(ctx, phones))
    app.include_router(reports_router(ctx))
    app.include_router(phone_metrics_router(ctx, phones))
    app.include_router(channels_router(ctx))
    app.include_router(snapshots_router(ctx))
    app.include_router(watch_router(ctx))
    app.include_router(repair_router(ctx))
    app.include_router(assistant_router(ctx))
    app.include_router(accounts_router(ctx))
    app.include_router(vault_router(ctx))
    app.include_router(vault_items_router(ctx))
    app.include_router(voice_router(ctx.runtime.transcriber))
    cadence: bool = cadence_importable()
    app.include_router(talk_router(ctx, ctx.talk, read_cadence_control, cadence))

    @app.exception_handler(DotError)
    async def dot_error(request: Request, exc: DotError) -> JSONResponse:
        status: int = status_for(exc)
        # An error's context may hold an address with a key in it or an argument that is one (item 690): it is masked
        # here, for the response and the log alike, so that no route has to. The secrets Dot holds are read from the
        # env file, off the event loop.
        masked: JsonObject = await asyncio.to_thread(_masked_error_context, exc.context)
        if status == _SERVER_FAULT:
            log.error("request_failed", method=request.method, path=request.url.path, error=exc.message, context=masked)
        return _error_response(status, exc.message, masked)

    @app.exception_handler(HTTPException)
    async def framework_error(request: Request, exc: HTTPException) -> JSONResponse:
        """An answer of the web framework itself (no such path, a method a path does not take) in the shape of every
        other error of the API, with its headers."""
        return JSONResponse(
            ErrorView(message=str(exc.detail), context={"method": request.method, "path": request.url.path}).model_dump(
                mode="json", exclude_none=True
            ),
            status_code=exc.status_code,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        """What is wrong with each field, without the value that was refused: it may be a secret, an API key for one."""
        problems: list[JsonValue] = _JSON_LIST.validate_python(
            jsonable_encoder([{key: value for key, value in error.items() if key != "input"} for error in exc.errors()])
        )
        return _error_response(422, "the request is not valid", {"errors": problems})

    # Added before the guard, so that the guard wraps it and its answer carries the guard's headers (item 558).
    app.add_middleware(_AnswerFaults)
    # Inside the guard: a request it refuses is never read; one it lets through is held to its limit (item 942).
    app.add_middleware(
        BodyLimit,
        most=BODY_MOST,
        public_most=PUBLIC_BODY_MOST,
        guarded=needs_token,
        deadline_s=BODY_DEADLINE_S,
        floor_bytes_per_s=BODY_FLOOR_BYTES_PER_S,
    )
    app.add_middleware(_FirstWordRequest)
    app.add_middleware(
        LocalGuard,
        token=ctx.token,
        port=ctx.port,
        reach=frozenset(ctx.runtime.config.server.reach),
        phones=phones,
        held=partial(_phone_held, ctx),
        routes=app.routes,
    )
    # Added last to be the outermost layer, so that the pages' answers go through gzip as much as the API's (item 381).
    app.add_middleware(GzipExceptEventStreams)
    # The web app manifest has a type of its own that the platform's table may not know.
    mimetypes.add_type("application/manifest+json", ".webmanifest")
    app.routes.extend(asset_routes(KeptPages(assets, pages.build)))
    if cadence:
        # Cadence's page client, its worklets and its listening sounds (item 2652), for a call with Dot (item 2744).
        app.mount("/voice/static", _CadenceFiles(directory=cadence_static()), name="voice")
    # The web interface is mounted only when its index is among the kept pages (item 3399): with its files gone the
    # daemon still serves the API, shown pages and account callbacks, and `/` is a plain 404, never a 500.
    if "index.html" in pages.files:
        app.mount("/", ServedPages(pages), name="ui")
    return app
