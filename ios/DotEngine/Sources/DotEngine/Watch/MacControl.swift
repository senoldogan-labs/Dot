import Foundation

// What the owner's fingers do to the Mac while the phone holds it (`WS /api/desktop/control`,
// `dotagent/desktop/control_events.py`): the events and their messages, what the Mac answers, how messages wait on a slow
// link, and how a finger on the phone becomes a pointer, a scroll or a chord. Pure.

// MARK: Events

/// A modifier key of the Mac, in the order macOS writes them.
public enum MacModifier: String, Codable, Sendable, Equatable, CaseIterable {
    case ctrl
    case alt
    case shift
    case cmd

    public var symbol: String {
        switch self {
        case .ctrl: "⌃"
        case .alt: "⌥"
        case .shift: "⇧"
        case .cmd: "⌘"
        }
    }

    /// The modifier's name on a page (Playwright's).
    public var pageName: String {
        switch self {
        case .ctrl: "Control"
        case .alt: "Alt"
        case .shift: "Shift"
        case .cmd: "Meta"
        }
    }
}

/// A key of the phone's row of keys, which a phone's keyboard does not have; its raw value is the Mac's name of it.
public enum RowKey: String, Sendable, CaseIterable {
    case escape
    case tab
    case left
    case down
    case up
    case right
    case delete
    case enter = "return"

    public var pageName: String {
        switch self {
        case .escape: "Escape"
        case .tab: "Tab"
        case .left: "ArrowLeft"
        case .down: "ArrowDown"
        case .up: "ArrowUp"
        case .right: "ArrowRight"
        case .delete: "Backspace"
        case .enter: "Enter"
        }
    }
}

/// One event the Mac takes; each place is a fraction of its main display.
public enum MacControlEvent: Sendable, Equatable, Encodable {
    case move(PictureFraction)
    case down(PictureFraction, button: RemoteButton, clicks: Int, modifiers: [MacModifier])
    case up(PictureFraction, button: RemoteButton, clicks: Int, modifiers: [MacModifier])
    /// A scroll in the Mac's points: a positive `dy` shows what is above, as a finger that moves down does.
    case wheel(PictureFraction, dx: Double, dy: Double, modifiers: [MacModifier])
    /// A scroll the Mac lets run out by itself, from this speed in points a second.
    case fling(PictureFraction, vx: Double, vy: Double, modifiers: [MacModifier])
    case key(String)
    case text(String)
    /// Words that were sent are other words now: `erased` characters back, then `text`. The Mac takes it only where
    /// those words went, so it is sent to a Mac that says it does (`MacControlTold.ready`).
    case correct(erased: Int, text: String)

    public var isKeyboard: Bool {
        switch self {
        case .key, .text, .correct: true
        default: false
        }
    }

    fileprivate var isPointerPress: Bool {
        if case .down = self { return true }
        return false
    }

    private enum CodingKeys: String, CodingKey {
        case kind, x, y, button, clicks, modifiers, dx, dy, vx, vy, chord, text, erased
    }

    public func encode(to encoder: any Encoder) throws {
        var out: KeyedEncodingContainer<CodingKeys> = encoder.container(keyedBy: CodingKeys.self)
        func put(_ kind: String, at place: PictureFraction) throws {
            try out.encode(kind, forKey: .kind)
            try out.encode(place.x, forKey: .x)
            try out.encode(place.y, forKey: .y)
        }
        func put(_ button: RemoteButton, clicks: Int, modifiers: [MacModifier]) throws {
            try out.encode(button, forKey: .button)
            try out.encode(clicks, forKey: .clicks)
            try out.encode(modifiers, forKey: .modifiers)
        }
        switch self {
        case .move(let place):
            try put("move", at: place)
        case .down(let place, let button, let clicks, let modifiers):
            try put("down", at: place)
            try put(button, clicks: clicks, modifiers: modifiers)
        case .up(let place, let button, let clicks, let modifiers):
            try put("up", at: place)
            try put(button, clicks: clicks, modifiers: modifiers)
        case .wheel(let place, let dx, let dy, let modifiers):
            try put("wheel", at: place)
            try out.encode(dx, forKey: .dx)
            try out.encode(dy, forKey: .dy)
            try out.encode(modifiers, forKey: .modifiers)
        case .fling(let place, let vx, let vy, let modifiers):
            try put("fling", at: place)
            try out.encode(vx, forKey: .vx)
            try out.encode(vy, forKey: .vy)
            try out.encode(modifiers, forKey: .modifiers)
        case .key(let chord):
            try out.encode("key", forKey: .kind)
            try out.encode(chord, forKey: .chord)
        case .text(let text):
            try out.encode("text", forKey: .kind)
            try out.encode(text, forKey: .text)
        case .correct(let erased, let text):
            try out.encode("correct", forKey: .kind)
            try out.encode(erased, forKey: .erased)
            try out.encode(text, forKey: .text)
        }
    }
}

