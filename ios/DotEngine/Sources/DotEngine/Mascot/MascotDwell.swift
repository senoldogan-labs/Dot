import Foundation

/// A one-deadline anti-flicker rule. The view owns when to wake, not the engine.
public enum MascotDwell {
    public enum Decision: Equatable, Sendable {
        /// Show this state; an unchanged play identity is a no-op and keeps its playback time.
        case show(MascotState)
        case holdUntil(Date)
    }

    public static let minimum: TimeInterval = 1.2

    private static let preempting: Set<MascotState> = [.sleeping, .askRisky, .voiceLive, .blocked, .goalAchieved, .completed]

    public static func next(
        displayedPlayID: String, shownSince: Date, target: MascotState, targetPlayID: String, now: Date
    ) -> Decision {
        if displayedPlayID == targetPlayID || preempting.contains(target) { return .show(target) }
        let deadline = shownSince.addingTimeInterval(minimum)
        return now >= deadline ? .show(target) : .holdUntil(deadline)
    }
}
