"""Dot's iPhone app (item 997): the provider token APNs takes, the payloads an alert and a Live Activity carry (no more
than a fixed title and a chat's short title), and the watch that sends them, with a stand-in for Apple."""

import asyncio
import base64
import json
import re
import sqlite3
import struct
from collections.abc import Mapping
from pathlib import Path

import pytest
import pywebpush
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from dotagent import secrets
from dotagent.agent.approvals import QUESTION_LEFT_EVENT
from dotagent.agent.manager import BACKGROUND_SOURCE
from dotagent.config import ApnsConfig, AppConfig, load_config, load_default_config
from dotagent.core.errors import ConfigError
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.drafts.service import DRAFT_CREATED_EVENT
from dotagent.evals import EVAL_SOURCE
from dotagent.events import DAEMON_RESTARTED_EVENT, SYSTEM_RUN_ID
from dotagent.notify.apns import (
    ALERT_BODY,
    APPROVAL_CATEGORY,
    ATTRIBUTES_TYPE,
    DISMISS_AFTER_S,
    DOT_NEXT_TOPIC,
    FLEET_ID,
    START_TITLE,
    ApnsError,
    ApnsReply,
    ApnsSender,
    FleetState,
    LiveState,
    addressed,
    alert_payload,
    apns_set,
    approval_payload,
    badged,
    live_end_payload,
    live_start_payload,
    live_update_payload,
    load_key,
    localized_alert_payload,
    localized_approval_payload,
    provider_token,
    short_title,
)
from dotagent.notify.apns_watch import (
    ACTIVITY_LIFE_S,
    CHECK_EVERY_S,
    LIVE_REGISTERED_EVENT,
    OPEN_WAIT_S,
    PROGRESS_EVERY_S,
    START_AFTER_S,
    START_AT_ONCE,
    START_EVERY_S,
    TOLD_TITLE,
    ApnsWatch,
    ApprovalAlert,
    RowChange,
    follows_live,
    row_change,
    run_alert,
    system_alert,
    wake_phones,
)
from dotagent.notify.live_now import LiveNow, tool_now
from dotagent.notify.live_start import keep_live_start_token, live_start_token_of
from dotagent.notify.owner import OWNER_TOLD_EVENT
from dotagent.notify.private_preview import PreviewKeys, keep_opt_in, opted_in
from dotagent.notify.push import push_event, read_or_create_keys
from dotagent.notify.settings import PushSettings, keep_push_settings
from dotagent.phone.asks import PhoneLink
from dotagent.proactive import INITIATIVE_LOOK_GOAL, INITIATIVE_SOURCE, UNWATCHED_SOURCES
from dotagent.runtime import _guarded_files
from dotagent.scheduler import (
    SCHEDULE_FOLLOWS_EVENT,
    SCHEDULE_MISSED_EVENT,
    SCHEDULE_RUN_ENDED_EVENT,
    SCHEDULE_STOPPED_EVENT,
)
from dotagent.scheduler.notices import tells
from dotagent.server import REVIEW_SOURCE
from dotagent.store.db import Store
from dotagent.store.models import DraftRecord, EventRecord, RunMode, RunRecord, RunStatus

_NOW: float = 1_700_000_000.0
_DEVICE: str = "ab" * 32
_OTHER_DEVICE: str = "12" * 32
_START: str = "cd" * 40
_ACTIVITY: str = "ef" * 40
_CONFIG: ApnsConfig = ApnsConfig(
    key_path="/nowhere/key.p8", key_id="ABCDE12345", team_id="79DZ4AA4DW", topic="dev.dotagent.phone"
)


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class _Apple:
    """A stand-in for APNs: keeps what was posted and answers what it is told to."""

    def __init__(self, answers: Mapping[str, ApnsReply]) -> None:
        self.posted: list[tuple[str, dict[str, str], JsonObject]] = []
        self._answers: Mapping[str, ApnsReply] = answers

    async def post(self, url: str, headers: Mapping[str, str], body: bytes) -> ApnsReply:
        self.posted.append((url, dict(headers), json.loads(body)))
        return self._answers.get(url.rsplit("/", 1)[1], ApnsReply(status=200, reason=""))


@pytest.mark.parametrize(
    ("topic_setting", "expected_topic"),
    [("", "dev.dotagent.phone.next"), ('topic = "dev.dotagent.phone"\n', "dev.dotagent.phone")],
)
async def test_apns_targets_dotnext_by_default_and_honors_the_legacy_topic(
    tmp_path: Path, topic_setting: str, expected_topic: str
) -> None:
    config_path: Path = tmp_path / "config.toml"
    await asyncio.to_thread(
        config_path.write_text,
        '[apns]\nkey_path = "/test/key.p8"\nkey_id = "TESTKEY001"\nteam_id = "TESTTEAM01"\n' + topic_setting,
    )
    apple = _Apple({})
    config: AppConfig = await asyncio.to_thread(load_config, config_path)
    sender = ApnsSender(config.apns, ec.generate_private_key(ec.SECP256R1()), apple)
    await sender.send("sandbox", _DEVICE, "alert", "10", alert_payload("A task is done", "#/runs/run-1"))
    await sender.send(
        "sandbox", _START, "liveactivity", "10", live_start_payload(FleetState(active=0, rows=()), _NOW, "p1")
    )
    assert [headers["apns-topic"] for _, headers, _ in apple.posted] == [
        expected_topic,
        f"{expected_topic}.push-type.liveactivity",
    ]


def test_the_provider_token_is_es256_with_the_key_id_and_the_team_and_verifies() -> None:
    key: ec.EllipticCurvePrivateKey = ec.generate_private_key(ec.SECP256R1())
    token: str = provider_token(key, "ABCDE12345", "79DZ4AA4DW", int(_NOW))
    head, claims, signature = token.split(".")
    assert json.loads(_unb64(head)) == {"alg": "ES256", "kid": "ABCDE12345"}
    assert json.loads(_unb64(claims)) == {"iss": "79DZ4AA4DW", "iat": int(_NOW)}
    raw: bytes = _unb64(signature)
    assert len(raw) == 64
    der: bytes = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    key.public_key().verify(der, f"{head}.{claims}".encode("ascii"), ec.ECDSA(hashes.SHA256()))


