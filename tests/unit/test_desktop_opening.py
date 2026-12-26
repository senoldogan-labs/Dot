"""The wait for an application's window after it was opened (item 4315): being on the screen is not enough."""

from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from dotagent.config import load_default_config
from dotagent.core.errors import DesktopError, DesktopPermissionError
from dotagent.desktop import ax, screen, session
from dotagent.desktop.session import DesktopSession, no_browser_chrome
from dotagent.desktop.types import AppInfo, AppKind, Node, Rect, Snapshot, WindowInfo

_PID: int = 77
_NO_ANSWER: tuple[int, object | None] = (-25204, None)


def _on_the_screen(monkeypatch: pytest.MonkeyPatch, answers: list[tuple[int, object | None]]) -> None:
    """An application whose window is on the screen and that gives ``answers`` when asked, the last one for good."""
    window: WindowInfo = WindowInfo(
        window_id=1,
        pid=_PID,
        owner="Settings",
        title="",
        bounds=Rect(0, 0, 400, 300),
        layer=0,
        alpha=1.0,
        on_screen=True,
    )
    monkeypatch.setattr(screen, "windows_everywhere", lambda: (window,))
    monkeypatch.setattr(ax, "app_element", lambda pid, timeout_s: "app")
    monkeypatch.setattr(ax, "_read", lambda element, attribute: answers.pop(0) if len(answers) > 1 else answers[0])
    monkeypatch.setattr(session, "_WINDOW_POLL_S", 0.0)


def _session(tmp_path: Path) -> DesktopSession:
    return DesktopSession(load_default_config().desktop, tmp_path / "STOP", no_browser_chrome)


def _app(kind: AppKind) -> AppInfo:
    return AppInfo(pid=_PID, name="VPN", bundle_id="dev.vpn", bundle_path="/Applications/VPN.app", kind=kind,
                   frontmost=False)  # fmt: skip


async def test_an_application_of_the_menu_bar_alone_is_read_by_its_signs_once_no_window_came(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _on_the_screen(monkeypatch, [(0, "signs")])
    monkeypatch.setattr(screen, "windows_everywhere", tuple)
    monkeypatch.setattr(session, "_SIGNS_ENOUGH_S", 0.02)
    assert await _session(tmp_path)._wait_for_window(_app("accessory"), 0.5) == "readable"
    assert await _session(tmp_path)._wait_for_window(_app("regular"), 0.05) == "none"


async def test_signs_are_not_taken_for_the_window_that_comes_a_moment_later(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _on_the_screen(monkeypatch, [(0, "window")])
    window = screen.windows_everywhere()
    looks: list[tuple[WindowInfo, ...]] = [(), (), window]
    seen: list[int] = []

    def windows() -> tuple[WindowInfo, ...]:
        seen.append(len(seen))
        return looks[min(len(seen), len(looks)) - 1]

    monkeypatch.setattr(screen, "windows_everywhere", windows)
    assert await _session(tmp_path)._wait_for_window(_app("accessory"), 5.0) == "readable"
    assert len(seen) == 3


async def test_a_window_that_does_not_answer_yet_is_waited_for(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _on_the_screen(monkeypatch, [_NO_ANSWER, (0, "window"), _NO_ANSWER, (0, "window")])
    assert await _session(tmp_path)._wait_for_window(_app("regular"), 5.0) == "readable"


async def test_a_window_that_never_answers_is_not_called_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _on_the_screen(monkeypatch, [_NO_ANSWER])
    assert await _session(tmp_path)._wait_for_window(_app("regular"), 0.05) == "unreadable"


@pytest.mark.parametrize(("code", "error"), [(-25211, DesktopPermissionError), (-25201, DesktopError)])
async def test_what_waiting_cannot_mend_is_told_at_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, code: int, error: type[DesktopError]
) -> None:
    _on_the_screen(monkeypatch, [(code, None)])
    with pytest.raises(error):
        await _session(tmp_path)._wait_for_window(_app("regular"), 60.0)


async def test_an_application_with_signs_in_the_menu_bar_alone_is_not_woken_nor_sent_to_a_window(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sign: Node = Node(
        ref=1,
        role="AXMenuBar",
        subrole="",
        label="",
        value="",
        frame=None,
        enabled=True,
        focused=False,
        selected=False,
        indent=0,
    )
    signs: Snapshot = Snapshot(
        pid=_PID, nodes=(sign,), elements={}, next_ref=2, truncated=False, elapsed_ms=0.0, skipped={}
    )
    walked: session._Walk = session._Walk(snapshot=signs, windows=(), scale=1.0)
    monkeypatch.setattr(session, "_walk_job", lambda *args: walked)
    monkeypatch.setattr(session, "_look_from_now", lambda app: None)
    monkeypatch.setattr(session, "_refuse_shown_since", lambda look: None)
    held: DesktopSession = _session(tmp_path)
    woken: AsyncMock = AsyncMock(return_value=None)
    monkeypatch.setattr(held, "_wake", woken)
    view, _ = await held._look(held._thread("t"), _app("accessory"), session._window_view(2000))
    woken.assert_not_awaited()
    assert "desktop_screenshot" not in " ".join(view.notes)
