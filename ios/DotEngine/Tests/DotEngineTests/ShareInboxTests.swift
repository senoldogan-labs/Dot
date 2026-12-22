import Foundation
import XCTest

@testable import DotEngine

/// The share sheet's inbox (item 2143): a shared message is kept before it is sent, sent once under its key, and taken
/// into the app's outbox when the sheet could not send it.
final class ShareInboxTests: XCTestCase {
    private var folder: URL!
    private var daemon: FakeDaemon!

    override func setUp() async throws {
        folder = scratchFolder()
        daemon = FakeDaemon(version: "1.0")
        daemon.addChat("thr_1", title: "Chat")
    }

    override func tearDown() async throws { try? FileManager.default.removeItem(at: folder) }

    private var inbox: ShareInbox { ShareInbox(folder: folder.appending(path: "share-inbox", directoryHint: .isDirectory)) }
    private var mark: PairingMark { PairingMark(api: daemon.api()) }

    func testTheWordsSayTheNoteThenWhatWasSharedAndAnAddressOnce() throws {
        let post: URL = try XCTUnwrap(URL(string: "https://x.com/someone/status/1"))
        XCTAssertEqual(
            sharedWords(note: "  Install this skill ", texts: ["https://x.com/someone/status/1", " A post "], urls: [post]),
            "Install this skill\n\nA post\n\nhttps://x.com/someone/status/1")
        XCTAssertEqual(sharedWords(note: "", texts: [], urls: [post]), "Look at this.\n\nhttps://x.com/someone/status/1")
    }

    func testAKeptMessageIsReadBackWithItsFilesAndLeavesWhole() throws {
        let kept: SharedSend = try inbox.keep(
            id: "key-0000000000000001", target: .newChat(agent: "agt_1"), text: "Look",
            files: [(name: "shared-1.jpg", mediaType: "image/jpeg", data: Data([1, 2, 3]))], now: 10, pairing: mark)
        XCTAssertEqual(inbox.pending(), [kept])
        XCTAssertEqual(kept.files.first?.byteCount, 3)
        XCTAssertEqual(outboxAction(of: kept), .newChat(text: "Look", images: [], uploaded: [], start: .daemons, agent: "agt_1"))
        inbox.remove(kept)
        XCTAssertEqual(inbox.pending(), [])
        let left: [String] = (try? FileManager.default.contentsOfDirectory(atPath: inbox.folder.path)) ?? []
        XCTAssertEqual(left, [], "no file of a message let go stays behind")
    }

    func testAMessageForAChatIsQueuedThereUnderItsKeyWithItsFileUploadedFirst() async throws {
        let kept: SharedSend = try inbox.keep(
            id: "key-0000000000000002", target: .chat(thread: "thr_1"), text: "Explain the takeaway",
            files: [(name: "shared-1.jpg", mediaType: "image/jpeg", data: Data([9]))], now: 10, pairing: mark)
        let posted = try await deliver(kept, inbox: inbox, api: daemon.api(), clock: ManualClock(at: 20), keepRefused: false)
        XCTAssertTrue(posted)
        XCTAssertEqual(daemon.count("PUT", "/api/attachments/stream"), 1)
        let body: Data = try XCTUnwrap(daemon.bodies("POST", "/threads/thr_1/queue").last)
        let sent: QueueMessage = try JSONDecoder().decode(QueueMessage.self, from: body)
        XCTAssertEqual(sent.key, "key-0000000000000002")
        XCTAssertEqual(sent.text, "Explain the takeaway")
        XCTAssertEqual(sent.attachments, ["att_1"])
    }

