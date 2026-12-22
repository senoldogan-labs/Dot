"""What a phone's key may not do (item 678), on a served daemon: what is shown or connected on the Mac alone answers
the installation's token, not a phone's key, whatever Host header the phone's request writes (the eye of the vault
answered a phone's key with a loopback Host before); and a phone's key cannot widen for good what runs may do without
asking: add a connected app, switch the sandbox off, or add a rule that lets steps through (the extra checker may be
switched on and off from the phone, item 3191). What
narrows stays open to it, and so does yolo, the owner's to use from wherever they are: a schedule, a loop or an agent
kept in yolo. The Mac's token does it all. No network and no model service is used."""

import asyncio
import base64
import dataclasses
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from structlog.testing import capture_logs

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.core.errors import DesktopError
from dotagent.core.notify import Notifier
from dotagent.core.paths import ensure_layout
from dotagent.events import FREE_MODE_SWITCHED_EVENT, SYSTEM_RUN_ID
from dotagent.notify.apns import FLEET_ID
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.models import EventRecord, PushSubscription

pytestmark = pytest.mark.asyncio

TOKEN: str = "phone-limits-test-token"
TAILNET_NAME: str = "dot-mac.tailnet-test.ts.net"


@pytest.fixture
def own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home: Path = tmp_path / "home"
    monkeypatch.setenv("DOT_HOME", str(home))
    monkeypatch.setenv("DOT_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    ensure_layout()
    return home


async def _untold(title: str, message: str) -> None:
    """The notifier of a daemon that must tell the Mac nothing."""
    raise AssertionError(f"the Mac was told {title!r}: {message!r}")


@asynccontextmanager
async def _served(home: Path, notify: Notifier) -> AsyncIterator[tuple[httpx.AsyncClient, int, Runtime]]:
    """A daemon on ``home`` that a reverse proxy presents as ``TAILNET_NAME``, whose notifications to the Mac go to
    ``notify``: a client of its API, its port and its runtime."""
    await asyncio.to_thread(
        (home / "config.toml").write_text,
        f'[browser]\nheadless = true\n\n[server]\nreach = ["{TAILNET_NAME}"]\n',
        encoding="utf-8",
    )
    runtime: Runtime = dataclasses.replace(await build_runtime(load_config(home / "config.toml")), notify=notify)
    manager: RunManager = RunManager(runtime)
    try:
        stopping: asyncio.Event = asyncio.Event()
        listener = bind_listener("127.0.0.1", 0)
        port: int = listener.getsockname()[1]
        context: ServerContext = ServerContext(
            runtime=runtime,
            manager=manager,
            scheduler=None,
            token=TOKEN,
            host="127.0.0.1",
            port=port,
            started_at=time.time(),
            stopping=stopping,
        )
        server: DotServer = DotServer(serving_config(create_app(context)), stopping)
        serving: asyncio.Task[None] = asyncio.create_task(server.serve(sockets=[listener]))
        while not server.started:
            assert not serving.done(), "the server stopped while starting"
            await asyncio.sleep(0.05)
        try:
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}/api", timeout=30.0) as client:
                yield client, port, runtime
        finally:
            server.should_exit = True
            stopping.set()
            await serving
    finally:
        await manager.shutdown()
        await close_runtime(runtime)


async def _phone_key(client: httpx.AsyncClient) -> str:
    code: str = (await client.post("/phone/pairing", headers={"Authorization": f"Bearer {TOKEN}"})).json()["code"]
    paired: httpx.Response = await client.post(
        "/phone/pair", json={"code": code}, headers={"Host": TAILNET_NAME, "Origin": f"https://{TAILNET_NAME}"}
    )
    return str(paired.json()["token"])