def test_a_key_that_is_missing_or_not_p256_is_named_by_its_path_alone(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as missing:
        load_key(tmp_path / "none.p8")
    assert missing.value.context == {"path": str(tmp_path / "none.p8"), "error": "FileNotFoundError"}
    other: Path = tmp_path / "other.p8"
    other.write_bytes(
        ec.generate_private_key(ec.SECP384R1()).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    with pytest.raises(ConfigError, match="P-256"):
        load_key(other)
    assert apns_set(_CONFIG) and not apns_set(_CONFIG.model_copy(update={"key_path": ""}))


def test_an_alert_carries_its_title_and_a_fixed_line_and_a_live_activity_a_short_title() -> None:
    assert alert_payload("A task is done", "#/runs/run-1") == {
        "aps": {"alert": {"title": "A task is done", "body": ALERT_BODY}, "sound": "default"},
        "route": "#/runs/run-1",
    }
    assert short_title("  Find   ten leads\nfor the launch ") == "Find ten leads for the launch"
    assert short_title("x" * 80) == "x" * 39 + "…"
    row = LiveState(
        runId="run-1", title="Leads", agent="Dot", status="working", kind="thinking", line="Thinking", startedAt=_NOW
    )
    # A Live Activity's push brings no notification (item 1096): the owner is told when a run ends or waits.
    for payload in (
        live_update_payload(FleetState(active=1, rows=(row,)), _NOW),
        live_end_payload(FleetState(active=0, rows=()), _NOW),
    ):
        aps: object = payload["aps"]
        assert isinstance(aps, dict) and "alert" not in aps and "sound" not in aps


async def _run(store: Store, source: str, parent: str | None) -> RunRecord:
    thread = await store.create_thread("Find ten leads for the launch", source)
    return await store.create_run(
        thread.id, "goal", "task", "m:m", parent, source, "medium", "standard", None, "ask", False, None, None
    )


def _event(run_id: str, kind: str, data: JsonObject) -> EventRecord:
    return EventRecord(id=1, run_id=run_id, ts=_NOW, kind=kind, data=data)


def _state(posted: tuple[str, dict[str, str], JsonObject]) -> JsonObject:
    """The content state of a Live Activity's push read back."""
    aps: object = posted[2]["aps"]
    assert isinstance(aps, dict)
    state: object = aps["content-state"]
    assert isinstance(state, dict)
    return state


def _rows(posted: tuple[str, dict[str, str], JsonObject]) -> list[tuple[str, str]]:
    """The rows of a Live Activity's push read back, as (run id, status)."""
    rows: object = _state(posted)["rows"]
    assert isinstance(rows, list)
    return [(str(row["runId"]), str(row["status"])) for row in rows if isinstance(row, dict)]


def _registered() -> EventRecord:
    return EventRecord(id=0, run_id=SYSTEM_RUN_ID, ts=_NOW, kind=LIVE_REGISTERED_EVENT, data={"phone_id": "p1"})


async def test_the_owners_runs_are_rows_of_the_activity_the_app_opened_from_its_token_to_the_last_end(
    tmp_path: Path,
) -> None:
    """Items 1093 and 1096: the daemon starts no activity, which a push-to-start would announce; once the app opened
    one and gave its token, every change goes to it, the runs at work first, and it ends once the last ended run has
    stood its time."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        watch = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))
        await store.set_apns_device("p1", _DEVICE, _START, "sandbox", _NOW)
        first: RunRecord = await _run(store, "chat", None)
        second: RunRecord = await _run(store, "chat", None)
        assert follows_live(first)
        await watch.on_event(_event(first.id, "run_started", {}), _NOW)
        await watch.on_event(_event(second.id, "run_started", {}), _NOW + 1)
        assert apple.posted == []
        await store.set_live_activity(FLEET_ID, "p1", _ACTIVITY, _NOW + 2)
        await watch.on_event(_registered(), _NOW + 2)
        url, headers, _ = apple.posted[-1]
        assert url == f"https://api.sandbox.push.apple.com/3/device/{_ACTIVITY}"
        assert headers["apns-topic"] == "dev.dotagent.phone.push-type.liveactivity"
        assert headers["apns-push-type"] == "liveactivity" and headers["authorization"].startswith("bearer ")
        assert _state(apple.posted[-1])["active"] == 2
        # The newest run at work first.
        assert _rows(apple.posted[-1]) == [(second.id, "working"), (first.id, "working")]
        row: object = _state(apple.posted[-1])["rows"][0]  # type: ignore[index]  # a JSON payload read back
        assert isinstance(row, dict) and row["title"] == "Find ten leads for the launch" and row["agent"] == "Dot"
        # A wait is told as an alert that says nothing of the step, and on the row.
        await watch.on_event(
            _event(first.id, "approval_requested", {"severity": "approval", "summary": "Send it"}), _NOW + 3
        )
        alert_url, alert_headers, alert = apple.posted[-2]
        assert alert_url.endswith(_DEVICE) and alert_headers["apns-topic"] == "dev.dotagent.phone"
        assert alert["aps"]["alert"]["body"] == ALERT_BODY and "Send it" not in json.dumps(alert)  # type: ignore[index]  # a JSON payload read back
        assert (first.id, "waiting") in _rows(apple.posted[-1])
        # An ended run stays a row, after the runs at work.
        await watch.on_event(_event(second.id, "run_finished", {"status": "done", "result": "x"}), _NOW + 4)
        assert _state(apple.posted[-1])["active"] == 1
        assert _rows(apple.posted[-1]) == [(first.id, "waiting"), (second.id, "done")]
        await watch.on_event(_event(first.id, "run_finished", {"status": "cancelled", "result": "x"}), _NOW + 5)
        assert _rows(apple.posted[-1]) == [(first.id, "failed"), (second.id, "done")]
        # Each ended row goes once it has stood its time, and the activity with the last.
        posted: int = len(apple.posted)
        await watch.flush(_NOW + 4 + DISMISS_AFTER_S - 1)
        assert len(apple.posted) == posted
        await watch.flush(_NOW + 4 + DISMISS_AFTER_S)
        assert _rows(apple.posted[-1]) == [(first.id, "failed")]
        await watch.flush(_NOW + 5 + DISMISS_AFTER_S)
        url, _, ended = apple.posted[-1]
        assert url.endswith(_ACTIVITY) and ended["aps"]["event"] == "end"  # type: ignore[index]  # a JSON payload read back
        assert await store.live_activities_of(FLEET_ID) == []
        # The next run is told nothing until the app opens a new activity.
        posted = len(apple.posted)
        third: RunRecord = await _run(store, "chat", None)
        await watch.on_event(_event(third.id, "run_started", {}), _NOW + DISMISS_AFTER_S + 10)
        assert len(apple.posted) == posted
    finally:
        await store.close()


async def test_an_activity_whose_token_comes_before_its_run_waits_for_it_and_a_restart_ends_what_no_row_holds(
    tmp_path: Path,
) -> None:
    """Item 1096: the app opens the activity as the run it starts is made, and its token may reach the daemon first;
    the activity is not ended for having no row yet, and the run's start fills it; one whose request started no run
    (a message queued behind a held queue) ends after :data:`OPEN_WAIT_S`. And a daemon that starts again ends the
    activity it finds kept with no row (the pre-push review of item 1093)."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        watch = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        await store.set_live_activity(FLEET_ID, "p1", _ACTIVITY, _NOW)
        await watch.on_event(_registered(), _NOW)
        await watch.flush(_NOW + OPEN_WAIT_S - 1)
        assert apple.posted == [] and len(await store.live_activities_of(FLEET_ID)) == 1
        await watch.flush(_NOW + OPEN_WAIT_S)
        assert apple.posted[-1][0].endswith(_ACTIVITY) and apple.posted[-1][2]["aps"]["event"] == "end"  # type: ignore[index]  # a JSON payload read back
        assert await store.live_activities_of(FLEET_ID) == []
        apple.posted.clear()
        await store.set_live_activity(FLEET_ID, "p1", _ACTIVITY, _NOW)
        await watch.on_event(_registered(), _NOW)
        run: RunRecord = await _run(store, "chat", None)
        await watch.on_event(_event(run.id, "run_started", {}), _NOW + 1)
        assert apple.posted[-1][0].endswith(_ACTIVITY) and _rows(apple.posted[-1]) == [(run.id, "working")]
        posted: int = len(apple.posted)
        await watch.flush(_NOW + OPEN_WAIT_S)
        assert len(apple.posted) == posted
        # A daemon that starts again goes on showing the run still at work on the activity it finds, and ends it once
        # it finds none at work.
        again = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))
        await again.settle(_NOW + 2000)
        assert apple.posted[-1][0].endswith(_ACTIVITY) and apple.posted[-1][2]["aps"]["event"] == "update"  # type: ignore[index]  # a JSON payload read back
        assert _rows(apple.posted[-1]) == [(run.id, "working")]
        await store.finish_run(run.id, "done", "x")
        later = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))
        await later.settle(_NOW + 3000)
        assert apple.posted[-1][0].endswith(_ACTIVITY) and apple.posted[-1][2]["aps"]["event"] == "end"  # type: ignore[index]  # a JSON payload read back
        assert await store.live_activities_of(FLEET_ID) == []
        # An answer to a question the run left comes after it ended: nothing goes.
        posted = len(apple.posted)
        await watch.on_event(_event(run.id, "run_finished", {"status": "done", "result": "x"}), _NOW + 3001)
        alerts: int = len(apple.posted) - posted
        await watch.on_event(_event(run.id, "approval_decided", {}), _NOW + 3002)
        assert len(apple.posted) == posted + alerts
    finally:
        await store.close()


async def test_an_activity_older_than_ios_keeps_one_is_replaced_by_a_new_one(tmp_path: Path) -> None:
    """iOS ends a Live Activity after eight hours: its token goes nowhere and is forgotten, and the app opens a new one
    at the next run it starts."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        watch = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))
        await store.set_apns_device("p1", _DEVICE, _START, "sandbox", _NOW)
        await store.set_live_activity(FLEET_ID, "p1", _ACTIVITY, _NOW)
        run: RunRecord = await _run(store, "chat", None)
        await watch.on_event(_event(run.id, "run_started", {}), _NOW + 60)
        assert apple.posted[-1][0].endswith(_ACTIVITY)
        await watch.on_event(_event(run.id, "approval_requested", {"severity": "approval"}), _NOW + ACTIVITY_LIFE_S)
        assert not apple.posted[-1][0].endswith(_ACTIVITY)
        assert all(not url.endswith(_START) for url, _, _ in apple.posted)
        assert await store.live_activities_of(FLEET_ID) == []
    finally:
        await store.close()


async def test_a_helpers_or_a_schedules_run_has_no_live_activity_and_a_gone_token_is_forgotten(tmp_path: Path) -> None:
    """No push goes to a start token (item 1096); a device token that is gone takes the device."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple(
            {
                _DEVICE: ApnsReply(status=400, reason="BadDeviceToken"),
            }
        )
        watch = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))
        await store.set_apns_device("p1", _DEVICE, _START, "sandbox", _NOW)
        parent: RunRecord = await _run(store, "chat", None)
        for run in (await _run(store, "schedule", None), await _run(store, "chat", parent.id)):
            assert not follows_live(run)
            await watch.on_event(_event(run.id, "run_started", {}), _NOW)
        assert apple.posted == []
        await watch.on_event(_event(parent.id, "run_started", {}), _NOW)
        assert apple.posted == []
        await watch.on_event(_event(parent.id, "run_finished", {"status": "done", "result": "x"}), _NOW)
        assert await store.list_apns_devices() == []
    finally:
        await store.close()


async def test_a_token_registered_as_the_old_one_is_refused_stays_with_its_choice(tmp_path: Path) -> None:
    """Item 3725: APNs says the old token is gone after the phone registered a new one with its preview key."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        keys = PreviewKeys()

        class _Rotates(_Apple):
            async def post(self, url: str, headers: Mapping[str, str], body: bytes) -> ApnsReply:
                await keep_opt_in(store, "p1")
                await store.set_apns_device("p1", _OTHER_DEVICE, None, "sandbox", _NOW)
                keys.set("p1", _OTHER_DEVICE, base64.b64encode(bytes(32)).decode())
                return await super().post(url, headers, body)

        apple = _Rotates({_DEVICE: ApnsReply(status=410, reason="Unregistered")})
        watch = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple), preview_keys=keys)
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        run: RunRecord = await _run(store, "chat", None)
        await watch.on_event(_event(run.id, "run_finished", {"status": "done", "result": "x"}), _NOW)
        assert [device.device_token for device in await store.list_apns_devices()] == [_OTHER_DEVICE]
        assert await opted_in(store, "p1") and keys.key_for("p1", _OTHER_DEVICE) is not None
    finally:
        await store.close()


async def test_a_message_dot_wrote_goes_with_a_fixed_title(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        watch = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))
        await store.set_apns_device("p1", _DEVICE, None, "production", _NOW)
        told: JsonObject = {
            "title": "Your rent is due",
            "text": "Pay it",
            "url": "#/",
            "kind": "watcher",
            "subject": "w1",
        }
        await watch.on_event(EventRecord(id=0, run_id=SYSTEM_RUN_ID, ts=_NOW, kind=OWNER_TOLD_EVENT, data=told), _NOW)
        url, _, alert = apple.posted[-1]
        assert url.startswith("https://api.push.apple.com/")
        assert alert["aps"]["alert"]["title"] == TOLD_TITLE and "rent" not in json.dumps(alert)  # type: ignore[index]  # a JSON payload read back
    finally:
        await store.close()


def test_the_apns_key_is_guarded_from_the_runs_once_it_is_set() -> None:
    """Item 997 (review): the key of ``[apns] key_path`` is among the files no run reads, by the guard or the
    sandbox."""
    config: AppConfig = load_default_config()
    key: Path = Path("~/Library/Application Support/Dot-keys/AuthKey_TEST.p8")
    with_key: AppConfig = config.model_copy(update={"apns": config.apns.model_copy(update={"key_path": str(key)})})
    assert key.expanduser() in _guarded_files(with_key)
    assert all(path.suffix != ".p8" for path in _guarded_files(config))


async def test_an_activity_whose_token_comes_after_its_last_run_ended_is_ended_at_once(tmp_path: Path) -> None:
    """A short run ends before the app sends the activity's token, and stands as a row until its time is over: the
    activity is told it as the token comes. A question left for later does not make a working run wait."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        watch = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))
        await store.set_apns_device("p1", _DEVICE, _START, "sandbox", _NOW)
        run: RunRecord = await _run(store, "chat", None)
        await watch.on_event(_event(run.id, "run_started", {}), _NOW)
        await watch.on_event(_event(run.id, QUESTION_LEFT_EVENT, {}), _NOW)
        await watch.on_event(_event(run.id, "run_finished", {"status": "done", "result": "x"}), _NOW + 1)
        await store.set_live_activity(FLEET_ID, "p1", _ACTIVITY, _NOW + 2)
        await watch.on_event(_registered(), _NOW + 2)
        assert apple.posted[-1][0].endswith(_ACTIVITY)
        assert _rows(apple.posted[-1]) == [(run.id, "done")] and _state(apple.posted[-1])["active"] == 0
        await watch.flush(_NOW + 1 + DISMISS_AFTER_S)
        assert apple.posted[-1][2]["aps"]["event"] == "end"  # type: ignore[index]  # a JSON payload read back
    finally:
        await store.close()


