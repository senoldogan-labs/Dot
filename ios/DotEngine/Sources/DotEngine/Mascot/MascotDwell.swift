import Foundation

/// A one-deadline anti-flicker rule. The view owns when to wake, not the engine.
public enum MascotDwell {
    public enum Decision: Equatable, Sendable {
        /// Show this state; the same state is a no-op and keeps its playback time.
        case show(MascotState)
        case holdUntil(Date)
    }

    public static let minimum: TimeInterval = 1.2

    private static let preempting: Set<MascotState> = [.askRisky, .voiceLive, .blocked, .goalAchieved, .completed]

    public static func next(displayed: MascotState, shownSince: Date, target: MascotState, now: Date) -> Decision {
        if displayed == target || preempting.contains(target) { return .show(target) }
        let deadline = shownSince.addingTimeInterval(minimum)
        return now >= deadline ? .show(target) : .holdUntil(deadline)
    }
}
