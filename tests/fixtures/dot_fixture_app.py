"""A small AppKit application that the desktop smoke tests drive.

It opens one window with a button, a checkbox, a text field, a secure field, a scroll view and a pad that reacts to the
mouse. Every event it receives is appended to a JSON-lines log, so a test can compare what a tool did with what the
application actually saw. Five controls are there for what a step's outcome is checked against: a field that takes
digits alone and puts anything else back, a button that does nothing, a button whose result shows a moment later, a
button that brings Finder to the front, and a button that opens a sheet asking for a name, whose field is logged once,
when the sheet closes, with the button that closed it. Usage: ``python dot_fixture_app.py <log path>``.
"""

import json
import sys
import time
from pathlib import Path

import objc
from AppKit import (
    NSAlert,
    NSAlertFirstButtonReturn,
    NSApplication,
    NSApplicationActivationPolicyRegular,
    NSBackingStoreBuffered,
    NSBezelStyleRounded,
    NSButton,
    NSButtonTypeSwitch,
    NSColor,
    NSFont,
    NSFontAttributeName,
    NSForegroundColorAttributeName,
    NSMenu,
    NSMenuItem,
    NSRectFill,
    NSRunningApplication,
    NSScrollerStyleOverlay,
    NSScrollView,
    NSSecureTextField,
    NSSlider,
    NSString,
    NSTextField,
    NSTrackingActiveAlways,
    NSTrackingArea,
    NSTrackingInVisibleRect,
    NSTrackingMouseEnteredAndExited,
    NSTrackingMouseMoved,
    NSView,
    NSViewBoundsDidChangeNotification,
    NSWindow,
    NSWindowStyleMaskClosable,
    NSWindowStyleMaskMiniaturizable,
    NSWindowStyleMaskResizable,
    NSWindowStyleMaskTitled,
    NSWorkspace,
)
from Foundation import NSDate, NSMakePoint, NSMakeRect, NSNotificationCenter, NSObject, NSProcessInfo, NSRunLoop

_LOG_PATH: Path = Path(sys.argv[1])
_GRID_STEP: float = 100.0
_GRID_WIDTH: float = 1600.0
_GRID_HEIGHT: float = 2400.0
_MOVE_LOG_GAP_S: float = 0.05
# How long the slow button takes to show its result, and how long the fixture waits for Finder to be in front.
_SLOW_S: float = 1.2
_FRONT_WAIT_S: float = 3.0
_FINDER: str = "com.apple.finder"
_state: dict[str, float] = {"last_move": 0.0}


def log_event(kind: str, **fields: object) -> None:
    """Append one event to the log; the file is opened per event so a reader never sees a half-written line."""
    line: str = json.dumps({"event": kind, "t": round(time.time(), 3), **fields}, ensure_ascii=False)
    with _LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def where(view: NSView, event: object) -> tuple[float, float]:
    """The position of a mouse event in the coordinates of ``view`` (top-left origin for the flipped views here)."""
    point = view.convertPoint_fromView_(event.locationInWindow(), None)
    return round(float(point.x), 1), round(float(point.y), 1)