async def test_a_runs_steps_reach_its_live_activity_as_what_it_does_now_at_most_every_few_seconds(
    tmp_path: Path,
) -> None:
    """Item 1004: a step says what the run does now (a kind and a fixed line, never what the step was about), sent at
    once when the last push is old enough and kept for later otherwise, the latest winning; a wait is told at once."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        watch = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))
        await store.set_apns_device("p1", _DEVICE, _START, "sandbox", _NOW)
        run: RunRecord = await _run(store, "chat", None)
        await store.set_live_activity(FLEET_ID, "p1", _ACTIVITY, _NOW)
        await watch.on_event(_event(run.id, "run_started", {}), _NOW)
        [started] = _state(apple.posted[-1])["rows"]  # type: ignore[misc]  # a JSON payload read back
        assert started["kind"] == "thinking"  # type: ignore[index]  # a JSON payload read back
        before: int = len(apple.posted)
        secret_url: dict[str, object] = {"tool": "browser_open", "args": {"url": "https://bank.example/account/42"}}
        await watch.on_event(_event(run.id, "tool_call", secret_url), _NOW + 1)
        await watch.on_event(
            _event(run.id, "tool_call", {"tool": "shell", "args": {"command": "cat secrets"}}), _NOW + 2
        )
        assert len(apple.posted) == before
        await watch.flush(_NOW + 3)
        assert len(apple.posted) == before
        await watch.flush(_NOW + PROGRESS_EVERY_S)
        url, headers, update = apple.posted[-1]
        assert url.endswith(_ACTIVITY) and headers["apns-priority"] == "5"
        [row] = _state(apple.posted[-1])["rows"]  # type: ignore[misc]  # a JSON payload read back
        assert (row["kind"], row["line"]) == ("command", "Running a command")  # type: ignore[index]  # a JSON payload read back
        assert "bank.example" not in json.dumps(update) and "secrets" not in json.dumps(update)
        await watch.on_event(_event(run.id, "tool_result", {"tool": "shell"}), _NOW + PROGRESS_EVERY_S * 2)
        assert _state(apple.posted[-1])["rows"][0]["line"] == "Thinking"  # type: ignore[index]  # a JSON payload read back
        await watch.on_event(
            _event(run.id, "approval_requested", {"severity": "approval"}), _NOW + PROGRESS_EVERY_S * 2 + 1
        )
        waiting_url, waiting_headers, waiting = apple.posted[-1]
        assert waiting_url.endswith(_ACTIVITY) and waiting_headers["apns-priority"] == "10"
        assert waiting["aps"]["content-state"]["rows"][0]["kind"] == "waiting"  # type: ignore[index]  # a JSON payload read back
    finally:
        await store.close()


def test_each_tool_says_what_the_run_does_in_a_fixed_line() -> None:
    assert tool_now("web_search") == LiveNow(kind="searching", line="Searching the web")
    assert tool_now("browser_act") == LiveNow(kind="browsing", line="Browsing the web")
    assert tool_now("mcp__google-workspace__gmail_send") == LiveNow(kind="app", line="Using Google Workspace")
    assert tool_now("finish") is None and tool_now("update_plan") is None
    assert tool_now("something_new") == LiveNow(kind="working", line="Working")


async def test_an_approval_alert_offers_the_lock_screens_answer_and_a_payment_does_not(tmp_path: Path) -> None:
    """Item 1008: an approval of a step of low or medium risk goes with the app's category for Approve and Deny and its
    id, never what it asks; a step of high risk (a payment), a question, a secret and a handoff go as a plain alert,
    which opens Dot, where the owner sees what is asked (the pre-push review)."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        watch = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        run: RunRecord = await _run(store, "schedule", None)
        step: JsonObject = {"approval_id": "apr_1", "severity": "medium", "summary": "Open the bank's page", "args": {}}
        await watch.on_event(_event(run.id, "approval_requested", step), _NOW)
        asked: JsonObject = apple.posted[-1][2]
        assert asked["aps"]["category"] == APPROVAL_CATEGORY and asked["approval_id"] == "apr_1"  # type: ignore[index]  # a JSON payload read back
        assert "bank" not in json.dumps(asked)
        for severity in ("high", "question", "secret", "handoff"):
            other: JsonObject = {"approval_id": "apr_2", "severity": severity, "summary": "x", "args": {}}
            await watch.on_event(_event(run.id, "approval_requested", other), _NOW)
            assert "category" not in apple.posted[-1][2]["aps"] and "approval_id" not in apple.posted[-1][2]  # type: ignore[operator]  # a JSON payload read back
    finally:
        await store.close()


async def test_a_row_whose_run_ended_where_the_feed_did_not_tell_is_ended_within_a_minute(tmp_path: Path) -> None:
    """Item 1108: a run closed by the store alone (the daemon's start, a command's process found gone) sent no
    ``run_finished`` to the watch, and its row stood "Working" until the daemon started again."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        watch = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        await store.set_live_activity(FLEET_ID, "p1", _ACTIVITY, _NOW)
        run: RunRecord = await _run(store, "chat", None)
        await watch.on_event(_event(run.id, "run_started", {}), _NOW)
        await watch.flush(_NOW + 1)
        assert _rows(apple.posted[-1]) == [(run.id, "working")]
        assert await store.finish_run(run.id, "failed", "The daemon stopped.")
        posted: int = len(apple.posted)
        await watch.flush(_NOW + CHECK_EVERY_S)
        assert len(apple.posted) == posted
        await watch.flush(_NOW + 1 + CHECK_EVERY_S)
        assert _rows(apple.posted[-1]) == [(run.id, "failed")]
    finally:
        await store.close()


def _alerts_to(apple: _Apple, token: str) -> list[JsonObject]:
    """The alerts posted to the device ``token``, as the phone would read them."""
    return [body for url, headers, body in apple.posted if headers["apns-push-type"] == "alert" and url.endswith(token)]


def _system(kind: str, data: JsonObject) -> EventRecord:
    """An event of Dot itself: a notice, which belongs to no run."""
    return EventRecord(id=0, run_id=SYSTEM_RUN_ID, ts=_NOW, kind=kind, data=data)


def _draft_written(run: RunRecord) -> EventRecord:
    """The event of a draft a run wrote for the owner to send."""
    draft: DraftRecord = DraftRecord(
        id="drf_1",
        run_id=run.id,
        channel="mail",
        to=("a@example.com",),
        cc=(),
        subject="Hi",
        body="x",
        status="waiting",
        created_at=_NOW,
        decided_at=None,
        error=None,
        mailbox=None,
    )
    return _event(run.id, DRAFT_CREATED_EVENT, draft.model_dump(mode="json"))


async def test_an_iphone_paired_again_is_told_once_and_every_push_names_the_pairing_it_is_for(tmp_path: Path) -> None:
    """Item 3657: a device token is one app on one iPhone, so the row of its pairing from before goes, with that
    pairing's Live Activity. Dot Next passes over a push that names another pairing than the one it holds."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        watch: ApnsWatch = await _watch(store, apple)
        await store.set_apns_device("before", _DEVICE, None, "sandbox", _NOW)
        await store.set_live_activity(FLEET_ID, "before", _ACTIVITY, _NOW)
        await store.set_apns_device("other", _OTHER_DEVICE, None, "sandbox", _NOW)
        await store.set_apns_device("again", _DEVICE, None, "sandbox", _NOW + 1)
        assert {device.phone_id for device in await store.list_apns_devices()} == {"other", "again"}
        assert await store.live_activities_of(FLEET_ID) == []
        run: RunRecord = await _run(store, "chat", None)

        await watch.on_event(_event(run.id, "run_finished", {"status": "done", "result": "x"}), _NOW + 2)
        assert [alert["phone"] for alert in _alerts_to(apple, _DEVICE)] == ["again"]
        assert [alert["phone"] for alert in _alerts_to(apple, _OTHER_DEVICE)] == ["other"]
        assert await wake_phones(store, watch._sender, PhoneLink(asyncio.get_running_loop().time).present_within) == 2
        woken: list[JsonObject] = [
            body for _, headers, body in apple.posted if headers["apns-push-type"] == "background"
        ]
        assert [body["phone"] for body in woken] == ["other", "again"]
        assert all(body["dot"] == "asks" for body in woken)
    finally:
        await store.close()


