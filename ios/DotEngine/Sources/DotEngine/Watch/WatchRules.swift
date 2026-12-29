import Foundation

// The rules of watching from the phone (item 1838): what a run drives (its browser or the Mac's desktop), whether the
// owner holds it, what it is doing this moment for the picture's caption, a frame of the browser's cast, how smooth the
// picture is, and which quality of the Mac's screen to read. Pure.

// MARK: The browser's cast

/// One picture of a run's browser tab as Chrome painted it (`GET /api/runs/{id}/screencast`, event `frame`).
public struct CastFrame: Sendable, Equatable {
    public let url: String
    public let jpeg: Data

    public init(url: String, jpeg: Data) {
        self.url = url
        self.jpeg = jpeg
    }
}

private struct CastFrameWire: Decodable {
    let url: String
    let jpeg: String

    enum CodingKeys: String, CodingKey {
        case url
        case jpeg = "jpeg_b64"
    }
}

/// The frame a message of the cast carries; `nil` for a keep-alive or a message that is not a frame.
public func castFrame(of message: SSEMessage) -> CastFrame? {
    guard message.event == "frame", let wire: CastFrameWire = try? JSONDecoder().decode(CastFrameWire.self, from: Data(message.data.utf8)),
        let jpeg: Data = Data(base64Encoded: wire.jpeg)
    else { return nil }
    return CastFrame(url: wire.url, jpeg: jpeg)
}

/// What a batch of the cast's messages says of the tab.
public enum CastNews: Equatable, Sendable {
    /// Its newest picture.
    case frame(CastFrame)
    /// It has no page any more: its last tab closed (`cast_idle`).
    case noPage
    /// Nothing new: a page that stands still sends only keep-alives.
    case unchanged
}

/// The last word of `messages` wins: a picture after `cast_idle` is a new page, `cast_idle` after a picture leaves none.
/// Only the newest picture is decoded, so a slow phone shows the page as it is now.
public func castNews(of messages: [SSEMessage]) -> CastNews {
    for message in messages.reversed() {
        if message.event == "cast_idle" { return .noPage }
        if let frame: CastFrame = castFrame(of: message) { return .frame(frame) }
    }
    return .unchanged
}

/// Where Dot's pointer goes in the tab the cast shows (event `pointer`, item 4418), as shares of the page's width and
/// height, and whether it presses there. Chrome paints no pointer into its picture.
public struct CastPointer: Sendable, Equatable {
    public let x: Double
    public let y: Double
    public let click: Bool

    public init(x: Double, y: Double, click: Bool) {
        self.x = x
        self.y = y
        self.click = click
    }
}

private struct CastPointerWire: Decodable {
    let x: Double
    let y: Double
    let width: Double
    let height: Double
    let click: Bool
}

/// What a message of the cast says of the pointer: where it goes, or that the cast is on a tab it has not been in.
public enum CastPointerNews: Sendable, Equatable {
    case goes(CastPointer)
    case gone
}

/// What `messages` say of the pointer, in their order; a way off the page is left out.
public func castPointers(of messages: [SSEMessage]) -> [CastPointerNews] {
    messages.compactMap { message in
        if message.event == "pointer_gone" { return .gone }
        guard message.event == "pointer", let wire: CastPointerWire = try? JSONDecoder().decode(CastPointerWire.self, from: Data(message.data.utf8)),
            wire.width > 0, wire.height > 0, (0...wire.width).contains(wire.x), (0...wire.height).contains(wire.y)
        else { return nil }
        return .goes(CastPointer(x: wire.x / wire.width, y: wire.y / wire.height, click: wire.click))
    }
}

// MARK: What a run drives

/// Where a run acts that the phone can show live: its browser (the cast of its tab) or the Mac's desktop (the screen).
public enum RunSurface: String, Sendable, Equatable {
    case browser
    case desktop
}

/// The surface of the newest step of `events` that used one; `nil` while the run has used neither.
public func runSurface(_ events: [EventRecord]) -> RunSurface? {
    for event in events.reversed() where event.kind == "tool_call" {
        guard let tool: String = event.data["tool"]?.string else { continue }
        if tool.hasPrefix("browser_") { return .browser }
        if tool.hasPrefix("desktop_") { return .desktop }
    }
    return nil
}