async def test_a_phone_key_is_not_this_mac_whatever_host_it_writes(own_home: Path) -> None:
    async with _served(own_home, _untold) as (client, port, _):
        key: str = await _phone_key(client)
        # The Host of this Mac's own address, as a client can write it through the tailnet's proxy.
        phone: dict[str, str] = {"Authorization": f"Bearer {key}", "Host": f"127.0.0.1:{port}"}
        mac: dict[str, str] = {"Authorization": f"Bearer {TOKEN}"}
        revealed: httpx.Response = await client.post(
            "/vault/items/no-such-item/reveal", json={"part": "password"}, headers=phone
        )
        assert revealed.status_code == 403 and "on the Mac itself" in revealed.json()["message"]
        # The Mac's token gets past the check: there is no such item.
        assert (
            await client.post("/vault/items/no-such-item/reveal", json={"part": "password"}, headers=mac)
        ).status_code == 404
        mac_only: list[tuple[str, dict[str, str]]] = [
            ("/vault/connect", {}),
            ("/accounts/google/start", {}),
            ("/voice/allow", {"pane": "microphone"}),
        ]
        for path, body in mac_only:
            answer: httpx.Response = await client.post(path, json=body, headers=phone)
            assert answer.status_code in (403, 422) and "Mac" in answer.json()["message"], (path, answer.text)


async def test_a_phone_key_cannot_widen_for_good_what_runs_do_unasked(own_home: Path) -> None:
    async with _served(own_home, _untold) as (client, _, _):
        key: str = await _phone_key(client)
        phone: dict[str, str] = {"Authorization": f"Bearer {key}"}
        mac: dict[str, str] = {"Authorization": f"Bearer {TOKEN}"}
        widening: list[tuple[str, str, dict[str, object]]] = [
            ("POST", "/mcp/servers", {"service": None, "name": "x", "address": "npx x", "origin": "http://a"}),
            ("PUT", "/shell/sandbox", {"sandbox": False}),
            ("POST", "/rules", {"behavior": "allow", "tool_glob": "shell", "match_regex": "", "description": ""}),
        ]
        for method, path, body in widening:
            refused: httpx.Response = await client.request(method, path, json=body, headers=phone)
            assert refused.status_code == 403 and "a phone cannot" in refused.json()["message"], (path, refused.text)
        narrowing: list[tuple[str, str, dict[str, object]]] = [
            ("POST", "/schedules", {"name": "n", "goal": "g", "cron": "0 9 * * *", "approvals": "ask"}),
            ("POST", "/rules", {"behavior": "ask", "tool_glob": "shell", "match_regex": "", "description": ""}),
            # yolo is the owner's to use from wherever they are (the owner's word on item 678): a schedule or an agent
            # in yolo is made from the phone as on the Mac.
            ("POST", "/schedules", {"name": "y", "goal": "g", "cron": "0 9 * * *", "approvals": "yolo"}),
            (
                "POST",
                "/agents",
                {"name": "a", "role": "", "instructions": "", "effort": None, "approvals": "yolo"},
            ),
        ]
        for method, path, body in narrowing:
            allowed: httpx.Response = await client.request(method, path, json=body, headers=phone)
            assert allowed.status_code == 201, (path, allowed.text)
        # Free mode switched off narrows: a phone may (item 922).
        off: httpx.Response = await client.put("/policy/free", json={"free": False}, headers=phone)
        assert off.status_code == 200 and off.json() == {"free": False}, off.text
        rule: httpx.Response = await client.post(
            "/rules",
            json={"behavior": "allow", "tool_glob": "shell", "match_regex": "", "description": ""},
            headers=mac,
        )
        assert rule.status_code == 201
        rule_id: str = rule.json()["id"]
        await client.patch(f"/rules/{rule_id}", json={"enabled": False}, headers=mac)
        switched: httpx.Response = await client.patch(f"/rules/{rule_id}", json={"enabled": True}, headers=phone)
        assert switched.status_code == 403
        assert (await client.patch(f"/rules/{rule_id}", json={"enabled": True}, headers=mac)).status_code == 200


