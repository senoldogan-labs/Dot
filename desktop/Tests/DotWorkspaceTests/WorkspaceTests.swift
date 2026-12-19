import DotEngine
import Foundation
import Testing
@testable import DotWorkspace

@Test func approvalTargetsExposeInvisibleControls() {
    #expect(reviewText("one\u{202E}two\u{200B}") == "one<U+202E>two<U+200B>")
}

private enum SmokeFailure: Error {
    case timedOut(String)
    case notFixture
}

@MainActor private func until(_ event: String, _ ready: () -> Bool) async throws {
    let end = ContinuousClock.now.advanced(by: .seconds(20))
    while !ready() {
        guard ContinuousClock.now < end else { throw SmokeFailure.timedOut(event) }
        try await Task.sleep(for: .milliseconds(50))
    }
}

/// Run by desktop/test-workspace.sh against the local scripted model and a throwaway database.
@Test(.enabled(if: ProcessInfo.processInfo.environment["DOT_WORKSPACE_FIXTURE"] != nil))
@MainActor func desktopRoundTrip() async throws {
    let environment = ProcessInfo.processInfo.environment
    let origin = try #require(environment["DOT_WORKSPACE_FIXTURE"])
    let home = URL(filePath: try #require(environment["DOT_HOME"]), directoryHint: .isDirectory)
    let config = try String(contentsOf: home.appending(path: "config.toml"), encoding: .utf8)
    guard config.hasPrefix("# A throwaway home of ios/Next/scripts/e2e_daemon.py"),
          config.contains("main = \"ollama:scripted\"") else { throw SmokeFailure.notFixture }
    let engine = try await Connection(origin: origin, home: home).engine()
    let workspace = Workspace(engine: engine) { _ in Issue.record("Unexpected navigation") }
    let listener = Task { await workspace.listen() }
    defer { listener.cancel() }
    try await until("live sidebar") { workspace.transport == .up && !workspace.rows.isEmpty }
    let all = ChatGroups(rows: workspace.rows, query: "")
    #expect(!all.searching)
    #expect(ChatGroups(rows: workspace.rows, query: "  \n") == all)
    #expect(all.waiting.count + all.pinned.count + all.recent.count == workspace.rows.count)
    #expect(try await !engine.api.agents().isEmpty)
    #expect(try await !engine.api.teams().isEmpty)
    #expect(try await !engine.api.schedules().isEmpty)
    #expect(try await !engine.api.activity().isEmpty)
    let first = workspace.draft(for: .compose(.dot))
    first.text = "question: choose a day"
    await workspace.send(first, to: .compose(.dot), steering: nil)
    try await until("new chat receipt") { workspace.destination.thread != nil }
    let id = try #require(workspace.destination.thread)
    let chat = Conversation()
    let reading = Task { await watchChat(id, engine: engine, mode: .showAll, target: chat) }
    defer { reading.cancel() }
    try await until("live question") { chat.live && !chat.entries.isEmpty }
    let question = try #require(chat.entries.first?.ask)
    #expect(canRespondHere(question))
    #expect(question.kind == .question)
    #expect(question.options.first?.label == "Monday")
    await workspace.perform(.decision(approval: question.id, run: question.runId, thread: id,
                                      approve: true, note: "Monday", remember: false))
    try await until("recorded answer") {
        chat.entries.isEmpty && chatPhase(of: chat.view) == .done && chat.items.contains { item in
            guard case .decision(let recorded) = item else { return false }
            return recorded.approvalId == question.id && recorded.status == "approved" && recorded.note == "Monday"
        }
    }
    let next = workspace.draft(for: .thread(id))
    next.text = "A second message"
    let note = home.appending(path: "note.txt")
    try "Local fixture".write(to: note, atomically: true, encoding: .utf8)
    next.files = [note]
    await workspace.send(next, to: .thread(id), steering: nil)
    try await until("follow-up with attachment") {
        chat.latest?.goal.contains("A second message") == true && chatPhase(of: chat.view) == .done
    }
    #expect(try String(contentsOf: note, encoding: .utf8) == "Local fixture")
    #expect(next.files.isEmpty && next.text.isEmpty)
    #expect(chat.items.contains { if case .owner(_, _, _, let files) = $0 { return files.contains { $0.name == "note.txt" } }; return false })
    await workspace.perform(.rename(thread: id, title: "Design review"))
    await workspace.perform(.pin(thread: id, pinned: true))
    try await until("pinned result") {
        ChatGroups(rows: workspace.rows, query: "design").pinned.first?.summary.id == id
    }
    reading.cancel()
    await reading.value
    #expect(await engine.store.chat(id) == nil)
    listener.cancel()
    await listener.value
}
