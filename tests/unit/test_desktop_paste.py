"""A paste through the clipboard puts back what the owner had copied, whether or not the paste went through (item 555),
on a fake pasteboard: nothing here touches the clipboard of this Mac."""

from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace

import pytest
from AppKit import NSPasteboardItem

from dotagent.core.errors import DesktopError
from dotagent.desktop import actions
from dotagent.desktop import input as hid
from dotagent.desktop.cua import CuaResult
from dotagent.desktop.types import Step

_PLAIN: str = "public.utf8-plain-text"


class _Item:
    def __init__(self, data: dict[str, bytes]) -> None:
        self._data: dict[str, bytes] = data

    def types(self) -> Sequence[str]:
        return tuple(self._data)

    def dataForType_(self, data_type: str) -> bytes | None:
        return self._data.get(data_type)


class _Pasteboard:
    """A clipboard of one item that counts its changes as the real one does; what it refuses is ``refuses``, and what
    someone else puts on it while the paste waits is ``taken_over_by``, while its snapshot is read is
    ``copied_while_reading``, and over the text to paste, before the keys, is ``copied_over_ours``."""

    def __init__(self, items: list[dict[str, bytes]], refuses: bool = False) -> None:
        self.items: list[dict[str, bytes]] = items
        self.refuses: bool = refuses
        self.count: int = 1
        self.taken_over_by: dict[str, bytes] | None = None
        self.copied_while_reading: dict[str, bytes] | None = None
        self.copied_over_ours: dict[str, bytes] | None = None
        # The text reads back changed (a normalising clipboard manager) with no copy of anyone's: no count moves.
        self.reads_back_changed: bool = False

    def pasteboardItems(self) -> Sequence[_Item]:
        items: list[_Item] = [_Item(data) for data in self.items]
        if self.copied_while_reading is not None:
            # The owner copies while the snapshot is being read: the read above is of the older clipboard.
            self.items = [self.copied_while_reading]
            self.copied_while_reading = None
            self.count += 1
        return items

    def clearContents(self) -> int:
        self.items = []
        self.count += 1
        return self.count

    def setString_forType_(self, text: str, data_type: str) -> bool:
        if self.refuses:
            return False
        if not self.items:
            self.items = [{}]
        # Writing to a clipboard the paste just cleared moves no count, as on the Mac: only a clear (ours, or
        # someone else's copy) does.
        self.items[0][data_type] = text.encode()
        if self.copied_over_ours is not None and data_type != _PLAIN:
            # The owner copies over the text to paste, after it was put on the clipboard and before the keys.
            self.items = [self.copied_over_ours]
            self.copied_over_ours = None
            self.count += 1
        return True

    def stringForType_(self, data_type: str) -> str | None:
        data: bytes | None = self.items[0].get(data_type) if self.items else None
        if data is None:
            return None
        return data.decode() + "\r" if self.reads_back_changed else data.decode()

    def changeCount(self) -> int:
        return self.count

    def writeObjects_(self, objects: Sequence[NSPasteboardItem]) -> bool:
        self.items = [{str(kind): bytes(item.dataForType_(kind)) for kind in item.types()} for item in objects]
        self.count += 1
        return True


def _patched(monkeypatch: pytest.MonkeyPatch, board: _Pasteboard, posted: list[object]) -> None:
    # The name the module reaches the clipboard by is replaced, never the class: nothing here may find the real one.
    monkeypatch.setattr(hid, "NSPasteboard", SimpleNamespace(generalPasteboard=lambda: board))
    monkeypatch.setattr(hid, "chord_events", lambda source, chord: [chord])

    def post(events: Sequence[object]) -> None:
        posted.extend(events)
        if board.taken_over_by is not None:
            board.items = [board.taken_over_by]
            board.count += 1

    monkeypatch.setattr(hid, "post", post)


_COPIED: dict[str, bytes] = {_PLAIN: b"what the owner copied", "public.png": b"\x89PNG-bytes"}


