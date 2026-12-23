"""Live Mac control from the phone, slice 2 (item 3501): five inert routes over remote_hold. A paired phone signs
its enable and each hold with its registered Face ID key; input batches are receipts only, nothing posts input. A hold
is given only with the Mac's own input watched, which ends it (item 3774)."""

import asyncio
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Annotated, cast

from fastapi import APIRouter, Request, Response
from pydantic import Field

from dotagent.core.errors import DesktopError, DotError, InvalidValueError, NotFoundError, PhoneRefused, RunConflict
from dotagent.core.logs import get_logger
from dotagent.core.paths import failsafe_path, payment_keys_path
from dotagent.core.types import FrozenModel
from dotagent.desktop.hand import watch_the_mac
from dotagent.desktop.remote_hold import (
    Challenge,
    HoldRefused,
    InputClass,
    Lease,
    RemoteHold,
    Scope,
    TargetFacts,
    told_at,
)
from dotagent.desktop.safety import system_prompt_shown
from dotagent.desktop.types import AppInfo, WindowInfo
from dotagent.payments.keys import KeysFile, PaymentKeys, key_waits, phone_signed, untrusted_face_id
from dotagent.server.context import ServerContext
from dotagent.server.routes_phone import asking_phone

log = get_logger(__name__)


class RemoteInputBody(FrozenModel):
    enabled: bool
    nonce: str = Field(default="", max_length=256)
    expires_at: int = 0
    signature: str = Field(default="", max_length=4096)


class ScopeBody(FrozenModel):
    display: str
    input_classes: list[str]
    max_duration_s: int


class HoldBody(ScopeBody):
    hold_id: str
    signature: str = Field(max_length=4096)


class InputBody(FrozenModel):
    kind: str
    count: int = Field(ge=1, le=1000)
    frame_generation: int | None = None
    pressed: list[Annotated[str, Field(max_length=32)]] = Field(default_factory=list, max_length=64)


class HoldView(FrozenModel):  # one answer shape for the five routes; unanswered fields stay ``None``
    enabled: bool | None = None
    hold_id: str | None = None
    nonce: str | None = None
    expires_at: int | None = None
    scope_hash: str | None = None
    accepted: int | None = None
    warning: str | None = None


class HoldStatus(FrozenModel):
    warning: str | None


@asynccontextmanager
async def _mapped() -> AsyncIterator[None]:
    try:
        yield
    except HoldRefused as error:
        kind: type[DotError] = {403: PhoneRefused, 404: NotFoundError, 409: RunConflict}.get(error.status, PhoneRefused)
        raise kind(error.reason, {}) from error


def _scope(body: ScopeBody) -> Scope:
    if not set(body.input_classes) <= {"pointer", "keyboard"}:
        raise InvalidValueError("an input class is pointer or keyboard", {})
    try:
        return Scope(body.display, cast(frozenset[InputClass], frozenset(body.input_classes)), body.max_duration_s)
    except ValueError as error:
        raise InvalidValueError(str(error), {}) from error


def _real_facts() -> TargetFacts:
    """What the Mac shows and takes keys for now (item 3771: secure event input and macOS's own prompts too)."""
    try:
        from dotagent.desktop import apps, screen

        listed: tuple[AppInfo, ...] = apps.list_apps()
        windows: tuple[WindowInfo, ...] = screen.windows_on_screen()
        if not windows:  # the menu bar alone is one: a list of none was not read (item 3825)
            raise DesktopError("macOS listed no window on the screen", {})
        front: AppInfo | None = next((app for app in listed if app.frontmost), None)
        return TargetFacts(
            screen.screen_state(windows),
            front.name if front is not None else "",
            front.bundle_id if front is not None else None,
            screen.secure_event_input(),
            system_prompt_shown(windows, {app.pid: app.bundle_id for app in listed}),
        )
    except (DesktopError, ImportError, OSError) as error:  # a broken probe refuses the hold, never allows it
        log.warning("desktop_hold_facts_unavailable", error_type=type(error).__name__, error=str(error))
        return TargetFacts("unavailable", "", None, False, False)


class _HoldDeps:  # the hold, its lock and the registered keys as last read; a pending key never verifies
    def __init__(self, hold: RemoteHold) -> None:
        self.hold: RemoteHold = hold
        self.lock: asyncio.Lock = asyncio.Lock()
        self.keys: KeysFile = KeysFile(phones={}, passkeys=[])
        hold.set_verify(self.verify)

    def verify(self, phone_id: str, message: bytes, signature: str) -> bool:
        return phone_signed(self.keys, phone_id, message, signature)

    async def refresh(self) -> None:
        self.keys = await asyncio.to_thread(PaymentKeys(payment_keys_path()).read)
        self.hold.set_verify(self.verify)

    async def facts(self) -> TargetFacts:
        return self.hold.facts() if self.hold.facts is not None else await asyncio.to_thread(_real_facts)

    def watch_hand(self, lease: Lease) -> None:
        """Have the owner's own mouse or keyboard end ``lease`` (item 3774): a Mac that cannot be watched gives none."""
        watched: bool = False
        try:
            if self.hold.watch is not None:
                self.hold.watch(lease)
            else:
                watch_the_mac(self.hold, lease)
            watched = True
        except (DesktopError, ImportError, OSError) as error:
            log.warning("desktop_hold_unwatched", error_type=type(error).__name__, error=str(error))
            reason: str = error.message if isinstance(error, DesktopError) else str(error)
            raise RunConflict(f"no hold starts: {reason}", {}) from error
        finally:
            if not watched:  # whatever failed, a lease nobody watches does not stay
                self.hold.unwatched(lease)

    def refuse_failsafe(self) -> None:
        if failsafe_path().exists():
            log.info("desktop_hold_refused", reason="the failsafe is engaged")
            raise RunConflict("the failsafe is engaged, so no hold starts or takes input", {})


