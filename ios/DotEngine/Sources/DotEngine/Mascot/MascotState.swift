import Foundation

/// The clip Dot can show. Raw values are asset keys, not daemon protocol or display words.
public enum MascotState: String, CaseIterable, Hashable, Sendable {
    case idle
    case thinking
    case searching
    case browserUse = "browser_use"
    case desktopAct = "desktop_act"
    case writing
    case creating
    case voiceLive = "voice_live"
    case askRisky = "ask_risky"
    case scheduleRun = "schedule_run"
    case sleeping
    case memorySaving = "memory_saving"
    case completed
    case goalAchieved = "goal_achieved"
    case blocked

    public var loops: Bool {
        switch self {
        case .memorySaving, .completed, .goalAchieved, .blocked: false
        default: true
        }
    }

    /// The view localizes this key for VoiceOver. It does not read it as a label verbatim.
    public var accessibilityLabelKey: String { "mascot.state.\(rawValue)" }
}

/// What the engine already knows. A reaction is a pending event, not something inferred anew on each paint.
public struct MascotSignal: Equatable, Sendable {
    public let isConnected: Bool
    public let isVoiceActive: Bool
    public let hasPendingApproval: Bool
    public let interactiveWork: WorkNow?
    public let hasScheduledRun: Bool
    public let scheduledWork: WorkNow?
    public let streamedCharacters: Int
    public let reaction: MascotReaction?

    public init(
        isConnected: Bool, isVoiceActive: Bool, hasPendingApproval: Bool, interactiveWork: WorkNow?,
        hasScheduledRun: Bool, scheduledWork: WorkNow?, streamedCharacters: Int, reaction: MascotReaction?
    ) {
        self.isConnected = isConnected
        self.isVoiceActive = isVoiceActive
        self.hasPendingApproval = hasPendingApproval
        self.interactiveWork = interactiveWork
        self.hasScheduledRun = hasScheduledRun
        self.scheduledWork = scheduledWork
        self.streamedCharacters = streamedCharacters
        self.reaction = reaction
    }
}

/// A question or a request to step away is not necessarily a risky approval. Only the approval signal says it is.
public func mascotState(for signal: MascotSignal) -> MascotState {
    if !signal.isConnected { return .sleeping }
    if signal.isVoiceActive { return .voiceLive }
    if signal.hasPendingApproval { return .askRisky }
    if let reaction = signal.reaction { return reaction.state }

    let work = signal.interactiveWork ?? signal.scheduledWork
    guard work != nil || signal.hasScheduledRun else { return .idle }
    if case .tool(let step)? = work, let state = mascotToolState(step.tool), state.loops { return state }
    if signal.streamedCharacters > 40 { return .writing }
    return signal.interactiveWork == nil ? .scheduleRun : .thinking
}

/// Named memory-writing tools return a one-shot. The caller records it once rather than painting it on every read.
func mascotToolState(_ name: String) -> MascotState? {
    let tool = bareMascotTool(name)
    if tool.hasPrefix("desktop_") { return .desktopAct }
    if tool.hasPrefix("create_") || tool.hasPrefix("generate_") { return .creating }
    if tool.hasPrefix("draft_") { return .writing }
    switch tool {
    case "browser_act", "browser_navigate", "browser_click", "browser_check", "browser_new_tab", "browser_back",
        "browser_scroll", "browser_switch_tab", "browser_close_tab", "browser_upload":
        return .browserUse
    case "web_search", "web_fetch", "web_extract", "browser_read", "browser_look", "browser_find", "browser_snapshot",
        "browser_read_text", "browser_extract", "read_file", "grep", "find", "memory_search":
        return .searching
    case "memory_edit", "memory_save", "memory_update", "soul_edit": return .memorySaving
    case "write_file": return .creating
    case "send_message", "edit_file": return .writing
    default: return nil
    }
}

private func bareMascotTool(_ name: String) -> String {
    guard name.hasPrefix("mcp__"), let separator = name.range(of: "__", options: .backwards),
        separator.lowerBound > name.index(name.startIndex, offsetBy: 5)
    else { return name }
    return String(name[separator.upperBound...])
}
