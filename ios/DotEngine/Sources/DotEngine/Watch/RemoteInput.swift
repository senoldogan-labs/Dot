import Foundation

// What the owner does to a held run's page from the phone (`POST /api/runs/{id}/input`, `dotagent/browser/remote_input.py`):
// pointer, wheel and key events, each place a fraction of the picture, which the page's own size turns into a point, so
// that the cast's scaling does not move it. The same events the web's `control.js` sends.

/// A mouse button of the page.
public enum RemoteButton: String, Codable, Sendable, Equatable {
    case left
    case right
}

/// A place on the picture: 0 at its left or top edge, 1 at its right or bottom edge.
public struct PictureFraction: Codable, Sendable, Equatable {
    public let x: Double
    public let y: Double

    public init(x: Double, y: Double) {
        self.x = x
        self.y = y
    }
}

/// The browser's own buttons.
public enum PageStep: String, Codable, Sendable, Equatable {
    case back
    case forward
    case reload
}

/// One event of a batch the daemon takes.
public enum RemoteInputEvent: Sendable, Equatable, Encodable {
    case move(PictureFraction)
    /// The daemon holds the modifiers down from the press until the release that names them.
    case down(PictureFraction, button: RemoteButton, clicks: Int, modifiers: [MacModifier])
    case up(PictureFraction, button: RemoteButton, clicks: Int, modifiers: [MacModifier])
    /// A scroll by `dx`, `dy` CSS pixels at a place.
    case wheel(PictureFraction, dx: Double, dy: Double)
    /// A key or chord as Playwright names it ("Enter", "Backspace", "Shift+Tab").
    case key(String)
    /// Text typed (at most `remoteTextLimit` characters an event).
    case text(String)
    /// Words that were sent are other words now: `erased` characters back, then `text`. The page takes it only in the
    /// field those words went to, so it is sent to a Mac that says it does (`RemoteInputResult.corrects`).
    case correct(erased: Int, text: String)
    case go(PageStep)

    public var isKeyboard: Bool {
        switch self {
        case .key, .text, .correct: true
        default: false
        }
    }

    public var isPointerPress: Bool {
        if case .down = self { return true }
        return false
    }

    enum CodingKeys: String, CodingKey {
        case kind, x, y, button, clicks, modifiers, dx, dy, key, text, to, erased
    }

    public func encode(to encoder: any Encoder) throws {
        var out: KeyedEncodingContainer<CodingKeys> = encoder.container(keyedBy: CodingKeys.self)
        switch self {
        case .move(let at):
            try out.encode("move", forKey: .kind)
            try out.encode(at.x, forKey: .x)
            try out.encode(at.y, forKey: .y)
        case .down(let at, let button, let clicks, let modifiers), .up(let at, let button, let clicks, let modifiers):
            try out.encode(isDown ? "down" : "up", forKey: .kind)
            try out.encode(at.x, forKey: .x)
            try out.encode(at.y, forKey: .y)
            try out.encode(button, forKey: .button)
            try out.encode(clicks, forKey: .clicks)
            // Left out when there are none, so that a daemon that does not know them takes the event.
            if !modifiers.isEmpty { try out.encode(modifiers.map(\.pageName), forKey: .modifiers) }
        case .wheel(let at, let dx, let dy):
            try out.encode("wheel", forKey: .kind)
            try out.encode(at.x, forKey: .x)
            try out.encode(at.y, forKey: .y)
            try out.encode(dx, forKey: .dx)
            try out.encode(dy, forKey: .dy)
        case .key(let key):
            try out.encode("key", forKey: .kind)
            try out.encode(key, forKey: .key)
        case .text(let text):
            try out.encode("text", forKey: .kind)
            try out.encode(text, forKey: .text)
        case .correct(let erased, let text):
            try out.encode("correct", forKey: .kind)
            try out.encode(erased, forKey: .erased)
            try out.encode(text, forKey: .text)
        case .go(let step):
            try out.encode("go", forKey: .kind)
            try out.encode(step, forKey: .to)
        }
    }

    private var isDown: Bool {
        if case .down = self { return true }
        return false
    }
}

/// The most events one batch carries, and the most text one event carries (the daemon's own limits).
public let remoteBatchLimit: Int = 64
public let remoteTextLimit: Int = 500
/// The farthest one wheel event scrolls either way, in CSS pixels (the daemon's limit).
public let remoteWheelLimit: Double = 4000

/// What the page took: how many events, and the page's address and size in CSS pixels at the time.
public struct RemoteInputResult: Codable, Sendable, Equatable {
    public let accepted: Int
    public let url: String
    public let width: Int
    public let height: Int
    /// Whether the Mac takes `correct` events; a Mac from before item 4175 does not say.
    public let corrects: Bool?
    /// Whether what stood behind a step back was left out, as the page gone back to had not come (item 4205). A Mac from
    /// before does not say.
    public let leftOut: Bool?

    enum CodingKeys: String, CodingKey {
        case accepted, url, width, height, corrects
        case leftOut = "left_out"
    }

    public init(accepted: Int, url: String, width: Int, height: Int, corrects: Bool?, leftOut: Bool?) {
        self.accepted = accepted
        self.url = url
        self.width = width
        self.height = height
        self.corrects = corrects
        self.leftOut = leftOut
    }
}

struct RemoteInputBatch: Encodable, Sendable {
    let events: [RemoteInputEvent]
}

/// A tap on the picture as the page takes it: the pointer moves there, presses and lets go.
public func tapEvents(at place: PictureFraction, button: RemoteButton, clicks: Int, modifiers: [MacModifier]) -> [RemoteInputEvent] {
    [.move(place), .down(place, button: button, clicks: clicks, modifiers: modifiers), .up(place, button: button, clicks: clicks, modifiers: modifiers)]
}

/// Text cut into events the daemon takes (each at most `remoteTextLimit` characters).
public func textEvents(_ text: String) -> [RemoteInputEvent] {
    var events: [RemoteInputEvent] = []
    var rest: Substring = Substring(text)
    while !rest.isEmpty {
        events.append(.text(String(rest.prefix(remoteTextLimit))))
        rest = rest.dropFirst(remoteTextLimit)
    }
    return events
}

/// The scroll of the page for a finger's drag of `dx`, `dy` points on a picture drawn `drawnWidth` points wide of a
/// page `pageWidth` CSS pixels wide: the page moves with the finger (a drag up scrolls down), as far as the finger went
/// on the page's own scale, within the daemon's limit.
public func scrollFor(dx: Double, dy: Double, drawnWidth: Double, pageWidth: Double) -> (dx: Double, dy: Double) {
    guard drawnWidth > 0, pageWidth > 0 else { return (0, 0) }
    let scale: Double = pageWidth / drawnWidth
    func clamp(_ value: Double) -> Double { min(remoteWheelLimit, max(-remoteWheelLimit, value)) }
    return (clamp(-dx * scale), clamp(-dy * scale))
}

/// The batches `events` go in, in order, each at most `remoteBatchLimit` events.
public func inputBatches(_ events: [RemoteInputEvent]) -> [[RemoteInputEvent]] {
    stride(from: 0, to: events.count, by: remoteBatchLimit).map { Array(events[$0..<min($0 + remoteBatchLimit, events.count)]) }
}
