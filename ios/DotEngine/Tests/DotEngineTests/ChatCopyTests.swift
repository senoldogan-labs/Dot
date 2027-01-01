import Foundation
import XCTest

@testable import DotEngine

/// Item 4305: a chat's copy on disk was rewritten whole at every leaving, backgrounding and view, megabytes for
/// nothing changed. An unchanged copy is not written again, a changed one is written compressed, and the plain
/// copy an older build wrote is still read.
final class ChatCopyTests: XCTestCase {
    private let now: Double = 1_800_000_000

    private final class Writes: @unchecked Sendable {
        private let lock: NSLock = NSLock()
        private var files: [String] = []

        func record(_ file: URL) {
            lock.lock()
            files.append(file.lastPathComponent)
            lock.unlock()
        }

        func count(_ name: String) -> Int {
            lock.lock()
            defer { lock.unlock() }
            return files.filter { $0 == name }.count
        }
    }

    private func record(_ id: String, at: Double, result: String? = nil) -> RunRecord {
        RunRecord(
            id: id, threadId: "thr_1", goal: "goal of \(id)", mode: "task", model: "m", status: "done", createdAt: at,
            finishedAt: at + 1, result: result ?? "answer of \(id)", parentRunId: nil, source: "ui", effort: nil,
            inputTokens: nil, outputTokens: nil, approvals: nil, followsReaction: nil)
    }

    private func view(revision: Int, runs: [RunRecord]) -> ThreadView {
        ThreadView(
            revision: revision, thread: ThreadRecord(id: "thr_1", title: "Chat", source: "ui", createdAt: 1, updatedAt: 1, agentId: nil),
            summary: nil, runs: runs, older: false, newest: nil, newestEvents: [], newestEventsCut: false,
            queue: QueueView(held: false, messages: [], besideRunId: nil, besideThreadId: nil),
            asks: [], helpers: [], background: [], reactions: [], drafts: [])
    }

    func testAnUnchangedChatCopyIsNotWrittenAgainAndAChangedOneIs() async {
        let folder: URL = scratchFolder()
        defer { try? FileManager.default.removeItem(at: folder) }
        let writes: Writes = Writes()
        let cache: SyncCache = SyncCache(
            folder: folder.appending(path: "cache", directoryHint: .isDirectory), beforeWrite: { writes.record($0) })
        let store: SyncStore = SyncStore(cache: cache, clock: ManualClock(at: now))
        await store.daemon(DaemonIdentity(version: "1.0", store: "store_a"))
        await store.chatOpened("thr_1")
        let first: ThreadView = view(revision: 1, runs: [record("r1", at: 1)])
        _ = await store.chatViewLoaded("thr_1", view: first, connection: 0)
        XCTAssertEqual(writes.count("thr_1.json"), 1, "the view that came is kept once")
        await store.persist("thr_1")
        await store.persistAll()
        await store.chatClosed("thr_1")
        XCTAssertEqual(writes.count("thr_1.json"), 1, "backgrounding and leaving behind it write nothing more")
        // Opened again from its copy and told the same view: still nothing to write.
        await store.chatOpened("thr_1")
        _ = await store.chatViewLoaded("thr_1", view: first, connection: 0)
        await store.chatClosed("thr_1")
        XCTAssertEqual(writes.count("thr_1.json"), 1, "a chat opened and left as it was writes nothing")
        // A changed picture is kept again.
        await store.chatOpened("thr_1")
        _ = await store.chatViewLoaded("thr_1", view: view(revision: 2, runs: [record("r1", at: 1, result: "another answer")]), connection: 0)
        XCTAssertEqual(writes.count("thr_1.json"), 2, "the change is written")
    }

    func testAnUnchangedCopyIsWrittenAgainBeforeItIsTooOldAndOnceItWasDropped() async {
        let folder: URL = scratchFolder()
        defer { try? FileManager.default.removeItem(at: folder) }
        let writes: Writes = Writes()
        let clock: ManualClock = ManualClock(at: now)
        let cache: SyncCache = SyncCache(folder: folder.appending(path: "cache", directoryHint: .isDirectory)) { writes.record($0) }
        let store: SyncStore = SyncStore(cache: cache, clock: clock)
        await store.daemon(DaemonIdentity(version: "1.0", store: "store_a"))
        let first: ThreadView = view(revision: 1, runs: [record("r1", at: 1)])
        func visit() async {
            await store.chatOpened("thr_1")
            _ = await store.chatViewLoaded("thr_1", view: first, connection: 0)
            await store.chatClosed("thr_1")
        }
        await visit()
        clock.advance(2 * 3600)
        await visit()
        XCTAssertEqual(writes.count("thr_1.json"), 1, "two hours later the copy is young enough")
        clock.advance(2 * 3600)
        await visit()
        XCTAssertEqual(writes.count("thr_1.json"), 2, "after four it is written anew, so that it does not run out")
        clock.advance(13 * 3600)
        await visit()
        XCTAssertEqual(writes.count("thr_1.json"), 3, "one that ran out was deleted as it was read, and is written again")
    }

    func testThePlainCopyAnOlderBuildWroteIsReadAndTheNewOneIsCompressed() throws {
        let folder: URL = scratchFolder()
        defer { try? FileManager.default.removeItem(at: folder) }
        let cache: SyncCache = SyncCache(folder: folder.appending(path: "cache", directoryHint: .isDirectory), beforeWrite: nil)
        let answer: String = String(repeating: "The answer says it at length. ", count: 200)
        let chat: ChatProjection = ChatProjection.drawn(
            view: view(revision: 1, runs: [record("r1", at: 1, result: answer)]), events: [], freshness: .live)
        let file: URL = folder.appending(path: "cache/chats/thr_1.json")
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        let plain: Data = try JSONEncoder().encode(
            CacheEnvelope(schema: CacheRules.schema, daemonVersion: "1.0", savedAt: now, workingAt: nil, content: chat))
        try plain.write(to: file)
        XCTAssertEqual(cache.loadChat("thr_1", now: now)?.content, chat, "the plain copy is read as before")
        XCTAssertTrue(cache.saveChat(chat, version: "1.0", now: now))
        let kept: Data = try Data(contentsOf: file)
        XCTAssertNotEqual(kept.first, UInt8(ascii: "{"), "the copy kept now is not plain JSON")
        XCTAssertLessThan(kept.count, plain.count / 2, "and much smaller")
        XCTAssertEqual(cache.loadChat("thr_1", now: now)?.content, chat, "and it reads back whole")
    }

    func testACopyThatCannotBeReadIsDeletedAndNoneIsShown() throws {
        let folder: URL = scratchFolder()
        defer { try? FileManager.default.removeItem(at: folder) }
        let cache: SyncCache = SyncCache(folder: folder.appending(path: "cache", directoryHint: .isDirectory), beforeWrite: nil)
        let file: URL = folder.appending(path: "cache/chats/thr_1.json")
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data([0x00, 0x01, 0x02, 0x03]).write(to: file)
        XCTAssertNil(cache.loadChat("thr_1", now: now))
        XCTAssertFalse(FileManager.default.fileExists(atPath: file.path), "unreadable is deleted, as it always was")
    }
}