class GridView(NSView):
    """A tall and wide document with a labelled grid, so a scroll shows up in screenshots too."""

    def isFlipped(self) -> bool:
        return True

    def drawRect_(self, rect: object) -> None:
        NSColor.whiteColor().setFill()
        NSRectFill(self.bounds())
        attributes = {
            NSFontAttributeName: NSFont.systemFontOfSize_(12),
            NSForegroundColorAttributeName: NSColor.darkGrayColor(),
        }
        rows: int = int(_GRID_HEIGHT // _GRID_STEP)
        columns: int = int(_GRID_WIDTH // _GRID_STEP)
        for row in range(rows):
            for column in range(columns):
                NSString.stringWithString_(f"r{row} c{column}").drawAtPoint_withAttributes_(
                    NSMakePoint(column * _GRID_STEP + 6, row * _GRID_STEP + 6), attributes
                )


class LoggingScrollView(NSScrollView):
    """A scroll view that reports the wheel events it receives."""

    def scrollWheel_(self, event: object) -> None:
        log_event(
            "wheel",
            dx=float(event.scrollingDeltaX()),
            dy=float(event.scrollingDeltaY()),
            precise=bool(event.hasPreciseScrollingDeltas()),
        )
        objc.super(LoggingScrollView, self).scrollWheel_(event)


class PadView(NSView):
    """A surface that reports clicks, drags, hovering, the context menu and key presses."""

    def isFlipped(self) -> bool:
        return True

    def acceptsFirstResponder(self) -> bool:
        return True

    def acceptsFirstMouse_(self, event: object) -> bool:
        return True

    def drawRect_(self, rect: object) -> None:
        NSColor.colorWithCalibratedRed_green_blue_alpha_(0.85, 0.92, 1.0, 1.0).setFill()
        NSRectFill(self.bounds())

    def updateTrackingAreas(self) -> None:
        objc.super(PadView, self).updateTrackingAreas()
        for area in list(self.trackingAreas()):
            self.removeTrackingArea_(area)
        options: int = (
            NSTrackingMouseMoved | NSTrackingMouseEnteredAndExited | NSTrackingActiveAlways | NSTrackingInVisibleRect
        )
        self.addTrackingArea_(
            NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(self.bounds(), options, self, None)
        )

    def mouseDown_(self, event: object) -> None:
        self.window().makeFirstResponder_(self)
        x, y = where(self, event)
        log_event("pad_down", x=x, y=y, clicks=int(event.clickCount()), modifiers=int(event.modifierFlags()))

    def mouseDragged_(self, event: object) -> None:
        x, y = where(self, event)
        log_event("pad_drag", x=x, y=y)

    def mouseUp_(self, event: object) -> None:
        x, y = where(self, event)
        log_event("pad_up", x=x, y=y, clicks=int(event.clickCount()))

    def mouseMoved_(self, event: object) -> None:
        now: float = time.monotonic()
        if now - _state["last_move"] < _MOVE_LOG_GAP_S:
            return
        _state["last_move"] = now
        x, y = where(self, event)
        log_event("pad_move", x=x, y=y)

    def mouseEntered_(self, event: object) -> None:
        log_event("pad_enter")

    def mouseExited_(self, event: object) -> None:
        log_event("pad_exit")

    def keyDown_(self, event: object) -> None:
        log_event("key", chars=str(event.characters()), code=int(event.keyCode()), modifiers=int(event.modifierFlags()))

    def menuForEvent_(self, event: object) -> object:
        x, y = where(self, event)
        log_event("pad_context", x=x, y=y)
        menu = NSMenu.alloc().initWithTitle_("Pad")
        for title in ("Alpha", "Beta"):
            item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, "contextPicked:", "")
            item.setTarget_(self.window().delegate())
            menu.addItem_(item)
        return menu


class FixtureDelegate(NSObject):
    """Owns the controls and turns their actions into log events."""

    def init(self) -> "FixtureDelegate":
        ready: FixtureDelegate = objc.super(FixtureDelegate, self).init()
        ready.count = 0
        ready.counter_label = None
        ready.digits_field = None
        ready.saved = 0
        ready.saved_label = None
        return ready

    def incrementPressed_(self, sender: object) -> None:
        self.count += 1
        self.counter_label.setStringValue_(f"Counter: {self.count}")
        log_event("button", name="increment", count=self.count)

    def checkboxToggled_(self, sender: object) -> None:
        log_event("checkbox", name="enabled", on=bool(sender.state()))

    def contextPicked_(self, sender: object) -> None:
        log_event("context_pick", item=str(sender.title()))

    def pingChosen_(self, sender: object) -> None:
        log_event("menu", item="Ping")

    def controlTextDidChange_(self, notification: object) -> None:
        field = notification.object()
        secure: bool = bool(field.isKindOfClass_(NSSecureTextField))
        if secure:
            log_event("text", field="secret", length=len(str(field.stringValue())))
        elif field == self.digits_field:
            # The field takes digits alone: anything else typed into it is taken out again at once.
            kept: str = "".join(char for char in str(field.stringValue()) if char.isdigit())
            field.setStringValue_(kept)
            log_event("text", field="digits", value=kept)
        else:
            log_event("text", field="name", value=str(field.stringValue()))

    def slowPressed_(self, sender: object) -> None:
        log_event("slow_press")
        self.performSelector_withObject_afterDelay_("slowDone:", None, _SLOW_S)

    def slowDone_(self, sender: object) -> None:
        self.saved += 1
        self.saved_label.setStringValue_(f"Saved {self.saved}")
        log_event("slow_done", count=self.saved)

    def finderPressed_(self, sender: object) -> None:
        """Bring Finder to the front and return once it is there, so that whoever pressed finds it in front."""
        finders = NSRunningApplication.runningApplicationsWithBundleIdentifier_(_FINDER)
        if not finders:
            log_event("front_other", front=False)
            return
        application = NSApplication.sharedApplication()
        if application.respondsToSelector_("yieldActivationToApplication:"):
            application.yieldActivationToApplication_(finders[0])
        finders[0].activateWithOptions_(0)
        deadline: float = time.monotonic() + _FRONT_WAIT_S
        front: bool = False
        while not front and time.monotonic() < deadline:
            NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.05))
            active = NSWorkspace.sharedWorkspace().frontmostApplication()
            front = active is not None and str(active.bundleIdentifier()) == _FINDER
        log_event("front_other", front=front)

    def exportPressed_(self, sender: object) -> None:
        """A sheet that asks for a name, with Export and Cancel: what the run typed counts only once Export takes it."""
        alert = NSAlert.alloc().init()
        alert.setMessageText_("Export")
        alert.setInformativeText_("Name the export.")
        alert.addButtonWithTitle_("Export")
        alert.addButtonWithTitle_("Cancel")
        field = NSTextField.alloc().initWithFrame_(NSMakeRect(0, 0, 220, 24))
        field.setPlaceholderString_("Export name")
        field.setAccessibilityLabel_("Export name")
        alert.setAccessoryView_(field)
        alert.window().setInitialFirstResponder_(field)

        def answered(code: int) -> None:
            chosen: str = "Export" if code == NSAlertFirstButtonReturn else "Cancel"
            log_event("dialog", button=chosen, value=str(field.stringValue()))

        alert.beginSheetModalForWindow_completionHandler_(sender.window(), answered)
        log_event("dialog_open")

    def scrolled_(self, notification: object) -> None:
        origin = notification.object().bounds().origin
        log_event("scrolled", x=round(float(origin.x), 1), y=round(float(origin.y), 1))

    def windowDidBecomeKey_(self, notification: object) -> None:
        log_event("window_key")

    def applicationShouldTerminateAfterLastWindowClosed_(self, application: object) -> bool:
        return True

    def applicationDidFinishLaunching_(self, notification: object) -> None:
        window = build_window(self)
        window.makeKeyAndOrderFront_(None)
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        frame = window.frame()
        log_event(
            "ready",
            pid=int(NSProcessInfo.processInfo().processIdentifier()),
            window=[round(float(v), 1) for v in (frame.origin.x, frame.origin.y, frame.size.width, frame.size.height)],
        )


