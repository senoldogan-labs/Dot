"""Pushes to Dot's iPhone app through APNs (item 997, docs/phone.md): the alerts of the owner's runs, and the
Live Activity of the owner's runs on the lock screen and in the Dynamic Island, which the app opens and the daemon
updates.

The daemon signs with the APNs key of ``[apns]`` (a .p8 file kept outside Dot's home, which no run reads), whose
token it makes anew every 50 minutes or when APNs reports it expired. The key is read
when the sender is made and lives in this process alone: it is never logged, returned or written anywhere.

Apple reads what APNs carries: an alert carries its title alone (``Open Dot to
see it``), and a Live Activity the first 40 characters of its chat's title, which is what makes it worth seeing.

The pure parts (the payloads, the token's claims) are apart from the one that talks to Apple (:class:`ApnsSender` and
its :class:`ApnsTransport`), which the tests replace."""

import asyncio
import base64
import json
import time
from collections.abc import Mapping
from http import HTTPStatus
from pathlib import Path
from typing import Literal, Protocol

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from pydantic import BaseModel, ValidationError

from dotagent.config import ApnsConfig
from dotagent.core.errors import ConfigError, DotError
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.notify.live_now import LiveKind
from dotagent.store.models import ApnsEnvironment

log = get_logger(__name__)

HOSTS: dict[ApnsEnvironment, str] = {
    "sandbox": "https://api.sandbox.push.apple.com",
    "production": "https://api.push.apple.com",
}
# How long a provider token is used before a new one is made: APNs refuses one older than an hour.
TOKEN_EVERY_S: float = 50 * 60.0
# The category of an approval the lock screen may answer (items 1008 and 3726). It offers to refuse alone: Dot Next's
# notification service extension gives the notification the category that also allows, once it has put the step's
# summary on it. A build of the app that does not register this category offers no action.
APPROVAL_CATEGORY: str = "DOT_APPROVAL_REFUSE"
# What an alert says under its title: nothing of what happened, which Apple would read.
ALERT_BODY: str = "Open Dot to see it."
# What the alert that comes with a Live Activity started by push says (item 1425): Apple requires one, so that a person
# is told of an activity they did not start; fixed, like every alert's words.
START_TITLE: str = "Dot is working"
# The type of the activity's attributes, as the app declares it (``DotFleetAttributes``).
ATTRIBUTES_TYPE: str = "DotFleetAttributes"
DOT_NEXT_TOPIC: str = "dev.dotagent.phone.next"
# How much of a chat's title a Live Activity shows.
TITLE_CHARS: int = 40
# How long a Live Activity of a run whose end never came stays before iOS marks it stale.
STALE_AFTER_S: float = 4 * 3600.0
# How long a run that ended stays a row of the Live Activity (item 1093), and how long the activity of runs that all
# ended stays on the lock screen.
DISMISS_AFTER_S: float = 15 * 60.0
# The one Live Activity of a phone (item 1093): every run of the owner's a row of it. The key its token
# is kept under (``live_activities.run_id``) and the id in its attributes.
FLEET_ID: str = "fleet"
# The rows the activity shows at most: the runs at work first, then those that ended last. A lock screen holds about so
# many lines.
FLEET_ROWS: int = 4
# What APNs answers about a token that is no use any more: the app was removed, or the token is of another topic or
# environment. The device is forgotten.
_GONE_REASONS: frozenset[str] = frozenset({"BadDeviceToken", "Unregistered", "DeviceTokenNotForTopic"})
_GONE_STATUS: int = 410
_JWT_PARTS: int = 32

type LiveStatus = Literal["working", "waiting", "done", "failed"]
type PushType = Literal["alert", "liveactivity", "background"]
# How soon APNs delivers a push: at once (10, an alert, a start, a wait, an end), or when it suits the phone's battery
# (5, a step of a run at work, which comes often; Apple limits the pushes of priority 10 a Live Activity takes).
type PushPriority = Literal["10", "5"]


class LiveState(FrozenModel):
    """One run as a row of the Live Activity, as the app's ``DotFleetAttributes.Row`` reads it."""

    runId: str
    title: str
    agent: str
    status: LiveStatus
    kind: LiveKind
    line: str
    startedAt: float