async def test_a_phone_key_changes_the_browser_settings_as_the_web_page_does(own_home: Path) -> None:
    """Item 2083: Dot Next's Browser page writes the same settings the web page does. They are not held from a phone,
    for the owner's word on item 678 is that a phone may use yolo, which reaches further than a Chrome
    choice, a DevTools port or remote input: this pins what the phone is trusted with, so that a guard added later
    is chosen, not found."""
    async with _served(own_home, _untold) as (client, _, _):
        key: str = await _phone_key(client)
        phone: dict[str, str] = {"Authorization": f"Bearer {key}"}
        writes: list[tuple[str, dict[str, object]]] = [
            ("/browser/enabled", {"enabled": True}),
            ("/browser/raise", {"raise_window": False}),
            ("/browser/remote-input", {"remote_input": True}),
        ]
        for path, body in writes:
            answered: httpx.Response = await client.post(path, json=body, headers=phone)
            assert answered.status_code == 200, (path, answered.text)


async def test_a_phone_key_cannot_loosen_the_rules_but_keeps_yolo_in_reach(own_home: Path) -> None:
    """The security review of item 678: a rule that asks deleted, switched off or passed by a move widens what runs do
    as an allow rule does, and a server another agent set up is started by Dot as one added on Connectors is. yolo is
    not held from a phone: its schedules and agents are the owner's to keep from wherever they are."""
    async with _served(own_home, _untold) as (client, _, _):
        key: str = await _phone_key(client)
        phone: dict[str, str] = {"Authorization": f"Bearer {key}"}
        mac: dict[str, str] = {"Authorization": f"Bearer {TOKEN}"}
        asking: httpx.Response = await client.post(
            "/rules", json={"behavior": "ask", "tool_glob": "shell", "match_regex": "", "description": ""}, headers=mac
        )
        rule_id: str = asking.json()["id"]
        refused: list[httpx.Response] = [
            await client.patch(f"/rules/{rule_id}", json={"enabled": False}, headers=phone),
            await client.delete(f"/rules/{rule_id}", headers=phone),
            await client.post(f"/rules/{rule_id}/move", json={"direction": "down"}, headers=phone),
            await client.put(
                "/skills/elsewhere",
                json={"kind": "server", "agent": "claude", "name": "x", "added": True},
                headers=phone,
            ),
            await client.post(
                "/skills/elsewhere/import",
                json={"items": [{"kind": "server", "agent": "claude", "name": "x"}]},
                headers=phone,
            ),
        ]
        assert [answer.status_code for answer in refused] == [403] * 5, [answer.text for answer in refused]
        # yolo is the owner's to use from wherever they are (the owner's word on item 678): from the phone, a schedule
        # runs as an agent kept in yolo, one kept in yolo is switched on again, and an agent kept in yolo goes on.
        agent: httpx.Response = await client.post(
            "/agents",
            json={"name": "Night", "role": "", "instructions": "", "effort": None, "approvals": "yolo"},
            headers=phone,
        )
        assert agent.status_code == 201, agent.text
        agent_id: str = agent.json()["id"]
        through: httpx.Response = await client.post(
            "/schedules", json={"name": "n", "goal": "g", "cron": "0 9 * * *", "agent_id": agent_id}, headers=phone
        )
        assert through.status_code == 201, through.text
        kept: httpx.Response = await client.post(
            "/schedules",
            json={"name": "k", "goal": "g", "cron": "0 9 * * *", "approvals": "yolo", "enabled": False},
            headers=phone,
        )
        assert kept.status_code == 201, kept.text
        schedule_id: str = kept.json()["record"]["id"]
        assert (await client.post(f"/schedules/{schedule_id}/enable", headers=phone)).status_code == 200
        assert (await client.post(f"/agents/{agent_id}/pause", headers=phone)).status_code == 200
        assert (await client.post(f"/agents/{agent_id}/resume", headers=phone)).status_code == 200
        # The extra checker may be switched off from the phone (item 3191).
        judge_off: httpx.Response = await client.put("/judge", json={"provider": "none"}, headers=phone)
        assert judge_off.status_code == 200 and judge_off.json()["provider"] == "none", judge_off.text
        assert (await client.delete(f"/rules/{rule_id}", headers=mac)).status_code == 200
        # An allow rule above a preapproved one asks of a run that read a page where the preapproved one does not: a
        # phone may not take it away (item 981, the security audit of 2026-11-05), and may take away one with none
        # after it.
        preapproved: httpx.Response = await client.post(
            "/rules",
            json={"behavior": "preapproved", "tool_glob": "shell", "match_regex": "git", "description": ""},
            headers=mac,
        )
        narrow: httpx.Response = await client.post(
            "/rules",
            json={"behavior": "allow", "tool_glob": "shell", "match_regex": "git push", "description": ""},
            headers=mac,
        )
        narrow_id: str = narrow.json()["id"]
        assert (await client.post(f"/rules/{narrow_id}/move", json={"direction": "up"}, headers=mac)).status_code == 200
        uncovering: list[httpx.Response] = [
            await client.patch(f"/rules/{narrow_id}", json={"enabled": False}, headers=phone),
            await client.delete(f"/rules/{narrow_id}", headers=phone),
        ]
        assert [answer.status_code for answer in uncovering] == [403, 403], [answer.text for answer in uncovering]
        assert (await client.delete(f"/rules/{preapproved.json()['id']}", headers=mac)).status_code == 200
        assert (await client.patch(f"/rules/{narrow_id}", json={"enabled": False}, headers=phone)).status_code == 200
        assert (await client.delete(f"/rules/{narrow_id}", headers=phone)).status_code == 200


