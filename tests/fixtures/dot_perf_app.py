"""A small AppKit window for the timing harness's window tasks (item 3031): a name field, a checkbox, a button that
counts and a button that saves. Save appends one JSON line to the log, ``saved`` with the three values, so that a task
is judged by what the application received and not by what a run says. ``b`` draws the same window another way: other
labels and the controls in the opposite order. Usage: ``python dot_perf_app.py <log path> <a|b>``.

It is built from ``dot_fixture_app.py``, which the desktop tests have driven on a Mac: the same log (one JSON line per
event, the file opened for each), the same ``NSObject`` delegate, accessibility labels and activation, and the same menu
bar (without its Edit menu a paste into a field does nothing). Beyond that one it logs what the harness needs: the
``ready`` line names the application as the Mac's own lists give it (its pid, name and bundle id), which is what the
harness's check that nothing else was acted on compares a run's steps with, and Save ends the editing of the name field
before it reads it, so that the text still being typed is the text saved."""

import json
import sys
import time
from pathlib import Path

import objc
from AppKit import (
    NSApplication,
    NSApplicationActivationPolicyRegular,
    NSBackingStoreBuffered,
    NSBezelStyleRounded,
    NSButton,
    NSButtonTypeSwitch,
    NSMenu,
    NSMenuItem,
    NSRunningApplication,
    NSTextField,
    NSWindow,
    NSWindowStyleMaskClosable,
    NSWindowStyleMaskMiniaturizable,
    NSWindowStyleMaskResizable,
    NSWindowStyleMaskTitled,
)
from Foundation import NSMakeRect, NSObject, NSProcessInfo

_LOG_PATH: Path = Path(sys.argv[1])
_VARIANT: str = sys.argv[2]
_PROCESS_NAME: str = "DotPerfForm"
_WINDOW_TITLE: str = "Dot Perf Form"
_LABELS: dict[str, dict[str, str]] = {
    "a": {"name": "Name", "enabled": "Enabled", "add": "Increment", "save": "Save"},
    "b": {"name": "Full name", "enabled": "Active", "add": "Add one", "save": "Apply"},
}
# The tops of the four controls, from the top of the window down.
_ROW_Y: tuple[float, ...] = (160, 120, 80, 40)


def log_event(kind: str, **fields: object) -> None:
    """Append one event to the log; the file is opened per event so a reader never sees a half-written line."""
    line: str = json.dumps({"event": kind, "t": round(time.time(), 3), **fields}, ensure_ascii=False)
    with _LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


class PerfDelegate(NSObject):
    """Owns the controls and turns their actions into log events."""

    def init(self) -> "PerfDelegate":
        ready: PerfDelegate = objc.super(PerfDelegate, self).init()
        ready.count = 0
        ready.counter_label = None
        ready.name_field = None
        ready.enabled_box = None
        return ready

    def addPressed_(self, sender: object) -> None:
        self.count += 1
        self.counter_label.setStringValue_(f"Count: {self.count}")
        log_event("counted", count=self.count)

    def checkboxToggled_(self, sender: object) -> None:
        log_event("checkbox", on=bool(sender.state()))

    def controlTextDidChange_(self, notification: object) -> None:
        log_event("text", value=str(notification.object().stringValue()))

    def savePressed_(self, sender: object) -> None:
        # What is still being typed is committed to the field before it is read.
        sender.window().endEditingFor_(None)
        log_event(
            "saved",
            name=str(self.name_field.stringValue()),
            enabled=bool(self.enabled_box.state()),
            count=self.count,
        )

    def applicationShouldTerminateAfterLastWindowClosed_(self, application: object) -> bool:
        return True

    def applicationDidFinishLaunching_(self, notification: object) -> None:
        window = build_window(self)
        window.makeKeyAndOrderFront_(None)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        me = NSRunningApplication.currentApplication()
        log_event(
            "ready",
            pid=int(NSProcessInfo.processInfo().processIdentifier()),
            variant=_VARIANT,
            name=str(me.localizedName() or ""),
            bundle=str(me.bundleIdentifier() or ""),
            process=_PROCESS_NAME,
            title=_WINDOW_TITLE,
        )


