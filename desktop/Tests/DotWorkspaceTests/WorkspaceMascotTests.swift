import DotEngine
import Foundation
import Testing

@testable import DotLook
@testable import DotWorkspace

@Test func workspaceMascotUsesOneAnchorWithTheSidebarFirst() {
    let places: [Destination] = [.compose(.dot), .pending("draft"), .thread("thread"), .activity, .routines, .agents]
    for destination in places {
        #expect(WorkspaceMascotPlacement.place(sidebarOpen: true, destination: destination, showsMascot: true) == .sidebar)
    }
    #expect(WorkspaceMascotPlacement.place(sidebarOpen: false, destination: .compose(.dot), showsMascot: true) == .emptyChat)
    #expect(WorkspaceMascotPlacement.place(sidebarOpen: false, destination: .pending("draft"), showsMascot: true) == .activeChat)
    #expect(WorkspaceMascotPlacement.place(sidebarOpen: false, destination: .thread("thread"), showsMascot: true) == .activeChat)
    #expect(WorkspaceMascotPlacement.place(sidebarOpen: false, destination: .activity, showsMascot: true) == nil)
}

@Test func workspaceMascotClipsMatchTheEngine() {
    #expect(MascotClip.allCases.count == DotEngine.MascotState.allCases.count)
    for state in DotEngine.MascotState.allCases {
        let clip = workspaceMascotClip(state)
        #expect(clip.rawValue == state.rawValue)
        #expect(clip.loops == state.loops)
    }
}

private func cue(_ thread: String, _ run: String, _ status: String, live: Bool) -> WorkspaceMascotCue {
    WorkspaceMascotCue(
        threadID: thread, live: live, runID: run, status: status, endReason: nil, interactiveWork: nil,
        scheduledWork: nil, hasScheduledRun: false, approval: false, voice: false, written: 0,
        memoryAction: nil, reachedGoal: false)
}

@Test @MainActor func workspaceMascotUsesTheLiveWindowRectForTheSelectedPlace() {
    let input = WorkspaceMascotInput()
    let window = NSObject()
    let otherWindow = NSObject()
    let overlay = UUID()
    let oldSidebar = UUID()
    let sidebar = UUID()
    input.report(CGRect(x: 12, y: 25, width: 680, height: 500), frame: .overlay,
                 window: ObjectIdentifier(window), probe: overlay)
    input.report(CGRect(x: 12, y: 400, width: 100, height: 100), frame: .place(.sidebar),
                 window: ObjectIdentifier(otherWindow), probe: oldSidebar)
    #expect(input.pose(for: .sidebar) == nil)

    input.report(CGRect(x: 12, y: 400, width: 200, height: 100), frame: .place(.sidebar),
                 window: ObjectIdentifier(window), probe: sidebar)
    input.retire(.place(.sidebar), probe: oldSidebar)
    #expect(input.pose(for: .sidebar)?.center == CGPoint(x: 100, y: 75))
    input.report(CGRect(x: 12, y: 400, width: 240, height: 100), frame: .place(.sidebar),
                 window: ObjectIdentifier(window), probe: sidebar)
    #expect(input.pose(for: .sidebar)?.center == CGPoint(x: 120, y: 75))
    #expect(input.pose(for: .activeChat) == nil)
    #expect(input.pose(for: nil) == nil)

    input.retire(.place(.sidebar), probe: sidebar)
    #expect(input.pose(for: .sidebar) == nil)
}

@Test func workspaceMascotDoesNotReplayHistoryOrCarryAClipToAnotherChat() throws {
    var playback = WorkspaceMascotPlayback()
    playback.observe(cue("first", "old", "done", live: true))
    #expect(playback.reactions.next == nil)
    playback.observe(cue("first", "new", "running", live: true))
    playback.observe(cue("first", "new", "done", live: true))
    let clip = try #require(playback.reactions.next)
    #expect(clip.id == "new/completed")
    playback.shown(clip.id)
    playback.observe(cue("second", "history", "done", live: false))
    #expect(playback.reactions.next == nil)
    playback.ended(clip.id)
    playback.observe(cue("second", "history", "done", live: true))
    playback.observe(cue("first", "new", "done", live: true))
    #expect(playback.reactions.next == nil)
}

@Test func workspaceMascotAccessibilityReadsTheShownStateInDotsLanguage() throws {
    let resources = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("Resources", isDirectory: true)
    let bundle = try #require(Bundle(url: resources))
    let english = Locale(identifier: "en")
    let turkish = Locale(identifier: "tr")
    #expect(workspaceMascotAccessibilityValue(.searching, in: english, bundle: bundle) == "Searching")
    #expect(workspaceMascotAccessibilityValue(.completed, in: english, bundle: bundle) == "Task completed")
    #expect(workspaceMascotAccessibilityValue(.searching, in: turkish, bundle: bundle) == "Araştırıyor")
    #expect(workspaceMascotAccessibilityValue(.completed, in: turkish, bundle: bundle) == "Görev tamamlandı")
    for state in MascotState.allCases {
        let translated = workspaceMascotAccessibilityValue(state, in: turkish, bundle: bundle)
        #expect(translated != state.accessibilityLabelKey)
        #expect(translated != workspaceMascotAccessibilityValue(state, in: english, bundle: bundle))
    }
}