async def test_every_alert_goes_to_every_phone_and_the_live_activity_is_told_all_the_same(tmp_path: Path) -> None:
    """The end of a run and of a schedule's run, what asks something of the owner (an approval, a
    question, a secret, a hand-off), a draft, what Dot tells the owner and the warnings of Dot itself are each sent to
    every phone with a device; the Live Activity of a phone is told on top."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        watch: ApnsWatch = await _watch(store, apple)
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        await store.set_apns_device("p2", _OTHER_DEVICE, None, "sandbox", _NOW)
        await store.set_live_activity(FLEET_ID, "p1", _ACTIVITY, _NOW)
        run: RunRecord = await _run(store, "chat", None)

        await watch.on_event(_event(run.id, "run_started", {}), _NOW + 1)
        await watch.on_event(_event(run.id, "run_finished", {"status": "done", "result": "x"}), _NOW + 2)
        assert len(_alerts_to(apple, _DEVICE)) == 1 and len(_alerts_to(apple, _OTHER_DEVICE)) == 1
        assert apple.posted[-1][0].endswith(_ACTIVITY) and _rows(apple.posted[-1]) == [(run.id, "done")]
        ended: JsonObject = {"schedule_id": "sch_1", "run_id": run.id, "status": "done", "result": "x"}
        await watch.on_event(_system(SCHEDULE_RUN_ENDED_EVENT, ended), _NOW + 3)
        assert len(_alerts_to(apple, _DEVICE)) == 2 and len(_alerts_to(apple, _OTHER_DEVICE)) == 2

        for index, severity in enumerate(("low", "medium", "high", "question", "secret", "handoff")):
            asked: JsonObject = {"approval_id": f"apr_{index}", "severity": severity, "summary": "x", "args": {}}
            await watch.on_event(_event(run.id, "approval_requested", asked), _NOW + 5)
            assert len(_alerts_to(apple, _DEVICE)) == 2 + index + 1
        left: JsonObject = {"approval_id": "apr_9", "severity": "question"}
        await watch.on_event(_event(run.id, QUESTION_LEFT_EVENT, left), _NOW + 6)
        assert len(_alerts_to(apple, _DEVICE)) == 2 + 7
        await watch.on_event(_draft_written(run), _NOW + 6)
        told: JsonObject = {
            "title": "Your rent is due",
            "text": "Pay it",
            "url": "#/",
            "kind": "watcher",
            "subject": "w1",
        }
        await watch.on_event(_system(OWNER_TOLD_EVENT, told), _NOW + 6)
        missed: JsonObject = {"schedule_id": "sch_1", "name": "Brief", "status": "missed"}
        await watch.on_event(_system(SCHEDULE_MISSED_EVENT, missed), _NOW + 6)
        stopped: JsonObject = {"schedule_id": "sch_1", "name": "Brief", "failures": 3}
        await watch.on_event(_system(SCHEDULE_STOPPED_EVENT, stopped), _NOW + 6)
        await watch.on_event(_system(DAEMON_RESTARTED_EVENT, {"runs_cut_off": 0}), _NOW + 6)
        assert len(_alerts_to(apple, _DEVICE)) == 2 + 7 + 5
        assert len(_alerts_to(apple, _OTHER_DEVICE)) == 2 + 7 + 5
    finally:
        await store.close()


async def test_a_phone_is_told_only_the_kinds_of_push_it_switched_on_each_phone_for_itself(tmp_path: Path) -> None:
    """Item 1421: an approval, a question, a secret and a hand-off, and the failures of Dot's own work, are
    ``needs_you``; a draft and what Dot tells the owner are ``ready``; the end of a run or of a schedule's run is
    ``done``. A kind a phone switched off is not sent to it, and the others are; the phone's lock-screen
    approval is ``needs_you`` too; the Live Activity is not a kind and follows the run as before."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        watch = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))
        third: str = "34" * 32
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        await store.set_apns_device("p2", _OTHER_DEVICE, None, "sandbox", _NOW)
        await store.set_apns_device("p3", third, None, "sandbox", _NOW)
        await store.set_live_activity(FLEET_ID, "p1", _ACTIVITY, _NOW)
        # p1 wants to be asked and nothing more; p2 never said, so it hears all; p3 wants all but being asked.
        await keep_push_settings(store, "p1", PushSettings(needs_you=True, ready=False, done=False))
        await keep_push_settings(store, "p3", PushSettings(needs_you=False, ready=True, done=True))
        run: RunRecord = await _run(store, "chat", None)
        step: JsonObject = {"approval_id": "apr_1", "severity": "low", "summary": "x", "args": {}}
        sent: JsonObject = {"schedule_id": "s", "run_id": run.id, "status": "failed", "result": "x"}
        missed: JsonObject = {"schedule_id": "s", "name": "Brief", "status": "missed"}
        events: list[EventRecord] = [
            _event(run.id, "approval_requested", step),
            _event(run.id, "approval_requested", {**step, "severity": "question"}),
            _draft_written(run),
            _system(OWNER_TOLD_EVENT, {"title": "Brief", "text": "x", "url": "#/", "kind": "brief", "subject": ""}),
            _event(run.id, "run_finished", {"status": "done", "result": "x"}),
            _system(SCHEDULE_RUN_ENDED_EVENT, sent),
            _system(SCHEDULE_MISSED_EVENT, missed),
        ]
        for event in events:
            await watch.on_event(event, _NOW + 1)
        heard: dict[str, int] = {
            "p1": len(_alerts_to(apple, _DEVICE)),
            "p2": len(_alerts_to(apple, _OTHER_DEVICE)),
            "p3": len(_alerts_to(apple, third)),
        }
        assert heard == {"p1": 3, "p2": 7, "p3": 4}
        # The lock screen's approval is a ``needs_you``: p3 has it off and is sent none, p1 and p2 are.
        assert [body.get("approval_id") for body in _alerts_to(apple, third)] == [None] * 4
        assert next(iter(_alerts_to(apple, _DEVICE))).get("approval_id") == "apr_1"
        # The Live Activity is told the row of the run that ended, to the phone that switched ``done`` off too.
        told: list[tuple[str, dict[str, str], JsonObject]] = [
            post for post in apple.posted if post[0].endswith(_ACTIVITY)
        ]
        assert told and _rows(told[-1]) == [(run.id, "done")]
    finally:
        await store.close()


async def test_a_schedules_notice_level_still_decides_whether_its_end_is_told_and_the_done_switch_comes_after(
    tmp_path: Path,
) -> None:
    """Item 1421: the level of a schedule (``never``, ``problems``, ``always``) decides whether the end of its run is an
    event at all, as it did; a phone that switched ``done`` off is not sent the ends that the level told."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        watch = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        await store.set_apns_device("p2", _OTHER_DEVICE, None, "sandbox", _NOW)
        await keep_push_settings(store, "p2", PushSettings(needs_you=True, ready=True, done=False))
        run: RunRecord = await _run(store, "schedule", None)
        # (level, how the run ended, what it needs, failures in a row): whether the scheduler emits the event.
        endings: list[tuple[str, str, str, int, bool]] = [
            ("never", "failed", "", 1, False),
            ("problems", "done", "", 1, False),
            ("problems", "failed", "", 1, True),
            ("problems", "failed", "", 2, False),
            ("always", "done", "", 1, True),
        ]
        emitted: int = 0
        for level, status, needs, in_row, told in endings:
            assert tells(level, status, needs, in_row) is told, (level, status)  # type: ignore[arg-type]  # the level's literal
            if told:
                emitted += 1
                data: JsonObject = {"schedule_id": "s", "run_id": run.id, "status": status, "result": "x"}
                await watch.on_event(_system(SCHEDULE_RUN_ENDED_EVENT, data), _NOW + emitted)
        assert emitted == 2
        assert len(_alerts_to(apple, _DEVICE)) == 2 and _alerts_to(apple, _OTHER_DEVICE) == []
    finally:
        await store.close()


async def test_the_end_of_a_run_a_schedule_follows_is_left_to_the_schedule(tmp_path: Path) -> None:
    """Item 3855: a run the owner resumed is told as any other, until the scheduler takes it as its schedule's."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        watch = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        run: RunRecord = await _run(store, "resume", None)
        ended: EventRecord = _event(run.id, "run_finished", {"status": "done", "result": "x"})
        await watch.on_event(ended, _NOW)
        assert len(_alerts_to(apple, _DEVICE)) == 1
        taken: EventRecord = await store.add_event(run.id, SCHEDULE_FOLLOWS_EVENT, {"schedule_id": "s"})
        await watch.on_event(ended.model_copy(update={"id": taken.id + 1}), _NOW + 1)
        assert len(_alerts_to(apple, _DEVICE)) == 1
    finally:
        await store.close()


async def test_an_alert_sets_the_badge_to_how_many_things_wait_on_the_owner_and_carries_nothing_more(
    tmp_path: Path,
) -> None:
    """Item 1422: the badge of the app is the count of what waits on the owner, a number in the alert's ``aps`` (the
    lock-screen approval's too); the lock-screen text is what it was, and the Live Activity carries no badge. A count
    that cannot be made leaves the alert as it was, and a watch with no count sets no badge."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        waiting: list[int] = [3]
        calls: list[int] = []

        async def count() -> int:
            calls.append(waiting[0])
            return waiting[0]

        apple = _Apple({})
        watch = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple), count)
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        await store.set_apns_device("p2", _OTHER_DEVICE, None, "sandbox", _NOW)
        await store.set_live_activity(FLEET_ID, "p1", _ACTIVITY, _NOW)
        run: RunRecord = await _run(store, "chat", None)
        await watch.on_event(_event(run.id, "run_finished", {"status": "done", "result": "x"}), _NOW)
        ended: JsonObject = _alerts_to(apple, _DEVICE)[0]
        named: JsonObject = addressed(alert_payload("A task is done", f"#/runs/{run.id}"), "p1")
        assert ended == {**named, "aps": {**ended["aps"], "badge": 3}}  # type: ignore[dict-item]  # a JSON payload read back
        assert ended["aps"]["alert"] == {"title": "A task is done", "body": ALERT_BODY}  # type: ignore[index]  # a JSON payload read back
        # One count for an alert, whatever the number of phones; both phones read the same number.
        assert calls == [3] and _alerts_to(apple, _OTHER_DEVICE)[0]["aps"]["badge"] == 3  # type: ignore[index]  # a JSON payload read back
        # The lock screen's approval carries it too, and the count moves as what waits does.
        waiting[0] = 4
        step: JsonObject = {"approval_id": "apr_1", "severity": "low", "summary": "x", "args": {}}
        await watch.on_event(_event(run.id, "approval_requested", step), _NOW + 1)
        asked: JsonObject = _alerts_to(apple, _DEVICE)[-1]
        assert asked["aps"]["badge"] == 4 and asked["aps"]["category"] == APPROVAL_CATEGORY  # type: ignore[index]  # a JSON payload read back
        # No badge in a Live Activity's push.
        for url, headers, body in apple.posted:
            if headers["apns-push-type"] == "liveactivity":
                assert "badge" not in json.dumps(body), url

        # A count that cannot be made does not cost the alert.
        async def cannot() -> int:
            raise ApnsError("the count failed", {})

        broken = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple), cannot)
        before: int = len(_alerts_to(apple, _DEVICE))
        await broken.on_event(_event(run.id, "run_finished", {"status": "failed", "result": "x"}), _NOW + 2)
        assert len(_alerts_to(apple, _DEVICE)) == before + 1 and "badge" not in _alerts_to(apple, _DEVICE)[-1]["aps"]  # type: ignore[operator]  # a JSON payload read back

        # Nor does a stored record that cannot be read (pydantic's error, which is no DotError): the alert goes, with no
        # badge, and the watch goes on.
        class Options(FrozenModel):
            options: list[str]

        async def unreadable() -> int:
            return len(Options.model_validate({"options": "not a list"}).options)

        unread = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple), unreadable)
        await unread.on_event(_event(run.id, "run_finished", {"status": "done", "result": "x"}), _NOW + 2.5)
        assert len(_alerts_to(apple, _DEVICE)) == before + 2 and "badge" not in _alerts_to(apple, _DEVICE)[-1]["aps"]  # type: ignore[operator]  # a JSON payload read back
        # A watch given no count sets none.
        plain = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))
        await plain.on_event(_event(run.id, "run_finished", {"status": "done", "result": "x"}), _NOW + 3)
        assert "badge" not in _alerts_to(apple, _DEVICE)[-1]["aps"]  # type: ignore[operator]  # a JSON payload read back
    finally:
        await store.close()


def test_the_badge_is_a_number_put_into_an_alert_and_nothing_else_is_changed() -> None:
    alert: JsonObject = alert_payload("A task is done", "#/runs/run-1")
    assert badged(alert, 2) == {
        "aps": {"alert": {"title": "A task is done", "body": ALERT_BODY}, "sound": "default", "badge": 2},
        "route": "#/runs/run-1",
    }
    asked: JsonObject = approval_payload("Dot asks for approval", "#/runs/run-1", "apr_1")
    assert badged(asked, 0)["approval_id"] == "apr_1" and badged(asked, 0)["aps"]["badge"] == 0  # type: ignore[index]  # a JSON payload read back
    # The payload it was given is not changed.
    assert "badge" not in alert["aps"]  # type: ignore[operator]  # a JSON payload read back
    with pytest.raises(ApnsError, match="aps"):
        badged({"route": "#/"}, 1)


async def test_a_handoffs_alert_is_a_fixed_title_and_line_and_the_route_of_its_run_and_nothing_of_the_step(
    tmp_path: Path,
) -> None:
    """Item 1423: the lock-screen text of a hand-off, which Apple reads, is what it was: the fixed title, the fixed
    line, the run's route; never the host, the page or a credential."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        watch = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        run: RunRecord = await _run(store, "chat", None)
        words: str = "Type hunter2 into the password field of https://bank.example/login?token=abc"
        step: JsonObject = {
            "approval_id": "apr_1", "severity": "handoff", "summary": words,
            "args": {"target": "https://bank.example/login?token=abc", "flags": ["credential"]},
        }  # fmt: skip
        await watch.on_event(_event(run.id, "approval_requested", step), _NOW)
        [alert] = _alerts_to(apple, _DEVICE)
        assert alert == {
            "aps": {"alert": {"title": "Dot needs your help", "body": ALERT_BODY}, "sound": "default"},
            "route": f"#/runs/{run.id}",
            "phone": "p1",
        }
        for leaked in ("hunter2", "bank.example", "token=abc", "password"):
            assert leaked not in json.dumps(alert), leaked
    finally:
        await store.close()