/// The Mac's own limits: events in a message, characters (Unicode scalars) in a text, a scroll's points, a fling's speed.
public let macBatchLimit: Int = 64
public let macTextLimit: Int = 500
public let macWheelLimit: Double = 4000
public let macFlingLimit: Double = 20000

/// One message: `seq` grows with each of a hold, `at_ms` is the phone's own clock.
public struct MacControlBatch: Encodable, Sendable, Equatable {
    public let seq: Int
    public let atMs: Int
    public let events: [MacControlEvent]

    private enum CodingKeys: String, CodingKey {
        case seq, events
        case atMs = "at_ms"
    }
}

/// A press and its release at one place.
public func macClick(at place: PictureFraction, button: RemoteButton, clicks: Int, modifiers: [MacModifier]) -> [MacControlEvent] {
    [.down(place, button: button, clicks: clicks, modifiers: modifiers), .up(place, button: button, clicks: clicks, modifiers: modifiers)]
}

/// `text` in events the Mac takes, each at most `macTextLimit` scalars.
public func macTextEvents(_ text: String) -> [MacControlEvent] { textPieces(text).map(MacControlEvent.text) }

/// `text` cut between characters, never inside one, each piece at most `macTextLimit` scalars.
func textPieces(_ text: String) -> [String] {
    var pieces: [String] = []
    var piece: String = ""
    var length: Int = 0
    for character in text {
        let size: Int = character.unicodeScalars.count
        if length + size > macTextLimit, !piece.isEmpty {
            pieces.append(piece)
            piece = ""
            length = 0
        }
        // One character of more marks than a text holds is no writing of anybody's.
        guard size <= macTextLimit else { continue }
        piece.append(character)
        length += size
    }
    if !piece.isEmpty { pieces.append(piece) }
    return pieces
}

/// A key with its modifiers as the Mac names a chord ("shift+cmd+4").
public func macChord(_ key: String, modifiers: [MacModifier]) -> String {
    (MacModifier.allCases.filter(modifiers.contains).map(\.rawValue) + [key]).joined(separator: "+")
}

/// The key of a character typed while a modifier is down; `nil` for one the Mac's chords do not know (ç, an emoji).
public func macChordKey(of character: Character) -> String? {
    switch character {
    case " ": return "space"
    case "\n": return "return"
    case "\t": return "tab"
    default:
        let key: String = String(character).lowercased()
        guard key.count == 1, key.unicodeScalars.count == 1, "abcdefghijklmnopqrstuvwxyz0123456789=-][';\\,/.`".contains(key) else { return nil }
        return key
    }
}

// MARK: What the Mac says

/// Why something was not done (`RefusalReason` of `desktop/control_target.py`).
public enum MacRefusal: String, Sendable, Equatable, CaseIterable {
    case late
    case outOfScope = "out_of_scope"
    case systemPrompt = "system_prompt"
    case passwordManager = "password_manager"
    case dotWindow = "dot_window"
    case passwordPrompt = "password_prompt"
    case noKeyboard = "no_keyboard"
    case keyboardMoved = "keyboard_moved"
    /// A correction of words that did not go where the Mac's keyboard is now.
    case wordsElsewhere = "words_elsewhere"
    case noSuchKey = "no_such_key"
    case unread
    /// One this build has no name for.
    case other
}

/// Why the hold is over (`EndReason` of `desktop/remote_hold.py`, and `replaced` of a later connection).
public enum MacControlEnd: String, Sendable, Equatable, CaseIterable {
    case drop
    case expiry
    case idle
    case revoke
    case settingOff = "setting_off"
    case unpair
    case locked
    case displayChanged = "display_changed"
    case physical
    case unwatched
    case replaced
    case other
}