@Test func workspaceMascotHidesEveryPlacementWhenTurnedOff() {
    for sidebarOpen in [false, true] {
        for destination: Destination in [.compose(.dot), .pending("draft"), .thread("thread"), .activity, .routines, .agents] {
            #expect(WorkspaceMascotPlacement.place(
                sidebarOpen: sidebarOpen, destination: destination, showsMascot: false) == nil)
        }
    }
}

@Test func workspaceMascotDoesNotSayOfflineWhileConnecting() {
    for transport: Transport in [.connecting, .reconnecting(attempt: 1), .up] {
        #expect(!workspaceMascotIsOffline(transport))
    }
    #expect(workspaceMascotIsOffline(.offline))
    #expect(!workspaceMascotIsOffline(.keyRefused))
    #expect(!workspaceMascotIsOffline(.daemonTooOld))
    #expect(!workspaceMascotIsOffline(.notYourDot))
}

private func mascotRun(source: String) -> RunRecord {
    RunRecord(id: "run", threadId: "thread", goal: "Task", mode: "task", model: "fixture", status: "running",
              createdAt: 1, finishedAt: nil, result: "", parentRunId: nil, source: source, effort: nil,
              inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
}

private func mascotChat(run: RunRecord, events: [EventRecord]) throws -> ChatProjection {
    let thread = try JSONDecoder().decode(ThreadRecord.self, from: Data(
        #"{"id":"thread","title":"Chat","source":"ui","created_at":1,"updated_at":1}"#.utf8))
    let queue = QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil)
    let view = ThreadView(
        revision: 1, thread: thread, summary: nil, runs: [run], older: false, newest: nil, newestEvents: [],
        newestEventsCut: false, queue: queue, asks: [], helpers: [], background: [], reactions: [], drafts: [])
    return ChatProjection.drawn(view: view, events: events, freshness: .live)
}

@Test func workspaceMascotCueUsesAnAnswerableApprovalAndScheduledWork() {
    let run = mascotRun(source: "schedule")
    let chat = ChatProjection(threadId: run.threadId)
    let approval = ApprovalRecord(
        id: "approval", runId: run.id, createdAt: 1, status: "pending", tool: "calendar",
        summary: "Change an event", severity: "medium", args: nil, note: nil, keptUntil: nil, decidedBy: nil)
    let entries = dockEntries(
        asks: [approval], chatRuns: [run.id], outbox: [], online: true, local: [:], shown: [], decided: [:],
        answeredHere: [])
    let cue = workspaceMascotCue(chat, run: run, work: .thinking, entries: entries)
    #expect(cue.approval)
    #expect(cue.hasScheduledRun)
    #expect(cue.interactiveWork == nil)
    #expect(cue.scheduledWork == .thinking)

    let ordinary = workspaceMascotCue(chat, run: mascotRun(source: "ui"), work: .thinking, entries: [])
    #expect(!ordinary.approval)
    #expect(!ordinary.hasScheduledRun)
    #expect(ordinary.interactiveWork == .thinking)
    #expect(ordinary.scheduledWork == nil)
}

@Test func workspaceMascotCueUsesMemoryActionAndOnlyASuccessfulGoalResult() throws {
    let run = mascotRun(source: "ui")
    let memory = EventRecord(id: 1, runId: run.id, ts: 1, kind: "tool_call", data: [
        "tool": .string("memory"), "args": .object(["action": .string("save")])])
    let goal = EventRecord(id: 2, runId: run.id, ts: 2, kind: "tool_call", data: [
        "tool": .string("objective_update"), "args": .object(["status": .string("done")]), "call_id": .string("goal")])
    let work = WorkNow.tool(HelperStep(tool: "memory", target: "", line: "", at: 1))
    let wrong = EventRecord(id: 3, runId: run.id, ts: 3, kind: "tool_result", data: [
        "call_id": .string("unrelated"), "ok": .bool(true)])
    let failed = EventRecord(id: 4, runId: run.id, ts: 4, kind: "tool_result", data: [
        "call_id": .string("goal"), "ok": .bool(false)])
    let success = EventRecord(id: 5, runId: run.id, ts: 5, kind: "tool_result", data: [
        "call_id": .string("goal"), "ok": .bool(true)])
    let pending = try mascotChat(run: run, events: [memory, goal, wrong, failed])
    let completed = try mascotChat(run: run, events: [memory, goal, success])
    let cue = workspaceMascotCue(pending, run: run, work: work, entries: [])
    #expect(cue.memoryAction == "save")
    #expect(!cue.reachedGoal)
    let finished = workspaceMascotCue(completed, run: run, work: .thinking, entries: [])
    #expect(finished.reachedGoal)
    #expect(finished.memoryAction == nil)
}

@Test func workspaceMascotCueUsesOnlyUnsettledVoiceForTheSelectedRun() {
    let run = mascotRun(source: "ui")
    let chat = ChatProjection(threadId: run.threadId)
    let heard = EventRecord(id: 0, runId: run.id, ts: 1, kind: "heard", data: ["text": .string("Hello")])
    let (speaking, _) = ChatReducer.frame(chat, .live(heard), connection: chat.marks.connection)
    #expect(workspaceMascotCue(speaking, run: run, work: nil, entries: []).voice)
    let settled = EventRecord(id: 0, runId: run.id, ts: 2, kind: "heard",
                              data: ["text": .string("Hello"), "final": .bool(true)])
    let (ready, _) = ChatReducer.frame(speaking, .live(settled), connection: speaking.marks.connection)
    #expect(!workspaceMascotCue(ready, run: run, work: nil, entries: []).voice)
}
