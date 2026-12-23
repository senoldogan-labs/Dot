"""Item 3870: a script that presses a control that pays is a payment, and one that types or shows such words is none."""

from pathlib import Path

import pytest

from dotagent.policy.engine import payment_guard
from dotagent.policy.script_press import PressLanguage, presses_to_pay
from dotagent.policy.shell import assess_applescript, assess_shell
from dotagent.policy.types import ActionInfo

_IN_STORE: str = 'tell application "System Events" to tell process "Store"\n{}\nend tell'
_LOOP: str = "repeat with b in buttons of window 1\n{}\nend repeat"
_JXA: str = "const w = Application('System Events').processes.byName('Store').windows[0];\n{}"


def _language(script: str) -> PressLanguage:
    return "JavaScript" if script.startswith("const w = ") else "AppleScript"


PAYS: tuple[str, ...] = (
    _JXA.format('const name = "Buy now"; w.buttons.whose({name})[0].click();'),
    _JXA.format('const label = "Buy now"; w.buttons.whose({name: label})[0].click();'),
    _JXA.format('const pay = "Buy now"; w.buttons.byName(ready ? pay : "Close").click();'),
    _JXA.format("w.buttons().find(function (b) { return /^Pay/.test(b.name()); }).click();"),
    _IN_STORE.format('click item 1 of (every button of window 1 whose name is "Buy now")'),
    _IN_STORE.format('click (first button whose name is "Buy now") of window 1'),
    _JXA.format(
        'w.buttons().find(b => { if (b.name() === "Cancel") return false; return b.name() === "Pay now"; }).click();'
    ),
    _JXA.format('w.buttons().find(b => { if (b.name() === "Pay now") return true; return false; }).click();'),
    _JXA.format('w.buttons().find(b => { if (!b.enabled()) { return; } return b.name() === "Pay now"; }).click();'),
    _JXA.format(
        'w.buttons().find(b => {\n  const n = b.name();\n  if (n === "Pay now")\n    return true;\n'
        "  return false;\n}).click();"
    ),
    _JXA.format(
        'w.buttons().find(b => { const n = b.name(); if (!n) return false; return (n === "Pay now"); }).click();'
    ),
    _JXA.format('w.buttons().find(b => {\nif (!b.enabled()) return false;\nreturn named(b, "Pay now");\n}).click();'),
    _IN_STORE.format(
        'repeat with b in buttons of window 1\nif not (name of b is "Cancel" or name of b is "Help") then\n'
        'if name of b is "Pay now" then click b\nend if\nend repeat'
    ),
    _IN_STORE.format('click (first button of window 1 whose name is "Pay now" and not (enabled is false or focused))'),
    _JXA.format('for (const b of w.buttons()) !(b.name() !== "Pay now") && b.click();'),
    _JXA.format('for (const b of w.buttons()) !(b.name() === "Pay now" || b.name() === "Buy") || b.click();'),
    _JXA.format('w.buttons.whose({_and: [{name: "Pay now"}, {_not: [{enabled: false}]}]})[0].click();'),
    'tell application "System Events" to tell process "Store" to tell button "Pay now" of window 1 to click',
    'tell application "System Events" to tell process "Store" to tell button "Buy" of window 1 to perform '
    'action "AXPress"',
    'tell application "System Events" to tell button "Pay now" of window 1 of process "Store"\nclick\nend tell',
    _IN_STORE.format('tell button "Pay now" of window 1\nif enabled then\ndelay 1\nend\nclick\nend tell'),
    _JXA.format('w.buttons().find(b => b.name() === "Pay now")?.click();'),
    _JXA.format('const pay = w.buttons.byName("Pay now"); pay?.click?.();'),
    _JXA.format('const pay = w.buttons.byName("Pay now"); pay?.["click"]();'),
    _JXA.format("w.buttons().find(b => /^Buy$/.test(b.name())).click();"),
    _JXA.format("w.buttons().find(b => b.name().match(/^\\s*(?:Pay|Buy)\\b/i)).click();"),
    _JXA.format("w.buttons().find(b => /^[Pp]ay\\s+\\$\\d+/.test(b.name())).click();"),
    _JXA.format('const wanted = new RegExp("^Buy$"); w.buttons().find(b => wanted.test(b.name())).click();'),
    _JXA.format('const öde = w.buttons.byName("Öde"); öde.click();'),
    _JXA.format('function şimdi(düğme) { düğme.click(); } şimdi(w.buttons.byName("Pay now"));'),
    _IN_STORE.format('click button "Pay now" of window 1'),
    _IN_STORE.format('click button "Buy" of group 2 of window 1'),
    _IN_STORE.format('click menu item "Place Order" of menu 1 of menu bar item "Shop" of menu bar 1'),
    _IN_STORE.format('perform action "AXPress" of button "Satın Al" of window 1'),
    _IN_STORE.format('click (first button of window 1 whose name is "Pay now")'),
    _IN_STORE.format('click (first button of window 1 whose description contains "Buy")'),
    _IN_STORE.format('repeat with b in buttons of window 1\nif name of b = "Öde" then click b\nend repeat'),
    _IN_STORE.format('set payLabel to "Pay now"\nclick button payLabel of window 1'),
    _IN_STORE.format('tell button ¬\n"Pay €19.90" of window 1 to click'),
    _JXA.format('w.buttons.byName("Pay now").click();'),
    _JXA.format("w.buttons['Buy'].actions['AXPress'].perform();"),
    _JXA.format('w.buttons.whose({name: "Buy now"})[0].click();'),
    _JXA.format('w.buttons().find(b => b.name() === "Pay now").click();'),
    _JXA.format('const label = "Pay now"; w.buttons.byName(label).click();'),
    _JXA.format('w.buttons.byName("\\x50ay now").click();'),
    _IN_STORE.format('click button named "Pay now" of window 1'),
    _IN_STORE.format('click (first button of window 1 whose name is in {"Pay now", "Buy"})'),
    _IN_STORE.format('repeat with n in {"Pay now"}\nclick button n of window 1\nend repeat'),
    _IN_STORE.format(
        'repeat with b in buttons of window 1\nset n to name of b\nif n is "Buy" then click b\nend repeat'
    ),
    _IN_STORE.format('-- the 5" box\nclick button "Pay now" of window 1'),
    _IN_STORE.format('set b to button "Pay now" of window 1\nclick b'),
    _IN_STORE.format('tell button "Pay now" of window 1\nclick\nend tell'),
    'on press(label)\ntell application "System Events" to click button label of window 1\nend press\npress("Pay now")',
    _JXA.format("w.buttons.byName(`Pay now`).click();"),
    _JXA.format('w.buttons["Pay now"]["click"]();'),
    _JXA.format('w.buttons().filter(b => ["Pay now", "Buy"].includes(b.name()))[0].click();'),
    _JXA.format('w.buttons().forEach(b => { if (b.name() === "Pay now") b.click(); });'),
    _JXA.format('for (const b of w.buttons()) { const n = b.name(); if (n.includes("Pay now")) { b.click(); } }'),
    _JXA.format('for (const b of w.buttons()) { if (b.name() !== "Pay now") continue; b.click(); }'),
    _JXA.format('const pay = w.buttons.byName("Pay now");\npay.click();'),
    _JXA.format('["Pay now"].forEach(n => w.buttons.byName(n).click());'),
    _JXA.format('const press = (n) => w.buttons.byName(n).click();\npress("Pay now");'),
    _JXA.format('w.buttons\n  .byName("Pay now")\n  .click();'),
    _JXA.format('const se = Application("System Events"); se.click(w.buttons.byName("Pay now"));'),
    _IN_STORE.format('click (first button of window 1 where its name is "Pay now")'),
    _IN_STORE.format('set b to first button of window 1 where its name is "Pay now"\nclick b'),
    _IN_STORE.format(_LOOP.format('if name of b is "Buy now" then\nset target to b\nend if') + "\nclick target"),
    _IN_STORE.format(_LOOP.format('if name of b is "Pay now" then exit repeat') + "\nclick b"),
    _IN_STORE.format(_LOOP.format('if name of b is not "Pay now" then\nlog "no"\nelse\nclick b\nend if')),
    _IN_STORE.format(
        'if x then\nset b to button "Pay now" of window 1\nelse\nset b to button "Cancel" of window 1\nend if\nclick b'
    ),
    _IN_STORE.format(
        "repeat with i from 1 to count of buttons of window 1\n"
        'if name of button i of window 1 is "Pay now" then click button i of window 1\nend repeat'
    ),
    _IN_STORE.format('if name of button 1 of window 1 is "Pay now" then click button 1 of window 1'),
    _IN_STORE.format('set wanted to "Pay now"\n' + _LOOP.format("if name of b is wanted then click b")),
    _JXA.format(
        "const bs = w.buttons();\n"
        'for (let i = 0; i < bs.length; i++) { if (bs[i].name() === "Pay now") bs[i].click(); }'
    ),
    _JXA.format(
        'for (let i = 0; i < 9; i++) { const n = w.buttons[i].name(); if (n === "Buy") { w.buttons[i].click(); } }'
    ),
    _JXA.format('let target; for (const b of w.buttons()) { if (b.name() === "Pay now") target = b; } target.click();'),
    _JXA.format('w.buttons().forEach(b => b.name() === "Pay now" && b.click());'),
    _JXA.format("w.buttons().find(b => /pay now/i.test(b.name())).click(); // don't wait"),
    # A name it is not, said twice or where the other way leads to the press.
    _JXA.format('for (const b of w.buttons()) { if (b.name().indexOf("Pay now") !== -1) b.click(); }'),
    _JXA.format('w.buttons().find(b => b.name().indexOf("Pay now") !== -1).click();'),
    _JXA.format('for (const b of w.buttons()) { b.name() !== "Pay now" || b.click(); }'),
    _JXA.format('for (const b of w.buttons()) { b.name() !== "Pay now" ? null : b.click(); }'),
    _JXA.format('for (const b of w.buttons()) { (b.name() === "Pay now" || b.name() === "OK") && b.click(); }'),
    _JXA.format('w.buttons().find(b => { if (b.name() !== "Pay now") return false; return true; }).click();'),
    _IN_STORE.format('click (first button of window 1 whose name is not "Cancel" and name contains "Pay")'),
    'on press(label)\ntell application "System Events" to tell process "Store"\nrepeat with b in buttons of window 1\n'
    'if name of b is label then click b\nend repeat\nend tell\nend press\npress("Pay now")',
    _JXA.format(
        "function press(label) { for (const b of w.buttons()) { if (b.name() === label) b.click(); } }\n"
        'press("Pay now");'
    ),
    _JXA.format('const press = (label) => w.buttons().find(b => b.name() === label).click();\npress("Pay now");'),
    _JXA.format(
        'function press(\n  count,\n  label\n) {\n  w.buttons.byName(label).click();\n}\npress(\n  1,\n  "Pay now"\n);'
    ),
    _JXA.format('const pay =\n  w.buttons.byName("Pay now");\npay.click();'),
    _JXA.format('for (const b of w.buttons()) {\n  b.name() === "Pay now" &&\n    b.click();\n}'),
    _JXA.format('for (const b of w.buttons()) {\n  b.name() === "Pay now"\n    && b.click();\n}'),
    _JXA.format('for (const b of w.buttons()) {\n  b.name() !== "Pay now"\n    || b.click();\n}'),
    _JXA.format('for (const b of w.buttons()) {\n  b.name() === "Pay now"\n    ? b.click()\n    : null;\n}'),
    _JXA.format(
        'for (const b of w.buttons()) {\n  if (\n    b.enabled() &&\n    b.name() === "Pay now"\n  )\n    b.click();\n}'
    ),
    _JXA.format('const pay = w.buttons().find(\n  b =>\n    b.name() === "Pay now"\n);\npay.click();'),
    # What is denied is that the control is there yet, not its name.
    _JXA.format('let b; while (!(b = w.buttons().find(x => x.name() === "Pay now"))) delay(1); b.click();'),
    _JXA.format('let b; if (!(b = w.buttons().find(x => x.name() === "Pay now"))) delay(1); b.click();'),
    _JXA.format(
        'let b; while (!((b = w.buttons().find(function (x) { return x.name() === "Pay now"; })) && b.enabled())) '
        "delay(1); b.click();"
    ),
    _JXA.format('w.buttons().filter(b => !!(b.name() || "").includes("Pay now"))[0].click();'),
    _JXA.format('for (const b of w.buttons()) { !(b.name() || "").includes("Pay now") || b.click(); }'),
    _JXA.format('for (const b of w.buttons()) { (b.name() || "").includes("Pay now") && b.click(); }'),
    _JXA.format('for (const b of w.buttons()) { if (!b.enabled() || b.name() === "Pay now") b.click(); }'),
    _JXA.format('!(function () { w.buttons().forEach(b => b.enabled() && b.name() === "Pay now" && b.click()); })();'),
    _JXA.format('!(function () { for (const b of w.buttons()) { if (b.name() === "Pay now") b.click(); } })();'),
    _JXA.format("!(function () { " + "delay(1); " * 150 + 'const b = w.buttons.byName("Pay now"); b.click(); })();'),
    _IN_STORE.format(_LOOP.format('if not (name of b is not "Pay now") then click b')),
    _IN_STORE.format(_LOOP.format('if not (name of b ≠ "Pay now" or enabled of b is false) then click b')),
)

