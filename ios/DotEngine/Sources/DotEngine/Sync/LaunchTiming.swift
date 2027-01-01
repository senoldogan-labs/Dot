import Foundation

// How long the app took to start from nothing on this phone (item 4482), as its owner waited for it. Pure: the caller
// gives the times, a monotonic clock's in seconds.

/// One start from nothing, until the first rows the owner can read. A chat's id stays on the phone: what goes to the Mac
/// are the numbers alone.
public struct LaunchTiming: Sendable, Equatable {
    /// What a start opens by itself.
    public enum Place: Sendable, Equatable {
        case chat(String)
        case list
    }

    /// An app started for the screen is asked for it at once; one that waits longer was started for a push or a live card,
    /// and when the owner tapped later is not known.
    static let atOnce: Double = 1
    /// iOS ends an app that has drawn nothing after this long, so an older process was not started by the tap.
    static let longest: Double = 20
    /// Rows that come later are not the start's: the Mac was not there, and the owner has long left the chat or written in it. One
    /// who left it and came back sooner did wait that long until they could read it.
    static let waited: Double = 30

    public let began: Double
    /// iOS had started the process before the tap: the clock begins as it calls the app.
    public let prepared: Bool
    /// The system's own part: until it had loaded the app and called it; `nil` when that was done before the tap.
    public let loadMs: Int?
    public private(set) var frameMs: Int?
    public private(set) var chatMs: Int?
    public private(set) var listMs: Int?
    private var opens: Place?

    /// The start of a `process`, which iOS `called` and then asked onto the screen (`shown`); `saysPrepared` is iOS's own
    /// word on it. `nil` for an app that was started for something else.
    public init?(process: Double, called: Double, shown: Double, saysPrepared: Bool) {
        guard shown - called < Self.atOnce else { return nil }
        prepared = saysPrepared || called - process > Self.longest
        began = prepared ? called : process
        loadMs = prepared ? nil : Self.milliseconds(from: process, to: called)
    }

    public mutating func drewFrame(at now: Double) {
        if frameMs == nil { frameMs = Self.milliseconds(from: began, to: now) }
    }

    /// The app opens `place` by itself: only its rows are the start's, not those of a chat the owner taps later; `nil` where a tap
    /// named another place.
    public mutating func opens(_ place: Place?) { opens = place }

    /// Whether the first rows of `place` are still to come.
    public func waits(for place: Place) -> Bool { opens == place && chatMs == nil && listMs == nil }

    public mutating func drewRows(of place: Place, at now: Double) {
        guard waits(for: place) else { return }
        guard now - began <= Self.waited else {
            opens = nil
            return
        }
        let ms: Int = Self.milliseconds(from: began, to: now)
        switch place {
        case .chat: chatMs = ms
        case .list: listMs = ms
        }
    }

    /// The start as a report of its own, told at `now`, which is `wall` in Unix seconds; `nil` for one that drew nothing.
    public func report(now: Double, wall: Double, appVersion: String, osVersion: String) -> PhoneReport? {
        guard let frameMs else { return nil }
        let beganAt: Double = wall - (now - began)
        var report: PhoneReport = PhoneReport(
            source: .app, beginsAt: beganAt, endsAt: beganAt + Double(chatMs ?? listMs ?? frameMs) / 1000, appVersion: appVersion, osVersion: osVersion)
        report.launchLoadMs = loadMs
        report.launchFrameMs = frameMs
        report.launchChatMs = chatMs
        report.launchListMs = listMs
        report.launchPrepared = prepared
        return report
    }

    private static func milliseconds(from: Double, to: Double) -> Int { max(0, Int(((to - from) * 1000).rounded())) }
}
