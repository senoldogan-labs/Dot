import DotEngine
import Foundation
import Observation

enum WorkspaceMascotPlacement: Hashable {
    case sidebar, emptyChat, activeChat

    static func place(sidebarOpen: Bool, destination: Destination, showsMascot: Bool) -> Self? {
        guard showsMascot else { return nil }
        if sidebarOpen { return .sidebar }
        switch destination {
        case .compose: return .emptyChat
        case .pending, .thread: return .activeChat
        case .activity, .routines, .agents: return nil
        }
    }
}

/// The mascot announces "Offline" only when the device has no link to the Mac; handshake progress and refused keys
/// do not.
func workspaceMascotIsOffline(_ transport: Transport) -> Bool {
    switch transport {
    case .offline: true
    case .connecting, .up, .reconnecting, .keyRefused, .daemonTooOld, .notYourDot: false
    }
}

/// The shared coordinate space is the AppKit window, in points with its origin at the bottom left.
enum WorkspaceMascotFrame: Hashable {
    case overlay
    case place(WorkspaceMascotPlacement)
}

struct WorkspaceMascotPose: Equatable {
    let place: WorkspaceMascotPlacement
    let center: CGPoint
}

@MainActor @Observable
final class WorkspaceMascotInput {
    var cue: WorkspaceMascotCue?

    private struct Sample: Equatable {
        let window: ObjectIdentifier
        let probe: UUID
        let rect: CGRect
    }
    private var frames: [WorkspaceMascotFrame: Sample] = [:]

    func report(_ rect: CGRect, frame: WorkspaceMascotFrame, window: ObjectIdentifier, probe: UUID) {
        let sample = Sample(window: window, probe: probe, rect: rect)
        if frames[frame] != sample { frames[frame] = sample }
    }

    func retire(_ frame: WorkspaceMascotFrame, probe: UUID) {
        if frames[frame]?.probe == probe { frames.removeValue(forKey: frame) }
    }

    func pose(for place: WorkspaceMascotPlacement?) -> WorkspaceMascotPose? {
        guard let place, let target = frames[.place(place)], let overlay = frames[.overlay],
              target.window == overlay.window, !target.rect.isEmpty, !overlay.rect.isEmpty
        else { return nil }
        return WorkspaceMascotPose(
            place: place,
            center: CGPoint(x: target.rect.midX - overlay.rect.minX, y: overlay.rect.maxY - target.rect.midY))
    }
}

struct WorkspaceMascotCue: Equatable, Sendable {
    let threadID: String
    let live: Bool
    let runID: String
    let status: String
    let endReason: String?
    let interactiveWork: WorkNow?
    let scheduledWork: WorkNow?
    let hasScheduledRun: Bool
    let approval: Bool
    let voice: Bool
    let written: Int
    let memoryAction: String?
    let reachedGoal: Bool
}

func workspaceMascotCue(_ chat: ChatProjection, run: RunRecord, work: WorkNow?, entries: [DockEntry]) -> WorkspaceMascotCue {
    let events = chat.runs[run.id]?.events.suffix(64) ?? []
    let memoryAction: String?
    if case .tool(let step)? = work, step.tool == "memory" {
        memoryAction = events.last { $0.kind == "tool_call" && $0.data["tool"]?.string == "memory" }?.data["args"]?["action"]?.string
    } else {
        memoryAction = nil
    }
    let goalCalls = Set(events.compactMap { event in
        event.kind == "tool_call" && event.data["tool"]?.string == "objective_update" && event.data["args"]?["status"]?.string == "done"
            ? event.data["call_id"]?.string : nil
    })
    let reachedGoal = !goalCalls.isEmpty && events.contains {
        $0.kind == "tool_result" && $0.data["ok"]?.bool == true && ($0.data["call_id"]?.string).map(goalCalls.contains) == true
    }
    let scheduled = run.isActive && run.source == "schedule"
    return WorkspaceMascotCue(
        threadID: chat.threadId, live: chat.freshness == .live, runID: run.id, status: run.status, endReason: run.endReason,
        interactiveWork: scheduled ? nil : work, scheduledWork: scheduled ? work : nil, hasScheduledRun: scheduled,
        approval: entries.contains { $0.ask.kind == .approval && $0.phase.answerable },
        voice: chat.heard[run.id]?.settled == false, written: chat.writing[run.id]?.prefix(41).count ?? 0,
        memoryAction: memoryAction, reachedGoal: reachedGoal)
}

struct WorkspaceMascotPlayback {
    private var previous: WorkspaceMascotCue?
    private(set) var reactions = MascotReactions()

    mutating func observe(_ cue: WorkspaceMascotCue?) {
        guard let cue else {
            if previous != nil { leaveThread() }
            return
        }
        if previous?.threadID != cue.threadID { leaveThread() }
        guard cue.live else { return }
        guard let old = previous else {
            previous = cue
            return
        }
        if old.runID != cue.runID || old.status != cue.status || old.endReason != cue.endReason {
            reactions.observeRunEnd(status: cue.status, endReason: cue.endReason, runID: cue.runID)
        }
        if let action = cue.memoryAction { reactions.observeToolCall(tool: "memory", action: action, runID: cue.runID) }
        if cue.reachedGoal && (old.runID != cue.runID || !old.reachedGoal) { reactions.goalAchieved(runID: cue.runID) }
        previous = cue
    }

    mutating func shown(_ playID: String) { reactions.clipShown(playID) }
    mutating func ended(_ playID: String) { reactions.clipEnded(playID) }

    private mutating func leaveThread() {
        while let reaction = reactions.next { reactions.clipEnded(reaction.id) }
        previous = nil
    }
}