async def test_a_phone_key_makes_the_loop_of_a_chat_in_yolo(own_home: Path) -> None:
    """``/loop`` from the phone makes the loop of a chat that runs in yolo, as on the Mac (the owner's word on item 678:
    they run their Dot from the phone when away from the Mac)."""
    async with _served(own_home, _untold) as (client, _, runtime):
        key: str = await _phone_key(client)
        phone: dict[str, str] = {"Authorization": f"Bearer {key}"}
        thread = await runtime.store.create_thread("Watch", "test")
        run = await runtime.store.create_run(
            thread.id,
            "watch",
            "task",
            "ollama:x",
            None,
            "test",
            "medium",
            "standard",
            None,
            "yolo",
            False,
            None,
            None,
        )
        made: httpx.Response = await client.post(
            f"/runs/{run.id}/loop", json={"every": "1h", "text": "Check the inbox"}, headers=phone
        )
        assert made.status_code == 201, made.text
        assert made.json()["options"]["approvals"] == "yolo"


async def test_only_a_phones_own_key_registers_its_app_for_apns_and_its_removal_forgets_it(own_home: Path) -> None:
    """Item 997: the iPhone app registers its APNs tokens with its phone's key, never the Mac's token; a Live Activity's
    token is taken for a run that has one; removing the phone forgets them."""
    async with _served(own_home, _untold) as (client, _, runtime):
        key: str = await _phone_key(client)
        phone: dict[str, str] = {"Authorization": f"Bearer {key}"}
        mac: dict[str, str] = {"Authorization": f"Bearer {TOKEN}"}
        tokens: dict[str, object] = {"device_token": "ab" * 32, "start_token": "cd" * 40, "environment": "sandbox"}
        refused: httpx.Response = await client.post("/phone/apns", json=tokens, headers=mac)
        assert refused.status_code == 403, refused.text
        assert (
            await client.post("/phone/apns", json={**tokens, "device_token": "x"}, headers=phone)
        ).status_code == 422
        assert (await client.post("/phone/apns", json=tokens, headers=phone)).status_code == 204
        [device] = await runtime.store.list_apns_devices()
        assert device.start_token == "cd" * 40 and device.environment == "sandbox"
        thread = await runtime.store.create_thread("Leads", "chat")
        run = await runtime.store.create_run(
            thread.id, "goal", "task", "m:m", None, "chat", "medium", "standard", None, "ask", False, None, None
        )
        # The phone's one Live Activity (item 1093); an activity of one run, from an app before it, is not Dot's.
        activity: dict[str, str] = {"run_id": FLEET_ID, "token": "ef" * 40}
        assert (await client.post("/phone/apns/activity", json=activity, headers=phone)).status_code == 204
        assert [kept.token for kept in await runtime.store.live_activities_of(FLEET_ID)] == ["ef" * 40]
        of_a_run: dict[str, str] = {"run_id": run.id, "token": "ef" * 40}
        assert (await client.post("/phone/apns/activity", json=of_a_run, headers=phone)).status_code == 404
        # The end of an older activity leaves the token of the one kept; swiped away, its own token is forgotten.
        older: dict[str, str] = {"token": "12" * 40}
        assert (await client.delete("/phone/apns/activity", params=older, headers=phone)).status_code == 204
        assert [kept.token for kept in await runtime.store.live_activities_of(FLEET_ID)] == ["ef" * 40]
        own: dict[str, str] = {"token": "ef" * 40}
        assert (await client.delete("/phone/apns/activity", params=own, headers=phone)).status_code == 204
        assert await runtime.store.live_activities_of(FLEET_ID) == []
        # An app that opens with no activity has any token forgotten.
        assert (await client.post("/phone/apns/activity", json=activity, headers=phone)).status_code == 204
        assert (await client.delete("/phone/apns/activity", headers=phone)).status_code == 204
        assert await runtime.store.live_activities_of(FLEET_ID) == []
        assert (await client.post("/phone/apns/activity", json=activity, headers=phone)).status_code == 204
        assert (await client.delete(f"/phone/phones/{device.phone_id}", headers=mac)).status_code == 204
        assert await runtime.store.list_apns_devices() == []
        assert await runtime.store.live_activities_of(FLEET_ID) == []


