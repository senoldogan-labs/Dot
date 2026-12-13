/// The identity of one clip, so that a late callback cannot consume a different run's reaction.
public struct MascotReaction: Hashable, Sendable {
    fileprivate enum Kind: Int, Hashable, Sendable {
        case blocked, goalAchieved, memorySaving, completed
    }

    public let runID: String
    fileprivate let kind: Kind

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
    private var pending: [MascotReaction] = []
    private var seen: Set<MascotReaction> = []
    private var ended: Set<String> = []

    public init() {}

    /// Highest priority, with earlier arrivals first among reactions of the same kind.
    public var next: MascotReaction? {
        pending.min { $0.kind.rawValue < $1.kind.rawValue }
    }

    /// Pass the stored end, not the status shown by the chat. A live blocked status may just be a question.
    public mutating func observeRunEnd(status: String, endReason: String?, runID: String) {
        guard status == "done" || status == "failed" || status == "cancelled",
            ended.insert(runID).inserted
        else { return }
        if status == "failed" {
            enqueue(.blocked, runID: runID)
        } else if status == "done", endReason != ownerWait {
            enqueue(.completed, runID: runID)
        }
    }

    public mutating func observeWork(_ work: WorkNow, runID: String) {
        if case .tool(let step) = work, mascotToolState(step.tool) == .memorySaving {
            memorySaveStarted(runID: runID)
        }
    }

    /// Also used when a tool with both read and write actions starts a save.
    public mutating func memorySaveStarted(runID: String) {
        enqueue(.memorySaving, runID: runID)
    }

    public mutating func goalAchieved(runID: String) {
        enqueue(.goalAchieved, runID: runID)
    }

    /// Acknowledge the reaction that reached its end, not the current winner or the entire queue.
    public mutating func clipEnded(_ reaction: MascotReaction) {
        pending.removeAll { $0 == reaction }
    }

    private mutating func enqueue(_ kind: MascotReaction.Kind, runID: String) {
        let reaction = MascotReaction(runID: runID, kind: kind)
        if seen.insert(reaction).inserted { pending.append(reaction) }
    }
}