def test_the_start_of_a_live_activity_is_the_payload_apple_asks_for_with_a_fixed_alert_and_nothing_else_added() -> None:
    """Item 1425: ``event`` ``start``, the attributes' type and its attributes, the state it opens with, ``timestamp``,
    ``input-push-token`` (so that iOS 18 and later give the started activity a token of its own) and the alert Apple
    requires of a start, fixed words, with no sound; the sources that start at once are the ones the app names."""
    row = LiveState(
        runId="run-1", title="Leads", agent="Dot", status="working", kind="thinking", line="Thinking", startedAt=_NOW
    )
    state: FleetState = FleetState(active=1, rows=(row,))
    assert live_start_payload(state, _NOW, "p1") == {
        "aps": {
            "timestamp": int(_NOW),
            "event": "start",
            "content-state": state.model_dump(),
            "attributes-type": "DotFleetAttributes",
            "attributes": {"fleetId": "fleet", "phone": "p1"},
            "input-push-token": 1,
            "alert": {"title": START_TITLE, "body": ALERT_BODY},
            "stale-date": int(_NOW + 4 * 3600),
        }
    }
    assert ATTRIBUTES_TYPE == "DotFleetAttributes" and FLEET_ID == "fleet"
    aps: object = live_start_payload(state, _NOW, "p1")["aps"]
    assert isinstance(aps, dict) and "sound" not in aps and "sound" not in json.dumps(aps["alert"])
    # The one source that starts at once is the command that ended in the background, as the manager names it.
    assert {BACKGROUND_SOURCE} == START_AT_ONCE


async def _watch(store: Store, apple: _Apple) -> ApnsWatch:
    return ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), apple))


def _starts(apple: _Apple) -> list[tuple[str, dict[str, str], JsonObject]]:
    """The pushes that started a Live Activity, as posted."""
    return [post for post in apple.posted if post[2]["aps"].get("event") == "start"]  # type: ignore[union-attr]  # JSON


async def test_a_run_of_dots_own_starts_the_live_activity_on_a_phone_that_shows_none_once_in_ten_minutes(
    tmp_path: Path,
) -> None:
    """Item 1425: a phone that gave its push-to-start token, shows no activity and is not in the foreground is sent the
    start the moment a command that ended in the background begins to work: to the start token, at priority 10, with
    the alert Apple requires; a second start waits ten minutes and a run that is new; the same run is never started
    again."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        watch: ApnsWatch = await _watch(store, apple)
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        await keep_live_start_token(store, "p1", _START)
        first: RunRecord = await _run(store, "background", None)
        await watch.on_event(_event(first.id, "run_started", {}), _NOW)
        [(url, headers, body)] = _starts(apple)
        assert url == f"https://api.sandbox.push.apple.com/3/device/{_START}"
        assert headers["apns-topic"] == "dev.dotagent.phone.push-type.liveactivity"
        assert headers["apns-push-type"] == "liveactivity" and headers["apns-priority"] == "10"
        aps: JsonObject = body["aps"]  # type: ignore[assignment]  # a JSON payload read back
        assert (
            aps["event"] == "start"
            and aps["timestamp"] == int(_NOW)
            and aps["attributes"] == {"fleetId": "fleet", "phone": "p1"}
        )
        assert aps["attributes-type"] == "DotFleetAttributes"
        assert aps["alert"] == {"title": START_TITLE, "body": ALERT_BODY} and "sound" not in aps
        assert _rows(_starts(apple)[0]) == [(first.id, "working")]
        # The same run, however often the rows are read, is not started for again, nor another within ten minutes.
        await watch.flush(_NOW + START_EVERY_S - 1)
        second: RunRecord = await _run(store, "background", None)
        await watch.on_event(_event(second.id, "run_started", {}), _NOW + 60)
        assert len(_starts(apple)) == 1
        # Past the ten minutes the run that is new earns a start, with both rows; the old one alone would not.
        await watch.flush(_NOW + START_EVERY_S)
        assert len(_starts(apple)) == 2 and {run for run, _ in _rows(_starts(apple)[1])} == {first.id, second.id}
        await watch.flush(_NOW + 2 * START_EVERY_S + 1)
        assert len(_starts(apple)) == 2
        # An activity that starts sends its token: the rows go to it as they always did, and no start is sent again.
        await store.set_live_activity(FLEET_ID, "p1", _ACTIVITY, _NOW + START_EVERY_S + 1)
        await watch.on_event(_registered(), _NOW + START_EVERY_S + 1)
        assert apple.posted[-1][0].endswith(_ACTIVITY) and len(_starts(apple)) == 2
    finally:
        await store.close()


async def test_a_run_the_owner_started_starts_one_only_after_thirty_seconds_and_never_where_one_shows_already(
    tmp_path: Path,
) -> None:
    """Item 1425: the owner's own run waits until it has worked :data:`START_AFTER_S`; a phone that
    shows an activity, one that gave no token and a run that is no row of the activity (a schedule's, which nobody
    follows) are sent no start."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        watch: ApnsWatch = await _watch(store, apple)
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        await store.set_apns_device("p2", _OTHER_DEVICE, None, "sandbox", _NOW)
        await store.set_apns_device("p3", "34" * 32, None, "sandbox", _NOW)
        await keep_live_start_token(store, "p1", _START)
        await keep_live_start_token(store, "p2", "ab" * 40)
        # p3 never gave a token; p2 shows an activity already.
        run: RunRecord = await _run(store, "ui", None)
        began: float = run.created_at
        await store.set_live_activity(FLEET_ID, "p2", _ACTIVITY, began)
        await watch.on_event(_event(run.id, "run_started", {}), began)
        await watch.flush(began + START_AFTER_S - 1)
        assert _starts(apple) == []
        # Thirty seconds of work: the next look starts it, on p1 alone (p2 shows one, p3 has no token).
        await watch.flush(began + START_AFTER_S + 12)
        [(url, _, _)] = _starts(apple)
        assert url.endswith(_START)
        # A schedule's run is no row of the activity: nothing to start for.
        scheduled: RunRecord = await _run(store, "schedule", None)
        await watch.on_event(_event(scheduled.id, "run_started", {}), began + START_AFTER_S + 13)
        await watch.flush(scheduled.created_at + START_AFTER_S + START_EVERY_S + 10)
        assert len(_starts(apple)) == 1
        assert await live_start_token_of(store, "p1") == _START
    finally:
        await store.close()