async def test_a_foreign_push_host_is_refused_and_a_removed_phone_takes_its_subscriptions(
    own_home: Path,
) -> None:
    """Item 1311: Dot posts a signed push to a subscription's address, so a foreign host is refused with why, for a
    phone's key as for the Mac's token; a phone's own subscriptions go when it is removed, and the others stay."""
    async with _served(own_home, _untold) as (client, _, runtime):
        first: str = await _phone_key(client)
        second: str = await _phone_key(client)
        mac: dict[str, str] = {"Authorization": f"Bearer {TOKEN}"}
        phones: dict[str, str] = {"first": f"Bearer {first}", "second": f"Bearer {second}"}
        keys: dict[str, str] = {
            "p256dh": base64.urlsafe_b64encode(
                ec.generate_private_key(ec.SECP256R1())
                .public_key()
                .public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
            ).decode("ascii"),
            "auth": base64.urlsafe_b64encode(b"0123456789abcdef").decode("ascii"),
        }

        async def subscribe(endpoint: str, authorization: str) -> httpx.Response:
            return await client.post(
                "/push/subscriptions",
                json={"endpoint": endpoint, "expirationTime": None, "keys": keys},
                headers={"Authorization": authorization},
            )

        for who in (f"Bearer {TOKEN}", phones["first"]):
            refused: httpx.Response = await subscribe("https://attacker.example/x", who)
            assert refused.status_code == 422, refused.text
            assert "attacker.example is not a push service" in refused.json()["message"]
            assert "push_hosts" in refused.json()["message"]
        assert await runtime.store.list_push_subscriptions() == []
        apple: str = "https://web.push.apple.com/"
        for endpoint, who in (
            (apple + "mac", f"Bearer {TOKEN}"),
            (apple + "first", phones["first"]),
            ("https://fcm.googleapis.com/fcm/send/first-too", phones["first"]),
            ("https://updates.push.services.mozilla.com/wpush/v2/second", phones["second"]),
        ):
            assert (await subscribe(endpoint, who)).status_code == 201, endpoint
        owned: dict[str, str | None] = {s.endpoint: s.phone_id for s in await runtime.store.list_push_subscriptions()}
        first_id: str | None = owned[apple + "first"]
        assert first_id is not None and owned[apple + "mac"] is None
        assert owned["https://fcm.googleapis.com/fcm/send/first-too"] == first_id
        assert (await client.delete(f"/phone/phones/{first_id}", headers=mac)).status_code == 204
        assert sorted(s.endpoint for s in await runtime.store.list_push_subscriptions()) == [
            "https://updates.push.services.mozilla.com/wpush/v2/second",
            apple + "mac",
        ]


