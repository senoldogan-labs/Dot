import Foundation
import XCTest

@testable import DotEngine

/// Item 4305: a chat's copy on disk was rewritten whole at every leaving, backgrounding and view, megabytes for
/// nothing changed. An unchanged copy is not written again, a changed one is written compressed, and the plain
/// copy an older build wrote is still read. The measurement tests print their numbers for the lead to run on a
/// Mac; they assert only that the copy comes back whole and smaller.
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

    /// The chat of the measurement: 60 tasks of 50 events each, an event carrying about a kilobyte of words, the
    /// size item 4261 measured a kept copy at.
    private func bigChat() -> ChatProjection {
        let words: String = String(repeating: "The owner asked for the thing and the answer came back with the details. ", count: 14)
        var events: [EventRecord] = []
        for task in 1...60 {
            for step in 1...50 {
                events.append(
                    EventRecord(
                        id: (task - 1) * 50 + step, runId: String(format: "r%03d", task), ts: Double(task * 100 + step),
                        kind: "assistant", data: ["text": .string(words), "step": .int(step), "tool_calls": .array([])]))
            }
        }
        let runs: [RunRecord] = (1...60).map { record(String(format: "r%03d", $0), at: Double($0 * 100)) }
        return ChatProjection.drawn(view: view(revision: 1, runs: runs), events: events, freshness: .live)
    }

    private func milliseconds(_ work: () -> Void) -> Double {
        let start: ContinuousClock.Instant = ContinuousClock.now
        work()
        let elapsed: Duration = ContinuousClock.now - start
        return Double(elapsed.components.seconds) * 1000 + Double(elapsed.components.attoseconds) / 1e15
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
        let chat: ChatProjection = ChatProjection.drawn(
            view: view(revision: 1, runs: [record("r1", at: 1)]), events: [], freshness: .live)
        let file: URL = folder.appending(path: "cache/chats/thr_1.json")
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        let plain: Data = try JSONEncoder().encode(
            CacheEnvelope(schema: CacheRules.schema, daemonVersion: "1.0", savedAt: now, workingAt: nil, content: chat))
        try plain.write(to: file)
        XCTAssertEqual(cache.loadChat("thr_1", now: now)?.content, chat, "the plain copy is read as before")
        XCTAssertTrue(cache.saveChat(chat, version: "1.0", now: now))
        let kept: Data = try Data(contentsOf: file)
        XCTAssertNotEqual(kept.first, UInt8(ascii: "{"), "the copy kept now is not plain JSON")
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

    /// The numbers item 4305 asks for, printed: bytes and milliseconds to save and load the 60 by 50 chat plain
    /// and compressed, and what knowing a copy is unchanged costs (the whole comparison, at a save only).
    func testTheCopyOfSixtyTasksMeasuredPlainAndCompressed() throws {
        let folder: URL = scratchFolder()
        defer { try? FileManager.default.removeItem(at: folder) }
        let cache: SyncCache = SyncCache(folder: folder.appending(path: "cache", directoryHint: .isDirectory), beforeWrite: nil)
        let chat: ChatProjection = bigChat()
        let envelope: CacheEnvelope<ChatProjection> = CacheEnvelope(
            schema: CacheRules.schema, daemonVersion: "1.0", savedAt: now, workingAt: nil, content: chat)
        let plain: Data = try JSONEncoder().encode(envelope)
        let plainFile: URL = folder.appending(path: "plain.json")
        let plainSave: Double = milliseconds { try? plain.write(to: plainFile, options: [.atomic]) }
        var plainLoaded: CacheEnvelope<ChatProjection>?
        let plainLoad: Double = milliseconds {
            plainLoaded = (try? Data(contentsOf: plainFile)).flatMap { try? JSONDecoder().decode(CacheEnvelope<ChatProjection>.self, from: $0) }
        }
        let compressedSave: Double = milliseconds { _ = cache.saveChat(chat, version: "1.0", now: now) }
        var loaded: CacheEnvelope<ChatProjection>?
        let compressedLoad: Double = milliseconds { loaded = cache.loadChat("thr_1", now: now) }
        let kept: Int = try Data(contentsOf: folder.appending(path: "cache/chats/thr_1.json")).count
        var same: Bool = false
        let compare: Double = milliseconds { for _ in 0..<100 { same = chat.sameCachedCopy(as: chat) } } / 100
        print(
            "item 4305 copy 60x50: plain \(plain.count) bytes save \(plainSave) ms load \(plainLoad) ms; "
                + "compressed \(kept) bytes save \(compressedSave) ms load \(compressedLoad) ms; "
                + "unchanged compare \(compare) ms")
        XCTAssertTrue(same)
        XCTAssertEqual(plainLoaded?.content, chat)
        XCTAssertEqual(loaded?.content, chat, "the compressed copy comes back whole")
        XCTAssertLessThan(kept, plain.count / 3, "the words compress well past a third")
    }

    /// Item 4305 mend B, measured before it is built: one frame on the 60 by 50 chat, split into reading the
    /// frame, reducing it, and the whole-picture comparison the store and the screen each make of it.
    func testOneFrameOnSixtyTasksMeasuredInItsParts() throws {
        let chat: ChatProjection = bigChat()
        let words: String = String(repeating: "One more line of the answer, with the details in it. ", count: 20)
        let event: EventRecord = EventRecord(
            id: 3001, runId: "r060", ts: 6100, kind: "assistant",
            data: ["text": .string(words), "step": .int(51), "tool_calls": .array([])])
        let wire: String = try String(decoding: JSONEncoder().encode(event), as: UTF8.self)
        let message: SSEMessage = SSEMessage(event: nil, data: wire, id: "3001")
        let rounds: Int = 200
        var frame: StreamFrame = .resync
        let decode: Double = milliseconds { for _ in 0..<rounds { frame = readFrame(message) } } / Double(rounds)
        var next: ChatProjection = chat
        let reduce: Double = milliseconds {
            for _ in 0..<rounds { next = ChatReducer.frame(chat, frame, connection: chat.marks.connection).0 }
        } / Double(rounds)
        var changed: Bool = false
        let compare: Double = milliseconds { for _ in 0..<rounds { changed = next != chat } } / Double(rounds)
        var unchanged: Bool = false
        let equalCompare: Double = milliseconds { for _ in 0..<rounds { unchanged = chat != chat } } / Double(rounds)
        print(
            "item 4305 frame 60x50: decode \(decode) ms reduce \(reduce) ms compare-changed \(compare) ms "
                + "compare-unchanged \(equalCompare) ms")
        guard case .event = frame else { return XCTFail("the frame reads as its event") }
        XCTAssertTrue(changed, "the frame changed the picture")
        XCTAssertFalse(unchanged)
    }
}