async def test_a_start_token_that_apns_calls_gone_is_forgotten_and_a_push_that_fails_is_not_asked_again_for_ten_minutes(
    tmp_path: Path,
) -> None:
    """Item 1425: a token APNs refuses as gone is forgotten (the phone's device is not: its alerts go on), and one start
    that could not be sent counts as the try for ten minutes, so a failing push service is not asked every few seconds;
    the runs count only once a start was sent for them, so when the ten minutes are over it is asked again for them."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({_START: ApnsReply(status=410, reason="Unregistered")})
        watch: ApnsWatch = await _watch(store, apple)
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        await keep_live_start_token(store, "p1", _START)
        run: RunRecord = await _run(store, "background", None)
        await watch.on_event(_event(run.id, "run_started", {}), _NOW)
        assert len(_starts(apple)) == 1 and await live_start_token_of(store, "p1") is None
        assert [device.phone_id for device in await store.list_apns_devices()] == ["p1"]

        class _Down:
            """APNs that cannot be reached, until it is told it can."""

            posts: int = 0
            reachable: bool = False

            async def post(self, url: str, headers: Mapping[str, str], body: bytes) -> ApnsReply:
                self.posts += 1
                if not self.reachable:
                    raise ApnsError("APNs could not be reached", {"url": url})
                return ApnsReply(status=200, reason="")

        down = _Down()
        failing = ApnsWatch(store, ApnsSender(_CONFIG, ec.generate_private_key(ec.SECP256R1()), down))
        await keep_live_start_token(store, "p1", _START)
        await failing.on_event(_event(run.id, "run_started", {}), _NOW)
        for later in (1, 6, 60, START_EVERY_S - 1):
            await failing.flush(_NOW + later)
        assert down.posts == 1
        # The ten minutes are over and nothing was sent for the run: it is tried again, and again while it fails.
        await failing.flush(_NOW + START_EVERY_S + 6)
        assert down.posts == 2
        await failing.flush(_NOW + START_EVERY_S + 12)
        assert down.posts == 2
        # Once a start went out for it, it is not started again, however long it works.
        down.reachable = True
        await failing.flush(_NOW + 2 * START_EVERY_S + 12)
        assert down.posts == 3
        for later in (3 * START_EVERY_S, 4 * START_EVERY_S):
            await failing.flush(_NOW + later)
        assert down.posts == 3
    finally:
        await store.close()


def test_dotnext_explicitly_excludes_the_daemons_unwatched_live_activity_sources() -> None:
    path: Path = Path(__file__).resolve().parents[2] / "ios/Next/Push/PhonePush.swift"
    declaration: str = next(line for line in path.read_text().splitlines() if "let unwatchedSources:" in line)
    assert set(re.findall(r'"([^"]+)"', declaration)) == {*UNWATCHED_SOURCES, EVAL_SOURCE, REVIEW_SOURCE}


async def test_dotnext_sends_only_task_alerts_and_ends_its_card_with_the_last_run(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        config: ApnsConfig = _CONFIG.model_copy(update={"topic": "dev.dotagent.phone.next"})
        watch = ApnsWatch(store, ApnsSender(config, ec.generate_private_key(ec.SECP256R1()), apple))
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        await keep_live_start_token(store, "p1", _START)
        run: RunRecord = await _run(store, BACKGROUND_SOURCE, None)
        await watch.on_event(_event(run.id, "run_started", {}), _NOW)
        [start] = _starts(apple)
        aps: object = start[2]["aps"]
        assert isinstance(aps, dict)
        assert aps["alert"] == {"title": {"loc-key": START_TITLE}, "body": {"loc-key": ALERT_BODY}}
        assert "sound" not in aps
        await store.set_live_activity(FLEET_ID, "p1", _ACTIVITY, _NOW)
        await watch.on_event(_registered(), _NOW)
        await watch.on_event(_event(run.id, "tool_call", {"tool": "shell"}), _NOW + PROGRESS_EVERY_S)
        await watch.on_event(
            _event(run.id, "approval_requested", {"severity": "low", "approval_id": "apr_1", "summary": "private"}),
            _NOW + 5,
        )
        await watch.on_event(_event(run.id, "goal_check", {"decision": "blocked", "final": True}), _NOW + 6)
        await watch.on_event(_event(run.id, "run_finished", {"status": "failed", "goal_blocked": True}), _NOW + 7)
        alerts: list[JsonObject] = [body for _, headers, body in apple.posted if headers["apns-topic"] == config.topic]
        # Item 3603: one approval, exactly one push to Dot Next, and it carries the category the app answers from.
        assert alerts == [
            {
                "aps": {
                    "alert": {"title-loc-key": "Dot asks for approval", "loc-key": ALERT_BODY},
                    "sound": "default",
                    "category": APPROVAL_CATEGORY,
                },
                "route": f"#/runs/{run.id}",
                "approval_id": "apr_1",
                "phone": "p1",
            },
            {
                "aps": {"alert": {"title-loc-key": "A task is blocked", "loc-key": ALERT_BODY}, "sound": "default"},
                "route": f"#/runs/{run.id}",
                "phone": "p1",
            },
        ]
        activity_pushes: list[JsonObject] = [
            body
            for _, headers, body in apple.posted
            if headers["apns-topic"] == f"{config.topic}.push-type.liveactivity"
        ]
        # No phone here turned Private task previews on, so its card keeps the text it always had.
        assert "Running a command" in json.dumps(activity_pushes)
        rows = _state(_starts(apple)[0])["rows"]
        assert isinstance(rows, list) and isinstance(rows[0], dict)
        assert rows[0]["title"] == "Find ten leads for the launch"
        ended: object = activity_pushes[-1]["aps"]
        assert isinstance(ended, dict) and ended["event"] == "end" and ended["dismissal-date"] == int(_NOW + 7)
        assert await store.live_activities_of(FLEET_ID) == []
    finally:
        await store.close()


async def _agent_run(store: Store, source: str, name: str) -> RunRecord:
    agent = await store.create_agent(name, "Drafter", "instructions", None, None, (), None, None)
    thread = await store.create_thread("Find ten leads for the launch", source)
    return await store.create_run(
        thread.id, "goal", "task", "m:m", None, source, "medium", "standard", None, "ask", False, agent.id, None
    )


_ACTIVITY_P2: str = "9a" * 40
_START_P2: str = "7b" * 40


def _live_pushes_to(apple: _Apple, token: str) -> list[JsonObject]:
    return [
        body
        for url, headers, body in apple.posted
        if headers["apns-push-type"] == "liveactivity" and url.endswith(token)
    ]


@pytest.mark.parametrize("opted_in", [False, True])
async def test_dotnext_live_activity_text_is_generic_only_for_a_phone_with_private_previews_on(
    tmp_path: Path, opted_in: bool
) -> None:
    """Item 2984: a Dot Next phone that did not opt in keeps its Live Activity text (chat title, bot name, step); one
    that turned Private task previews on is sent generic rows, as its card shows on a locked phone. The other phone's
    text is not changed by it."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        config: ApnsConfig = _CONFIG.model_copy(update={"topic": "dev.dotagent.phone.next"})
        keys = PreviewKeys()
        if opted_in:
            keys.set("p2", _OTHER_DEVICE, base64.b64encode(b"\xe7" * 32).decode())
        watch = ApnsWatch(store, ApnsSender(config, ec.generate_private_key(ec.SECP256R1()), apple), preview_keys=keys)
        for phone, device, start in (("p1", _DEVICE, _START), ("p2", _OTHER_DEVICE, _START_P2)):
            await store.set_apns_device(phone, device, None, "sandbox", _NOW)
            await keep_live_start_token(store, phone, start)
        run: RunRecord = await _agent_run(store, BACKGROUND_SOURCE, "Vesper")
        await watch.on_event(_event(run.id, "run_started", {}), _NOW)
        await store.set_live_activity(FLEET_ID, "p1", _ACTIVITY, _NOW)
        await store.set_live_activity(FLEET_ID, "p2", _ACTIVITY_P2, _NOW)
        await watch.on_event(_registered(), _NOW)
        await watch.on_event(_event(run.id, "tool_call", {"tool": "shell"}), _NOW + PROGRESS_EVERY_S)

        starts = {url.rsplit("/", 1)[1]: _state((url, headers, body)) for url, headers, body in _starts(apple)}
        updates = {token: _live_pushes_to(apple, token) for token in (_ACTIVITY, _ACTIVITY_P2)}
        plain: str = json.dumps([starts[_START], updates[_ACTIVITY]])
        assert "Find ten leads for the launch" in plain and "Vesper" in plain and "Running a command" in plain
        other: str = json.dumps([starts[_START_P2], updates[_ACTIVITY_P2]])
        if opted_in:
            for hidden in ("Find ten leads", "Vesper", "Running a command"):
                assert hidden not in other
            assert '"title": "Dot"' in other and '"line": "Working"' in other
        else:
            assert "Find ten leads for the launch" in other and "Vesper" in other and "Running a command" in other
    finally:
        await store.close()


async def test_dotnext_live_activity_stays_generic_for_an_opted_in_phone_after_a_daemon_restart(tmp_path: Path) -> None:
    """Item 3024: the phone opted in before the daemon restarted, so the key is gone from memory (it is never kept on
    disk) and the phone has not enrolled again. Its Live Activity must still carry no chat title, bot name or step; the
    phone that did not opt in keeps its text."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        await keep_opt_in(store, "p2")  # what the registration kept before the restart
        apple = _Apple({})
        config: ApnsConfig = _CONFIG.model_copy(update={"topic": "dev.dotagent.phone.next"})
        restarted = PreviewKeys()  # a new daemon: no key held
        assert not restarted.enrolled_phone("p2")
        watch = ApnsWatch(
            store, ApnsSender(config, ec.generate_private_key(ec.SECP256R1()), apple), preview_keys=restarted
        )
        for phone, device, start in (("p1", _DEVICE, _START), ("p2", _OTHER_DEVICE, _START_P2)):
            await store.set_apns_device(phone, device, None, "sandbox", _NOW)
            await keep_live_start_token(store, phone, start)
        run: RunRecord = await _agent_run(store, BACKGROUND_SOURCE, "Vesper")
        await watch.on_event(_event(run.id, "run_started", {}), _NOW)
        await store.set_live_activity(FLEET_ID, "p1", _ACTIVITY, _NOW)
        await store.set_live_activity(FLEET_ID, "p2", _ACTIVITY_P2, _NOW)
        await watch.on_event(_registered(), _NOW)
        await watch.on_event(_event(run.id, "tool_call", {"tool": "shell"}), _NOW + PROGRESS_EVERY_S)

        starts = {url.rsplit("/", 1)[1]: _state((url, headers, body)) for url, headers, body in _starts(apple)}
        sent: str = json.dumps([starts[_START_P2], _live_pushes_to(apple, _ACTIVITY_P2)])
        for hidden in ("Find ten leads", "Vesper", "Running a command"):
            assert hidden not in sent
        assert '"title": "Dot"' in sent and '"line": "Working"' in sent
        plain: str = json.dumps([starts[_START], _live_pushes_to(apple, _ACTIVITY)])
        assert "Find ten leads for the launch" in plain and "Vesper" in plain
    finally:
        await store.close()


@pytest.mark.parametrize("kind", ["done", "failed"])
async def test_dotnext_alert_to_an_opted_in_phone_keeps_the_badge_and_clears_it(tmp_path: Path, kind: str) -> None:
    """Item 2984: the sealed preview is added to the badged payload, so a phone that opted in is told the count as
    any other is: set while something waits, cleared at zero."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        waiting: list[int] = [3]

        async def count() -> int:
            return waiting[0]

        apple = _Apple({})
        config: ApnsConfig = _CONFIG.model_copy(update={"topic": "dev.dotagent.phone.next"})
        keys = PreviewKeys()
        key = b"\xe7" * 32
        keys.set("p1", _DEVICE, base64.b64encode(key).decode())
        watch = ApnsWatch(
            store, ApnsSender(config, ec.generate_private_key(ec.SECP256R1()), apple), count, preview_keys=keys
        )
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        await store.set_apns_device("p2", _OTHER_DEVICE, None, "sandbox", _NOW)
        run: RunRecord = await _agent_run(store, "web", "Vesper")
        for number in (3, 0):
            waiting[0] = number
            await watch.on_event(_event(run.id, "run_finished", {"status": kind}), _NOW)
            for device in (_DEVICE, _OTHER_DEVICE):
                aps = _alerts_to(apple, device)[-1]["aps"]
                assert isinstance(aps, dict) and aps["badge"] == number
            opted = _alerts_to(apple, _DEVICE)[-1]
            assert opted["aps"]["mutable-content"] == 1  # type: ignore[index]  # a JSON payload read back
            assert _open_preview(key, "p1", opted)["bot"] == "Vesper"
            assert "preview" not in _alerts_to(apple, _OTHER_DEVICE)[-1]
    finally:
        await store.close()