    func testTheAppTakesWhatTheSheetCouldNotSendIntoItsOutboxOnceUnderTheSameKey() async throws {
        let kept: SharedSend = try inbox.keep(
            id: "key-0000000000000003", target: .newChat(agent: nil), text: "Review this article",
            files: [(name: "shared-1.jpg", mediaType: "image/jpeg", data: Data([7, 7]))], now: 10, pairing: mark)
        let outbox: Outbox = Outbox(
            directory: folder.appending(path: "outbox", directoryHint: .isDirectory), api: daemon.api(), link: LinkWatcher(initial: .down),
            clock: ManualClock(at: 1_800_000_000), policy: .delivery, jitter: { 0 }, maySend: { _ in true })
        let taken: Int = await outbox.adopt(from: inbox)
        XCTAssertEqual(taken, 1)
        XCTAssertEqual(inbox.pending(), [], "a message taken leaves the inbox")
        let items: [OutboxItem] = await outbox.current
        XCTAssertEqual(items.map(\.id), [kept.id], "the sheet's key is the outbox's: the daemon starts it once")
        XCTAssertEqual(items.first?.kind, .run)
        XCTAssertEqual(items.first?.images.count, 1, "its file came with it")
        // The same message kept again (the app ended before the inbox let it go) is not a second item.
        _ = try inbox.keep(id: kept.id, target: kept.target, text: kept.text, files: [], now: 11, pairing: mark)
        _ = await outbox.adopt(from: inbox)
        let again: [OutboxItem] = await outbox.current
        XCTAssertEqual(again.map(\.id), [kept.id])
        XCTAssertEqual(inbox.pending(), [])
        await outbox.suspend()
    }

    private func box(clock: ManualClock, online: Bool) -> Outbox {
        Outbox(directory: folder.appending(path: "outbox"), api: daemon.api(), link: LinkWatcher(initial: online ? .up : .down),
               clock: clock, policy: .delivery, jitter: { 0 }, maySend: { _ in true })
    }

    private func lostAnswer(at clock: ManualClock) async throws -> SharedSend {
        let share = try inbox.keep(id: newMessageKey(), target: .chat(thread: "thr_1"), text: "One share",
                                   files: [(name: "note.txt", mediaType: "text/plain", data: Data([77]))], now: 10, pairing: mark)
        daemon.loseNextAnswers(1)
        do {
            _ = try await deliver(share, inbox: inbox, api: daemon.api(), clock: clock, keepRefused: false)
            XCTFail("the first queue reply should be lost")
        } catch { XCTAssertTrue(error.isRetryable) }
        XCTAssertEqual(daemon.acceptedTexts, ["One share"])
        return share
    }

    func testExpiredLostAnswerIsKeptAcrossRelaunchWithoutAnotherPost() async throws {
        let clock = ManualClock(at: 100)
        let share = try await lostAnswer(at: clock)
        clock.advance(86_401)
        let outbox = box(clock: clock, online: true)
        let taken = await outbox.adopt(from: inbox)
        XCTAssertEqual(taken, 1)
        await outbox.quiesce()
        let next = box(clock: clock, online: true)
        let snapshot = await next.current
        let item = try XCTUnwrap(snapshot.first)
        XCTAssertEqual(item.id, share.id)
        XCTAssertEqual(item.createdAt, 100, "the attempted time, not the share's creation or adoption")
        XCTAssertEqual(item.failure, .tooOld)
        XCTAssertEqual(item.phase, .failed)
        let kept = await next.recover(item.id)
        XCTAssertEqual(kept?.attachments.first?.name, "note.txt")
        XCTAssertEqual(daemon.count("POST", "/threads/thr_1/queue"), 1)
        await next.retry(item.id)
        try await daemonState(daemon, "the owner chose another send") { $0.acceptedTexts.count == 2 }
        let posts = try daemon.bodies("POST", "/threads/thr_1/queue").map { try JSONDecoder().decode(QueueMessage.self, from: $0) }
        XCTAssertEqual(posts.count, 2)
        XCTAssertNotEqual(posts.first?.key, posts.last?.key)
        await next.quiesce()
    }

    func testRecentLostAnswerRetriesTheSameKeyOnly() async throws {
        let clock = ManualClock(at: 100)
        let share = try await lostAnswer(at: clock)
        clock.advance(3600)
        let outbox = box(clock: clock, online: true)
        _ = await outbox.adopt(from: inbox)
        try await daemonState(daemon, "second queue request") { $0.count("POST", "/threads/thr_1/queue") == 2 }
        let keys = try daemon.bodies("POST", "/threads/thr_1/queue").map { try JSONDecoder().decode(QueueMessage.self, from: $0).key }
        XCTAssertEqual(keys, [share.id, share.id])
        XCTAssertEqual(daemon.acceptedTexts, ["One share"])
        await outbox.quiesce()
    }

