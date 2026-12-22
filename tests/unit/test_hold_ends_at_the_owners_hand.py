"""The owner's own mouse or keyboard ends a phone hold (item 3774). The watch runs for real, its thread and the hold's
routes too, over a stand-in for Quartz: no test watches or touches the Mac it runs on."""

import os
import queue
import sys
import time
from collections.abc import Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from tests.unit.test_desktop_hold_routes import INPUT, _app, _client, _enable, _start_body

from dotagent.desktop.hand import HandWatch
from dotagent.desktop.remote_hold import Lease

_KEY_DOWN: int = 10
_DISABLED_BY_USER: int = -1


class _Quartz(ModuleType):
    """What the watch asks of Quartz. An event is the id of the process that posted it, the one field it reads."""

    kCGEventKeyDown = _KEY_DOWN
    kCGEventFlagsChanged, kCGEventLeftMouseDown, kCGEventRightMouseDown, kCGEventOtherMouseDown = 12, 1, 3, 25
    kCGEventMouseMoved, kCGEventLeftMouseDragged, kCGEventRightMouseDragged, kCGEventOtherMouseDragged = 5, 6, 7, 27
    kCGEventScrollWheel = 22
    kCGEventTapDisabledByTimeout, kCGEventTapDisabledByUserInput = -2, _DISABLED_BY_USER
    kCGSessionEventTap = kCGHeadInsertEventTap = kCGEventTapOptionListenOnly = 0
    kCGEventSourceUnixProcessID, kCFRunLoopDefaultMode = 41, "default"

    def __init__(self, *, granted: bool, tap: bool) -> None:
        super().__init__("Quartz")
        self.granted: bool = granted
        self.tap: bool = tap
        self.events: queue.Queue[tuple[int, int]] = queue.Queue()
        self.standing: int = 0
        self.can_enable: bool = True
        self.enabled: bool = False
        self.callback: Callable[[None, int, int, None], int] | None = None

    def CGPreflightListenEventAccess(self) -> bool:
        return self.granted

    def CGEventMaskBit(self, kind: int) -> int:
        return 1 << kind

    def CGEventTapCreate(
        self, _at: int, _place: int, _options: int, _mask: int, callback: Callable[[None, int, int, None], int], _: None
    ) -> str | None:
        if not self.tap:
            return None
        self.callback = callback
        self.standing += 1
        return "tap"

    def CFMachPortCreateRunLoopSource(self, _allocator: None, _tap: str, _order: int) -> str:
        return "source"

    def CFRunLoopGetCurrent(self) -> str:
        return "loop"

    def CFRunLoopAddSource(self, _loop: str, _source: str, _mode: str) -> None:
        return None

    def CGEventTapEnable(self, _tap: str, on: bool) -> None:
        self.enabled = on and self.can_enable

    def CGEventTapIsEnabled(self, _tap: str) -> bool:
        return self.enabled

    def CFMachPortInvalidate(self, _tap: str) -> None:
        self.standing -= 1

    def CGEventGetIntegerValueField(self, event: int, field: int) -> int:
        assert field == self.kCGEventSourceUnixProcessID, "the watch reads who posted an event and nothing else"
        return event

    def CFRunLoopRunInMode(self, _mode: str, _seconds: float, _once: bool) -> None:
        assert self.callback is not None
        try:
            kind, source_pid = self.events.get(timeout=0.01)
        except queue.Empty:
            return
        self.callback(None, kind, source_pid, None)
        self.events.task_done()


def _quartz(monkeypatch: pytest.MonkeyPatch, *, granted: bool, tap: bool) -> _Quartz:
    quartz = _Quartz(granted=granted, tap=tap)
    monkeypatch.setitem(sys.modules, "Quartz", quartz)
    return quartz


def _wait(done: Callable[[], bool]) -> None:
    deadline: float = time.monotonic() + 5
    while not done():
        assert time.monotonic() < deadline, "not in 5 s"
        time.sleep(0.01)