class FleetState(FrozenModel):
    """What the Live Activity shows (item 1093), as the app's ``DotFleetAttributes.ContentState`` reads it: how many
    runs are at work (working or waiting for the owner) and the rows, at most :data:`FLEET_ROWS`."""

    active: int
    rows: tuple[LiveState, ...]


class ApnsReply(FrozenModel):
    """What APNs answered: its status and, when it refused, its reason (``BadDeviceToken``)."""

    status: int
    reason: str


class ApnsRefusal(BaseModel):
    """What APNs answers when it refuses a push: ``{"reason": "BadDeviceToken"}`` (and, for a gone token, when)."""

    reason: str


class ApnsError(DotError):
    """APNs refused a push, or could not be reached."""


class ApnsNotSent(ApnsError):
    """A push that surely did not reach the phone: APNs was not connected to, or answered that it did not take it
    (item 3880)."""


class ApnsTransport(Protocol):
    """Where a push goes: APNs over HTTP/2, or a stand-in in the tests."""

    async def post(self, url: str, headers: Mapping[str, str], body: bytes) -> ApnsReply: ...


def gone(reply: ApnsReply) -> bool:
    """Whether APNs said the token is no use any more."""
    return reply.status == _GONE_STATUS or reply.reason in _GONE_REASONS


def short_title(title: str) -> str:
    """A chat's title as a Live Activity shows it: one line, at most :data:`TITLE_CHARS` characters."""
    line: str = " ".join(title.split())
    return line if len(line) <= TITLE_CHARS else line[: TITLE_CHARS - 1].rstrip() + "…"


def addressed(payload: JsonObject, phone_id: str) -> JsonObject:
    """``payload``, an alert or a wake, naming the pairing it is for (item 3657): Dot Next opens, answers and wakes for
    a push of the Mac it is paired with now alone. The id is the public part of the phone's key."""
    return {**payload, "phone": phone_id}


def alert_payload(title: str, route: str) -> JsonObject:
    """An alert: its title, the line that says to open Dot, and the route a tap opens."""
    return {"aps": {"alert": {"title": title, "body": ALERT_BODY}, "sound": "default"}, "route": route}


def localized_alert_payload(title: str, route: str) -> JsonObject:
    """A DotNext alert resolved from the app's string catalogue using the phone's chosen language. The app's
    notification service extension puts Dot's face on it before it shows (``mutable-content``, item 4344)."""
    aps: JsonObject = {
        "alert": {"title-loc-key": title, "loc-key": ALERT_BODY},
        "sound": "default",
        "mutable-content": 1,
    }
    return {"aps": aps, "route": route}


def badged(payload: JsonObject, count: int) -> JsonObject:
    """``payload``, an alert, with the app's badge set to ``count``: how many things wait on the owner (item 1422), a
    number and nothing of what they are."""
    aps: object = payload.get("aps")
    if not isinstance(aps, dict):
        raise ApnsError("an alert has no aps dictionary to put the badge in", {"keys": ", ".join(sorted(payload))})
    return {**payload, "aps": {**aps, "badge": count}}


def approval_payload(title: str, route: str, approval_id: str) -> JsonObject:
    """The alert of an approval a run waits for (item 1008), which the app's notification answers on the lock screen,
    each answer after Face ID (:data:`APPROVAL_CATEGORY`). It carries the approval's id, never what it asks."""
    return _approval({"title": title, "body": ALERT_BODY}, route, approval_id)


def localized_approval_payload(title: str, route: str, approval_id: str) -> JsonObject:
    """Dot Next's approval alert (item 3603): the same category and id, with the title and body resolved from the
    app's string catalogue in the phone's language, as its other task alerts are."""
    payload: JsonObject = _approval({"title-loc-key": title, "loc-key": ALERT_BODY}, route, approval_id)
    aps: object = payload["aps"]
    assert isinstance(aps, dict)
    return {**payload, "aps": {**aps, "mutable-content": 1}}


def _approval(alert: JsonObject, route: str, approval_id: str) -> JsonObject:
    return {
        "aps": {"alert": alert, "sound": "default", "category": APPROVAL_CATEGORY},
        "route": route,
        "approval_id": approval_id,
    }


