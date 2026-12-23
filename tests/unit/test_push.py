"""Web push (item 52): the key pair is made once and kept private, an event of a run or of Dot itself becomes the
message the phone shows (or none), and a subscription's push service that says gone makes the subscription go."""

import base64
import json
import stat
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import pywebpush
import requests
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import VapidException
from pywebpush import WebPushException
from structlog.testing import capture_logs

from dotagent.config import NotifyConfig, load_defaults
from dotagent.core.errors import PushSubscriptionHeld
from dotagent.events import SYSTEM_RUN_ID
from dotagent.notify import push
from dotagent.notify.keys import keys_problem
from dotagent.notify.push import (
    PUSH_GROUPS,
    PUSH_KINDS,
    WAITING_TITLE,
    PushError,
    PushKeys,
    PushMessage,
    PushTotals,
    gone,
    message_group,
    notice_message,
    push_event,
    push_group,
    push_message,
    read_or_create_keys,
    task_notice,
)
from dotagent.store.db import Store
from dotagent.store.models import EventRecord, PushSubscription, RunRecord

_NOW: float = 1_700_000_000.0


def _run(parent: str | None) -> RunRecord:
    return RunRecord(
        id="run-1",
        thread_id="thr-1",
        goal="Find ten leads for the launch and write them down",
        mode="task",
        model="scripted",
        status="running",
        created_at=_NOW,
        finished_at=None,
        result="",
        steps=0,
        input_tokens=0,
        output_tokens=0,
        parent_run_id=parent,
        source="test",
        effort=None,
        speed="standard",
        once=None,
        approvals="ask",
        goal_mode=False,
        agent_id=None,
        rewindable=False,
    )


def _event(kind: str, data: dict[str, object]) -> EventRecord:
    return EventRecord(id=1, run_id="run-1", ts=_NOW, kind=kind, data=data)


def _notice(kind: str, data: dict[str, object]) -> EventRecord:
    return EventRecord(id=0, run_id=SYSTEM_RUN_ID, ts=_NOW, kind=kind, data=data)


def test_the_keys_are_made_once_private_and_reused(tmp_path: Path) -> None:
    path: Path = tmp_path / "vapid-key.pem"
    first: PushKeys = read_or_create_keys(path)
    assert path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO) == 0
    assert "PRIVATE KEY" in first.private_pem and len(first.public_key) == 87
    assert read_or_create_keys(path) == first


