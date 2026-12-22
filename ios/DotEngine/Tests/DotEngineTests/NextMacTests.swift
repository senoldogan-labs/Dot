import Foundation
import XCTest

@testable import DotEngine

/// Nothing kept for one Mac is sent to the next (item 3739): what a share was kept under, what a reset of the Mac's Dot
/// and the forgetting of a Mac leave, and what the share inbox's sweep takes.
final class NextMacTests: XCTestCase {
    private var folder: URL!
    private var daemon: FakeDaemon!

    override func setUp() async throws {
        folder = scratchFolder()
        daemon = FakeDaemon(version: "1.0")
        daemon.addChat("thr_1", title: "Chat")
    }

    override func tearDown() async throws { try? FileManager.default.removeItem(at: folder) }

    private var inbox: ShareInbox { ShareInbox.under(folder) }
    private var outboxFolder: URL { folder.appending(path: "outbox", directoryHint: .isDirectory) }
    private let note = (name: "note.txt", mediaType: "text/plain", data: Data([77]))

    private func box() -> Outbox {
        Outbox(
            directory: outboxFolder, api: daemon.api(), link: LinkWatcher(initial: .down), clock: ManualClock(at: 20), policy: .delivery,
            jitter: { 0 }, maySend: { _ in true })
    }

    private func names(in directory: URL) throws -> [String] { try FileManager.default.contentsOfDirectory(atPath: directory.path).sorted() }

    func testAShareKeptUnderAnotherPairingIsDroppedNotSent() async throws {
        // Another Mac, and the same address paired again as another phone.
        let paired: DaemonAPI = DaemonAPI(host: daemon.host, key: "phone.0123456789ab.secret", session: .shared, streamSession: .shared)
        let others: [PairingMark] = [PairingMark(api: FakeDaemon(version: "1.0").api()), PairingMark(api: paired)]
        for mark in others {
            _ = try inbox.keep(id: newMessageKey(), target: .newChat(agent: nil), text: "For another Mac", files: [note], now: 10, pairing: mark)
        }
        let outbox: Outbox = box()
        let taken: Int = await outbox.adopt(from: inbox)
        let items: [OutboxItem] = await outbox.current
        XCTAssertEqual(taken, 0)
        XCTAssertEqual(items, [])
        XCTAssertEqual(try names(in: inbox.folder), [], "the records and their files are gone")
        await outbox.suspend()
    }

    func testAShareAnEarlierVersionKeptGoesToTheMacPairedWhenItIsRead() async throws {
        let kept: SharedSend = try inbox.keep(
            id: newMessageKey(), target: .newChat(agent: nil), text: "Older share", files: [], now: 10, pairing: PairingMark(api: daemon.api()))
        let record: URL = inbox.folder.appending(path: kept.id + ".ready")
        var fields: [String: Any] = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: record)) as? [String: Any])
        XCTAssertNotNil(fields.removeValue(forKey: "pairing"))
        try JSONSerialization.data(withJSONObject: fields).write(to: record)
        let outbox: Outbox = box()
        _ = await outbox.adopt(from: inbox)
        let items: [OutboxItem] = await outbox.current
        XCTAssertEqual(items.map(\.id), [kept.id])
        await outbox.suspend()
    }

    func testTheSweepTakesOldOrphansAndUnreadableRecordsAndKeepsTheRest() throws {
        let kept: SharedSend = try inbox.keep(
            id: "kept", target: .newChat(agent: nil), text: "Waiting", files: [note], now: 10, pairing: PairingMark(api: daemon.api()))
        let made: Date = Date()
        for name in ["gone-0.file", "broken.ready.unreadable"] { try Data([1]).write(to: inbox.folder.appending(path: name)) }
        XCTAssertEqual(inbox.sweep(now: made.addingTimeInterval(60)), 0, "a share being written is not swept")
        XCTAssertEqual(inbox.sweep(now: made.addingTimeInterval(ShareInbox.sweptAfter + 60)), 2)
        XCTAssertEqual(try names(in: inbox.folder), ["kept-0.file", "kept.ready"], "a message still to send keeps its files")
        XCTAssertEqual(inbox.pending(), [kept])
    }

    /// An unreadable outbox kept aside, and the record that its notice was seen.
    private func keptAside() throws {
        try FileManager.default.createDirectory(at: outboxFolder, withIntermediateDirectories: true)
        for name in ["outbox.unreadable.json", "outbox-recovery-seen.json"] {
            try Data("[]".utf8).write(to: outboxFolder.appending(path: name))
        }
    }

    func testForgettingLeavesNothingInTheOutboxFolder() async throws {
        try keptAside()
        let outbox: Outbox = box()
        await outbox.clear()
        XCTAssertFalse(FileManager.default.fileExists(atPath: outboxFolder.path))
    }

    func testAResetLetsTheFilesKeptAsideGo() async throws {
        try keptAside()
        let outbox: Outbox = box()
        await outbox.dropForReset()
        XCTAssertEqual(try names(in: outboxFolder), [])
    }

    func testWhatAPairingLeftIsErasedWithoutAnEngine() throws {
        try keptAside()
        _ = try inbox.keep(id: "kept", target: .newChat(agent: nil), text: "Waiting", files: [], now: 10, pairing: PairingMark(api: daemon.api()))
        let cache: SyncCache = SyncCache(folder: folder.appending(path: "cache", directoryHint: .isDirectory), beforeWrite: nil)
        cache.saveLastContact(1)

        Engine.eraseKept(in: folder)

        XCTAssertNil(cache.loadLastContact())
        XCTAssertEqual(try names(in: folder), [])
    }

    func testAResetDotDropsSharesForItsChatsAndSendsTheNewChatOnes() async throws {
        let first: Rig = Rig(daemon: daemon, folder: folder)
        await first.supervisor.start()
        _ = try await snapshot(of: first.store, "the first daemon's list is live") { $0.list.freshness == .live }
        await first.supervisor.stop()

        // The same address: the same pairing, a new and empty Dot behind it.
        let reset: FakeDaemon = FakeDaemon(version: daemon.version)
        let mark: PairingMark = PairingMark(api: reset.api())
        _ = try inbox.keep(id: newMessageKey(), target: .chat(thread: "thr_1"), text: "About this chat", files: [], now: 10, pairing: mark)
        _ = try inbox.keep(id: newMessageKey(), target: .newChat(agent: nil), text: "A new one", files: [], now: 11, pairing: mark)
        let after: Rig = Rig(daemon: reset, folder: folder)
        await after.supervisor.start()
        let live: EngineSnapshot = try await snapshot(of: after.store, "the reset daemon is taken and the new chat sent") {
            $0.list.freshness == .live && $0.outbox.isEmpty && $0.reset != nil
        }
        XCTAssertEqual(live.reset?.words, ["About this chat"], "the words are kept for the owner")
        XCTAssertEqual(reset.acceptedTexts, ["A new one"])
        XCTAssertEqual(reset.count("POST", "/api/threads/thr_1/queue"), 0)
        XCTAssertEqual(inbox.pending(), [])
        await after.supervisor.stop()
    }
}
