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

/// How many characters of an answer the mascot takes for writing.
let mascotWritesPast: Int = 40

/// A question or a request to step away is not necessarily a risky approval. Only the approval signal says it is.
public func mascotState(for signal: MascotSignal) -> MascotState {
    if !signal.isConnected { return .sleeping }
    if signal.isVoiceActive { return .voiceLive }
    if signal.hasPendingApproval { return .askRisky }
    if let reaction = signal.reaction { return reaction.state }

    let work = signal.interactiveWork ?? signal.scheduledWork
    guard work != nil || signal.hasScheduledRun else { return .idle }
    if case .tool(let step)? = work, let state = mascotToolState(step.tool) { return state }
    if signal.streamedCharacters > mascotWritesPast { return .writing }
    return signal.interactiveWork == nil ? .scheduleRun : .thinking
}

/// A state alone cannot distinguish consecutive clips for different runs.
public func mascotPlayID(state: MascotState, reaction: MascotReaction?) -> String {
    if let reaction, reaction.state == state { return reaction.id }
    return state.rawValue
}

private func mascotToolState(_ name: String) -> MascotState? {
    let tool = bareMascotTool(name)
    if tool.hasPrefix("desktop_") { return .desktopAct }
    if tool.hasPrefix("create_") || tool.hasPrefix("generate_") { return .creating }
    if tool.hasPrefix("draft_") { return .writing }
    switch tool {
    case "browser_console", "browser_extract", "browser_find", "browser_links",
        "browser_logins", "browser_read_text", "browser_requests", "browser_screenshot", "browser_snapshot",
        "browser_wait_text", "find_files", "list_dir", "memory_search", "read_file", "safari_read", "search_files",
        "web_fetch", "web_search":
        return .searching
    case "safari_act", "safari_open": return .browserUse
    case "write_file": return .creating
    case "edit_file", "mail_draft", "send_to_chat", "write_notes": return .writing
    default: return tool.hasPrefix("browser_") ? .browserUse : nil
    }
}

func bareMascotTool(_ name: String) -> String {
    guard name.hasPrefix("mcp__"), let separator = name.range(of: "__", options: .backwards),
        separator.lowerBound > name.index(name.startIndex, offsetBy: 5)
    else { return name }
    return String(name[separator.upperBound...])
}