public enum MacControlTold: Sendable, Equatable {
    /// The main display in points, the last message that was begun, and whether the Mac takes `correct` events.
    case ready(width: Double, height: Double, appliedSeq: Int, corrects: Bool)
    case notReady(reason: String)
    case done(seq: Int)
    case refused(MacRefusal)
    case ended(MacControlEnd)
}

private struct MacControlToldWire: Decodable {
    let kind: String
    let width: Double?
    let height: Double?
    let appliedSeq: Int?
    let seq: Int?
    let reason: String?
    let corrects: Bool?

    enum CodingKeys: String, CodingKey {
        case kind, width, height, seq, reason, corrects
        case appliedSeq = "applied_seq"
    }
}

/// What a message of the Mac says; `nil` for one that this build does not know.
public func macControlTold(_ message: String) -> MacControlTold? {
    guard let wire: MacControlToldWire = try? JSONDecoder().decode(MacControlToldWire.self, from: Data(message.utf8)) else { return nil }
    switch wire.kind {
    case "ready":
        guard let width = wire.width, let height = wire.height, width > 0, height > 0, let applied = wire.appliedSeq else { return nil }
        return .ready(width: width, height: height, appliedSeq: applied, corrects: wire.corrects == true)
    case "not_ready": return .notReady(reason: wire.reason ?? "")
    case "done": return wire.seq.map(MacControlTold.done)
    case "refused": return .refused(wire.reason.flatMap(MacRefusal.init) ?? .other)
    case "ended": return .ended(wire.reason.flatMap(MacControlEnd.init) ?? .other)
    default: return nil
    }
}

// MARK: Messages on their way

/// What waits to be sent and what the Mac has not answered yet. Only `window` messages are on their way at once: on a
/// slow link the rest wait here, where moves and scrolls become one, and not in the network, where they would come as an
/// old path long after the finger.
public struct MacControlQueue: Sendable, Equatable {
    public static let window: Int = 12
    public let waiting: [MacControlEvent]
    /// The number of the last message sent, and of the last the Mac says is done.
    public let sent: Int
    public let done: Int
    /// How much text each message on its way holds: the Mac types it a character at a time and answers after the last.
    private let typed: [Int: Int]
    /// Whether typing waits for a press: the Mac refused words since the last one, so its keyboard is not where the owner
    /// thinks (item 4210). What is typed behind the press goes after it, and a Mac that refuses the press refuses it too.
    public let typingBlocked: Bool

    public init() {
        self.init(waiting: [], sent: 0, done: 0, typed: [:], typingBlocked: false)
    }

    private init(waiting: [MacControlEvent], sent: Int, done: Int, typed: [Int: Int], typingBlocked: Bool) {
        self.waiting = waiting
        self.sent = sent
        self.done = done
        self.typed = typed
        self.typingBlocked = typingBlocked
    }

    public var unanswered: Int { sent - done }

    /// How long the Mac may take to answer, in milliseconds, before the link counts as gone.
    public var patienceMs: Int { 4000 + typed.values.reduce(0, +) * 15 }

    public func adding(_ events: [MacControlEvent]) -> MacControlQueue {
        var all: [MacControlEvent] = waiting
        var blocked: Bool = typingBlocked
        for event in events {
            if event.isPointerPress { blocked = false }
            if blocked && event.isKeyboard { continue }
            if let last = all.last, let one = macMerged(last, event) {
                all[all.count - 1] = one
            } else {
                all.append(event)
            }
        }
        return MacControlQueue(waiting: all, sent: sent, done: done, typed: typed, typingBlocked: blocked)
    }

    /// After the Mac refused words: what waits to be typed is let go, with the presses from before the refusal; a release
    /// and a move still go, and so does the count of what was sent.
    public func hearing(refusal: MacRefusal) -> MacControlQueue {
        guard [.keyboardMoved, .wordsElsewhere, .noKeyboard].contains(refusal) else { return self }
        return MacControlQueue(
            waiting: waiting.filter { !$0.isKeyboard && !$0.isPointerPress }, sent: sent, done: done, typed: typed, typingBlocked: true)
    }