# What a background push that wakes Dot Next for Dot's asks carries (item 2335): no alert, nothing of the ask, which the
# app takes from the daemon over its own link.
WAKE_PAYLOAD: JsonObject = {"aps": {"content-available": 1}, "dot": "asks"}


def live_update_payload(state: FleetState, now: float) -> JsonObject:
    """The push that changes the Live Activity."""
    return {
        "aps": {
            "timestamp": int(now),
            "event": "update",
            "content-state": state.model_dump(),
            "stale-date": int(now + STALE_AFTER_S),
        }
    }


def live_start_payload(state: FleetState, now: float, phone_id: str) -> JsonObject:
    """The push that starts the Live Activity on a phone whose app is not showing one (item 1425, iOS 17.2 and later),
    sent to the phone's push-to-start token: ``event`` ``start``, the activity's type and its attributes
    (``{"fleetId": "fleet"}`` and ``phone``, the pairing it is for: Dot Next ends one of a Mac it left, item 3657), the
    state it opens with, and the alert Apple requires of a start, a fixed title and the
    fixed line (Apple's "Starting and updating Live Activities with ActivityKit push notifications", under "Construct
    the payload that starts a Live Activity"). ``input-push-token`` ``1`` is what that page gives iOS 18 and later to
    start an activity "and receive a new push token": the app needs the activity's own token to send it to the daemon
    (``POST /api/phone/apns/activity``), and the daemon updates the activity by it from then on. A phone on iOS 17.2
    has no such key to read and starts the activity as before. It carries no sound: a start is not worth waking anyone
    for."""
    return _live_start(state, now, phone_id, {"title": START_TITLE, "body": ALERT_BODY})


def localized_live_start_payload(state: FleetState, now: float, phone_id: str) -> JsonObject:
    return _live_start(state, now, phone_id, {"title": {"loc-key": START_TITLE}, "body": {"loc-key": ALERT_BODY}})


def _live_start(state: FleetState, now: float, phone_id: str, alert: JsonObject) -> JsonObject:
    return {
        "aps": {
            "timestamp": int(now),
            "event": "start",
            "content-state": state.model_dump(),
            "attributes-type": ATTRIBUTES_TYPE,
            "attributes": {"fleetId": FLEET_ID, "phone": phone_id},
            "input-push-token": 1,
            "alert": alert,
            "stale-date": int(now + STALE_AFTER_S),
        }
    }


def live_end_payload(state: FleetState, now: float) -> JsonObject:
    """The push that ends the Live Activity once no run is left to show: it goes from the lock screen at once."""
    return {
        "aps": {
            "timestamp": int(now),
            "event": "end",
            "content-state": state.model_dump(),
            "dismissal-date": int(now),
        }
    }


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def provider_token(key: ec.EllipticCurvePrivateKey, key_id: str, team_id: str, issued_at: int) -> str:
    """The ES256 token APNs takes as the provider's: the key's id in its head, the team and when it was made in its
    claims, the signature as the two 32-byte halves JWT wants (not the DER the library gives)."""
    head: str = _b64url(json.dumps({"alg": "ES256", "kid": key_id}, separators=(",", ":")).encode())
    claims: str = _b64url(json.dumps({"iss": team_id, "iat": issued_at}, separators=(",", ":")).encode())
    signing: bytes = f"{head}.{claims}".encode("ascii")
    r, s = decode_dss_signature(key.sign(signing, ec.ECDSA(hashes.SHA256())))
    return f"{head}.{claims}.{_b64url(r.to_bytes(_JWT_PARTS, 'big') + s.to_bytes(_JWT_PARTS, 'big'))}"


def load_key(path: Path) -> ec.EllipticCurvePrivateKey:
    """The APNs key at ``path``: a P-256 private key in PEM, as Apple gives it. Raises :class:`ConfigError` naming the
    path, never the key, when it is missing or of another kind."""
    try:
        key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    except (OSError, ValueError) as error:
        raise ConfigError("the APNs key cannot be read", {"path": str(path), "error": type(error).__name__}) from error
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ConfigError("the APNs key is not a P-256 key", {"path": str(path)})
    return key