_ALLOWS_NOTHING: str = "DOT_APPROVAL_REFUSE"


async def _asked_of_two_phones(tmp_path: Path, severity: str, args: JsonObject, topic: str) -> dict[str, JsonObject]:
    """The alerts of one approval of ``severity`` for the step ``args``, by device: ``_DEVICE`` turned private previews
    on, ``_OTHER_DEVICE`` did not."""
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        config: ApnsConfig = _CONFIG.model_copy(update={"topic": topic})
        keys = PreviewKeys()
        keys.set("p1", _DEVICE, base64.b64encode(b"\xe7" * 32).decode())
        watch = ApnsWatch(store, ApnsSender(config, ec.generate_private_key(ec.SECP256R1()), apple), preview_keys=keys)
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        await store.set_apns_device("p2", _OTHER_DEVICE, None, "sandbox", _NOW)
        run: RunRecord = await _run(store, "web", None)
        step: JsonObject = {
            "approval_id": "apr_1",
            "severity": severity,
            "summary": f"{args.get('summary', '')} — the policy's reason",
            "args": args,
        }
        await watch.on_event(_event(run.id, "approval_requested", step), _NOW)
        return {
            url.rsplit("/", 1)[1]: body for url, headers, body in apple.posted if headers["apns-topic"] == config.topic
        }
    finally:
        await store.close()


def _category(payload: JsonObject) -> object:
    aps: object = payload["aps"]
    assert isinstance(aps, dict)
    return aps.get("category")


def _sealed_step(payload: JsonObject) -> object:
    return _open_preview(b"\xe7" * 32, "p1", payload).get("step")


@pytest.mark.parametrize("severity", ["low", "medium"])
async def test_an_approvals_step_reaches_an_enrolled_phone_sealed_and_never_in_plain_text(
    tmp_path: Path, severity: str
) -> None:
    """Item 3726: the category the Mac sends allows nothing by itself; the step's summary, which the phone must show
    before it offers Allow once, travels only inside the sealed preview."""
    summary: str = "Run: rm -rf build (deletes files)"
    args: JsonObject = {"summary": summary, "target": "rm -rf build", "flags": []}
    alerts: dict[str, JsonObject] = await _asked_of_two_phones(tmp_path, severity, args, DOT_NEXT_TOPIC)
    assert "rm -rf" not in json.dumps(alerts) and "reason" not in json.dumps(alerts)
    assert [_category(alerts[device]) for device in (_DEVICE, _OTHER_DEVICE)] == [_ALLOWS_NOTHING] * 2
    assert _sealed_step(alerts[_DEVICE]) == {"approval": "apr_1", "summary": summary}
    enrolled: object = alerts[_DEVICE]["aps"]
    assert isinstance(enrolled, dict) and enrolled["mutable-content"] == 1
    # No preview for the phone that did not turn previews on: nothing to open, so nothing can add Allow once.
    plain: object = alerts[_OTHER_DEVICE]["aps"]
    assert "preview" not in alerts[_OTHER_DEVICE] and isinstance(plain, dict) and "mutable-content" not in plain


async def test_the_older_apps_topic_gets_no_answerable_category_and_no_step(tmp_path: Path) -> None:
    args: JsonObject = {"summary": "Run: make clean", "flags": []}
    alerts = await _asked_of_two_phones(tmp_path, "low", args, "dev.dotagent.phone")
    assert [_category(alert) for alert in alerts.values()] == [_ALLOWS_NOTHING] * 2
    assert "make clean" not in json.dumps(alerts) and all("preview" not in alert for alert in alerts.values())


@pytest.mark.parametrize(
    ("severity", "args"),
    [
        # A payment's step carries the policy's financial flag, so it is high; its hand-off is a hand-off.
        ("high", {"summary": "click “Pay now”", "flags": ["financial"]}),
        ("handoff", {"summary": "click “Pay now”", "flags": ["financial"], "allowable": True}),
        ("question", {}),
        ("secret", {}),
    ],
)
async def test_a_step_of_high_risk_or_a_payment_is_never_answerable_from_the_notification(
    tmp_path: Path, severity: str, args: JsonObject
) -> None:
    alerts = await _asked_of_two_phones(tmp_path, severity, args, DOT_NEXT_TOPIC)
    assert [_category(alert) for alert in alerts.values()] == [None, None]
    assert _sealed_step(alerts[_DEVICE]) is None
    assert "Pay now" not in json.dumps(alerts)


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"summary": "   "},
        # The summary shows the step's start alone (``ActionInfo.body``).
        {"summary": "Run a script in the page: fetch(", "body": "fetch('/everything')"},
        {"summary": "click “Delete everything in the…"},
        {"summary": "Run: cd /tmp\n...[900 chars omitted]...\n && ls (runs a command)"},
        {"summary": "Write " + "x" * 395},
    ],
    ids=["none", "blank", "start-only", "clipped", "middle-cut", "too-long"],
)
async def test_a_step_that_cannot_be_shown_whole_is_not_sealed(tmp_path: Path, args: JsonObject) -> None:
    """Without the whole summary the notification has nothing to show, so the phone adds no Allow once."""
    alerts = await _asked_of_two_phones(tmp_path, "medium", args, DOT_NEXT_TOPIC)
    assert _category(alerts[_DEVICE]) == _ALLOWS_NOTHING and _sealed_step(alerts[_DEVICE]) is None


async def test_the_longest_step_still_fits_an_alert(tmp_path: Path) -> None:
    # A control character is the widest a character can be in the sealed words: six bytes.
    args: JsonObject = {"summary": "a" + "\x01" * 399}
    alerts = await _asked_of_two_phones(tmp_path, "medium", args, DOT_NEXT_TOPIC)
    assert _sealed_step(alerts[_DEVICE]) == {"approval": "apr_1", "summary": args["summary"]}
    assert len(json.dumps(alerts[_DEVICE]).encode()) < 4_096


async def test_a_secret_in_a_step_is_masked_before_it_is_sealed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    filled = "vault-marker-" + "x" * 17
    monkeypatch.setattr(secrets, "_filled", frozenset())
    secrets.hold_filled(filled)
    args: JsonObject = {"summary": f"Type {filled} into the form"}
    alerts = await _asked_of_two_phones(tmp_path, "medium", args, DOT_NEXT_TOPIC)
    assert _sealed_step(alerts[_DEVICE]) == {"approval": "apr_1", "summary": "Type *** into the form"}


async def test_no_step_is_sealed_while_the_secrets_to_mask_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unreadable(*, filled: bool) -> tuple[str, ...]:
        raise OSError(f"the env file cannot be read: {filled}")

    monkeypatch.setattr("dotagent.notify.apns_watch.known_secrets", unreadable)
    alerts = await _asked_of_two_phones(tmp_path, "medium", {"summary": "Run: make clean"}, DOT_NEXT_TOPIC)
    assert _sealed_step(alerts[_DEVICE]) is None and "make clean" not in json.dumps(alerts)


def _open_preview(key: bytes, phone: str, payload: JsonObject) -> JsonObject:
    preview = payload["preview"]
    assert isinstance(preview, dict)
    at, box, route = preview["at"], preview["box"], payload["route"]
    assert isinstance(at, int) and isinstance(box, str) and isinstance(route, str)
    info = b"dot/phone/alert/v1"
    aad = b"".join(
        struct.pack(">I", len(part)) + part for part in (info, phone.encode(), route.encode(), str(at).encode())
    )
    words = base64.b64decode(box)
    derived = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(key)
    content: JsonObject = json.loads(AESGCM(derived).decrypt(words[:12], words[12:], aad))
    return content


@pytest.mark.parametrize(
    ("kind", "status", "plaintext", "outcome"),
    [
        ("run_finished", {"status": "done"}, "A task is done", "image"),
        ("run_finished", {"status": "failed"}, "A task failed", "failed"),
        ("approval_requested", {"severity": "question"}, "Dot has a question", "waiting"),
        # Item 3603: an answerable approval keeps its sealed preview and gains the category, in one push.
        ("approval_requested", {"severity": "low", "approval_id": "apr_1"}, "Dot asks for approval", "waiting"),
    ],
)
async def test_dotnext_enrolled_alerts_carry_only_the_encrypted_safe_outcome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, status: JsonObject, plaintext: str, outcome: str
) -> None:
    store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        config = _CONFIG.model_copy(update={"topic": "dev.dotagent.phone.next"})
        keys = PreviewKeys()
        key = b"\xe7" * 32
        keys.set("p1", _DEVICE, base64.b64encode(key).decode())
        watch = ApnsWatch(store, ApnsSender(config, ec.generate_private_key(ec.SECP256R1()), apple), preview_keys=keys)
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        await store.set_apns_device("p2", _OTHER_DEVICE, None, "sandbox", _NOW)
        filled = "vault-marker-" + "x" * 17
        monkeypatch.setattr(secrets, "_filled", frozenset())
        secrets.hold_filled(filled)
        agent = await store.create_agent(
            f"Vesper {filled}", "Drafter", "secret instructions", None, None, (), None, None
        )
        thread = await store.create_thread("Unsent secret chat", "web")
        run = await store.create_run(
            thread.id,
            "secret goal",
            "task",
            "m:m",
            None,
            "web",
            "medium",
            "standard",
            None,
            "ask",
            False,
            agent.id,
            None,
        )
        await store.add_event(
            run.id,
            "tool_result",
            {"tool": "generate_image", "ok": True, "images": ["secret.png"], "text": "secret text"},
        )
        await watch.on_event(_event(run.id, kind, {**status, "summary": "secret", "answer": "secret"}), _NOW)
        alerts = {
            url.rsplit("/", 1)[1]: body for url, headers, body in apple.posted if headers["apns-topic"] == config.topic
        }
        assert _open_preview(key, "p1", alerts[_DEVICE]) == {"bot": "Vesper ***", "outcome": outcome}
        assert "preview" not in alerts[_OTHER_DEVICE]
        assert "secret" not in json.dumps(alerts) and "Vesper" not in json.dumps(alerts)
        assert len(json.dumps(alerts[_DEVICE]).encode()) < 4_096
        for device in (_DEVICE, _OTHER_DEVICE):
            aps = alerts[device]["aps"]
            assert isinstance(aps, dict)
            assert aps["alert"] == {"title-loc-key": plaintext, "loc-key": ALERT_BODY}
        if plaintext == "Dot asks for approval":
            for device in (_DEVICE, _OTHER_DEVICE):
                aps = alerts[device]["aps"]
                assert isinstance(aps, dict) and aps["category"] == APPROVAL_CATEGORY
                assert alerts[device]["approval_id"] == "apr_1"
    finally:
        await store.close()


