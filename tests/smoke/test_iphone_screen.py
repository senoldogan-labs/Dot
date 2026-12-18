"""The iPhone's screen tools and its handover (item 2334), offline: a stand-in WebDriverAgent on this Mac answers the
real adapter and desk, and a served daemon takes the owner's answer. Nothing reaches a real phone or a model."""

import asyncio
import base64
import io
import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from PIL import Image

from dotagent.config import PhoneConfig, load_default_config
from dotagent.core.errors import ApprovalRejected, PhoneNotHanded, PhoneRuleRefused
from dotagent.phone.desk import PhoneDesk
from dotagent.phone.handover import PhoneHandover
from dotagent.phone.types import ActOutcome, LeaseEnd, PhoneStep, StepReview, TakeAsk
from dotagent.phone.wda import WdaClient

pytestmark = pytest.mark.asyncio

MESSAGES: str = "com.apple.MobileSMS"
SAFARI: str = "com.apple.mobilesafari"
ONE_PASSWORD: str = "com.1password.1password"
SOURCE: str = (Path(__file__).resolve().parents[1] / "fixtures" / "wda_messages_source.xml").read_text(encoding="utf-8")
_EMPTY: str = (
    '<XCUIElementTypeApplication name="{name}" label="{name}" visible="true" x="0" y="0" width="393" height="852">'
    '<XCUIElementTypeButton label="Open" visible="true" x="10" y="10" width="80" height="40"/>'
    "</XCUIElementTypeApplication>"
)


def _sign(key: ec.EllipticCurvePrivateKey, message: bytes) -> str:
    return base64.b64encode(key.sign(message, ec.ECDSA(hashes.SHA256()))).decode()


def _png() -> str:
    buffer: io.BytesIO = io.BytesIO()
    Image.new("RGB", (39, 85), (20, 40, 60)).save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode()


@dataclass
class Phone:
    """What the stand-in WebDriverAgent shows and has been asked: the app in front, whether it is locked and on its
    charger, and every request with its body."""

    url: str = ""
    front: str = MESSAGES
    # What an app's screen shows, where it is not the stand-in's own (item 2346).
    sources: dict[str, str] = field(default_factory=dict)
    locked: bool = False
    on_power: bool = True
    requests: list[tuple[str, str, str]] = field(default_factory=list)

    def acted(self) -> list[str]:
        return [path for method, path, _ in self.requests if method == "POST" and path != "/session"]

    def read(self) -> list[str]:
        return [
            path for method, path, _ in self.requests if method == "GET" and ("source" in path or "screenshot" in path)
        ]