    func testStoppedBeforePostingIsStillSentOnceAfterADay() async throws {
        let clock = ManualClock(at: 10)
        let share = try inbox.keep(id: newMessageKey(), target: .chat(thread: "thr_1"), text: "From offline", files: [], now: clock.now(), pairing: mark)
        daemon.offline = true
        do {
            _ = try await deliver(share, inbox: inbox, api: daemon.api(), clock: clock, keepRefused: false)
            XCTFail("the proof cannot reach an offline Mac")
        } catch { XCTAssertTrue(error.isRetryable) }
        clock.advance(86_401)
        daemon.offline = false
        let outbox = box(clock: clock, online: true)
        _ = await outbox.adopt(from: inbox)
        // The extension wakes after the app took its record: it cannot take the POST back.
        let posted = try await deliver(share, inbox: inbox, api: daemon.api(), clock: clock, keepRefused: false)
        XCTAssertFalse(posted)
        try await daemonState(daemon, "the unattempted share is accepted") { $0.acceptedTexts == ["From offline"] }
        XCTAssertEqual(daemon.count("POST", "/threads/thr_1/queue"), 1)
        await outbox.quiesce()
    }

    func testUnreadableQueueAnswerKeepsTheAttemptButARefusalRemovesIt() async throws {
        let path = "/api/threads/thr_1/queue"
        let clock = ManualClock(at: 20)
        let files = [(name: "note.txt", mediaType: "text/plain", data: Data([77]))]
        let share = try inbox.keep(id: newMessageKey(), target: .chat(thread: "thr_1"), text: "One share", files: files, now: 10, pairing: mark)
        daemon.failNext("POST", path: path, status: 201, body: "{}")
        do {
            _ = try await deliver(share, inbox: inbox, api: daemon.api(), clock: clock, keepRefused: false)
            XCTFail("the queue receipt is unreadable")
        } catch {
            guard case .undecodable(let route, _) = error else { return XCTFail("unexpected error: \(error)") }
            XCTAssertEqual(route, path)
            XCTAssertEqual(keptForTheApp(error), .noAnswer)
        }
        XCTAssertEqual(inbox.pending().first?.firstAttemptAt, 20)
        XCTAssertEqual(try Data(contentsOf: inbox.folder.appending(path: share.files[0].stored)), Data([77]))
        XCTAssertEqual(keptForTheApp(.undecodable(path: "/api/runs", detail: "missing receipt")), .noAnswer)
        XCTAssertNil(keptForTheApp(.undecodable(path: "/api/attachments/stream", detail: "missing attachment")))
        let next = try inbox.keep(id: newMessageKey(), target: share.target, text: "Refused", files: files, now: 11, pairing: mark)
        daemon.failNext("POST", path: path, status: 422, body: #"{"detail":"too long"}"#)
        do {
            _ = try await deliver(next, inbox: inbox, api: daemon.api(), clock: clock, keepRefused: false)
            XCTFail("the queue request is refused")
        } catch { XCTAssertEqual(error.statusCode, 422) }
        XCTAssertEqual(inbox.pending().map(\.id), [share.id])
        XCTAssertFalse(FileManager.default.fileExists(atPath: inbox.folder.appending(path: next.files[0].stored).path))
    }

    func testARefusalKeptForTheAppIsAdoptedAsFailedAndNotSentAgain() async throws {
        let clock = ManualClock(at: 20)
        let share = try inbox.keep(id: newMessageKey(), target: .newChat(agent: nil), text: "Plan my day", files: [], now: 10, pairing: mark)
        daemon.failNext("POST", path: "/api/runs", status: 422, body: #"{"detail":"too long"}"#)
        do {
            _ = try await deliver(share, inbox: inbox, api: daemon.api(), clock: clock, keepRefused: true)
            XCTFail("the new chat is refused")
        } catch { XCTAssertEqual(error.statusCode, 422) }
        let kept: SharedSend = try XCTUnwrap(inbox.pending().first)
        XCTAssertEqual(kept.refusal, SharedRefusal(code: 422, detail: "too long"))
        XCTAssertEqual(kept.firstAttemptAt, 20, "the attempt's time rides in the refused record's name")
        let outbox = box(clock: clock, online: true)
        _ = await outbox.adopt(from: inbox)
        await outbox.quiesce()
        let adopted: [OutboxItem] = await outbox.current
        let item: OutboxItem = try XCTUnwrap(adopted.first)
        XCTAssertEqual(item.phase, .failed)
        XCTAssertEqual(item.failure, .refused(code: 422, detail: "too long"))
        XCTAssertEqual(item.text, "Plan my day", "the words stay for Not sent")
        XCTAssertEqual(daemon.count("POST", "/api/runs"), 1, "adopting a refused message sends nothing again")
        await outbox.retry(item.id)
        try await daemonState(daemon, "Try again sends it under the same key") { $0.acceptedTexts == ["Plan my day"] }
        await outbox.quiesce()
    }

    func testSheetReturnsFalseWithoutAPostWhenTheAppTookTheShare() async throws {
        let clock = ManualClock(at: 10)
        let share = try inbox.keep(id: newMessageKey(), target: .newChat(agent: nil), text: "One share", files: [], now: 1, pairing: mark)
        let outbox = box(clock: clock, online: false)
        let taken = await outbox.adopt(from: inbox)
        XCTAssertEqual(taken, 1)
        let posted = try await deliver(share, inbox: inbox, api: daemon.api(), clock: clock, keepRefused: false)
        XCTAssertFalse(posted)
        XCTAssertEqual(daemon.count("POST", "/api/runs"), 0)
        let pending = await outbox.current
        XCTAssertEqual(pending.map(\.id), [share.id])
        await outbox.quiesce()
    }

    func testOlderBuildsUnmarkedRecordIsAmbiguousNotANeverSentShare() async throws {
        let key = newMessageKey()
        let created: Double = 10
        let share = try inbox.keep(id: key, target: .newChat(agent: nil), text: "Older share", files: [], now: created, pairing: mark)
        try JSONEncoder().encode(share).write(to: inbox.folder.appending(path: key + ".json"))
        inbox.remove(share)
        let outbox = box(clock: ManualClock(at: created + 86_401), online: true)
        _ = await outbox.adopt(from: inbox)
        let current = await outbox.current
        XCTAssertEqual(current.first?.failure, .tooOld)
        XCTAssertEqual(current.first?.createdAt, created)
        XCTAssertEqual(daemon.count("POST", "/runs"), 0)
        await outbox.quiesce()
    }

    func testOnlyPreviouslyAttemptedKeysPastThePhoneMarginNeedAnOwnerDecision() {
        var item = OutboxItem(id: "id", action: .newChat(text: "Hi", images: [], uploaded: [], start: .daemons, agent: nil), createdAt: 100)
        XCTAssertFalse(item.holdIfExpired(at: 86_501))
        item.attempts = 1
        XCTAssertTrue(item.isExpired(at: 99))
        XCTAssertFalse(item.holdIfExpired(at: 100 + OutboxItem.keyKept))
        XCTAssertTrue(item.holdIfExpired(at: 100 + OutboxItem.keyKept + 1))
        XCTAssertEqual(item.failure, .tooOld)
    }

    func testARecordThatCannotBeReadIsSetAsideNotReadAgain() throws {
        try FileManager.default.createDirectory(at: inbox.folder, withIntermediateDirectories: true)
        try Data("not json".utf8).write(to: inbox.folder.appending(path: "broken.json"))
        XCTAssertEqual(inbox.pending(), [])
        XCTAssertTrue(FileManager.default.fileExists(atPath: inbox.folder.appending(path: "broken.json.unreadable").path))
        XCTAssertEqual(inbox.pending(), [])
    }
}