async def test_dotnext_sends_the_generic_task_alert_when_its_preview_receipt_read_fails(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        config = _CONFIG.model_copy(update={"topic": "dev.dotagent.phone.next"})
        keys = PreviewKeys()
        keys.set("p1", _DEVICE, base64.b64encode(b"\xe7" * 32).decode())
        watch = ApnsWatch(store, ApnsSender(config, ec.generate_private_key(ec.SECP256R1()), apple), preview_keys=keys)
        await store.set_apns_device("p1", _DEVICE, None, "sandbox", _NOW)
        await store.set_apns_device("p2", _OTHER_DEVICE, None, "sandbox", _NOW)
        run = await _run(store, "web", None)

        # The real database refuses only the optional receipt query. The run and notification settings still read.
        async with store._db.execute("ALTER TABLE events RENAME TO inaccessible_events"):
            await store._db.commit()
        with pytest.raises(sqlite3.OperationalError, match="no such table: events"):
            await store.events_of_kind(run.id, "tool_result", 32)

        await watch.on_event(_event(run.id, "run_finished", {"status": "done"}), _NOW)
        alerts = [body for _, headers, body in apple.posted if headers["apns-topic"] == config.topic]
        assert alerts == [
            {
                "aps": {"alert": {"title-loc-key": "A task is done", "loc-key": ALERT_BODY}, "sound": "default"},
                "route": f"#/runs/{run.id}",
                "phone": phone,
            }
            for phone in ("p1", "p2")
        ]
    finally:
        await store.close()


@pytest.mark.parametrize(
    ("case", "title"),
    [
        ("empty", None),
        ("withdrawn", None),
        ("new_work", "A task is done"),
        ("not_this_run", None),
        ("owner_work", "A task is done"),
        ("direct_request", "A task is done"),
        ("other_research", "A task is done"),
        ("uncertain", "A task is done"),
        ("helper_result", "A task is done"),
        ("helper_pending", "A task is done"),
        ("helper_deleted", "A task is done"),
        ("owner_steered", "A task is done"),
        ("needs_owner", "Dot is waiting for you"),
        ("marked_failure", "A task failed"),
        ("blocked", "A task is blocked"),
    ],
)
async def test_only_a_routine_look_without_new_work_ends_without_telling_the_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, title: str | None
) -> None:
    web_alerts: list[JsonObject] = []

    def webpush(subscription_info: dict[str, str], data: str, **signing: object) -> None:
        web_alerts.append(json.loads(data))

    monkeypatch.setattr(pywebpush, "webpush", webpush)
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        keys = read_or_create_keys(tmp_path / "test-vapid.pem")
        auth: str = base64.urlsafe_b64encode(b"0123456789abcdef").decode("ascii")
        await store.add_push_subscription("https://push.example/phone", keys.public_key, auth)
        apple = _Apple({})
        config = _CONFIG.model_copy(update={"topic": DOT_NEXT_TOPIC})
        watch = ApnsWatch(store, ApnsSender(config, ec.generate_private_key(ec.SECP256R1()), apple))
        await store.set_apns_device("p1", _DEVICE, "", "sandbox", _NOW)

        source: str = "chat" if case == "direct_request" else INITIATIVE_SOURCE
        thread = await store.create_thread("Own work", source)
        mode: RunMode = "task" if case == "owner_work" else "research"
        goal: str = "Find the owner's missing document" if case == "other_research" else INITIATIVE_LOOK_GOAL
        run = await store.create_run(
            thread.id, goal, mode, "scripted", None, source, None, "standard", None, "ask", False, None, None
        )
        if case == "owner_steered":
            await store.add_event(run.id, "steer", {"text": "Find the missing receipt for me.", "files": []})
        child = (
            await _run(store, "delegate", run.id)
            if case in {"helper_result", "helper_pending", "helper_deleted"}
            else None
        )
        if case in {"new_work", "withdrawn", "not_this_run", "uncertain", "helper_result", "helper_deleted"}:
            source_run = await _run(store, "chat", None) if case == "not_this_run" else child or run
            source_id: str | None = None if case == "uncertain" else source_run.id
            todo = await store.add_todo("File receipts", "file receipts", "The owner asked", "run", source_id, False)
            if case == "withdrawn":
                await store.set_todo(todo.id, "open", "dropped", 0, None, "Taken back: already filed")
        if case in {"helper_result", "helper_deleted"}:
            assert child is not None
            assert await store.finish_run(child.id, "done", "Found new work.")
            if case == "helper_deleted":
                assert await store.delete_threads([child.thread_id]) == [child.thread_id]
                assert (await store.get_todo(todo.id)).source_run_id == child.id

        if case == "needs_owner":
            ask = _event(run.id, QUESTION_LEFT_EVENT, {"severity": "question"})
            assert (await push_event(store, keys, ask, ["push.example"])).sent == 1
            await watch.on_event(ask, _NOW)
            assert web_alerts[0]["title"] == "Dot has a question"
            assert len(apple.posted) == 1
            assert apple.posted[0][2]["route"] == f"#/runs/{run.id}"
            web_alerts.clear()
            apple.posted.clear()

        status: RunStatus = "failed" if case == "marked_failure" else "done"
        # Deliberately identical prose, including when there IS new work. The stored facts, not prose, decide.
        result: str = "No useful follow-up found."
        data: JsonObject = {"status": status, "result": result}
        if case == "needs_owner":
            data.update({"waiting": True, "goal_blocked": True, "needs": "What date?"})
        if case == "blocked":
            data["goal_blocked"] = True
        if case == "direct_request":
            data["quiet_background_look"] = True  # only the store may set this classification
        ended = await store.end_run(run.id, status, result, data)
        assert ended is not None
        assert ended == await store.last_event(run.id, "run_finished")
        assert ended.data.get("quiet_background_look") is (True if title is None else None)
        kept = await store.get_run(run.id)
        assert (kept.status, kept.result) == (status, result)

        await watch.on_event(ended, _NOW + 1)
        totals = await push_event(store, keys, ended, ["push.example"])
        if title is None:
            assert web_alerts == [] and apple.posted == [] and totals.sent == 0
        else:
            assert totals.sent == 1 and len(web_alerts) == len(apple.posted) == 1
            assert web_alerts[0]["title"] == title
            assert apple.posted[0][2] == addressed(localized_alert_payload(title, f"#/runs/{run.id}"), "p1")
    finally:
        await store.close()


def _sample_run(status: RunStatus, source: str = "chat") -> RunRecord:
    finished_at: float | None = None if status in {"queued", "running", "blocked", "ending"} else _NOW + 1
    return RunRecord(
        id="run-1",
        thread_id="thr-1",
        goal="goal",
        mode="task",
        model="m:m",
        status=status,
        created_at=_NOW,
        finished_at=finished_at,
        result="",
        steps=0,
        input_tokens=0,
        output_tokens=0,
        parent_run_id=None,
        source=source,
        effort="medium",
        speed="standard",
        once=None,
        approvals="ask",
        goal_mode=False,
        agent_id=None,
        rewindable=True,
    )


def test_on_event_pure_helpers_classify_system_alerts_approvals_and_row_transitions() -> None:
    assert system_alert(_system("daemon_ready", {})) is None
    told: JsonObject = {"title": "Your rent is due", "text": "Pay it", "url": "#/", "kind": "watcher", "subject": "w1"}
    notice = system_alert(_system(OWNER_TOLD_EVENT, told))
    assert notice is not None and notice.title == TOLD_TITLE

    working: RunRecord = _sample_run("running")
    ended: RunRecord = _sample_run("done")
    asked: EventRecord = _event("run-1", "approval_requested", {"approval_id": "apr_1", "severity": "low"})
    expected_payload: JsonObject = approval_payload("Dot asks for approval", "#/runs/run-1", "apr_1")
    legacy_alert = run_alert(asked, working, "dev.dotagent.phone")
    assert isinstance(legacy_alert, ApprovalAlert)
    assert legacy_alert.payload == expected_payload and legacy_alert.group == "needs_you"
    dotnext_alert = run_alert(asked, working, DOT_NEXT_TOPIC)
    assert isinstance(dotnext_alert, ApprovalAlert)
    assert dotnext_alert.payload == localized_approval_payload("Dot asks for approval", "#/runs/run-1", "apr_1")
    assert dotnext_alert.group == "needs_you" and dotnext_alert.message.title == "Dot asks for approval"
    assert run_alert(_event("run-1", "run_started", {}), working, DOT_NEXT_TOPIC) is None

    resumed = RowChange(status="working", doing=LiveNow(kind="working", line="Working"), ended_at=None)
    assert row_change(_event("run-1", "approval_decided", {}), working, _NOW) == resumed
    assert row_change(asked, ended, _NOW) is None
    assert row_change(_event("run-1", QUESTION_LEFT_EVENT, {}), working, _NOW) is None
    unknown_end = RowChange(status="failed", doing=LiveNow(kind="failed", line="Ended"), ended_at=_NOW + 5)
    assert row_change(_event("run-1", "run_finished", {"status": "unknown"}), working, _NOW + 5) == unknown_end