    /// The next message at `atMs`, and the queue after it; `nil` while nothing waits or too much is on its way.
    public func next(atMs: Int) -> (batch: MacControlBatch, queue: MacControlQueue)? {
        guard !waiting.isEmpty, unanswered < Self.window else { return nil }
        let events: [MacControlEvent] = Array(waiting.prefix(macBatchLimit))
        let text: Int = events.reduce(0) { typed, event in
            switch event {
            case .text(let piece): typed + piece.unicodeScalars.count
            case .correct(let erased, let piece): typed + erased + piece.unicodeScalars.count
            default: typed
            }
        }
        return (
            MacControlBatch(seq: sent + 1, atMs: atMs, events: events),
            MacControlQueue(
                waiting: Array(waiting.dropFirst(events.count)), sent: sent + 1, done: done,
                typed: text > 0 ? typed.merging([sent + 1: text]) { $1 } : typed, typingBlocked: typingBlocked)
        )
    }

    /// A message of no events, which says that the phone is there and asks whether the Mac is.
    public func pulse(atMs: Int) -> (batch: MacControlBatch, queue: MacControlQueue) {
        (
            MacControlBatch(seq: sent + 1, atMs: atMs, events: []),
            MacControlQueue(waiting: waiting, sent: sent + 1, done: done, typed: typed, typingBlocked: typingBlocked)
        )
    }

    public func hearing(done seq: Int) -> MacControlQueue {
        MacControlQueue(
            waiting: waiting, sent: sent, done: min(max(done, seq), sent), typed: typed.filter { $0.key > seq }, typingBlocked: typingBlocked)
    }

    /// A new connection: nothing of before is sent again, as the screen has changed since, and the count goes on.
    public func reconnected(appliedSeq: Int) -> MacControlQueue {
        let last: Int = max(sent, appliedSeq)
        return MacControlQueue(waiting: [], sent: last, done: last, typed: [:], typingBlocked: typingBlocked)
    }
}

/// One event that does what both do, or `nil` when both are needed: only the last of moves in a row matters, and scrolls
/// in a row add up.
func macMerged(_ last: MacControlEvent, _ event: MacControlEvent) -> MacControlEvent? {
    switch (last, event) {
    case (.move, .move):
        return event
    case (.wheel(_, let dx, let dy, let modifiers), .wheel(let place, let moreX, let moreY, let same))
    where modifiers == same && abs(dx + moreX) <= macWheelLimit && abs(dy + moreY) <= macWheelLimit:
        return .wheel(place, dx: dx + moreX, dy: dy + moreY, modifiers: same)
    default:
        return nil
    }
}

// MARK: From a finger to the Mac

/// Where a finger that moved by `dx`, `dy` points in `seconds` puts the pointer: a slow finger moves it finely and a
/// quick one across the display, as a trackpad does. `width` and `height` are the display's points.
public func macPointer(
    _ from: PictureFraction, dx: Double, dy: Double, seconds: Double, width: Double, height: Double
) -> PictureFraction {
    guard width > 0, height > 0 else { return from }
    let gain: Double = macPointerGain(speed: hypot(dx, dy) / max(seconds, 0.004))
    return PictureFraction(
        x: min(1, max(0, from.x + dx * gain / width)),
        y: min(1, max(0, from.y + dy * gain / height)))
}

/// How many of the Mac's points one point of the finger is, at `speed` points a second.
public func macPointerGain(speed: Double) -> Double {
    let (slow, quick): (Double, Double) = (30, 900)
    let along: Double = min(1, max(0, (speed - slow) / (quick - slow)))
    return 0.9 + (4.6 - 0.9) * along * (2 - along)
}

/// How far the Mac scrolls for a finger's `points` on the trackpad.
public let macPadScrollGain: Double = 2.6
/// A finger that leaves slower than this, in the Mac's points a second, leaves the page where it is.
public let macFlingFrom: Double = 120

/// The scroll of `dx`, `dy` points of a finger, each `scale` of the Mac's points.
public func macWheel(at place: PictureFraction, dx: Double, dy: Double, scale: Double, modifiers: [MacModifier]) -> MacControlEvent {
    func clamp(_ value: Double) -> Double { min(macWheelLimit, max(-macWheelLimit, value * scale)) }
    return .wheel(place, dx: clamp(dx), dy: clamp(dy), modifiers: modifiers)
}

