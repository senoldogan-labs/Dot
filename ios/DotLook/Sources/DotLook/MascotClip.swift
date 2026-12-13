import Foundation

/// The mascot's clips the owner chose: one 720×720 HEVC clip with alpha, 24 fps, 8 s, per state, and one still drawn
/// until a clip's first frame. The names are file names only; nothing sends them over the wire.
public enum MascotClip: String, CaseIterable, Sendable {
    case idle, thinking, searching, writing, creating, sleeping, completed, blocked
    case browserUse = "browser_use"
    case desktopAct = "desktop_act"
    case voiceLive = "voice_live"
    case askRisky = "ask_risky"
    case scheduleRun = "schedule_run"
    case memorySaving = "memory_saving"
    case goalAchieved = "goal_achieved"

    /// The clip's path inside DotLook's bundle.
    public var relativePath: String { "Mascot/\(rawValue).mov" }

    /// The still's path inside DotLook's bundle.
    public static let stillPath = "Mascot/still.png"

    /// Whether the clip loops; the four reactions play once and hand back to the underlying state.
    var loops: Bool {
        switch self {
        case .memorySaving, .completed, .goalAchieved, .blocked: false
        default: true
        }
    }
}