def _browser_keys() -> dict[str, str]:
    """The keys of a new subscription, as ``PushSubscription.toJSON()`` gives them."""
    point: bytes = (
        ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    )
    return {
        "p256dh": base64.urlsafe_b64encode(point).decode("ascii"),
        "auth": base64.urlsafe_b64encode(b"0123456789abcdef").decode("ascii"),
    }


async def test_a_key_changes_only_its_own_push_subscriptions(own_home: Path) -> None:
    """Item 3727: a phone's key deleted or took over any subscription by its endpoint. It changes only those it
    registered, the installation's token those of no phone, and another's is answered as one that is not there."""
    async with _served(own_home, _untold) as (client, _, runtime):
        first: dict[str, str] = {"Authorization": f"Bearer {await _phone_key(client)}"}
        second: dict[str, str] = {"Authorization": f"Bearer {await _phone_key(client)}"}
        mac: dict[str, str] = {"Authorization": f"Bearer {TOKEN}"}
        of_first: str = "https://web.push.apple.com/SECRET-of-first"
        of_mac: str = "https://web.push.apple.com/SECRET-of-mac"
        of_none: str = "https://web.push.apple.com/SECRET-of-none"

        async def subscribe(endpoint: str, who: dict[str, str]) -> httpx.Response:
            return await client.post(
                "/push/subscriptions", json={"endpoint": endpoint, "keys": _browser_keys()}, headers=who
            )

        async def unsubscribe(endpoint: str, who: dict[str, str]) -> httpx.Response:
            return await client.delete("/push/subscriptions", params={"endpoint": endpoint}, headers=who)

        assert (await subscribe(of_first, first)).status_code == 201
        assert (await subscribe(of_mac, mac)).status_code == 201
        kept: list[PushSubscription] = await runtime.store.list_push_subscriptions()
        absent: httpx.Response = await unsubscribe(of_none, second)
        assert absent.status_code == 404, absent.text
        for endpoint, who in ((of_first, second), (of_mac, second), (of_first, mac)):
            refused: httpx.Response = await unsubscribe(endpoint, who)
            assert (refused.status_code, refused.json()) == (404, absent.json()), refused.text
            taken: httpx.Response = await subscribe(endpoint, who)
            assert taken.status_code == 409, taken.text
            assert "SECRET" not in taken.text
        assert await runtime.store.list_push_subscriptions() == kept
        foreign: httpx.Response = await subscribe("https://attacker.example/SECRET-of-first", second)
        assert foreign.status_code == 422 and "SECRET" not in foreign.text, foreign.text
        for endpoint, who in ((of_first, first), (of_mac, mac)):
            assert (await subscribe(endpoint, who)).status_code == 201
        renewed: list[PushSubscription] = await runtime.store.list_push_subscriptions()
        assert [(s.endpoint, s.phone_id, s.created_at) for s in renewed] == [
            (s.endpoint, s.phone_id, s.created_at) for s in kept
        ]
        assert all(new.p256dh != old.p256dh for new, old in zip(renewed, kept, strict=True))
        for endpoint, who in ((of_first, first), (of_mac, mac)):
            assert (await unsubscribe(endpoint, who)).status_code == 204
        assert await runtime.store.list_push_subscriptions() == []