class HttpTransport:
    """APNs over HTTP/2 (httpx with ``h2``), one connection kept for every push, as Apple asks."""

    def __init__(self) -> None:
        import httpx

        self._client: httpx.AsyncClient = httpx.AsyncClient(http2=True, timeout=10.0)

    async def post(self, url: str, headers: Mapping[str, str], body: bytes) -> ApnsReply:
        import httpx

        try:
            answer: httpx.Response = await self._client.post(url, headers=dict(headers), content=body)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as error:
            # Raised before the request is written. Any later failure may have delivered it.
            raise ApnsNotSent("APNs could not be connected to", {"url": url, "error": str(error)}) from error
        except httpx.HTTPError as error:
            raise ApnsError("APNs could not be reached", {"url": url, "error": str(error)}) from error
        if answer.status_code == 200:
            return ApnsReply(status=200, reason="")
        try:
            refusal: ApnsRefusal = ApnsRefusal.model_validate_json(answer.content)
        except ValidationError as error:
            raise ApnsError(
                "APNs refused a push with an answer that is not its own",
                {"url": url, "status": answer.status_code, "body": answer.text[:200]},
            ) from error
        return ApnsReply(status=answer.status_code, reason=refusal.reason)

    async def aclose(self) -> None:
        await self._client.aclose()


class ApnsSender:
    """Sends pushes to the app with the key of ``config``, through ``transport``."""

    def __init__(self, config: ApnsConfig, key: ec.EllipticCurvePrivateKey, transport: ApnsTransport) -> None:
        self._config: ApnsConfig = config
        self._key: ec.EllipticCurvePrivateKey = key
        self._transport: ApnsTransport = transport
        self._token: str = ""
        self._token_at: float = 0.0
        self._unconfirmed: str | None = None
        self._lock: asyncio.Lock = asyncio.Lock()

    @property
    def topic(self) -> str:
        return self._config.topic

    async def _bearer(self, rejected: str | None) -> str:
        async with self._lock:
            now: float = time.time()
            # A late refusal of the old token must not replace the new one another send already obtained.
            replace = self._token == rejected and self._token != self._unconfirmed
            if self._token == "" or replace or now - self._token_at >= TOKEN_EVERY_S:
                self._token = provider_token(self._key, self._config.key_id, self._config.team_id, int(now))
                self._token_at = now
                # A refused replacement must not double every later attempt of the same Live Activity.
                self._unconfirmed = self._token if replace else None
            return self._token

    async def send(
        self,
        environment: ApnsEnvironment,
        device_token: str,
        push_type: PushType,
        priority: PushPriority,
        payload: JsonObject,
    ) -> ApnsReply:
        """Post ``payload`` to the device of ``device_token`` at ``priority``; a Live Activity's at its own topic."""
        topic: str = (
            f"{self._config.topic}.push-type.liveactivity" if push_type == "liveactivity" else self._config.topic
        )
        bearer: str = await self._bearer(None)
        headers: dict[str, str] = {
            "authorization": f"bearer {bearer}",
            "apns-topic": topic,
            "apns-push-type": push_type,
            "apns-priority": priority,
        }
        url: str = f"{HOSTS[environment]}/3/device/{device_token}"
        body: bytes = json.dumps(payload).encode("utf-8")
        reply: ApnsReply = await self._transport.post(url, headers, body)
        if reply.status == HTTPStatus.FORBIDDEN and reply.reason == "ExpiredProviderToken":
            # Before its time only when this Mac's clock is wrong, so it is told even when the second try goes through.
            log.warning("apns_token_expired", push_type=push_type)
            renewed: str = await self._bearer(bearer)
            if renewed != bearer:
                bearer = renewed
                reply = await self._transport.post(url, {**headers, "authorization": f"bearer {bearer}"}, body)
        if reply.status == HTTPStatus.OK and self._unconfirmed == bearer:
            self._unconfirmed = None
        if reply.status != 200 and not gone(reply):
            log.warning("apns_refused", status=reply.status, reason=reply.reason, push_type=push_type)
        return reply


def read_key(config: ApnsConfig) -> ec.EllipticCurvePrivateKey:
    """The APNs key of ``config``'s ``key_path`` (see :func:`load_key`)."""
    return load_key(Path(config.key_path).expanduser())


def apns_set(config: ApnsConfig) -> bool:
    """Whether ``config`` names a key: without one the app gets no pushes, and no connection to Apple is made."""
    return config.key_path != "" and config.key_id != "" and config.team_id != ""