async def _watched(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    env = await _app(tmp_path, monkeypatch)
    env.ctx.remote_hold.watch = None  # the real watch, over the stand-in
    return env


async def test_the_owners_hand_ends_the_hold_and_dots_own_events_do_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = await _watched(tmp_path, monkeypatch)
    quartz = _quartz(monkeypatch, granted=True, tap=True)
    with _client(env) as client:
        _enable(client, env)
        hold_id, body = _start_body(client, env)
        assert client.post("/api/desktop/hold", headers=env.owner, json=body).status_code == 200
        path = f"/api/desktop/hold/{hold_id}/input"
        for pressed in ("mouse-left", "shift"):
            batch = {**INPUT, "pressed": [pressed]}
            assert client.post(path, headers=env.owner, json=batch).status_code == 200
        lease = env.ctx.remote_hold.lease

        for source_pid in (os.getpid(), 4242):  # Dot's own, and a program's it runs
            quartz.events.put((_KEY_DOWN, source_pid))
        _wait(lambda: quartz.events.unfinished_tasks == 0)  # both reached the watch
        assert env.ctx.remote_hold.lease is lease and quartz.standing == 1
        assert client.post(path, headers=env.owner, json={**INPUT, "pressed": []}).status_code == 200

        quartz.events.put((_KEY_DOWN, 0))
        _wait(lambda: quartz.standing == 0)
        assert lease.ended == "physical" and env.ctx.remote_hold.lease is None
        assert [r.pressed for r in lease.receipts if r.action_class == "release"] == ["shift", "mouse-left"]
        assert client.post(path, headers=env.owner, json=INPUT).status_code == 404
        assert client.delete(f"/api/desktop/hold/{hold_id}", headers=env.owner).status_code == 404
        assert [r.pressed for r in lease.receipts if r.action_class == "release"] == ["shift", "mouse-left"]


@pytest.mark.parametrize(
    ("end", "reason"), [("tap disabled", "unwatched"), ("tap off without a word", "unwatched"), ("drop", "drop")]
)
async def test_the_watch_and_the_hold_end_together(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, end: str, reason: str
) -> None:
    env = await _watched(tmp_path, monkeypatch)
    quartz = _quartz(monkeypatch, granted=True, tap=True)
    with _client(env) as client:
        _enable(client, env)
        hold_id, body = _start_body(client, env)
        assert client.post("/api/desktop/hold", headers=env.owner, json=body).status_code == 200
        lease = env.ctx.remote_hold.lease
        if end == "drop":
            assert client.delete(f"/api/desktop/hold/{hold_id}", headers=env.owner).status_code == 204
        elif end == "tap disabled":
            quartz.events.put((_DISABLED_BY_USER, 0))
        else:
            quartz.enabled = False
        _wait(lambda: quartz.standing == 0)
        assert lease.ended == reason


@pytest.mark.parametrize(
    ("granted", "tap", "can_enable", "said"),
    [
        (False, True, True, "Input Monitoring"),
        (True, False, True, "made no event tap"),
        (True, True, False, "did not switch on the event tap"),
    ],
)
async def test_no_hold_is_given_where_the_mac_cannot_be_watched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, granted: bool, tap: bool, can_enable: bool, said: str
) -> None:
    env = await _watched(tmp_path, monkeypatch)
    _quartz(monkeypatch, granted=granted, tap=tap).can_enable = can_enable
    with _client(env) as client:
        _enable(client, env)
        _hold_id, body = _start_body(client, env)
        refused = client.post("/api/desktop/hold", headers=env.owner, json=body)
        assert refused.status_code == 409 and said in refused.text, refused.text
        assert env.ctx.remote_hold.lease is None


async def test_a_watch_that_fails_in_any_way_leaves_no_lease(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = await _watched(tmp_path, monkeypatch)

    def broken(_lease: Lease) -> None:
        raise RuntimeError("can't start new thread")

    env.ctx.remote_hold.watch = broken
    with _client(env) as client:
        _enable(client, env)
        _hold_id, body = _start_body(client, env)
        refused = client.post("/api/desktop/hold", headers=env.owner, json=body)
        assert refused.status_code == 500 and env.ctx.remote_hold.lease is None, refused.text


def test_the_events_dot_builds_are_not_the_owners_hand() -> None:
    """Real events, never posted: each carries this process's id from the start, as it does at the tap."""
    quartz = pytest.importorskip("Quartz", reason="the events are macOS's own")
    from dotagent.desktop import input as hid
    from dotagent.desktop.chords import Chord
    from dotagent.desktop.types import Point

    source = hid.make_source()
    built = (
        *hid.chord_events(source, Chord(key="a", modifiers=("shift",))),
        *hid.left_click_events(source, Point(x=1, y=1), 1, ()),
        *hid.text_events(source, "a"),
    )
    hands: list[None] = []
    watch = HandWatch(lambda: True, lambda: hands.append(None), lambda: None)
    for item in built:
        watch._event(None, quartz.CGEventGetType(item.event), item.event, None)
    assert not hands
    quartz.CGEventSetIntegerValueField(built[0].event, quartz.kCGEventSourceUnixProcessID, 0)  # as the Mac's own read
    watch._event(None, quartz.kCGEventKeyDown, built[0].event, None)
    assert hands == [None]