@contextmanager
def _wda() -> Iterator[Phone]:
    holder: list[Phone] = []
    png: str = _png()

    class Handler(BaseHTTPRequestHandler):
        def _answer(self, value: object) -> None:
            payload: bytes = json.dumps({"value": value, "sessionId": "S1"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:
            phone: Phone = holder[0]
            phone.requests.append(("GET", self.path, ""))
            path: str = self.path.removeprefix("/session/S1")
            if path == "/status":
                self._answer({"ready": True})
            elif path == "/wda/locked":
                self._answer(phone.locked)
            elif path == "/wda/batteryInfo":
                self._answer({"level": 0.8, "state": 2 if phone.on_power else 1})
            elif path == "/wda/activeAppInfo":
                self._answer({"bundleId": phone.front, "name": phone.front.rsplit(".", 1)[-1]})
            elif path == "/source":
                shown: str = SOURCE if phone.front == MESSAGES else _EMPTY.format(name=phone.front)
                self._answer(phone.sources.get(phone.front, shown))
            elif path == "/screenshot":
                self._answer(png)
            else:
                self._answer(None)

        def do_POST(self) -> None:
            phone: Phone = holder[0]
            length: int = int(self.headers.get("Content-Length") or 0)
            body: str = self.rfile.read(length).decode() if length else ""
            phone.requests.append(("POST", self.path, body))
            path: str = self.path.removeprefix("/session/S1")
            if path == "/wda/apps/activate":
                phone.front = str(json.loads(body)["bundleId"])
            elif path == "/wda/unlock":
                phone.locked = False
            self._answer({"sessionId": "S1"} if path == "/session" else None)

        def log_message(self, format: str, *args: object) -> None:
            return None

    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    holder.append(Phone(url=f"http://127.0.0.1:{server.server_address[1]}"))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield holder[0]
    finally:
        server.shutdown()
        server.server_close()


class _Devices:
    async def is_available(self, udid: str) -> bool:
        return False

    async def launch(self, udid: str, bundle: str) -> None:
        return None


@dataclass
class Told:
    asked: list[TakeAsk] = field(default_factory=list)
    ended: list[tuple[str, LeaseEnd]] = field(default_factory=list)
    questions: asyncio.Queue[TakeAsk] = field(default_factory=asyncio.Queue)


async def _no_wait(seconds: float) -> None:
    return None


def _desk(phone: Phone, told: Told, take: str) -> PhoneDesk:
    base: PhoneConfig = load_default_config().phone
    config: PhoneConfig = base.model_copy(
        update={"enabled": True, "wda_urls": [phone.url], "take": take, "take_wait_s": 2.0, "settle_ms": 0}
    )

    async def announce(ask: TakeAsk) -> None:
        told.asked.append(ask)
        told.questions.put_nowait(ask)

    async def ended(run_id: str, why: LeaseEnd) -> None:
        told.ended.append((run_id, why))

    clock = asyncio.get_running_loop().time
    return PhoneDesk(
        config,
        WdaClient(config.wda_urls, 5.0),
        _Devices(),
        clock,
        PhoneHandover(clock, announce, ended),
        ("dots-mac.tail1234.ts.net",),
        _no_wait,
    )


async def _allowed(desk: PhoneDesk, told: Told, run_id: str) -> None:
    taking: asyncio.Task[object] = asyncio.create_task(desk.take(run_id, "thr", False))
    ask: TakeAsk = await asyncio.wait_for(told.questions.get(), 5.0)
    assert ask.run_id == run_id
    desk.handover.answer(ask.id, True, "phone_1")
    await taking


async def _let_through(review: StepReview) -> None:
    return None


async def test_nothing_is_read_or_sent_before_the_owner_hands_the_phone_over() -> None:
    told: Told = Told()
    with _wda() as phone:
        desk: PhoneDesk = _desk(phone, told, "ask")
        try:
            with pytest.raises(PhoneNotHanded):
                await desk.read_screen("run_a")
            with pytest.raises(PhoneNotHanded, match="did not answer"):
                await desk.take("run_a", "thr", True)
            assert len(told.asked) == 1 and told.asked[0].tainted
            # One question per run: the next call is refused at once, and no second question goes out.
            with pytest.raises(PhoneNotHanded, match="asked once"):
                await desk.take("run_a", "thr", True)
            outcome: ActOutcome = await desk.act("run_a", [PhoneStep(action="tap", x=5, y=5)], _let_through)
            assert outcome.reports[0].sent == "not_sent" and outcome.screen is None
            assert len(told.asked) == 1 and phone.read() == [] and phone.acted() == []
        finally:
            await desk.aclose()


async def test_after_allow_a_run_reads_and_a_send_the_gate_refuses_is_never_sent() -> None:
    told: Told = Told()
    with _wda() as phone:
        desk: PhoneDesk = _desk(phone, told, "ask")
        try:
            await _allowed(desk, told, "run_a")
            screen = await desk.read_screen("run_a")
            send: int = next(element.ref for element in screen.elements if element.label == "Send")
            judged: list[StepReview] = []

            async def refuse(review: StepReview) -> None:
                judged.append(review)
                raise ApprovalRejected("the owner said no", {})

            outcome: ActOutcome = await desk.act("run_a", [PhoneStep(action="tap", ref=f"p{send}")], refuse)
            assert judged and judged[0].role == "messaging" and judged[0].target is not None
            assert outcome.reports[0].sent == "not_sent" and "Not allowed" in (outcome.reports[0].refusal or "")
            assert phone.acted() == []
            # A plain tap goes, once.
            done: ActOutcome = await desk.act("run_a", [PhoneStep(action="tap", x=5, y=840)], _let_through)
            assert done.reports[0].sent == "sent" and phone.acted() == ["/session/S1/actions"]
        finally:
            await desk.aclose()


async def test_a_password_manager_and_dot_next_are_never_read_opened_or_cast() -> None:
    told: Told = Told()
    with _wda() as phone:
        desk: PhoneDesk = _desk(phone, told, "ask")
        try:
            await _allowed(desk, told, "run_a")
            await desk.read_screen("run_a")
            for bundle in (ONE_PASSWORD, "dev.dotagent.phone.next", "com.apple.shortcuts", "com.apple.Preferences"):
                opened: ActOutcome = await desk.act(
                    "run_a", [PhoneStep(action="open_app", bundle=bundle)], _let_through
                )
                assert opened.reports[0].sent == "not_sent" and "never" in (opened.reports[0].refusal or "")
            assert "/session/S1/wda/apps/activate" not in phone.acted()
            # The owner opened 1Password themselves and handed the phone over again: nothing of it is read or cast.
            phone.front = ONE_PASSWORD
            reads_before: int = len(phone.read())
            desk.handover.left("run_a", ONE_PASSWORD)
            with pytest.raises(PhoneRuleRefused, match="never read"):
                await desk.read_screen("run_a")
            assert await desk.frame("run_a") is None
            assert len(phone.read()) == reads_before
        finally:
            await desk.aclose()


async def test_the_owner_switching_apps_or_locking_takes_the_phone_back() -> None:
    told: Told = Told()
    with _wda() as phone:
        desk: PhoneDesk = _desk(phone, told, "ask")
        try:
            await _allowed(desk, told, "run_a")
            await desk.read_screen("run_a")
            assert await desk.frame("run_a") is not None
            phone.front = SAFARI
            with pytest.raises(PhoneNotHanded, match="took the iPhone back"):
                await desk.take("run_a", "thr", False)
            assert told.ended == [("run_a", "touched")] and desk.handover.lease is None
            await _allowed(desk, told, "run_b")
            await desk.read_screen("run_b")
            phone.front = MESSAGES
            assert await desk.frame("run_b") is None, "a frame of another app than Dot left ends the hold"
            assert told.ended[-1] == ("run_b", "touched")
        finally:
            await desk.aclose()


async def test_a_frame_while_a_batch_opens_an_app_tells_no_touch() -> None:
    """Item 2366: the live view's frame between two steps of a batch that changed apps saw another app than the one
    Dot left, ended the hold as touched, and the batch's next step fell as not held."""
    told: Told = Told()
    with _wda() as phone:
        desk: PhoneDesk = _desk(phone, told, "ask")
        try:
            await _allowed(desk, told, "run_a")
            await desk.read_screen("run_a")
            frames: list[tuple[bytes, str] | None] = []

            async def frame_then_let_through(review: StepReview) -> None:
                frames.append(await desk.frame("run_a"))

            steps: list[PhoneStep] = [PhoneStep(action="open_app", bundle=SAFARI), PhoneStep(action="tap", x=5, y=5)]
            outcome: ActOutcome = await desk.act("run_a", steps, frame_then_let_through)
            assert [report.sent for report in outcome.reports] == ["sent", "sent"]
            assert frames and frames[0] is not None and frames[0][1] == SAFARI
            assert told.ended == [] and desk.handover.lease is not None
            # Between batches a switch is the owner's again.
            phone.front = MESSAGES
            assert await desk.frame("run_a") is None and told.ended == [("run_a", "touched")]
        finally:
            await desk.aclose()


async def test_idle_on_the_charger_hands_the_phone_over_unasked_and_unplugging_takes_it_back() -> None:
    told: Told = Told()
    with _wda() as phone:
        desk: PhoneDesk = _desk(phone, told, "idle_only")
        try:
            lease = await desk.take("run_a", "thr", False)
            assert lease.given == "idle" and told.asked == []
            await desk.read_screen("run_a")
            phone.on_power = False
            with pytest.raises(PhoneNotHanded, match="left its charger"):
                await desk.take("run_a", "thr", False)
            with pytest.raises(PhoneNotHanded, match="not free"):
                await desk.take("run_b", "thr", False)
            assert told.asked == []
        finally:
            await desk.aclose()


def _app(name: str, inner: str) -> str:
    return (
        f'<XCUIElementTypeApplication name="{name}" label="{name}" visible="true" x="0" y="0" width="393" '
        f'height="852">{inner}</XCUIElementTypeApplication>'
    )


async def test_the_live_view_sends_no_frame_of_what_is_never_read_whatever_app_shows_it() -> None:
    """Item 2346, the independent security review of item 2339: a frame is judged by what the screen shows, not by the
    app in front alone: Dot's web UI in Safari, Settings' Passwords pane and Notification Center listing Dot Next's
    notices send none, and an ordinary page does."""
    told: Told = Told()
    with _wda() as phone:
        desk: PhoneDesk = _desk(phone, told, "ask")
        try:
            await _allowed(desk, told, "run_a")
            await desk.read_screen("run_a")
            url_bar: str = '<XCUIElementTypeTextField name="URL" value="{host}" visible="true" width="9" height="9"/>'
            shown: list[tuple[str, str]] = [
                (SAFARI, _app("Safari", url_bar.format(host="dots-mac.tail1234.ts.net"))),
                (
                    "com.apple.Preferences",
                    _app(
                        "Settings",
                        '<XCUIElementTypeNavigationBar name="Passwords" visible="true" width="393" height="90"/>',
                    ),
                ),
                (
                    "com.apple.springboard",
                    _app(
                        "SpringBoard",
                        '<XCUIElementTypeCell label="Dot Next, Dot asks" visible="true" width="393" height="80"/>',
                    ),
                ),
            ]  # fmt: skip
            for bundle, source in shown:
                phone.front, phone.sources[bundle] = bundle, source
                desk.handover.left("run_a", bundle)
                assert await desk.frame("run_a") is None, bundle
            phone.front = SAFARI
            phone.sources[SAFARI] = _app("Safari", url_bar.format(host="example.com"))
            desk.handover.left("run_a", SAFARI)
            framed = await desk.frame("run_a")
            assert framed is not None and framed[1] == SAFARI
        finally:
            await desk.aclose()
