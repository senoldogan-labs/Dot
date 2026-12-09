"""A small AppKit window for the timing harness's Mac tasks (item 3031): a name field, a checkbox, a button that
counts and a button that saves. Save appends one JSON line to the log, ``saved`` with the three values, so that a task
is judged by what the application received and not by what a run says. ``b`` draws the same window another way:
other labels and the controls in the opposite order. Usage: ``python dot_perf_app.py <log path> <a|b>``."""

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
_LABELS: dict[str, dict[str, str]] = {
    "a": {"name": "Name", "enabled": "Enabled", "add": "Increment", "save": "Save"},
    "b": {"name": "Full name", "enabled": "Active", "add": "Add one", "save": "Apply"},
}
_ROW_Y: tuple[float, ...] = (200, 160, 120, 80, 40)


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

    def savePressed_(self, sender: object) -> None:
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
        log_event("ready", pid=int(NSProcessInfo.processInfo().processIdentifier()), variant=_VARIANT)


def _button(delegate: PerfDelegate, title: str, action: str, y: float) -> NSButton:
    button = NSButton.alloc().initWithFrame_(NSMakeRect(20, y, 160, 30))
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
    window.setTitle_("Dot Perf Form")
    window.setDelegate_(delegate)
    window.setReleasedWhenClosed_(False)
    window.center()
    content = window.contentView()

    counter = NSTextField.alloc().initWithFrame_(NSMakeRect(200, 204, 140, 22))
    counter.setStringValue_("Count: 0")
    counter.setEditable_(False)
    counter.setBezeled_(False)
    counter.setDrawsBackground_(False)
    delegate.counter_label = counter
    content.addSubview_(counter)

    name_field = NSTextField.alloc().initWithFrame_(NSMakeRect(20, 0, 300, 24))
    name_field.setPlaceholderString_(labels["name"])
    name_field.setAccessibilityLabel_(labels["name"])
    delegate.name_field = name_field

    box = NSButton.alloc().initWithFrame_(NSMakeRect(20, 0, 160, 26))
    box.setButtonType_(NSButtonTypeSwitch)
    box.setTitle_(labels["enabled"])
    delegate.enabled_box = box

    controls: list[object] = [
        name_field,
        box,
        _button(delegate, labels["add"], "addPressed:", 0),
        _button(delegate, labels["save"], "savePressed:", 0),
    ]
    # ``a`` lists the controls from the top down in this order, ``b`` in the opposite one.
    for control, y in zip(controls if _VARIANT == "a" else controls[::-1], _ROW_Y[1:], strict=True):
        frame = control.frame()
        control.setFrame_(NSMakeRect(frame.origin.x, y, frame.size.width, frame.size.height))
        content.addSubview_(control)
    return window


def main() -> None:
    NSProcessInfo.processInfo().setProcessName_("DotPerfForm")
    application = NSApplication.sharedApplication()
    application.setActivationPolicy_(NSApplicationActivationPolicyRegular)
    delegate = PerfDelegate.alloc().init()
    application.setDelegate_(delegate)
    application.run()


main()