/// A run of a chat the phone can show live (item 2288): the chat's own run or one of its helpers' (a sub-agent, a team's
/// bot), while it works and drives its browser or the Mac's desktop.
public struct LiveCandidate: Sendable, Equatable {
    public let run: String
    public let surface: RunSurface
    /// The helper's title, `nil` for the chat's own run.
    public let helper: String?

    public init(run: String, surface: RunSurface, helper: String?) {
        self.run = run
        self.surface = surface
        self.helper = helper
    }
}

/// The runs of a chat the phone can show live (item 2288), the chat's own run first, then its helpers at work, newest
/// first. A run counts by the newest step of its own that used a surface (`runSurface` of its `events`, when the chat
/// holds them), else, for a helper, by the step it is at now (`HelperView.step`), which the chat's view always carries.
public func liveCandidates(
    own: RunRecord?, ownEvents: [EventRecord], helpers: [HelperView], events: (String) -> [EventRecord]
) -> [LiveCandidate] {
    var found: [LiveCandidate] = []
    if let own, own.isActive, let surface: RunSurface = runSurface(ownEvents) {
        found.append(LiveCandidate(run: own.id, surface: surface, helper: nil))
    }
    let working: Set<String> = ["queued", "running", "blocked", "ending"]
    for helper in helpers.sorted(by: { $0.startedAt > $1.startedAt }) where working.contains(helper.status) {
        let surface: RunSurface? = runSurface(events(helper.runId)) ?? helper.step.flatMap { step in
            step.tool.hasPrefix("browser_") ? .browser : step.tool.hasPrefix("desktop_") ? .desktop : nil
        }
        if let surface { found.append(LiveCandidate(run: helper.runId, surface: surface, helper: helper.title)) }
    }
    return found
}

/// Whether the owner holds a run (takeover until handback), and whether the hold began on a screen (from the phone or
/// the page: input goes to the page) rather than on the Mac.
public enum RunHold: Sendable, Equatable {
    case free
    case held(onScreen: Bool)

    public var isHeld: Bool { self != .free }
}

/// The hold of a run by its newest `takeover` or `handback` event.
public func runHold(_ events: [EventRecord]) -> RunHold {
    guard let last: EventRecord = events.last(where: { $0.kind == "takeover" || $0.kind == "handback" }), last.kind == "takeover" else {
        return .free
    }
    return .held(onScreen: last.data["by"]?.string == "screen")
}

// MARK: What a run does now

/// What the run does to its page or the desktop this moment, for the picture's caption: the call itself, as the chat's
/// work log names it (its tool and target), so the live view and the chat say a call alike (item 1996).
public struct LiveAction: Sendable, Equatable {
    public let call: HelperStep

    public init(call: HelperStep) {
        self.call = call
    }
}

/// The newest call of `events` on a browser or the desktop that has no result yet, as an action; `nil` between steps.
public func liveAction(_ events: [EventRecord]) -> LiveAction? {
    guard !events.contains(where: { $0.kind == "run_finished" }) else { return nil }
    let answered: Set<String> = Set(events.filter { $0.kind == "tool_result" }.compactMap { $0.data["call_id"]?.string })
    for event in events.reversed() where event.kind == "tool_call" {
        guard let tool: String = event.data["tool"]?.string, tool.hasPrefix("browser_") || tool.hasPrefix("desktop_") else { continue }
        if let call: String = event.data["call_id"]?.string, answered.contains(call) { return nil }
        return helperStep(of: event).map(LiveAction.init(call:))
    }
    return nil
}

/// Whether a fresh picture belongs over the chat. The Mac's capture can keep sending even after a desktop call ends.
public func showsLiveMiniPlayer(surface: RunSurface, active: Bool, freshFrame: Bool, action: LiveAction?) -> Bool {
    guard active, freshFrame else { return false }
    return surface == .browser || action?.call.tool.hasPrefix("desktop_") == true
}

// MARK: Smoothness

/// How the picture comes: when the first frame came after the view opened, and the frames of the last two seconds.
public struct LiveFrameMeter: Sendable, Equatable {
    public private(set) var opened: Double
    public private(set) var firstFrame: Double?
    public private(set) var recent: [Double]
    public private(set) var frames: Int

