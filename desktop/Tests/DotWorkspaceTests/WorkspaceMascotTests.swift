import DotEngine
import Foundation
import Testing

@testable import DotLook
@testable import DotWorkspace

@Test func workspaceMascotUsesOneAnchorWithTheSidebarFirst() {
    let places: [Destination] = [.compose(.dot), .pending("draft"), .thread("thread"), .activity, .routines, .agents]
    for destination in places {
        #expect(WorkspaceMascotPlacement.place(sidebarOpen: true, destination: destination) == .sidebar)
    }
    #expect(WorkspaceMascotPlacement.place(sidebarOpen: false, destination: .compose(.dot)) == .emptyChat)
    #expect(WorkspaceMascotPlacement.place(sidebarOpen: false, destination: .pending("draft")) == .activeChat)
    #expect(WorkspaceMascotPlacement.place(sidebarOpen: false, destination: .thread("thread")) == .activeChat)
    #expect(WorkspaceMascotPlacement.place(sidebarOpen: false, destination: .activity) == nil)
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