def label(text: str, frame: tuple[float, float, float, float]) -> NSTextField:
    field = NSTextField.alloc().initWithFrame_(NSMakeRect(*frame))
    field.setStringValue_(text)
    field.setEditable_(False)
    field.setBezeled_(False)
    field.setDrawsBackground_(False)
    field.setSelectable_(False)
    return field


def build_window(delegate: FixtureDelegate) -> NSWindow:
    style: int = (
        NSWindowStyleMaskTitled
        | NSWindowStyleMaskClosable
        | NSWindowStyleMaskMiniaturizable
        | NSWindowStyleMaskResizable
    )
    window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        NSMakeRect(0, 0, 640, 520), style, NSBackingStoreBuffered, False
    )
    window.setTitle_("Dot Fixture")
    window.setDelegate_(delegate)
    window.setReleasedWhenClosed_(False)
    window.center()
    content = window.contentView()

    delegate.counter_label = label("Counter: 0", (20, 480, 200, 22))
    content.addSubview_(delegate.counter_label)

    button = NSButton.alloc().initWithFrame_(NSMakeRect(20, 440, 140, 30))
    button.setTitle_("Increment")
    button.setBezelStyle_(NSBezelStyleRounded)
    button.setTarget_(delegate)
    button.setAction_("incrementPressed:")
    content.addSubview_(button)

    checkbox = NSButton.alloc().initWithFrame_(NSMakeRect(180, 442, 140, 26))
    checkbox.setButtonType_(NSButtonTypeSwitch)
    checkbox.setTitle_("Enabled")
    checkbox.setTarget_(delegate)
    checkbox.setAction_("checkboxToggled:")
    content.addSubview_(checkbox)
    level = NSSlider.alloc().initWithFrame_(NSMakeRect(480, 316, 140, 24))
    level.setMinValue_(0.0)
    level.setMaxValue_(10.0)
    level.setDoubleValue_(2.0)
    level.setAccessibilityLabel_("Level")
    content.addSubview_(level)

    name_field = NSTextField.alloc().initWithFrame_(NSMakeRect(20, 400, 300, 24))
    name_field.setPlaceholderString_("Name")
    name_field.setDelegate_(delegate)
    name_field.setAccessibilityLabel_("Name")
    content.addSubview_(name_field)

    secret_field = NSSecureTextField.alloc().initWithFrame_(NSMakeRect(340, 400, 280, 24))
    secret_field.setPlaceholderString_("Password")
    secret_field.setDelegate_(delegate)
    content.addSubview_(secret_field)

    digits_field = NSTextField.alloc().initWithFrame_(NSMakeRect(340, 356, 130, 24))
    digits_field.setPlaceholderString_("Digits")
    digits_field.setDelegate_(delegate)
    digits_field.setAccessibilityLabel_("Digits")
    delegate.digits_field = digits_field
    content.addSubview_(digits_field)

    idle = NSButton.alloc().initWithFrame_(NSMakeRect(480, 352, 140, 30))
    idle.setTitle_("Idle")
    idle.setBezelStyle_(NSBezelStyleRounded)
    content.addSubview_(idle)

    slow = NSButton.alloc().initWithFrame_(NSMakeRect(340, 316, 130, 30))
    slow.setTitle_("Slow save")
    slow.setBezelStyle_(NSBezelStyleRounded)
    slow.setTarget_(delegate)
    slow.setAction_("slowPressed:")
    content.addSubview_(slow)

    delegate.saved_label = label("Saved 0", (480, 320, 140, 22))
    content.addSubview_(delegate.saved_label)

    finder = NSButton.alloc().initWithFrame_(NSMakeRect(340, 282, 160, 30))
    finder.setTitle_("Bring Finder")
    finder.setBezelStyle_(NSBezelStyleRounded)
    finder.setTarget_(delegate)
    finder.setAction_("finderPressed:")
    content.addSubview_(finder)

    export = NSButton.alloc().initWithFrame_(NSMakeRect(480, 440, 140, 30))
    export.setTitle_("Export…")
    export.setBezelStyle_(NSBezelStyleRounded)
    export.setTarget_(delegate)
    export.setAction_("exportPressed:")
    content.addSubview_(export)

    pad = PadView.alloc().initWithFrame_(NSMakeRect(20, 280, 300, 100))
    pad.setAccessibilityElement_(True)
    pad.setAccessibilityRole_("AXGroup")
    pad.setAccessibilityLabel_("Pad")
    content.addSubview_(pad)

    scroll = LoggingScrollView.alloc().initWithFrame_(NSMakeRect(20, 20, 600, 240))
    scroll.setHasVerticalScroller_(True)
    scroll.setHasHorizontalScroller_(True)
    # The scroll bars lie over the grid whatever the Mac's setting, so the grid shows 600 by 240 points of itself on any
    # Mac (the desktop bank's scroll task is judged by that size).
    scroll.setScrollerStyle_(NSScrollerStyleOverlay)
    scroll.setAccessibilityLabel_("Grid scroller")
    grid = GridView.alloc().initWithFrame_(NSMakeRect(0, 0, _GRID_WIDTH, _GRID_HEIGHT))
    scroll.setDocumentView_(grid)
    scroll.contentView().setPostsBoundsChangedNotifications_(True)
    NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
        delegate, "scrolled:", NSViewBoundsDidChangeNotification, scroll.contentView()
    )
    content.addSubview_(scroll)
    return window


def build_menu(delegate: FixtureDelegate) -> NSMenu:
    menubar = NSMenu.alloc().init()
    app_item = NSMenuItem.alloc().init()
    menubar.addItem_(app_item)
    app_menu = NSMenu.alloc().init()
    app_menu.addItemWithTitle_action_keyEquivalent_("Quit Dot Fixture", "terminate:", "q")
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
    actions_item = NSMenuItem.alloc().init()
    menubar.addItem_(actions_item)
    actions_menu = NSMenu.alloc().initWithTitle_("Actions")
    ping = actions_menu.addItemWithTitle_action_keyEquivalent_("Ping", "pingChosen:", "p")
    ping.setTarget_(delegate)
    actions_item.setSubmenu_(actions_menu)
    return menubar


def main() -> None:
    NSProcessInfo.processInfo().setProcessName_("DotFixture")
    application = NSApplication.sharedApplication()
    application.setActivationPolicy_(NSApplicationActivationPolicyRegular)
    delegate = FixtureDelegate.alloc().init()
    application.setDelegate_(delegate)
    application.setMainMenu_(build_menu(delegate))
    application.run()


main()
