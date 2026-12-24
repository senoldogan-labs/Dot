import Foundation

// The Mac's trackpad and row of keys used on a held run's page (item 4090): a page shows no pointer, so the phone keeps
// one of its own, and what the fingers do on the trackpad happens there. Pure.

/// The phone's own pointer on a held page: where the trackpad clicks.
public struct PagePointer: Equatable, Sendable {
    public let place: PictureFraction
    /// The modifiers the trackpad's drag began with, while it holds the button down.
    public let drag: [MacModifier]?

    public init(place: PictureFraction, drag: [MacModifier]?) {
        self.place = place
        self.drag = drag
    }
}

/// What one thing the fingers did on the trackpad does on a page.
public struct PagePadStep: Equatable, Sendable {
    public let pointer: PagePointer
    public let events: [RemoteInputEvent]
    /// Whether the latched modifiers went with it, so that those tapped once are let go.
    public let usedModifiers: Bool
}

/// The pointer and the events after `action` on a page of `width` by `height` CSS pixels, with `modifiers` latched. A
/// move goes as far as the Mac's pointer would; a scroll moves the page with the fingers, as far as the Mac's does.
public func pagePad(
    _ action: PadAction, pointer: PagePointer, width: Double, height: Double, modifiers: [MacModifier]
) -> PagePadStep {
    let place: PictureFraction = pointer.place
    func only(_ events: [RemoteInputEvent]) -> PagePadStep { PagePadStep(pointer: pointer, events: events, usedModifiers: false) }
    func click(_ button: RemoteButton, clicks: Int) -> PagePadStep {
        PagePadStep(pointer: pointer, events: tapEvents(at: place, button: button, clicks: clicks, modifiers: modifiers), usedModifiers: true)
    }
    switch action {
    case .move(let dx, let dy, let seconds):
        let moved: PictureFraction = macPointer(place, dx: dx, dy: dy, seconds: seconds, width: width, height: height)
        return PagePadStep(pointer: PagePointer(place: moved, drag: pointer.drag), events: [.move(moved)], usedModifiers: false)
    case .click(let count):
        return click(.left, clicks: count)
    case .rightClick:
        return click(.right, clicks: 1)
    case .armed:
        return only([])
    case .dragBegan:
        return PagePadStep(
            pointer: PagePointer(place: place, drag: modifiers),
            events: [.down(place, button: .left, clicks: 1, modifiers: modifiers)], usedModifiers: true)
    case .dragEnded:
        guard let held = pointer.drag else { return only([]) }
        return PagePadStep(
            pointer: PagePointer(place: place, drag: nil),
            events: [.up(place, button: .left, clicks: 1, modifiers: held)], usedModifiers: false)
    case .scroll(let dx, let dy):
        func wheel(_ finger: Double) -> Double { min(remoteWheelLimit, max(-remoteWheelLimit, -finger * macPadScrollGain)) }
        return only([.wheel(place, dx: wheel(dx), dy: wheel(dy))])
    case .scrollEnded:
        return only([])
    }
}

/// A key with its modifiers as a page takes a chord ("Shift+Meta+z").
public func pageChord(_ key: String, modifiers: [MacModifier]) -> String {
    (MacModifier.allCases.filter(modifiers.contains).map(\.pageName) + [key]).joined(separator: "+")
}

/// The key of a character typed while a modifier is down; `nil` for one no chord knows (ç, an emoji).
public func pageChordKey(of character: Character) -> String? {
    switch macChordKey(of: character) {
    case "space": "Space"
    case "return": "Enter"
    case "tab": "Tab"
    case let key: key
    }
}