@contextmanager
def _naming_a_waiting_key(deps: _HoldDeps, phone_id: str) -> Iterator[None]:
    """A signed request refused to a phone whose key Dot does not trust yet says so (item 3947)."""
    try:
        yield
    except HoldRefused as error:
        if error.status == 403 and key_waits(deps.keys, phone_id):
            raise untrusted_face_id() from error
        raise


def _enable_routes(router: APIRouter, deps: _HoldDeps) -> None:
    @router.post("/desktop/remote-input")
    async def remote_input(body: RemoteInputBody, http: Request) -> HoldView:
        phone: str = asking_phone(http)
        async with deps.lock, _mapped():
            if not body.enabled:
                deps.hold.disable(phone)
                return HoldView(enabled=False, nonce=None, expires_at=None)
            if not body.signature:
                nonce, expires_at, _message = deps.hold.enable_challenge(phone, deps.hold.now())
                return HoldView(enabled=False, nonce=nonce, expires_at=expires_at)
            await deps.refresh()
            with _naming_a_waiting_key(deps, phone):
                deps.hold.enable(phone, body.nonce, body.expires_at, body.signature, deps.hold.now())
            return HoldView(enabled=True, nonce=None, expires_at=None)


def _hold_routes(router: APIRouter, deps: _HoldDeps) -> None:
    @router.get("/desktop/hold")
    async def status(http: Request) -> HoldStatus:
        asking_phone(http)
        return HoldStatus(warning=deps.hold.shell_restart_warning)

    @router.post("/desktop/hold/challenge")
    async def challenge(body: ScopeBody, http: Request) -> HoldView:
        phone: str = asking_phone(http)
        async with deps.lock, _mapped():
            issued: Challenge = deps.hold.challenge(phone, _scope(body), deps.hold.now())
            return HoldView(hold_id=issued.hold_id, nonce=issued.nonce, expires_at=issued.expires_at,
                            scope_hash=issued.scope_hash)  # fmt: skip

    @router.post("/desktop/hold")
    async def start(body: HoldBody, http: Request) -> HoldView:
        phone: str = asking_phone(http)
        async with deps.lock, _mapped():
            scope: Scope = _scope(body)
            deps.refuse_failsafe()
            await deps.refresh()
            facts = await deps.facts()
            deps.refuse_failsafe()
            # What the watch sees waits for the hold's lock, so it ends the lease just given.
            with _naming_a_waiting_key(deps, phone), deps.hold.mutex:
                lease: Lease = deps.hold.start(phone, body.hold_id, scope, body.signature, facts, deps.hold.now())
                deps.watch_hand(lease)
            return HoldView(hold_id=lease.hold_id, expires_at=told_at(lease.expires_at, deps.hold.now(), time.time()),
                            warning=deps.hold.shell_restart_warning)  # fmt: skip

    @router.post("/desktop/hold/{hold_id}/input")
    async def record(hold_id: str, body: InputBody, http: Request) -> HoldView:
        phone: str = asking_phone(http)
        if body.kind not in ("pointer", "keyboard"):
            raise InvalidValueError("an input kind is pointer or keyboard", {})
        async with deps.lock, _mapped():
            kind: InputClass = cast(InputClass, body.kind)
            facts = await deps.facts()
            deps.refuse_failsafe()
            with deps.hold.mutex:  # an agent worker may lazily expire the lease at its cap
                deps.hold.record_input(phone, hold_id, kind, body.count, body.frame_generation, tuple(body.pressed),
                                       facts, deps.hold.now())  # fmt: skip
                expires_at: float = cast(Lease, deps.hold.lease).expires_at
                return HoldView(accepted=body.count, expires_at=told_at(expires_at, deps.hold.now(), time.time()))

    @router.delete("/desktop/hold/{hold_id}")
    async def drop(hold_id: str, http: Request) -> Response:
        phone: str = asking_phone(http)
        async with deps.lock, _mapped():
            deps.hold.end(phone, hold_id, deps.hold.now(), "drop")
            return Response(status_code=204)


def desktop_hold_router(ctx: ServerContext) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")
    deps: _HoldDeps = _HoldDeps(ctx.remote_hold)
    _enable_routes(router, deps)
    _hold_routes(router, deps)
    return router