@pytest.mark.parametrize(
    ("kind", "data", "parent", "expected"),
    [
        (
            "approval_requested",
            {"severity": "question", "summary": "Which colour? — asked", "args": {"question": "Which colour?"}},
            None,
            task_notice("Dot has a question", "run-1", "waiting"),
        ),
        (
            "question_left",
            {
                "approval_id": "apr-1",
                "tool": "ask_user",
                "summary": "Which colour?",
                "severity": "question",
                "args": {"question": "Which colour?", "options": []},
            },
            None,
            task_notice("Dot has a question", "run-1", "waiting"),
        ),
        (
            "approval_requested",
            {"severity": "handoff", "summary": "Open https://example.com/ — rule", "args": {}},
            "run-0",
            task_notice("Dot needs your help", "run-1", "waiting"),
        ),
        (
            "approval_requested",
            {"severity": "high", "summary": "rm -rf build — destructive", "args": {"kind": "shell"}},
            None,
            task_notice("Dot asks for approval", "run-1", "waiting"),
        ),
        (
            "run_finished",
            {"status": "done", "result": "\n  \nTen leads are in leads.csv.\n\n| name | site |", "needs": ""},
            None,
            task_notice("A task is done", "run-1", "done"),
        ),
        (
            "run_finished",
            {"status": "failed", "result": "The model provider failed: timed out", "needs": ""},
            None,
            task_notice("A task failed", "run-1", "failed"),
        ),
        (
            # Item 2249: an end the goal check did not accept is not verified, as the pages say it, not "failed".
            "run_finished",
            {"status": "failed", "end_reason": "goal_check_refused", "result": "Booked.", "needs": ""},
            None,
            task_notice("A task is not verified", "run-1", "failed"),
        ),
        (
            # Item 2981: the goal check's own trouble is no news for the owner: the run's answer finished.
            "run_finished",
            {"status": "failed", "end_reason": "goal_check_unavailable", "result": "Booked.", "needs": ""},
            None,
            task_notice("A task is done", "run-1", "done"),
        ),
        (
            # Item 2981: the goal check's own trouble is no news for the owner: the run's answer finished.
            "run_finished",
            {"status": "failed", "end_reason": "unavailable", "result": "Booked.", "needs": ""},
            None,
            task_notice("A task is done", "run-1", "done"),
        ),
        (
            # Item 2981: the goal check's own trouble is no news for the owner: the run's answer finished.
            "run_finished",
            {"status": "failed", "end_reason": "provider_refusal", "result": "Booked.", "needs": ""},
            None,
            task_notice("A task is done", "run-1", "done"),
        ),
        (
            # Item 2981: the goal check's own trouble is no news for the owner: the run's answer finished.
            "run_finished",
            {"status": "failed", "end_reason": "malformed_verdict", "result": "Booked.", "needs": ""},
            None,
            task_notice("A task is done", "run-1", "done"),
        ),
        (
            # Item 2981: a check that found the evidence not enough is an outcome, and is told.
            "run_finished",
            {"status": "failed", "end_reason": "unmet_evidence", "result": "Booked.", "needs": ""},
            None,
            task_notice("A task is not verified", "run-1", "failed"),
        ),
        (
            # Item 2581: a run that ended partly done says so, not "failed".
            "run_finished",
            {"status": "failed", "end_reason": "partial", "result": "1. Pack.", "needs": ""},
            None,
            task_notice("A task is partly done", "run-1", "failed"),
        ),
        (
            "run_finished",
            {"status": "failed", "goal_blocked": True, "result": "private obstacle"},
            None,
            task_notice("A task is blocked", "run-1", "waiting"),
        ),
        ("run_finished", {"status": "cancelled"}, None, None),
        ("goal_check", {"decision": "achieved", "final": True}, None, None),
        ("run_finished", {"status": "done", "result": "Done.", "needs": ""}, "run-0", None),
        ("run_started", {}, None, None),
    ],
)
def test_an_event_becomes_the_message_the_phone_shows_or_none(
    kind: str, data: dict[str, object], parent: str | None, expected: PushMessage | None
) -> None:
    assert push_message(_event(kind, data), _run(parent)) == expected


@pytest.mark.parametrize(
    ("kind", "data", "expected"),
    [
        (
            "schedule_missed",
            {
                "schedule_id": "sch-1",
                "name": "Morning digest",
                "status": "skipped: 125 minutes overdue (Dot was off or the Mac slept)",
            },
            PushMessage(
                title="A schedule did not run",
                phone_title="A schedule did not run",
                body="Morning digest: skipped: 125 minutes overdue (Dot was off or the Mac slept)",
                route="#/settings/schedules",
                state="failed",
            ),
        ),
        (
            "daemon_restarted",
            {"runs_cut_off": 0},
            PushMessage(
                title="Dot restarted after an unexpected stop",
                phone_title="Dot restarted after an unexpected stop",
                body="No task was cut off.",
                route="#/runs",
                state="failed",
            ),
        ),
        (
            "daemon_restarted",
            {"runs_cut_off": 1},
            PushMessage(
                title="Dot restarted after an unexpected stop",
                phone_title="Dot restarted after an unexpected stop",
                body="1 task was cut off.",
                route="#/runs",
                state="failed",
            ),
        ),
        (
            "daemon_restarted",
            {"runs_cut_off": 3},
            PushMessage(
                title="Dot restarted after an unexpected stop",
                phone_title="Dot restarted after an unexpected stop",
                body="3 tasks were cut off.",
                route="#/runs",
                state="failed",
            ),
        ),
        (
            "schedule_run_ended",
            {
                "schedule_id": "sch_1",
                "run_id": "run_1",
                "status": "failed",
                "result": "\nThe site moved.\nTried twice.",
            },
            PushMessage(
                title="A task failed",
                phone_title="A task failed",
                body="The site moved.",
                route="#/runs/run_1",
                state="failed",
            ),
        ),
        (
            "schedule_stopped",
            {"schedule_id": "sch_1", "name": "weekly report", "failures": 3},
            PushMessage(
                title="A schedule was switched off",
                phone_title="A schedule was switched off",
                body="weekly report: its last 3 tasks failed. Switch it back on in Scheduled tasks.",
                route="#/settings/schedules",
                state="failed",
            ),
        ),
        (
            "schedule_stopped",
            {"schedule_id": "sch_1", "name": "x" * 200, "failures": 5},
            PushMessage(
                title="A schedule was switched off",
                phone_title="A schedule was switched off",
                body="x" * 75 + "…: its last 5 tasks failed. Switch it back on in Scheduled tasks.",
                route="#/settings/schedules",
                state="failed",
            ),
        ),
        ("run_finished", {"status": "done", "result": "Done.", "needs": ""}, None),
    ],
)
def test_an_event_of_dot_itself_becomes_the_message_the_phone_shows_or_none(
    kind: str, data: dict[str, object], expected: PushMessage | None
) -> None:
    assert notice_message(_notice(kind, data)) == expected