def _button(delegate: PerfDelegate, title: str, action: str) -> NSButton:
    button = NSButton.alloc().initWithFrame_(NSMakeRect(20, 0, 160, 30))
    button.setTitle_(title)
    button.setBezelStyle_(NSBezelStyleRounded)
    button.setTarget_(delegate)
    button.setAction_(action)
    return button


def build_window(delegate: PerfDelegate) -> NSWindow:
    labels: dict[str, str] = _LABELS[_VARIANT]
    style: int = (
        NSWindowStyleMaskTitled
        | NSWindowStyleMaskClosable
        | NSWindowStyleMaskMiniaturizable
        | NSWindowStyleMaskResizable
    )
    window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        NSMakeRect(0, 0, 360, 280), style, NSBackingStoreBuffered, False
    )
    window.setTitle_(_WINDOW_TITLE)
    window.setDelegate_(delegate)
    window.setReleasedWhenClosed_(False)
    window.center()
    content = window.contentView()

    counter = NSTextField.alloc().initWithFrame_(NSMakeRect(200, 204, 140, 22))
    counter.setStringValue_("Count: 0")
    counter.setEditable_(False)
    counter.setBezeled_(False)
    counter.setDrawsBackground_(False)
    counter.setSelectable_(False)
    delegate.counter_label = counter
    content.addSubview_(counter)

    name_field = NSTextField.alloc().initWithFrame_(NSMakeRect(20, 0, 300, 24))
    name_field.setPlaceholderString_(labels["name"])
    name_field.setDelegate_(delegate)
    name_field.setAccessibilityLabel_(labels["name"])
    delegate.name_field = name_field

    box = NSButton.alloc().initWithFrame_(NSMakeRect(20, 0, 160, 26))
    box.setButtonType_(NSButtonTypeSwitch)
    box.setTitle_(labels["enabled"])
    box.setTarget_(delegate)
    box.setAction_("checkboxToggled:")
    delegate.enabled_box = box

    controls: list[object] = [
        name_field,
        box,
        _button(delegate, labels["add"], "addPressed:"),
        _button(delegate, labels["save"], "savePressed:"),
    ]
    # ``a`` lists the controls from the top down in this order, ``b`` in the opposite one.
    for control, y in zip(controls if _VARIANT == "a" else controls[::-1], _ROW_Y, strict=True):
        frame = control.frame()
        control.setFrame_(NSMakeRect(frame.origin.x, y, frame.size.width, frame.size.height))
        content.addSubview_(control)
    return window


def build_menu() -> NSMenu:
    """The menu bar of ``dot_fixture_app.py`` less its Ping: the Quit and Edit menus (Cut, Copy, Paste and Select All
    are what a paste into the name field goes through)."""
    menubar = NSMenu.alloc().init()
    app_item = NSMenuItem.alloc().init()
    menubar.addItem_(app_item)
    app_menu = NSMenu.alloc().init()
    app_menu.addItemWithTitle_action_keyEquivalent_(f"Quit {_WINDOW_TITLE}", "terminate:", "q")
    app_item.setSubmenu_(app_menu)
    edit_item = NSMenuItem.alloc().init()
    menubar.addItem_(edit_item)
    edit_menu = NSMenu.alloc().initWithTitle_("Edit")
    for title, selector, key in (
        ("Cut", "cut:", "x"),
        ("Copy", "copy:", "c"),
        ("Paste", "paste:", "v"),
        ("Select All", "selectAll:", "a"),
    ):
        edit_menu.addItemWithTitle_action_keyEquivalent_(title, selector, key)
    edit_item.setSubmenu_(edit_menu)
    return menubar


def main() -> None:
    NSProcessInfo.processInfo().setProcessName_(_PROCESS_NAME)
    application = NSApplication.sharedApplication()
    application.setActivationPolicy_(NSApplicationActivationPolicyRegular)
    delegate = PerfDelegate.alloc().init()
    application.setDelegate_(delegate)
    application.setMainMenu_(build_menu())
    application.run()


main()