async def test_a_phone_switches_free_mode_on_only_confirmed_and_the_mac_is_told(own_home: Path) -> None:
    """Item 2125, the owner's word: a paired phone switches free mode on, but only with ``confirmed`` (its app showed
    what free mode means and asked Face ID); the Mac is told first and the switch is logged with the phone. Off stays
    one request. A removed phone's key and a made-up one switch nothing, and nothing is told."""
    told: list[tuple[str, str]] = []

    async def tell(title: str, message: str) -> None:
        told.append((title, message))

    async with _served(own_home, tell) as (client, _, runtime):
        key: str = await _phone_key(client)
        phone: dict[str, str] = {"Authorization": f"Bearer {key}"}
        mac: dict[str, str] = {"Authorization": f"Bearer {TOKEN}"}
        unconfirmed: httpx.Response = await client.put("/policy/free", json={"free": True}, headers=phone)
        assert unconfirmed.status_code == 403 and "a phone switches free mode on only" in unconfirmed.json()["message"]
        assert not runtime.approvals.free and told == []
        with capture_logs() as logs:
            on: httpx.Response = await client.put("/policy/free", json={"free": True, "confirmed": True}, headers=phone)
        assert on.status_code == 200 and on.json() == {"free": True}, on.text
        assert runtime.approvals.free
        assert "free = true" in (own_home / "config.toml").read_text(encoding="utf-8")
        assert len(told) == 1 and told[0][0] == "Free mode is being switched on"
        # The pairing's User-Agent is no phone's, so the daemon calls it "Phone".
        assert "Your Phone asked" in told[0][1] and "Settings › Rules" in told[0][1]
        # Item 2496: a payment is asked in free mode too (item 2140), and the notice says so.
        assert "nothing but a payment" in told[0][1] and "payments included" not in told[0][1]
        # Item 2652: a task started by voice still waits for a tap before it reaches others, and the notice says so.
        assert "started by voice" in told[0][1]
        phone_id: str = key.split(".")[1]
        assert [(entry["on"], entry["by"], entry["phone"]) for entry in logs if entry["event"] == "free_mode_set"] == [
            (True, "phone", phone_id)
        ]
        off: httpx.Response = await client.put("/policy/free", json={"free": False}, headers=phone)
        assert off.status_code == 200 and off.json() == {"free": False} and len(told) == 1
        # The Mac's token needs no confirmation and tells nobody: the owner is at the Mac.
        assert (await client.put("/policy/free", json={"free": True}, headers=mac)).json() == {"free": True}
        assert (await client.put("/policy/free", json={"free": False}, headers=mac)).json() == {"free": False}
        assert len(told) == 1
        made_up: httpx.Response = await client.put(
            "/policy/free", json={"free": True, "confirmed": True}, headers={"Authorization": "Bearer phone.x.y"}
        )
        assert made_up.status_code == 401
        removed: httpx.Response = await client.delete(f"/phone/phones/{phone_id}", headers=mac)
        assert removed.status_code in (200, 204), removed.text
        gone: httpx.Response = await client.put("/policy/free", json={"free": True, "confirmed": True}, headers=phone)
        assert gone.status_code == 401, gone.text
        assert not runtime.approvals.free and len(told) == 1


