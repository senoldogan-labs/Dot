"""A menu path is folded the same way by the lookup that presses the entry and by the review that judges it (item
2529): "Apple…", "Äpple" or "Ａｐｐｌｅ" opened the Apple menu, while the review compared the bare casefold with "apple"
and left out its system-settings flag. The menu bar is a stand-in; nothing is pressed on the Mac."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from dotagent.core.errors import DesktopError
from dotagent.core.text import fold_menu_title
from dotagent.desktop import ax
from dotagent.desktop.safety import StepContext, assess_step
from dotagent.desktop.types import Step

_SPELLINGS: list[str] = ["Apple", "apple", " Apple ", "Apple…", "Apple...", "Äpple", "Ａｐｐｌｅ"]
_MENU_BAR: dict[str, object] = {
    "AXChildren": [
        {
            "AXTitle": "Apple",
            "AXChildren": [{"AXRole": "AXMenu", "AXChildren": [{"AXTitle": "Lock Screen"}]}],
        },
        {"AXTitle": "File", "AXChildren": [{"AXRole": "AXMenu", "AXChildren": [{"AXTitle": "Save"}]}]},
    ]
}


@pytest.mark.parametrize("first", _SPELLINGS)
def test_every_spelling_the_lookup_takes_for_the_apple_menu_is_judged_as_it(
    first: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pressed: list[object] = []
    monkeypatch.setattr(ax, "read_optional", lambda element, attribute, pid: element.get(attribute))
    monkeypatch.setattr(ax, "read_state", lambda element, pid: SimpleNamespace(enabled=True))
    monkeypatch.setattr(ax, "press", lambda element, pid: pressed.append(element))
    assert ax.choose_menu_item({"AXMenuBar": _MENU_BAR}, 1, [first, "Lock Screen"]) == "Apple > Lock Screen"
    assert pressed == [{"AXTitle": "Lock Screen"}]
    context: StepContext = StepContext(role="other", app="Finder", element=None, secure=False, line=None)
    judged = assess_step(Step(action="menu", path=[first, "Lock Screen"]), context, tmp_path, (), ())
    assert "system_settings" in judged.flags and judged.risk == "high"


def test_a_menu_other_than_the_apple_menu_is_not_judged_as_it(tmp_path: Path) -> None:
    context: StepContext = StepContext(role="other", app="Finder", element=None, secure=False, line=None)
    judged = assess_step(Step(action="menu", path=["File", "Save"]), context, tmp_path, (), ())
    assert "system_settings" not in judged.flags
    assert fold_menu_title("İçe Aktar…") == "ice aktar"


def test_a_menu_entry_that_pastes_asks_what_the_clipboard_holds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3881: a saved password is pasted by no task, however the application names its Paste."""

    def refuse() -> None:
        raise DesktopError("the clipboard holds a saved password", {})

    paste: dict[str, object] = {"AXTitle": "Yapıştır", "AXMenuItemCmdChar": "V"}
    copy: dict[str, object] = {"AXTitle": "Kopyala", "AXMenuItemCmdChar": "C"}
    entries: dict[str, object] = {"AXRole": "AXMenu", "AXChildren": [paste, copy]}
    bar: dict[str, object] = {"AXChildren": [{"AXTitle": "Düzen", "AXChildren": [entries]}]}
    pressed: list[object] = []
    monkeypatch.setattr(ax, "read_optional", lambda element, attribute, pid: element.get(attribute))
    monkeypatch.setattr(ax, "read_state", lambda element, pid: SimpleNamespace(enabled=True))
    monkeypatch.setattr(ax, "press", lambda element, pid: pressed.append(element))
    monkeypatch.setattr(ax, "check_pasteable", refuse)
    with pytest.raises(DesktopError, match="saved password"):
        ax.choose_menu_item({"AXMenuBar": bar}, 1, ["Düzen", "Yapıştır"])
    ax.choose_menu_item({"AXMenuBar": bar}, 1, ["Düzen", "Kopyala"])
    assert pressed == [copy]