/// The run-out of a scroll whose finger left at `vx`, `vy` points a second; `nil` when it left at rest.
public func macFling(at place: PictureFraction, vx: Double, vy: Double, scale: Double, modifiers: [MacModifier]) -> MacControlEvent? {
    func clamp(_ value: Double) -> Double { min(macFlingLimit, max(-macFlingLimit, value * scale)) }
    guard hypot(vx, vy) * scale >= macFlingFrom else { return nil }
    return .fling(place, vx: clamp(vx), vy: clamp(vy), modifiers: modifiers)
}

/// A modifier of the phone's row of keys: down for the next key or click, or until it is tapped again.
public enum MacLatch: Sendable, Equatable {
    case off
    case once
    case locked

    /// After a tap `sinceLast` seconds after the one before: a second quick one keeps it down, as Shift on the phone.
    public func tapped(sinceLast: Double) -> MacLatch {
        switch self {
        case .off: .once
        case .once: sinceLast < 0.4 ? .locked : .off
        case .locked: .off
        }
    }

    public var used: MacLatch { self == .once ? .off : self }
}

/// The modifiers of the row of keys as they are latched now.
public struct KeyLatches: Equatable, Sendable {
    private let latched: [MacModifier: MacLatch]
    private let tappedAtMs: [MacModifier: Int]

    public init() {
        self.init(latched: [:], tappedAtMs: [:])
    }

    private init(latched: [MacModifier: MacLatch], tappedAtMs: [MacModifier: Int]) {
        self.latched = latched
        self.tappedAtMs = tappedAtMs
    }

    public func latch(_ modifier: MacModifier) -> MacLatch { latched[modifier, default: .off] }

    /// Those that are down, in the order macOS writes them.
    public var down: [MacModifier] { MacModifier.allCases.filter { latch($0) != .off } }

    /// After a tap on `modifier` at `atMs` of the phone's clock.
    public func tapped(_ modifier: MacModifier, atMs: Int) -> KeyLatches {
        let since: Double = Double(atMs - tappedAtMs[modifier, default: 0]) / 1000
        return KeyLatches(
            latched: latched.merging([modifier: latch(modifier).tapped(sinceLast: since)]) { $1 },
            tappedAtMs: tappedAtMs.merging([modifier: atMs]) { $1 })
    }

    /// After one key or click, which lets go of those tapped once.
    public var used: KeyLatches { KeyLatches(latched: latched.mapValues(\.used), tappedAtMs: tappedAtMs) }

    /// `text` typed key by key on the phone's keyboard, in the parts it goes out in, and what stays down after it: a
    /// modifier tapped once goes with the first character alone, a locked one with each. A whole text (dictated,
    /// composed, pasted) does not come this way: it is written as it is (`FieldChange`).
    public func typing(_ text: String) -> (parts: [TypedPart], after: KeyLatches) {
        var latches: KeyLatches = self
        var parts: [TypedPart] = []
        var words: String = ""
        for character in text {
            let down: [MacModifier] = latches.down
            if down.isEmpty {
                words.append(character)
            } else if down == [.shift] {
                words.append(character.uppercased())
            } else {
                if !words.isEmpty { parts.append(.text(words)) }
                words = ""
                parts.append(.chord(character, down))
            }
            latches = latches.used
        }
        if !words.isEmpty { parts.append(.text(words)) }
        return (parts, latches)
    }
}

/// A part of a text typed with modifiers down: plain text, or one character as a chord.
public enum TypedPart: Equatable, Sendable {
    case text(String)
    case chord(Character, [MacModifier])
}

/// What a phone signs for the Mac: first that it may ask for it, then the hold itself.
public func macEnableMessage(phone: String, nonce: String, expiresAt: Int) -> Data {
    Data("dot-desktop-enable:v1:\(phone):\(nonce):\(expiresAt)".utf8)
}

public func macHoldMessage(phone: String, hold: String, nonce: String, expiresAt: Int, scopeHash: String) -> Data {
    Data("dot-desktop-hold:v1:\(phone):\(hold):\(nonce):\(expiresAt):\(scopeHash)".utf8)
}