def test_gone_is_what_the_push_service_says_with_404_or_410() -> None:
    assert gone(PushError("gone", {"endpoint": "https://push.example/1", "status": 410}))
    assert gone(PushError("gone", {"endpoint": "https://push.example/1", "status": 404}))
    assert not gone(PushError("refused", {"endpoint": "https://push.example/1", "status": 500}))
    assert not gone(PushError("unreachable", {"endpoint": "https://push.example/1", "status": None}))


@pytest.mark.asyncio
async def test_subscriptions_are_kept_by_endpoint_and_deleted(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        first: PushSubscription = await store.add_push_subscription("https://push.example/a", "p1", "a1")
        await store.add_push_subscription("https://push.example/a", "p2", "a2")
        await store.add_push_subscription("https://push.example/b", "p3", "a3")
        listed: list[PushSubscription] = await store.list_push_subscriptions()
        assert [(s.endpoint, s.p256dh, s.auth) for s in listed] == [
            ("https://push.example/a", "p2", "a2"),
            ("https://push.example/b", "p3", "a3"),
        ]
        assert listed[0].created_at == first.created_at
        await store.delete_push_subscription("https://push.example/a")
        assert [s.endpoint for s in await store.list_push_subscriptions()] == ["https://push.example/b"]
    finally:
        await store.close()


def test_keys_that_cannot_encrypt_a_message_are_named() -> None:
    point: bytes = (
        ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    )
    p256dh: str = base64.urlsafe_b64encode(point).decode("ascii")
    auth: str = base64.urlsafe_b64encode(b"0123456789abcdef").decode("ascii")
    assert keys_problem(p256dh, auth) is None
    assert keys_problem(p256dh.rstrip("="), auth.rstrip("=")) is None
    off_curve: str = base64.urlsafe_b64encode(b"\x04" + bytes(64)).decode("ascii")
    assert keys_problem(off_curve, auth) == "p256dh is not a point of P-256"
    assert keys_problem("!!!", auth) == "p256dh is not 65 bytes in URL-safe base64"
    assert keys_problem(p256dh, "c2hvcnQ") == "auth is not 16 bytes in URL-safe base64"


class _Answer:
    """What a push service answers, as pywebpush hands it on in a ``WebPushException``."""

    def __init__(self, status_code: int) -> None:
        self.status_code: int = status_code
        self.text: str = f"MARKER-answer-{status_code}"


# The hosts of the endpoints these tests store (``[notify] push_hosts`` in a daemon).
_HOSTS: tuple[str, ...] = ("push.example",)
# Dot's packaged ``[notify] push_hosts``.
_DEFAULT_HOSTS: list[str] = NotifyConfig.model_validate(load_defaults()["notify"]).push_hosts


def _usable_keys() -> tuple[str, str]:
    point: bytes = (
        ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    )
    return base64.urlsafe_b64encode(point).decode("ascii"), base64.urlsafe_b64encode(b"0123456789abcdef").decode(
        "ascii"
    )


@pytest.mark.asyncio
async def test_each_subscription_is_pushed_on_its_own_and_the_caller_gets_the_totals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The code review's Y15: one subscription that fails keeps no other from its message. A push service that calls a
    subscription gone (410) or keys that cannot encrypt get it deleted; any other refusal is logged and counted, and
    the subscription kept; the good one gets the message (pywebpush is a fake here: no push service is called)."""
    answers: dict[str, int] = {"https://push.example/gone": 410, "https://push.example/refusing": 500}
    taken: list[tuple[str, object]] = []

    def webpush(subscription_info: dict[str, str], data: str, **signing: object) -> None:
        endpoint: str = subscription_info["endpoint"]
        if endpoint in answers:
            raise WebPushException("Push failed", response=_Answer(answers[endpoint]))
        taken.append((endpoint, json.loads(data)))

    # The daemon loads pywebpush when it first sends (item 729), so the fake takes the library's own place.
    monkeypatch.setattr(pywebpush, "webpush", webpush)
    keys: PushKeys = read_or_create_keys(tmp_path / "vapid-key.pem")
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        p256dh, auth = _usable_keys()
        for endpoint in ("https://push.example/gone", "https://push.example/refusing", "https://push.example/good"):
            await store.add_push_subscription(endpoint, p256dh, auth)
        await store.add_push_subscription("https://push.example/unusable", "!!!", auth)
        totals: PushTotals = await push_event(store, keys, _notice("daemon_restarted", {"runs_cut_off": 0}), _HOSTS)
        assert totals == PushTotals(sent=1, failed=1, removed=2)
        assert taken == [
            (
                "https://push.example/good",
                {
                    "title": "Dot restarted after an unexpected stop",
                    "body": "No task was cut off.",
                    "route": "#/runs",
                    "state": "failed",
                },
            )
        ]
        assert [kept.endpoint for kept in await store.list_push_subscriptions()] == [
            "https://push.example/refusing",
            "https://push.example/good",
        ]
        # An event the phone is not told of reaches no push service.
        assert await push_event(store, keys, _notice("run_started", {}), _HOSTS) == PushTotals(
            sent=0, failed=0, removed=0
        )
        assert len(taken) == 1
    finally:
        await store.close()


class _Echo:
    """A refusal whose answer repeats the path it was posted to, as a push service's error page may."""

    def __init__(self, status_code: int, endpoint: str) -> None:
        self.status_code: int = status_code
        self.text: str = f"MARKER-{status_code} for {urlsplit(endpoint).path}"


@pytest.mark.asyncio
async def test_no_log_line_holds_more_of_an_endpoint_than_its_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3727: an endpoint's path is the subscription's secret, a paired phone reads the logs' tails, and whole
    endpoints were in them, the answers and the network's errors among them."""
    statuses: dict[str, int] = {"gone": 410, "busy": 503}

    def webpush(subscription_info: dict[str, str], data: str, **signing: object) -> None:
        endpoint: str = subscription_info["endpoint"]
        name: str = urlsplit(endpoint).path.rsplit("-", 1)[1]
        if name in statuses:
            raise WebPushException("Push failed", response=_Echo(statuses[name], endpoint))
        if name == "unreachable":
            # The address as requests spells it in its errors: not as it was given (``%2f`` becomes ``%2F``).
            path: str = requests.Request("POST", endpoint).prepare().path_url
            raise requests.ConnectionError(f"HTTPSConnectionPool: Max retries exceeded with url: {path} (no route)")
        if name == "unsigned":
            raise VapidException(f"Missing 'aud' from claims for {endpoint}")

    monkeypatch.setattr(pywebpush, "webpush", webpush)
    monkeypatch.setattr(push, "_AGAIN_AFTER_S", 0.0)
    keys: PushKeys = read_or_create_keys(tmp_path / "vapid-key.pem")
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        p256dh, auth = _usable_keys()
        for name in ("gone", "busy", "unreachable", "unsigned"):
            await store.add_push_subscription(f"https://push.example/wp/SECRET-{name}", p256dh, auth)
        quoted: str = "https://push.example/wp/SECRET%2f%53ECRET123-unreachable?q=%2fSECRET123456"
        await store.add_push_subscription(quoted, p256dh, auth)
        await store.add_push_subscription("https://push.example/wp/SECRET-unusable", "!!!", auth)
        await store.add_push_subscription("https://elsewhere.example/wp/SECRET-refused", p256dh, auth)
        with capture_logs() as logs:
            await push_event(store, keys, _notice("daemon_restarted", {"runs_cut_off": 0}), _HOSTS)
        assert sorted(str(entry["event"]) for entry in logs) == [
            "push_asked_again",
            "push_failed",
            "push_failed",
            "push_failed",
            "push_failed",
            "push_subscription_gone",
            "push_subscription_host_refused",
            "push_subscription_unusable",
        ]
        assert "SECRET" not in str(logs)
        assert all(entry["host"] in ("push.example", "elsewhere.example") for entry in logs)
        # What a refusal says is still there, but for the address.
        assert "MARKER-503" in str(logs) and "no route" in str(logs)
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_a_busy_push_service_is_asked_once_more(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A 503 lost the message before (the outside audit of 2026-10-17, R13); the service is asked once more, and a
    second refusal is the outcome (pywebpush is a fake here: no push service is called)."""
    answers: list[int] = [503]
    taken: list[str] = []

    def webpush(subscription_info: dict[str, str], data: str, **signing: object) -> None:
        if answers:
            raise WebPushException("Push failed", response=_Answer(answers.pop(0)))
        taken.append(subscription_info["endpoint"])

    # The daemon loads pywebpush when it first sends (item 729), so the fake takes the library's own place.
    monkeypatch.setattr(pywebpush, "webpush", webpush)
    keys: PushKeys = read_or_create_keys(tmp_path / "vapid-key.pem")
    p256dh, auth = _usable_keys()
    subscription: PushSubscription = PushSubscription(
        endpoint="https://push.example/busy", p256dh=p256dh, auth=auth, created_at=_NOW
    )
    message: PushMessage = PushMessage(title="t", phone_title="A task failed", body="b", route="#/runs", state="failed")
    await push.send_push(keys, subscription, message)
    assert taken == ["https://push.example/busy"]
    answers.extend([503, 503])
    with pytest.raises(PushError):
        await push.send_push(keys, subscription, message)
    assert answers == []


def test_a_blocked_end_is_told_under_needs_you() -> None:
    blocked: PushMessage | None = push_message(
        _event("run_finished", {"status": "failed", "goal_blocked": True, "result": "x"}), _run(None)
    )
    assert blocked is not None and message_group("run_finished", blocked) == "needs_you"


def test_the_end_of_a_schedules_run_is_its_schedules_to_tell() -> None:
    """Item 461: a run a schedule started is told by its schedule, at its level (``schedule_run_ended``)."""
    ended: EventRecord = _event("run_finished", {"status": "failed", "result": "The site moved.", "needs": ""})
    scheduled: RunRecord = _run(None).model_copy(update={"source": "schedule"})
    assert push_message(ended, scheduled) is None
    assert push_message(ended, _run(None)) == task_notice("A task failed", "run-1", "failed")


def test_the_end_of_a_run_that_waits_on_the_owner_says_it_waits_not_done() -> None:
    """Item 2070: a run done as far as it can go, waiting on the owner, is told as a wait, not as "done"; like every
    task notice it carries fixed words, and what it needs stays in its chat."""
    waiting: EventRecord = _event(
        "run_finished",
        {
            "status": "done",
            "result": "Four forms are filled.",
            "needs": "Press Submit in the four tabs.",
            "waiting": True,
            "goal_blocked": True,
        },
    )
    assert push_message(waiting, _run(None)) == task_notice(WAITING_TITLE, "run-1", "waiting")
    # Told with what waits on the owner, so that a phone's switch of that kind decides it, not the one of what ended.
    told: PushMessage | None = push_message(waiting, _run(None))
    assert told is not None and message_group("run_finished", told) == "needs_you"
    done: PushMessage | None = push_message(_event("run_finished", {"status": "done", "result": "Done."}), _run(None))
    assert done is not None and message_group("run_finished", done) == "done"
    # A failed run that said what it needs waits on the owner too (item 1061), as the web and the phone show it.
    said: EventRecord = _event("run_finished", {"status": "failed", "result": "No code.", "needs": "The bank's code."})
    assert push_message(said, _run(None)) == task_notice(WAITING_TITLE, "run-1", "waiting")
    silent: EventRecord = waiting.model_copy(update={"data": {**waiting.data, "needs": ""}})
    assert push_message(silent, _run(None)) == task_notice(WAITING_TITLE, "run-1", "waiting")


@pytest.mark.asyncio
async def test_a_push_is_signed_with_a_subject_apple_takes_and_a_refusal_keeps_its_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 992: every push to an iPhone was refused with 403 (253 of 253 in the owner's log), and only the status was
    kept. Apple refuses a VAPID subject it cannot reach (BadJwtToken), as "mailto:dot@localhost" was; the subject is an
    https: address now, and a refusal keeps what the service answered (pywebpush is a fake here)."""
    claims: list[object] = []

    def webpush(subscription_info: dict[str, str], data: str, **signing: object) -> None:
        claims.append(signing["vapid_claims"])
        raise WebPushException("Push failed", response=_Answer(403))

    monkeypatch.setattr(pywebpush, "webpush", webpush)
    keys: PushKeys = read_or_create_keys(tmp_path / "vapid-key.pem")
    p256dh, auth = _usable_keys()
    subscription: PushSubscription = PushSubscription(
        endpoint="https://web.push.apple.com/a", p256dh=p256dh, auth=auth, created_at=_NOW
    )
    message: PushMessage = PushMessage(title="t", phone_title="A task failed", body="b", route="#/runs", state="failed")
    with pytest.raises(PushError) as refused:
        await push.send_push(keys, subscription, message)
    assert claims == [{"sub": push.SUBJECT}]
    assert push.SUBJECT.startswith("https://") and "localhost" not in push.SUBJECT
    assert (refused.value.context["status"], refused.value.context["answer"]) == (403, "MARKER-answer-403")


class _Taken:
    """What a push service answers when it takes a message."""

    def __init__(self) -> None:
        self.status_code: int = 201
        self.text: str = ""
        self.headers: dict[str, str] = {}


@pytest.mark.asyncio
async def test_a_push_is_signed_by_pywebpush_itself_with_the_project_page_as_its_subject(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 1019: py_vapid's own check takes an https: subject with no path only, so every push with the project's page
    as its subject raised ``VapidException`` before it was sent, and the push watch ended. The real pywebpush signs here
    and only the post to the push service is a fake: no push service is called."""
    posted: list[dict[str, str]] = []

    def post(endpoint: str, **request: object) -> _Taken:
        headers: object = request["headers"]
        assert isinstance(headers, dict)
        posted.append({str(name): str(value) for name, value in headers.items()})
        return _Taken()

    monkeypatch.setattr(pywebpush.requests, "post", post)
    keys: PushKeys = read_or_create_keys(tmp_path / "vapid-key.pem")
    p256dh, auth = _usable_keys()
    subscription: PushSubscription = PushSubscription(
        endpoint="https://web.push.apple.com/a", p256dh=p256dh, auth=auth, created_at=_NOW
    )
    message: PushMessage = PushMessage(title="t", phone_title="A task failed", body="b", route="#/runs", state="failed")
    await push.send_push(keys, subscription, message)
    token: str = posted[0]["authorization"].removeprefix("vapid t=").split(",")[0]
    payload: str = token.split(".")[1]
    claims: dict[str, object] = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    assert (claims["sub"], claims["aud"]) == (push.SUBJECT, "https://web.push.apple.com")


@pytest.mark.asyncio
async def test_a_push_that_cannot_be_signed_is_one_failed_and_the_next_goes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 1058: py_vapid's refusal to sign ended the watch of the pushes, and the phone heard nothing until the daemon
    started again; it is a push that failed, and the next subscription is still sent to."""
    taken: list[str] = []

    def webpush(subscription_info: dict[str, str], data: str, **signing: object) -> None:
        if subscription_info["endpoint"] == "https://push.example/unsigned":
            raise VapidException("Missing 'sub' from claims. 'sub' is your admin email as a mailto: link.")
        taken.append(subscription_info["endpoint"])

    monkeypatch.setattr(pywebpush, "webpush", webpush)
    keys: PushKeys = read_or_create_keys(tmp_path / "vapid-key.pem")
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        p256dh, auth = _usable_keys()
        for endpoint in ("https://push.example/unsigned", "https://push.example/good"):
            await store.add_push_subscription(endpoint, p256dh, auth)
        with capture_logs() as logs:
            totals: PushTotals = await push_event(store, keys, _notice("daemon_restarted", {"runs_cut_off": 0}), _HOSTS)
        assert totals == PushTotals(sent=1, failed=1, removed=0)
        assert taken == ["https://push.example/good"]
        # Why it failed is in the log, as the watch's end said it before.
        failed: list[dict[str, object]] = [entry for entry in logs if entry["event"] == "push_failed"]
        assert len(failed) == 1 and "Missing 'sub'" in str(failed[0]["detail"])
    finally:
        await store.close()


async def test_a_subscription_stored_at_a_foreign_host_is_not_posted_to_and_the_others_are(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    taken: list[str] = []

    def webpush(subscription_info: dict[str, str], data: str, **signing: object) -> None:
        taken.append(subscription_info["endpoint"])
        assert json.loads(data)["title"]

    monkeypatch.setattr(pywebpush, "webpush", webpush)
    keys: PushKeys = read_or_create_keys(tmp_path / "vapid-key.pem")
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        p256dh, auth = _usable_keys()
        for endpoint in ("https://attacker.example/x", "https://web.push.apple.com/good"):
            await store.add_push_subscription(endpoint, p256dh, auth)
        with capture_logs() as logs:
            totals: PushTotals = await push_event(
                store, keys, _notice("daemon_restarted", {"runs_cut_off": 0}), _DEFAULT_HOSTS
            )
        assert totals == PushTotals(sent=1, failed=1, removed=0)
        assert taken == ["https://web.push.apple.com/good"]
        refused = [entry for entry in logs if entry["event"] == "push_subscription_host_refused"]
        assert len(refused) == 1 and refused[0]["setting"] == "[notify] push_hosts"
        # Kept, not deleted: the list is the owner's to change.
        assert len(await store.list_push_subscriptions()) == 2
    finally:
        await store.close()


async def test_a_subscription_is_the_phones_that_registered_it_and_goes_with_that_phone(tmp_path: Path) -> None:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        await store.add_push_subscription("https://push.example/mac", "p", "a")
        await store.add_push_subscription("https://push.example/one", "p", "a", "aaaaaaaaaaaa")
        await store.add_push_subscription("https://push.example/two", "p", "a", "bbbbbbbbbbbb")
        await store.add_push_subscription("https://push.example/one-more", "p", "a", "aaaaaaaaaaaa")
        # Neither the installation's token nor another phone changes what a phone holds (item 3727).
        for other in (None, "bbbbbbbbbbbb"):
            with pytest.raises(PushSubscriptionHeld):
                await store.add_push_subscription("https://push.example/one", "p2", "a2", other)
            assert not await store.delete_own_push_subscription("https://push.example/one", other)
        owners: dict[str, str | None] = {s.endpoint: s.phone_id for s in await store.list_push_subscriptions()}
        assert owners == {
            "https://push.example/mac": None,
            "https://push.example/one": "aaaaaaaaaaaa",
            "https://push.example/two": "bbbbbbbbbbbb",
            "https://push.example/one-more": "aaaaaaaaaaaa",
        }
        assert await store.delete_phone_push_subscriptions("aaaaaaaaaaaa") == 2
        assert sorted(s.endpoint for s in await store.list_push_subscriptions()) == [
            "https://push.example/mac",
            "https://push.example/two",
        ]
        assert await store.delete_phone_push_subscriptions("aaaaaaaaaaaa") == 0
    finally:
        await store.close()


def test_every_kind_of_push_is_told_as_one_of_three_kinds_the_owner_switches() -> None:
    """Item 1421: what asks the owner, and Dot's own failures they are to look at, is ``needs_you``; what is ready for
    them to look over ``ready``; the end of a run or a schedule's run ``done``. A kind of push that names no
    group is not a push, so a new one cannot join ``PUSH_KINDS`` without the owner being able to switch it."""
    assert PUSH_GROUPS == ("needs_you", "ready", "done")
    by_group: dict[str, set[str]] = {group: set() for group in PUSH_GROUPS}
    for kind in PUSH_KINDS:
        group = push_group(kind)
        assert group is not None, kind
        by_group[group].add(kind)
    assert by_group == {
        "needs_you": {
            "approval_requested",
            "question_left",
            "schedule_missed",
            "schedule_stopped",
            "daemon_restarted",
        },
        "ready": {"draft_created", "owner_told"},
        "done": {"run_finished", "schedule_run_ended"},
    }
    # What a run asks of the owner is what ``push_message`` builds a card's message for: each is ``needs_you``.
    assert {kind for kind in PUSH_KINDS if push_group(kind) == "needs_you"} >= push._ASKED_KINDS
    # The events of a run's work that are no push have no group.
    for kind in ("run_started", "tool_call", "approval_decided", "live_activity_registered"):
        assert push_group(kind) is None