NO_PAYMENT: tuple[str, ...] = (
    _JXA.format('const name = "Buy milk"; w.textFields[0].value = name; w.buttons.whose({name: "Add"})[0].click();'),
    _JXA.format('const name = "Buy milk";\nw.buttons.whose({_and: [{role: "AXButton", name: "Add"}]})[0].click();'),
    _JXA.format(
        'w.buttons().find(b => { if (b.name() === "OK") return true; console.log("Buy milk"); return false; }).click();'
    ),
    _IN_STORE.format('click item 1 of (every button of window 1 whose name is not "Buy now")'),
    _IN_STORE.format('click (first button whose name is not "Buy now") of window 1'),
    _IN_STORE.format('set b to item 1 of ((every button whose name is not "Buy now") of window 1)\nclick b'),
    _JXA.format('w.buttons().find(b => { if (b.name() === "Pay now") return false; return true; }).click();'),
    _JXA.format('w.buttons().filter(b => { if (b.name() === "Buy now") { return false; } return true; })[0].click();'),
    _IN_STORE.format(
        'repeat with b in buttons of window 1\nif not (name of b is "Pay now" or name of b is "Buy") then click b\n'
        "end repeat"
    ),
    _IN_STORE.format('click (first button of window 1 whose not (name is "Pay now" or name is "Buy now"))'),
    _IN_STORE.format('click (first button of window 1 whose not ((name is "Pay now") or (name is "Buy now")))'),
    _JXA.format('for (const b of w.buttons()) { if (!(b.name() === "Pay now" || b.name() === "Buy")) b.click(); }'),
    _JXA.format('for (const b of w.buttons()) !(b.name() === "Pay now" || b.name() === "Buy") && b.click();'),
    _JXA.format('w.buttons().filter(b => !(b.name() === "Pay now" || b.name() === "Buy"))[0].click();'),
    _JXA.format('w.buttons.whose({_not: [{name: "Pay now"}]})[0].click();'),
    _JXA.format('const c = w.windows.byName("Order now")?.buttons.byName("Close"); c.click();'),
    'tell application "System Events" to tell process "Pay now" to tell button "Cancel" of window 1 to click',
    'tell application "System Events" to tell button "Pay now" of window 1 of process "Store"\nget enabled\nend tell\n'
    'tell application "System Events" to tell process "Store" to click button "Cancel" of window 1',
    _JXA.format('w.buttons().find(b => b.name() === "Cancel")?.click();'),
    _JXA.format("w.buttons().find(b => /^(Where to buy|Payment methods|Order history)$/.test(b.name())).click();"),
    _IN_STORE.format('click button "Cancel" of window 1'),
    _IN_STORE.format('click button "Checkout" of window 1'),
    _IN_STORE.format('set value of text field 1 of window 1 to "Buy milk"\nclick button "Save" of window 1'),
    _IN_STORE.format('keystroke "Pay rent"\nclick button "Add" of window 1'),
    _IN_STORE.format('set note to "Buy milk"\nset value of text field 1 of window 1 to note\nclick button "Save"'),
    _IN_STORE.format('get exists button "Pay now" of window 1'),
    'tell application "Reminders" to make new reminder with properties {name:"Buy milk"}',
    'display dialog "Pay now" buttons {"OK"}',
    _JXA.format('w.textFields[0].value = "Buy milk"; w.buttons.byName("Save").click();'),
    _JXA.format('const items = ["Buy milk"]; w.buttons.byName("Save").click();'),
    'tell application "Reminders" to make new reminder with properties {name:"Buy milk"}\n'
    + _IN_STORE.format('click button "OK" of window 1'),
    'set note to "Buy milk"\ntell application "Reminders" to make new reminder with properties {name:note}\n'
    + _IN_STORE.format('click button "OK" of window 1'),
    _IN_STORE.format('if exists button "Pay now" of window 1 then click button "Cancel" of window 1'),
    _IN_STORE.format(
        'if exists button "Pay now" of window 1 then\nset b to button "Cancel" of window 1\nclick b\nend if'
    ),
    _IN_STORE.format('-- click button "Pay now"\nclick button "Cancel" of window 1'),
    _IN_STORE.format('(* click button "Pay now" *)\nclick button "Cancel" of window 1'),
    _IN_STORE.format('click button "Close" of window "Buy tickets"'),
    _IN_STORE.format('set w to window 1\nif exists button "Pay now" of w then click button "Cancel" of w'),
    _JXA.format('item.name = "Buy milk"; w.buttons.byName("Save").click();'),
    _JXA.format('if (w.buttons.byName("Pay now").exists()) { w.buttons.byName("Cancel").click(); }'),
    _JXA.format('// w.buttons.byName("Pay now").click()\nw.buttons.byName("Cancel").click();'),
    _JXA.format('app.make({new: "reminder", withProperties: {name: "Buy milk"}}); w.buttons.byName("OK").click();'),
    _JXA.format('for (const b of w.buttons()) { if (b.name() === "Save") b.click(); } note.title = "Buy milk";'),
    _IN_STORE.format(
        _LOOP.format('if name of b is "Save" then click b')
        + "\n"
        + _LOOP.format('if name of b is "Buy now" then set offered to true')
    ),
    _IN_STORE.format(
        _LOOP.format('if name of b is "Buy now" then set offered to true')
        + "\n"
        + _LOOP.format('if name of b is "Save" then click b')
    ),
    _IN_STORE.format(
        _LOOP.format('if name of b is "Buy now" then set offered to true\nif name of b is "Save" then click b')
    ),
    _IN_STORE.format(
        _LOOP.format('if name of b is "Buy now" then\nlog 1\nelse if name of b is "Save" then\nclick b\nend if')
    ),
    _IN_STORE.format(
        'set b to button "Buy now" of window 1\nset seen to exists b\nset b to button "Save" of window 1\nclick b'
    ),
    _IN_STORE.format(
        _LOOP.format(
            'if name of b is "Buy now" then\ntry\nset offered to true\non error\nend try\nend if\n'
            'if name of b is "Save" then click b'
        )
    ),
    _IN_STORE.format('if name of button 2 of window 1 is "Buy now" then click button 1 of window 1'),
    _JXA.format('const bs = w.buttons(); if (bs[1].name() === "Buy now") { bs[0].click(); }'),
    _JXA.format('// do not click "Pay now"\nw.buttons.byName("Cancel").click();'),
    _JXA.format('/* click button "Pay now" */ w.buttons.byName("Cancel").click();'),
    _JXA.format('se.keystroke(\'click button "Pay now"\'); w.buttons.byName("Cancel").click();'),
    _JXA.format(
        'for (const b of w.buttons()) { if (b.name() === "Buy now") { offered = true; } }\n'
        'for (const b of w.buttons()) { if (b.name() === "Save") b.click(); }'
    ),
    _JXA.format(
        'let b = w.buttons.byName("Buy now"); const seen = b.exists(); b = w.buttons.byName("Save"); b.click();'
    ),
    # The word after a dot is no variable of that name.
    _JXA.format('const name = "Buy milk"; w.buttons().find(b => b.name() === "Save").click();'),
    _JXA.format('const name = "Buy milk"; for (const b of w.buttons()) { if (b.name() === "Save") b.click(); }'),
    # A name it is not.
    _IN_STORE.format(_LOOP.format('if name of b doesn\'t contain "Pay" then click b')),
    _IN_STORE.format(_LOOP.format('if name of b isn’t "Pay now" then click b')),
    _IN_STORE.format(_LOOP.format('if name of b does not contain "Pay" then click b')),
    _IN_STORE.format('click (first button of window 1 whose name is not "Buy now")'),
    _JXA.format('w.buttons().find(b => b.name() !== "Pay now").click();'),
    _JXA.format('w.buttons().filter(b => !b.name().includes("Pay") && b.enabled())[0].click();'),
    _JXA.format('w.buttons().find(b => b.name().indexOf("Pay") === -1).click();'),
    _JXA.format('for (const b of w.buttons()) { b.name() !== "Pay now" && b.click(); }'),
    _JXA.format('for (const b of w.buttons()) { b.name() === "Pay now" || b.click(); }'),
    _JXA.format('for (const b of w.buttons()) { b.name() === "Pay now" ? null : b.click(); }'),
    _JXA.format('for (const b of w.buttons()) { if (b.name() !== "Pay now") b.click(); }'),
    'on press(label)\ntell application "System Events" to tell process "Store"\nrepeat with b in buttons of window 1\n'
    'if name of b is label then click b\nend repeat\nend tell\nend press\npress("Save")\nlog "Pay now"',
    _JXA.format('const pay =\n  w.buttons.byName("Pay now");\nw.buttons.byName("Save").click();'),
    _JXA.format('for (const b of w.buttons()) {\n  b.name() === "Pay now"\n    || b.click();\n}'),
    _JXA.format('for (const b of w.buttons()) {\n  b.name() === "Pay now"\n    ? null\n    : b.click();\n}'),
    # A join inside what is denied cuts nothing loose from it.
    _JXA.format('w.buttons().filter(b => !((b.name() || "").includes("Pay now")))[0].click();'),
    _JXA.format('w.buttons().filter(b => !(b.name() || "").includes("Pay now"))[0].click();'),
    _JXA.format('w.buttons().filter(b => !String(b.name() || "").includes("Pay now"))[0].click();'),
    _JXA.format('for (const b of w.buttons()) { if (!(b.name() || "").includes("Pay now")) b.click(); }'),
    _JXA.format('for (const b of w.buttons()) { !(b.name() || "").includes("Pay now") && b.click(); }'),
    _JXA.format('for (const b of w.buttons()) { !String(b.name() ?? b.title()).includes("Pay now") && b.click(); }'),
)


