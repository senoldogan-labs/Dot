import DotEngine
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

@Test func workspaceMascotClipsMatchTheEngine() throws {
    #expect(MascotClip.allCases.count == DotEngine.MascotState.allCases.count)
    for state in DotEngine.MascotState.allCases {
        let clip = try #require(MascotClip(rawValue: state.rawValue))
        #expect(clip.loops == state.loops)
    }
}

private func cue(_ thread: String, _ run: String, _ status: String, live: Bool) -> WorkspaceMascotCue {
    WorkspaceMascotCue(
        threadID: thread, live: live, runID: run, status: status, endReason: nil, interactiveWork: nil,
        scheduledWork: nil, hasScheduledRun: false, approval: false, voice: false, written: 0,
        memoryAction: nil, reachedGoal: false)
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