async def test_each_switch_of_free_mode_is_stored_with_where_it_came_from(own_home: Path) -> None:
    """Item 2627: every switch of free mode is stored as a ``free_mode_switched`` event of Dot itself, and logged, with
    where it came from: ``phone`` for a paired phone's key whatever its headers claim, and for the Mac's token ``web``,
    ``cli`` or ``api`` by its headers, so that a header never makes the Mac's switch a phone's."""
    told: list[tuple[str, str]] = []

    async def tell(title: str, message: str) -> None:
        told.append((title, message))

    async with _served(own_home, tell) as (client, port, runtime):
        key: str = await _phone_key(client)
        mac: str = f"Bearer {TOKEN}"
        switches: list[tuple[bool, dict[str, str], str]] = [
            # A phone that writes a browser's and curl's headers is the phone still.
            (
                True,
                {
                    "Authorization": f"Bearer {key}",
                    "Host": TAILNET_NAME,
                    "Origin": f"https://{TAILNET_NAME}",
                    "User-Agent": "curl/8.9.1",
                },
                "phone",
            ),
            (
                False,
                {"Authorization": mac, "Origin": f"http://127.0.0.1:{port}", "Sec-Fetch-Site": "same-origin"},
                "web",
            ),
            (True, {"Authorization": mac, "User-Agent": "curl/8.9.1"}, "cli"),
            # The Mac's token with a phone's User-Agent and its key in another header is no phone.
            (False, {"Authorization": mac, "User-Agent": "DotNext/1.0 (iPhone)", "X-Dot-Phone": key}, "api"),
        ]
        with capture_logs() as logs:
            for on, headers, _ in switches:
                answer: httpx.Response = await client.put(
                    "/policy/free", json={"free": on, "confirmed": True}, headers=headers
                )
                assert answer.status_code == 200 and answer.json() == {"free": on}, answer.text
        expected: list[tuple[bool, str]] = [(on, source) for on, _, source in switches]
        stored: list[EventRecord] = await runtime.store.events_of_kind(SYSTEM_RUN_ID, FREE_MODE_SWITCHED_EVENT, 10)
        assert [(event.data["on"], event.data["source"]) for event in stored] == expected
        assert [(entry["on"], entry["source"]) for entry in logs if entry["event"] == "free_mode_set"] == expected
        assert len(told) == 1, "only the phone's switch on tells the Mac"


async def test_a_phone_removed_while_the_mac_is_told_switches_nothing_and_the_last_switch_holds(own_home: Path) -> None:
    """Item 2125's security review: a phone removed while its switch waited on the Mac's notification left free mode
    on, over the Mac's later off. Switches are taken one at a time, and the phone is looked up again after the
    notification."""
    showing: asyncio.Event = asyncio.Event()
    shown: asyncio.Event = asyncio.Event()

    async def tell(title: str, message: str) -> None:
        showing.set()
        await shown.wait()

    async with _served(own_home, tell) as (client, _, runtime):
        key: str = await _phone_key(client)
        mac: dict[str, str] = {"Authorization": f"Bearer {TOKEN}"}
        switching: asyncio.Task[httpx.Response] = asyncio.create_task(
            client.put(
                "/policy/free", json={"free": True, "confirmed": True}, headers={"Authorization": f"Bearer {key}"}
            )
        )
        await asyncio.wait_for(showing.wait(), 10)
        removed: httpx.Response = await client.delete(f"/phone/phones/{key.split('.')[1]}", headers=mac)
        assert removed.status_code in (200, 204), removed.text
        off: asyncio.Task[httpx.Response] = asyncio.create_task(
            client.put("/policy/free", json={"free": False}, headers=mac)
        )
        await asyncio.sleep(0.2)
        assert not off.done(), "the Mac's switch waits for the one under way"
        shown.set()
        assert (await switching).status_code in (401, 404)
        assert (await off).json() == {"free": False}
        assert not runtime.approvals.free
        assert "free = true" not in (own_home / "config.toml").read_text(encoding="utf-8")


async def test_a_notification_that_cannot_be_shown_leaves_free_mode_off(own_home: Path) -> None:
    """Item 2125's pre-push review: the Mac hears of a phone's switch before it is written, so a notification that
    cannot be shown refuses the switch and writes nothing."""

    async def fail(title: str, message: str) -> None:
        raise DesktopError("the notification could not be shown", {"reason": "test"})

    async with _served(own_home, fail) as (client, _, runtime):
        key: str = await _phone_key(client)
        refused: httpx.Response = await client.put(
            "/policy/free", json={"free": True, "confirmed": True}, headers={"Authorization": f"Bearer {key}"}
        )
        assert refused.status_code == 500, refused.text
        assert not runtime.approvals.free
        assert "free = true" not in (own_home / "config.toml").read_text(encoding="utf-8")