def test_a_saved_password_copied_in_dot_pair_is_read_to_no_task(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3881: the mark Dot Pair puts beside a password it copied keeps the clipboard tool from handing it over;
    what the owner copied elsewhere is read as before."""
    swift: Path = Path(__file__).parents[2] / "pair/Sources/DotPair/SecretPasteboard.swift"
    assert f'PasteboardType("{hid.SAVED_PASSWORD_TYPE}")' in swift.read_text(encoding="utf-8")
    board: _Pasteboard = _Pasteboard([{_PLAIN: b"made-up-word", hid.SAVED_PASSWORD_TYPE: b"1"}])
    _patched(monkeypatch, board, [])
    with pytest.raises(DesktopError, match="saved password") as refused:
        hid.read_clipboard()
    assert "made-up-word" not in str(refused.value)
    board.items = [dict(_COPIED)]
    assert hid.read_clipboard() == "what the owner copied"


def test_a_paste_puts_no_saved_password_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3881: Dot Pair takes only its own copy off, so a password the paste put back stayed on the clipboard."""
    board: _Pasteboard = _Pasteboard([{_PLAIN: b"made-up-word", hid.SAVED_PASSWORD_TYPE: b"1"}])
    posted: list[object] = []
    _patched(monkeypatch, board, posted)
    hid.paste_text(object(), "a long text", 0.0)
    assert len(posted) == 1
    assert board.items == []


@pytest.mark.parametrize(("key", "pastes"), [("cmd+v", True), ("cmd+shift+v", True), ("v", False), ("cmd+c", False)])
@pytest.mark.parametrize("way", [actions._key, actions._background_key])
def test_no_task_pastes_a_saved_password(
    monkeypatch: pytest.MonkeyPatch, way: Callable[..., object], key: str, pastes: bool
) -> None:
    board: _Pasteboard = _Pasteboard([{_PLAIN: b"made-up-word", hid.SAVED_PASSWORD_TYPE: b"1"}])
    posted: list[object] = []
    _patched(monkeypatch, board, posted)
    monkeypatch.setattr(actions, "_check_secure", lambda env, inspection, doing: None)
    monkeypatch.setattr(actions, "_focused_window", lambda env: SimpleNamespace(window_id=1))
    inspection = SimpleNamespace(context=SimpleNamespace(app="Notes"))

    def driver_call(tool: str, arguments: object) -> CuaResult:
        posted.append(tool)
        return CuaResult("", False, None, "confirmed", {})

    env = SimpleNamespace(
        source=object(), app=SimpleNamespace(pid=1), background=SimpleNamespace(call=driver_call, name="driver")
    )

    def press() -> None:
        way(env, Step(action="key", key=key), inspection)

    if pastes:
        with pytest.raises(DesktopError, match="saved password"):
            press()
        assert posted == []
        board.items = [dict(_COPIED)]
    press()
    assert len(posted) == 1


def test_the_clipboard_is_put_back_after_a_paste(monkeypatch: pytest.MonkeyPatch) -> None:
    board: _Pasteboard = _Pasteboard([dict(_COPIED)])
    posted: list[object] = []
    _patched(monkeypatch, board, posted)
    hid.paste_text(object(), "a long text", 0.0)
    assert len(posted) == 1
    assert board.items == [_COPIED]


def test_the_clipboard_is_put_back_when_it_refuses_the_text(monkeypatch: pytest.MonkeyPatch) -> None:
    """The audit's F93: a pasteboard that refused the text failed the step with the owner's clipboard cleared."""
    board: _Pasteboard = _Pasteboard([dict(_COPIED)], refuses=True)
    posted: list[object] = []
    _patched(monkeypatch, board, posted)
    with pytest.raises(DesktopError, match="the clipboard refused the text"):
        hid.paste_text(object(), "a long text", 0.0)
    assert posted == []
    assert board.items == [_COPIED]


def test_the_clipboard_is_put_back_when_the_keys_cannot_be_posted(monkeypatch: pytest.MonkeyPatch) -> None:
    board: _Pasteboard = _Pasteboard([dict(_COPIED)])
    _patched(monkeypatch, board, [])

    def broken(events: Sequence[object]) -> None:
        raise DesktopError("the event tap is gone", {})

    monkeypatch.setattr(hid, "post", broken)
    with pytest.raises(DesktopError, match="the event tap is gone"):
        hid.paste_text(object(), "a long text", 0.0)
    assert board.items == [_COPIED]


def test_a_clipboard_someone_else_filled_while_the_paste_waited_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    board: _Pasteboard = _Pasteboard([dict(_COPIED)])
    board.taken_over_by = {_PLAIN: b"copied meanwhile"}
    _patched(monkeypatch, board, [])
    hid.paste_text(object(), "a long text", 0.0)
    assert board.items == [{_PLAIN: b"copied meanwhile"}]


def test_a_copy_made_while_the_snapshot_is_read_is_the_one_put_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3079: the snapshot read the older clipboard, the owner copied meanwhile, and the paste cleared the
    new copy and put the older one back."""
    board: _Pasteboard = _Pasteboard([dict(_COPIED)])
    board.copied_while_reading = {_PLAIN: b"copied meanwhile"}
    posted: list[object] = []
    _patched(monkeypatch, board, posted)
    hid.paste_text(object(), "a long text", 0.0)
    assert len(posted) == 1
    assert board.items == [{_PLAIN: b"copied meanwhile"}]


def test_a_copy_over_the_text_to_paste_is_kept_and_the_text_still_pastes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3079: the owner copies after the text was put on the clipboard and before the keys, so the paste
    would paste theirs and the restore would drop it."""
    board: _Pasteboard = _Pasteboard([dict(_COPIED)])
    board.copied_over_ours = {_PLAIN: b"copied meanwhile"}
    posted: list[object] = []
    _patched(monkeypatch, board, posted)
    at_post: list[list[dict[str, bytes]]] = []
    real_post = hid.post

    def post(events: Sequence[object]) -> None:
        at_post.append([dict(item) for item in board.items])
        real_post(events)

    monkeypatch.setattr(hid, "post", post)
    hid.paste_text(object(), "a long text", 0.0)
    assert len(posted) == 1
    assert at_post[0][0][_PLAIN] == b"a long text"
    assert board.items == [{_PLAIN: b"copied meanwhile"}]


def test_a_text_that_reads_back_changed_is_not_taken_for_a_copy(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3079, from review: a read-back that differs with no copy of anyone's (a clipboard manager that rewrites
    the string) must not make the paste's own text the clipboard it puts back; the owner's copy stays theirs."""
    board: _Pasteboard = _Pasteboard([dict(_COPIED)])
    board.reads_back_changed = True
    posted: list[object] = []
    _patched(monkeypatch, board, posted)
    hid.paste_text(object(), "a long text", 0.0)
    assert len(posted) == 1
    assert board.items == [_COPIED]