    static let window: Double = 2

    public init(opened: Double) {
        self.opened = opened
        firstFrame = nil
        recent = []
        frames = 0
    }

    /// The meter with a frame seen at `now` (seconds).
    public func seeing(at now: Double) -> LiveFrameMeter {
        var next: LiveFrameMeter = self
        if next.firstFrame == nil { next.firstFrame = now }
        next.frames += 1
        next.recent = next.recent.filter { now - $0 < Self.window } + [now]
        return next
    }

    /// Milliseconds from opening to the first frame; `nil` before it.
    public var firstFrameMs: Int? { firstFrame.map { Int((($0 - opened) * 1000).rounded()) } }

    /// Frames a second over the last two seconds at `now`.
    public func fps(at now: Double) -> Double {
        let inWindow: [Double] = recent.filter { now - $0 < Self.window }
        return Double(inWindow.count) / Self.window
    }
}

// MARK: Quality of the Mac's screen

/// The quality the daemon sends the screen in (`?quality=`, item 1837).
public enum WatchQuality: String, Sendable, Equatable, CaseIterable {
    case hd
    case light
    /// The Mac's own pixels, for a picture zoomed past HD (item 4125): the phone asks for it, nobody chooses it.
    case sharp
}

/// The owner's choice in the viewer: Auto (the link decides) or one quality.
public enum WatchQualityChoice: String, Sendable, Equatable, CaseIterable {
    case auto
    case hd
    case light
}

/// How far behind the Mac the picture is: each frame's arrival less its capture time, against the smallest such
/// difference seen (the clocks differ, the smallest is the link's own delay), in seconds.
public struct LagMeter: Sendable, Equatable {
    public private(set) var base: Double?
    /// The frames in a row that came more than `behind` seconds late.
    public private(set) var lateInARow: Int

    /// A picture this late is behind: the daemon drops what waits once half a second is queued on its side, so more than
    /// that is the link's queue.
    public static let behind: Double = 1.0
    /// This many late frames in a row make the link too slow for the quality.
    public static let tooSlowAfter: Int = 12

    public init() {
        base = nil
        lateInARow = 0
    }

    /// The meter with a frame captured at `micros` seen at `arrival` seconds.
    public func seeing(micros: UInt64, arrival: Double) -> LagMeter {
        var next: LagMeter = self
        let offset: Double = arrival - Double(micros) / 1_000_000
        let base: Double = min(next.base ?? offset, offset)
        next.base = base
        next.lateInARow = offset - base > Self.behind ? next.lateInARow + 1 : 0
        return next
    }

    public var tooSlow: Bool { lateInARow >= Self.tooSlowAfter }
}

/// The quality to read: the owner's choice, or for Auto the light one on a link that costs or is constrained (cellular,
/// Low Data Mode) and after the picture fell behind in HD.
public func watchQuality(choice: WatchQualityChoice, costlyLink: Bool, fellBehindInHD: Bool) -> WatchQuality {
    switch choice {
    case .hd: .hd
    case .light: .light
    case .auto: costlyLink || fellBehindInHD ? .light : .hd
    }
}

/// The longest side of the daemon's `hd`, in pixels.
public let hdLongestSide: Double = 1920

/// The quality follows a picture's size once the size has asked for it this long, so a pinch passes by without one.
public let zoomSettles: Duration = .milliseconds(300)

/// The quality to read for a picture whose longest side is drawn at `shown` pixels of the phone's screen (item 4125),
/// while `reading` is read and `base` is what the choice and the link give. Only HD gives way to `sharp`: from more than
/// 1.15 of HD's pixels on, and back below HD's own; in between, what is read stays. `sharpOut`: the link fell behind in
/// `sharp`, or the Mac does not know it.
public func zoomedQuality(base: WatchQuality, reading: WatchQuality, shown: Double, sharpOut: Bool) -> WatchQuality {
    guard base == .hd, !sharpOut else { return base }
    if shown > hdLongestSide * 1.15 { return .sharp }
    return shown >= hdLongestSide && reading == .sharp ? .sharp : .hd
}
