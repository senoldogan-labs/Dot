/// The identity of one clip, so that a late callback cannot consume a different run's reaction.
public struct MascotReaction: Hashable, Identifiable, Sendable {
    fileprivate enum Kind: Int, Hashable, Sendable {
        case blocked, goalAchieved, memorySaving, completed
    }

    public let runID: String
    fileprivate let kind: Kind
    public var id: String { "\(runID)/\(state.rawValue)" }

    public var state: MascotState {
        switch kind {
        case .blocked: .blocked
        case .goalAchieved: .goalAchieved
        case .memorySaving: .memorySaving
        case .completed: .completed
        }
    }
}

/// A value owned by a mascot session. Do not feed old history into a new session as new events.
public struct MascotReactions: Equatable, Sendable {
    static let retainedRunLimit = 128

    private var recentRuns: [String] = []
    private var pending: [MascotReaction] = []
    private var seen: Set<MascotReaction> = []
    private var ended: Set<String> = []
    private var displayedReaction: MascotReaction?

    public init() {}

    /// Highest priority, with earlier arrivals first among reactions of the same kind.
    public var next: MascotReaction? {
        pending.min { $0.kind.rawValue < $1.kind.rawValue }
    }

    /// Pass the stored end. A live blocked status and an owner wait are not completed work.
    public mutating func observeRunEnd(status: String, endReason: String?, runID: String) {
        guard endReason != ownerWait, status == "done" || status == "failed" || status == "cancelled",
            !ended.contains(runID)
        else { return }
        remember(runID)
        ended.insert(runID)
        switch shownStatus(status, endReason: endReason) {
        case "failed": enqueue(.blocked, runID: runID)
        case "done": enqueue(.completed, runID: runID)
        default: break
        }
    }

    /// Pass the actual call's action. The memory tool can also forget a note, which is not a save.
    public mutating func observeToolCall(tool: String, action: String?, runID: String) {
        guard bareMascotTool(tool) == "memory", action == "save" || action == "update" else { return }
        enqueue(.memorySaving, runID: runID)
    }

    public mutating func goalAchieved(runID: String) {
        enqueue(.goalAchieved, runID: runID)
    }

    /// Call when playback switches, not when a target is merely proposed. A reaction already shown and replaced
    /// should not start over later; a reaction that has never been shown still gets its turn.
    public mutating func clipShown(_ playID: String) {
        if let prior = displayedReaction, prior.id != playID { clipEnded(prior.id) }
        displayedReaction = pending.first { $0.id == playID }
    }

    /// Acknowledge the exact play identity, not the current winner or the entire queue.
    public mutating func clipEnded(_ playID: String) {
        pending.removeAll { $0.id == playID }
        if displayedReaction?.id == playID { displayedReaction = nil }
    }

    private mutating func enqueue(_ kind: MascotReaction.Kind, runID: String) {
        remember(runID)
        let reaction = MascotReaction(runID: runID, kind: kind)
        if seen.insert(reaction).inserted { pending.append(reaction) }
    }

    private mutating func remember(_ runID: String) {
        guard !recentRuns.contains(runID) else { return }
        recentRuns.append(runID)
        if recentRuns.count > Self.retainedRunLimit {
            let oldest = recentRuns.removeFirst()
            ended.remove(oldest)
            seen = seen.filter { $0.runID != oldest }
            pending.removeAll { $0.runID == oldest }
            if displayedReaction?.runID == oldest { displayedReaction = nil }
        }
    }
}