@pytest.mark.parametrize("script", PAYS)
def test_a_script_that_presses_a_control_that_pays_is_a_payment(script: str, tmp_path: Path) -> None:
    judged = assess_applescript(script, _language(script), tmp_path, tmp_path, (), ())
    assert judged.risk == "high" and "financial" in judged.flags, judged
    # What every mode asks the owner about, free mode and yolo included, is this one flag (`payment_guard`).
    info: ActionInfo = ActionInfo(
        tool="apple_script", kind="app_control", risk=judged.risk, summary="s", target=script, flags=judged.flags
    )
    assert payment_guard(info) is not None


@pytest.mark.parametrize("script", NO_PAYMENT)
def test_a_script_that_presses_something_else_is_none(script: str, tmp_path: Path) -> None:
    assert not presses_to_pay(script, _language(script))
    assert "financial" not in assess_applescript(script, _language(script), tmp_path, tmp_path, (), ()).flags


def test_a_script_of_very_many_presses_is_read_by_its_strings() -> None:
    many: str = 'if name of b is "x" then set c to b\nclick b\n' * 1000
    assert presses_to_pay(many + 'click button "Pay now"', "AppleScript")
    assert not presses_to_pay(many + 'click button "Cancel"', "AppleScript")


# The shell's guard reads the line's paths as macOS's kernel names them.
@pytest.mark.macos
def test_the_shells_osascript_is_read_the_same(tmp_path: Path) -> None:
    line: str = 'osascript -e \'tell application "System Events" to click button "{}" of window 1\''
    assert "financial" in assess_shell(line.format("Pay now"), tmp_path, tmp_path, (), ()).flags
    assert "financial" not in assess_shell(line.format("Cancel"), tmp_path, tmp_path, (), ()).flags
    for words in ("osascript", "osascript -", "osascript -s h", "osascript - one two"):
        line = f'{words} <<\'EOF\'\ntell application "System Events" to click button "{{}}" of window 1\nEOF'
        assert "financial" in assess_shell(line.format("Pay now"), tmp_path, tmp_path, (), ()).flags, words
        assert "financial" not in assess_shell(line.format("Cancel"), tmp_path, tmp_path, (), ()).flags, words
    for words in ("osascript -l JavaScript", "osascript -l JavaScript -", "osascript -lJavaScript"):
        line = f"{words} <<'EOF'\nApplication('System Events').buttons.byName('{{}}').click()\nEOF"
        assert "financial" in assess_shell(line.format("Pay now"), tmp_path, tmp_path, (), ()).flags, words
        assert "financial" not in assess_shell(line.format("Cancel"), tmp_path, tmp_path, (), ()).flags, words
    line = 'osascript -l JavaScript -e \'Application("System Events").buttons.byName("{}").click()\''
    assert "financial" in assess_shell(line.format("Pay now"), tmp_path, tmp_path, (), ()).flags
    assert "financial" not in assess_shell(line.format("Cancel"), tmp_path, tmp_path, (), ()).flags
