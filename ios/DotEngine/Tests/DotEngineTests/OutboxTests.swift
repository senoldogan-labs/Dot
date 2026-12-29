import Foundation
import XCTest

@testable import DotEngine

/// Outbox ordering and idempotency against a fake daemon and a manually advanced clock.
final class OutboxTests: XCTestCase {
    private var folder: URL!
    private var daemon: FakeDaemon!
    private var clock: ManualClock!
    private let quick: RetryPolicy = RetryPolicy(attempts: Int.max, base: 1, cap: 1, budget: Double.infinity)

    override func setUp() async throws {
        folder = scratchFolder()
        daemon = FakeDaemon(version: "1.0")
        daemon.addChat("thr_1", title: "Chat")
        daemon.addRun("run_1", thread: "thr_1", goal: "Work", status: "running", parent: nil)
        clock = ManualClock(at: 1_800_000_000)
    }

    override func tearDown() async throws { try? FileManager.default.removeItem(at: folder) }

    private func box(_ link: LinkWatcher, mayStartChat: @escaping @Sendable () async -> Bool) -> Outbox {
        Outbox(
            directory: folder, api: daemon.api(), link: link, clock: clock, policy: quick, jitter: { 0 },
            maySend: { action in
                if case .newChat = action { return await mayStartChat() }
                return true
            })
    }

    private func message(_ text: String) -> OutboxItem.Action { .message(thread: "thr_1", text: text, images: [], uploaded: [], picks: .none) }

    private func onDisk() throws -> [OutboxItem] { try Outbox.read(folder.appending(path: "outbox.json")) }

    /// Waits until the outbox's items satisfy `holds` (its own change stream wakes the wait; 5 s guard).
    private func items(_ outbox: Outbox, _ what: String, _ holds: @escaping @Sendable ([OutboxItem]) -> Bool) async throws {
        let changes: AsyncStream<[OutboxItem]> = await outbox.changes()
        let ok: Bool = await withTaskGroup(of: Bool.self) { group in
            group.addTask {
                for await items in changes where holds(items) { return true }
                return false
            }
            group.addTask {
                try? await Task.sleep(for: .seconds(5))
                return false
            }
            let first: Bool = await group.next() ?? false
            group.cancelAll()
            return first
        }
        if !ok {
            let left: [OutboxItem] = await outbox.current
            XCTFail("timed out: \(what); items=\(left)")
            throw TimedOut(what: what)
        }
    }

    private func collect(_ outbox: Outbox) async -> Collected {
        let collected: Collected = Collected()
        let stream: AsyncStream<OutboxOutcome> = await outbox.outcomes()
        collected.task = Task { for await outcome in stream { collected.add(outcome) } }
        return collected
    }

    // MARK: Messages

    func testMessagesMadeOfflineAreKeptOnDiskAndSentInOrderOnceWhenTheLinkReturns() async throws {
        let link: LinkWatcher = LinkWatcher(initial: .down)
        let first: Outbox = box(link, mayStartChat: { true })
        for text in ["one", "two", "three"] { try await first.enqueue(message(text), id: newMessageKey(), images: []) }
        XCTAssertEqual(try onDisk().count, 3, "kept on disk before any link")
        XCTAssertEqual(daemon.count("POST", "/queue"), 0, "nothing was asked of a network that is not there")
        // The app is killed here: a new outbox reads the file.
        await first.suspend()
        let second: Outbox = box(link, mayStartChat: { true })
        let held: [OutboxItem] = await second.current
        XCTAssertEqual(held.map(\.kind), [.queue, .queue, .queue])
        XCTAssertTrue(held.allSatisfy { $0.phase == .waiting })
        link.report(.up)
        await second.start()
        try await items(second, "all sent") { $0.isEmpty }
        XCTAssertEqual(daemon.acceptedTexts, ["one", "two", "three"], "in the order they were made")
        XCTAssertTrue(try onDisk().isEmpty, "what was sent leaves the file")
    }

    func testVideoAndDocumentKeepTheirNamesTypesAndBytesAcrossAnOfflineRestart() async throws {
        let link: LinkWatcher = LinkWatcher(initial: .down)
        let first: Outbox = box(link, mayStartChat: { true })
        let files: [OutgoingAttachment] = [
            OutgoingAttachment(name: "Walk.mp4", mediaType: "video/mp4", data: Data([0, 0, 0, 20, 102, 116, 121, 112])),
            OutgoingAttachment(name: "Notes.txt", mediaType: "text/plain", data: Data("walk notes".utf8)),
        ]
        try await first.enqueue(message("Two attachments"), id: newMessageKey(), attachments: files)
        await first.suspend()
        let next: Outbox = box(link, mayStartChat: { true })
        link.report(.up)
        await next.start()
        try await items(next, "message delivered") { $0.isEmpty }

        let uploads: [FakeDaemon.Seen] = daemon.requests.filter { $0.path == "/api/attachments/stream" && $0.method == "PUT" }
        XCTAssertEqual(uploads.count, files.count)
        for (request, file) in zip(uploads, files) {
            guard case .bytes(let data) = file.content else { return XCTFail("a document is held as bytes") }
            XCTAssertEqual(request.query, ["name": file.name, "media_type": file.mediaType])
            XCTAssertEqual(request.body, data, "the bytes are the body as they are, not base64 in JSON")
        }
        let sent: FakeDaemon.Seen = try XCTUnwrap(daemon.requests.first { $0.path == "/api/threads/thr_1/queue" && $0.method == "POST" })
        let message: QueueMessage = try JSONDecoder().decode(QueueMessage.self, from: XCTUnwrap(sent.body))
        XCTAssertEqual(message.attachments, ["att_1", "att_2"])
    }

    /// Item 4421: the Mac holds the value already, so the message names it and nothing is uploaded for it.
    func testASecretGoesWithItsMessageByTheIdTheMacGaveIt() async throws {
        let link: LinkWatcher = LinkWatcher(initial: .down)
        let first: Outbox = box(link, mayStartChat: { true })
        let note: OutgoingAttachment = OutgoingAttachment(name: "Notes.txt", mediaType: "text/plain", data: Data("notes".utf8))
        try await first.enqueue(message("Deploy it"), id: newMessageKey(), attachments: [OutgoingAttachment(secret: "API_KEY", id: "att_9_ab"), note])
        await first.suspend()
        let next: Outbox = box(link, mayStartChat: { true })
        link.report(.up)
        await next.start()
        try await items(next, "message delivered") { $0.isEmpty }

        XCTAssertEqual(daemon.count("PUT", "/api/attachments/stream"), 1, "the note alone")
        let sent: FakeDaemon.Seen = try XCTUnwrap(daemon.requests.first { $0.path == "/api/threads/thr_1/queue" && $0.method == "POST" })
        XCTAssertEqual(try JSONDecoder().decode(QueueMessage.self, from: XCTUnwrap(sent.body)).attachments, ["att_9_ab", "att_1"])
    }

    func testAVideoFileIsKeptBesideItsRecordAndSentAsTheRawBodyOfTheStreamedUpload() async throws {
        let link: LinkWatcher = LinkWatcher(initial: .down)
        let first: Outbox = box(link, mayStartChat: { true })
        let bytes: Data = Data((0..<300_000).map { UInt8($0 % 251) })
        let source: URL = folder.appending(path: "source-movie.mp4")
        try bytes.write(to: source)
        let video: OutgoingAttachment = OutgoingAttachment(name: "Walk.mp4", mediaType: "video/mp4", file: source, byteCount: bytes.count)
        let key: String = newMessageKey()
        try await first.enqueue(message("A video"), id: key, attachments: [video])
        // The composer's own file may go (its chip is removed, the system clears its temporary folder): the outbox kept a copy.
        try FileManager.default.removeItem(at: source)
        await first.suspend()
        let kept: URL = folder.appending(path: "outbox-images/\(key)-0.media")
        XCTAssertEqual(try Data(contentsOf: kept), bytes, "the video stays in the outbox's folder, not in its record")
        let record: Data = try Data(contentsOf: folder.appending(path: "outbox-images/\(key)-0.attachment"))
        XCTAssertLessThan(record.count, 2_000, "the record holds a name and no bytes")

        let next: Outbox = box(link, mayStartChat: { true })
        link.report(.up)
        await next.start()
        try await items(next, "message delivered") { $0.isEmpty }
        let uploads: [FakeDaemon.Seen] = daemon.requests.filter { $0.path == "/api/attachments/stream" }
        XCTAssertEqual(uploads.count, 1)
        let upload: FakeDaemon.Seen = try XCTUnwrap(uploads.first)
        XCTAssertEqual(upload.method, "PUT")
        XCTAssertEqual(upload.query, ["name": "Walk.mp4", "media_type": "video/mp4"])
        XCTAssertEqual(upload.body, bytes, "the file is the body as it is, not base64 in JSON")
        XCTAssertTrue(daemon.requests.allSatisfy { $0.path != "/api/attachments" }, "nothing went as JSON")
        XCTAssertFalse(FileManager.default.fileExists(atPath: kept.path), "what was sent leaves the folder")
    }

    func testCancellingAVideoUploadKeepsItsFileForRetry() async throws {
        daemon.holdUploads = true
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let source: URL = folder.appending(path: "movie.mp4")
        try Data(repeating: 7, count: 50_000).write(to: source)
        let key: String = newMessageKey()
        try await outbox.enqueue(message("A video"), id: key, attachments: [OutgoingAttachment(name: "Walk.mp4", mediaType: "video/mp4", file: source, byteCount: 50_000)])
        try await items(outbox, "uploading") { $0.first?.attachmentUpload?.count == 1 }
        await outbox.cancelUpload(key)
        try await items(outbox, "cancelled") { $0.first?.phase == .failed }
        XCTAssertTrue(FileManager.default.fileExists(atPath: folder.appending(path: "outbox-images/\(key)-0.media").path))

        daemon.holdUploads = false
        await outbox.retry(key)
        try await items(outbox, "delivered on retry") { $0.isEmpty }
        XCTAssertEqual(daemon.acceptedTexts, ["A video"])
        XCTAssertTrue(daemon.requests.contains { $0.path == "/api/attachments/stream" && $0.body?.count == 50_000 }, "the retry sent the kept file whole")
        XCTAssertFalse(FileManager.default.fileExists(atPath: folder.appending(path: "outbox-images/\(key)-0.media").path))
    }

    func testCancellingAnAttachmentStopsTheMessageAndKeepsItForRetry() async throws {
        daemon.holdUploads = true
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let key: String = newMessageKey()
        let file: OutgoingAttachment = OutgoingAttachment(name: "Notes.txt", mediaType: "text/plain", data: Data("notes".utf8))
        try await outbox.enqueue(message("Read these notes"), id: key, attachments: [file])
        try await items(outbox, "uploading") { $0.first?.attachmentUpload?.count == 1 }
        await outbox.cancelUpload(key)
        try await items(outbox, "cancelled") { $0.first?.phase == .failed && $0.first?.attachmentUpload == nil }
        XCTAssertEqual(try onDisk().first?.failure, .uploadCancelled)
        XCTAssertEqual(daemon.count("POST", "/queue"), 0)

        daemon.holdUploads = false
        await outbox.retry(key)
        try await items(outbox, "delivered on retry") { $0.isEmpty }
        XCTAssertEqual(daemon.acceptedTexts, ["Read these notes"])
        let sent: FakeDaemon.Seen = try XCTUnwrap(daemon.requests.first { $0.path.hasSuffix("/queue") && $0.method == "POST" })
        let queued: QueueMessage = try JSONDecoder().decode(QueueMessage.self, from: XCTUnwrap(sent.body))
        XCTAssertEqual(queued.attachments.count, 1)
    }

    /// Item 3929: a photo an older build kept is stopped as every other attachment is.
    func testCancellingAnOlderBuildsPhotoStopsItsUpload() async throws {
        daemon.holdUploads = true
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let key: String = newMessageKey()
        try await outbox.enqueue(message("(photo)"), id: key, images: [Data("jpeg-bytes".utf8)])
        try await items(outbox, "uploading") { $0.first?.attachmentUpload?.count == 1 }
        await outbox.cancelUpload(key)
        try await items(outbox, "cancelled") { $0.first?.phase == .failed && $0.first?.attachmentUpload == nil }
        XCTAssertEqual(try onDisk().first?.failure, .uploadCancelled)
        XCTAssertEqual(daemon.count("POST", "/queue"), 0)
    }

    func testAnAnswerLostAfterTheDaemonTookTheMessageDoesNotSendItTwice() async throws {
        daemon.loseNextAnswers(2)
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let outcomes: Collected = await collect(outbox)
        try await outbox.enqueue(message("exactly once"), id: newMessageKey(), images: [])
        try await clock.advancePastSleep(of: 0.5, count: 1, since: 0)
        try await clock.advancePastSleep(of: 0.5, count: 2, since: 0)
        try await items(outbox, "delivered") { $0.isEmpty }
        XCTAssertEqual(daemon.acceptedTexts, ["exactly once"], "the daemon took it once, by its key")
        XCTAssertEqual(daemon.count("POST", "/api/threads/thr_1/queue"), 3, "two answers lost, one heard")
        try await outcomes.wait { $0.count == 1 }
        guard case .delivered(_, let queue)? = outcomes.all.first else { return XCTFail("it was delivered") }
        XCTAssertEqual(queue.messages.map(\.text), ["exactly once"])
    }

    func testAMessageBeingSentAlreadyIsConfirmedFromItsReceiptWithoutPostingAgain() async throws {
        let path: String = "/api/threads/thr_1/queue"
        let receipt: String = "/api/outbox/receipt"
        let key: String = newMessageKey()
        daemon.failNext(path, status: 409, body: #"{"detail":"the message is being sent already"}"#)
        daemon.failNext("GET", path: receipt, status: 200, body: #"{"accepted":false}"#)
        daemon.failNext("GET", path: receipt, status: 200, body: #"{"accepted":true,"queue":{"held":false,"messages":[]}}"#)
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let outcomes: Collected = await collect(outbox)
        try await outbox.enqueue(message("patient"), id: key, images: [])
        try await clock.waitForSleep(of: 5, count: 1, since: 0)
        clock.advance(5)
        try await clock.waitForSleep(of: 5, count: 2, since: 0)
        clock.advance(115)
        try await items(outbox, "confirmed at the ceiling") { $0.isEmpty }
        try await outcomes.wait { $0.count == 1 }
        guard case .delivered(let item, _)? = outcomes.all.first else { return XCTFail("the receipt confirms delivery") }
        XCTAssertEqual(item.id, key)
        XCTAssertEqual(daemon.count("POST", path), 1)
        XCTAssertEqual(daemon.requests.filter { $0.path == receipt }.map { $0.query["key"] }, [key, key])
    }

    /// Item 3708: the Mac took the message and every answer was lost. Its receipt is asked before it is called "not sent".
    func testAMessageWhoseAnswersWereAllLostIsConfirmedByItsReceipt() async throws {
        let receipt: String = "/api/outbox/receipt"
        daemon.loseNextAnswers(mostUnansweredFailures)
        daemon.failNext("GET", path: receipt, status: 200, body: #"{"accepted":true,"queue":{"held":false,"messages":[]}}"#)
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let outcomes: Collected = await collect(outbox)
        try await outbox.enqueue(message("taken"), id: newMessageKey(), images: [])
        for number in 1..<mostUnansweredFailures { try await clock.advancePastSleep(of: 0.5, count: number, since: 0) }
        try await items(outbox, "confirmed") { $0.isEmpty }
        try await outcomes.wait { $0.count == 1 }
        guard case .delivered? = outcomes.all.first else { return XCTFail("the receipt confirms delivery") }
        XCTAssertEqual(daemon.acceptedTexts, ["taken"])
    }

    /// An answer that cannot be read says nothing of the message: with no receipt the phone does not say it was not sent.
    func testAnUnreadableAnswerAsksForTheReceiptAndIsUnconfirmedWithoutOne() async throws {
        let path: String = "/api/threads/thr_1/queue"
        let receipt: String = "/api/outbox/receipt"
        daemon.failNext(path, status: 200, body: "<html>")
        daemon.failNext(path, status: 200, body: "<html>")
        daemon.failNext("GET", path: receipt, status: 200, body: #"{"accepted":false}"#)
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        try await outbox.enqueue(message("first"), id: newMessageKey(), images: [])
        try await outbox.enqueue(message("second"), id: newMessageKey(), images: [])
        try await items(outbox, "both told") { $0.count == 2 && $0.allSatisfy { $0.phase == .failed } }
        let current: [OutboxItem] = await outbox.current
        XCTAssertEqual(current.map(\.failure), [.unreadable, .deliveryUnconfirmed], "the Mac had no receipt; then it could not be asked")
        XCTAssertEqual(daemon.count("GET", receipt), 2)
    }

    /// A server error may come after the Mac took the message: with no receipt to read it is not called refused. A full
    /// disk is the Mac's refusal, told in its own words.
    func testAServerErrorWithAnUnreadableReceiptIsUnconfirmedAndAFullDiskIsRefused() async throws {
        let path: String = "/api/threads/thr_1/queue"
        let receipt: String = "/api/outbox/receipt"
        for _ in 0..<mostAnsweredFailures { daemon.failNext(path, status: 500, body: "") }
        daemon.failNext("GET", path: receipt, status: 500, body: "")
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        try await outbox.enqueue(message("maybe there"), id: newMessageKey(), images: [])
        for number in 1..<mostAnsweredFailures { try await clock.advancePastSleep(of: 0.5, count: number, since: 0) }
        try await items(outbox, "told") { $0.first?.phase == .failed }
        let told: [OutboxItem] = await outbox.current
        XCTAssertEqual(told.map(\.failure), [.deliveryUnconfirmed])
        XCTAssertFalse(mayHaveArrived(.status(path: path, code: 507, body: ""), attempt: 1))
        XCTAssertTrue(mayHaveArrived(.status(path: path, code: 507, body: ""), attempt: 2))
    }

    /// Item 3708: the first try took the message out of the queue and its answer was lost, so the next finds none.
    func testAQueuedMessageGoneOnTheNextTryWasSteeredOrStarted() async throws {
        for (action, path) in [
            (OutboxItem.Action.steerQueued(thread: "thr_1", message: "q_1"), "/api/queue/q_1/steer"),
            (.sendQueuedNow(thread: "thr_1", message: "q_1"), "/api/queue/q_1/now"),
        ] {
            let slept: Int = clock.askedCount
            daemon.failNext(path, status: 503, body: "")
            daemon.failNext(path, status: 404, body: #"{"message":"no such queued message"}"#)
            daemon.failNext(path, status: 404, body: #"{"message":"no such queued message"}"#)
            let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
            let outcomes: Collected = await collect(outbox)
            try await outbox.enqueue(action, id: newMessageKey(), images: [])
            try await clock.advancePastSleep(of: 0.5, count: 1, since: slept)
            try await outcomes.wait { $0.count == 1 }
            guard case .done? = outcomes.all.first else { return XCTFail("\(path) landed") }
            try await outbox.enqueue(action, id: newMessageKey(), images: [])
            try await outcomes.wait { $0.count == 2 }
            guard case .refused? = outcomes.all.last else { return XCTFail("a first try that finds none is told") }
        }
    }

    func testAStopAndCardAnswerPassAWaitingMessageButTheNextMessageDoesNot() async throws {
        let path: String = "/api/threads/thr_1/queue"
        let receipt: String = "/api/outbox/receipt"
        let key: String = newMessageKey()
        daemon.failNext(path, status: 409, body: #"{"detail":"the message is being sent already"}"#)
        daemon.failNext("GET", path: receipt, status: 200, body: #"{"accepted":false}"#)
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        try await outbox.enqueue(message("head"), id: key, images: [])
        try await clock.waitForSleep(of: 5, count: 1, since: 0)
        try await outbox.enqueue(message("second"), id: newMessageKey(), images: [])
        try await outbox.enqueue(.stop(run: "run_2", thread: "thr_2"), id: newMessageKey(), images: [])
        try await outbox.enqueue(
            .decision(approval: "apr_ok", run: "run_1", thread: "thr_1", approve: true, note: "", remember: false),
            id: newMessageKey(), images: [])
        try await items(outbox, "the Stop and answer left while both messages wait") {
            $0.count == 2 && $0.allSatisfy { $0.isMessage && $0.phase == .waiting }
        }
        XCTAssertEqual(daemon.count("POST", "/api/runs/run_2/cancel"), 1)
        XCTAssertEqual(daemon.count("POST", "/api/approvals/apr_ok/decision"), 1)
        XCTAssertEqual(daemon.count("POST", path), 1, "the second message did not pass the head")

        try await clock.waitForSleep(of: 5, count: 2, since: 0)
        clock.advance(120)
        try await items(outbox, "the head is available for Try again and the next message went") {
            $0.count == 1 && $0.first?.failure == .deliveryUnconfirmed
        }
        XCTAssertEqual(daemon.count("GET", receipt), 1)
        XCTAssertEqual(daemon.acceptedTexts, ["second"])
        let disk: [OutboxItem] = try onDisk()
        XCTAssertEqual(disk.first?.id, key)
        XCTAssertEqual(disk.first?.failure, .deliveryUnconfirmed)
        await outbox.retry(key)
        try await items(outbox, "Try again keeps the original key") { $0.isEmpty }
        let posts = daemon.requests.filter { $0.method == "POST" && $0.path == path }
        guard posts.count == 3 else { return XCTFail("expected the original send, second message and explicit retry") }
        let keys: [String?] = try posts.map { post in
            let body: Data = try XCTUnwrap(post.body)
            let fields: [String: JSONValue] = try JSONDecoder().decode([String: JSONValue].self, from: body)
            return fields["key"]?.string
        }
        XCTAssertEqual(keys[0], key)
        XCTAssertEqual(keys[2], key)
    }

    func testReopeningDoesNotRestartTheWaitAndAnOlderMacStillGetsTryAgain() async throws {
        let path: String = "/api/threads/thr_1/queue"
        let key: String = newMessageKey()
        daemon.failNext(path, status: 409, body: #"{"detail":"the message is being sent already"}"#)
        let first: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        try await first.enqueue(message("waiting"), id: key, images: [])
        try await clock.waitForSleep(of: 5, count: 1, since: 0)
        await first.suspend()
        clock.advance(120)

        let reopened: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        await reopened.start()
        try await items(reopened, "the older route's 404 leaves Try again") { $0.first?.failure == .deliveryUnconfirmed }
        XCTAssertEqual(daemon.count("GET", "/api/outbox/receipt"), 1)
        XCTAssertEqual(daemon.count("POST", path), 1)
    }

    /// Item 2108: the Mac's disk below its floor refused a photo's upload with 507 and the phone tried it again unseen for
    /// minutes, the message "Pending". A 507 is the owner's at once, with the reason and Try again, and holds nothing.
    func testAPhotoUploadRefusedForAFullDiskIsNotSentAtOnceAndDoesNotHoldTheNext() async throws {
        daemon.failNext("/api/attachments/stream", status: 507, body: #"{"message":"the disk is nearly full"}"#)
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        try await outbox.enqueue(message("with a photo"), id: newMessageKey(), images: [Data([0xFF, 0xD8, 0xFF])])
        try await outbox.enqueue(message("after it"), id: newMessageKey(), images: [])
        try await items(outbox, "the photo's message stays, refused") { $0.count == 1 && $0.first?.phase == .failed }
        XCTAssertEqual(daemon.acceptedTexts, ["after it"])
        let current: [OutboxItem] = await outbox.current
        let held: OutboxItem = try XCTUnwrap(current.first)
        XCTAssertEqual(held.failure, .macDiskFull)
        XCTAssertEqual(daemon.count("PUT", "/api/attachments/stream"), 1, "asked once: a full disk does not pass by asking again")
        await outbox.retry(held.id)
        try await items(outbox, "sent once the owner tries again") { $0.isEmpty }
        XCTAssertEqual(daemon.acceptedTexts, ["after it", "with a photo"])
    }

    /// Item 2108: a 5xx that does not pass is tried three times, then, with no receipt at the Mac, the
    /// message says the Mac's words instead of "Pending".
    func testAServerErrorThatDoesNotPassStopsAfterThreeTries() async throws {
        for _ in 0..<3 { daemon.failNext("/api/threads/thr_1/queue", status: 500, body: #"{"message":"boom"}"#) }
        daemon.failNext("GET", path: "/api/outbox/receipt", status: 200, body: #"{"accepted":false}"#)
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        try await outbox.enqueue(message("tried"), id: newMessageKey(), images: [])
        try await clock.advancePastSleep(of: 0.5, count: 1, since: 0)
        try await clock.advancePastSleep(of: 0.5, count: 2, since: 0)
        try await items(outbox, "refused after three tries") { $0.first?.phase == .failed }
        let current: [OutboxItem] = await outbox.current
        let held: OutboxItem = try XCTUnwrap(current.first)
        XCTAssertEqual(held.failure, .refused(code: 500, detail: "boom"))
        XCTAssertEqual(daemon.count("POST", "/api/threads/thr_1/queue"), 3)
    }

    func testDeliveryVerdicts() {
        let path: String = "/api/x"
        XCTAssertEqual(deliveryVerdict(.status(path: path, code: 507, body: ""), failures: 1), .refuse)
        XCTAssertEqual(deliveryVerdict(.status(path: path, code: 413, body: ""), failures: 1), .refuse)
        XCTAssertEqual(deliveryVerdict(.status(path: path, code: 503, body: ""), failures: 2), .again)
        XCTAssertEqual(deliveryVerdict(.status(path: path, code: 503, body: ""), failures: 3), .refuse)
        XCTAssertEqual(deliveryVerdict(.status(path: path, code: 409, body: "the message is being sent already"), failures: 99), .again)
        XCTAssertEqual(deliveryVerdict(.status(path: path, code: 409, body: "the chat is being deleted"), failures: 1), .refuse)
        XCTAssertEqual(deliveryVerdict(.transport(path: path, underlying: URLError(.timedOut)), failures: 4), .again)
        XCTAssertEqual(deliveryVerdict(.transport(path: path, underlying: URLError(.timedOut)), failures: 5), .refuse)
        XCTAssertEqual(deliveryVerdict(.status(path: path, code: 400, body: ""), failures: 1), .refuse)
        // Nothing went out when the proof stopped it (item 2957): held, however many times, never refused.
        XCTAssertEqual(deliveryVerdict(.unproven(host: "mac.ts.net"), failures: 99), .hold)
        XCTAssertEqual(deliveryVerdict(.proofUnanswered(host: "mac.ts.net", detail: "403"), failures: 99), .hold)
        XCTAssertEqual(deliveryVerdict(.status(path: "/api/proof", code: 502, body: ""), failures: 99), .hold)
        XCTAssertEqual(deliveryVerdict(.daemonTooOld(host: "mac.ts.net"), failures: 99), .hold)
    }

    /// A Stop reads its route's 404 as "already over"; the proof's 404 is never that, so the Stop is not done unsent.
    func testAStopIsNotDoneWhenTheAddressHasNoProof() async throws {
        daemon.failNext("GET", path: "/api/proof", status: 404, body: #"{"detail":"Not Found"}"#)
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let outcomes: Collected = await collect(outbox)
        try await outbox.enqueue(.stop(run: "run_1", thread: "thr_1"), id: newMessageKey(), images: [])
        let daemon: FakeDaemon = daemon
        try await items(outbox, "the Stop held after the proof's 404") { $0.first?.phase == .waiting && daemon.count("GET", "/api/proof") >= 1 }
        XCTAssertTrue(outcomes.all.isEmpty, "not done: nothing was sent")
        XCTAssertEqual(daemon.count("POST", "/api/runs/run_1/cancel"), 0)
        await outbox.nudge()
        try await outcomes.wait { $0.count == 1 }
        guard case .done = outcomes.all[0] else { return XCTFail("done once sent: \(outcomes.all[0])") }
        XCTAssertEqual(daemon.count("POST", "/api/runs/run_1/cancel"), 1)
    }

    func testAMessageIsHeldWhileTheAddressDoesNotProveItselfAndSentOnceItDoes() async throws {
        daemon.provedKey = "phone.ffffffffffff." + String(repeating: "R", count: 43)
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        try await outbox.enqueue(message("held"), id: newMessageKey(), images: [])
        let daemon: FakeDaemon = daemon
        try await items(outbox, "held after the proof failed") { $0.first?.phase == .waiting && daemon.count("GET", "/api/proof") >= 1 }
        let current: [OutboxItem] = await outbox.current
        let held: OutboxItem = try XCTUnwrap(current.first)
        XCTAssertNil(held.failure, "not refused: the Mac was never sent it")
        XCTAssertEqual(held.attempts, 0, "the try that stopped at the proof is not counted")
        XCTAssertTrue(daemon.requests.allSatisfy { $0.authorization == nil }, "no request carried the key")
        XCTAssertEqual(daemon.acceptedTexts, [])
        // The address is fixed: the next look proves it and sends the message.
        daemon.provedKey = FakeDaemon.key
        await outbox.nudge()
        try await items(outbox, "sent once proven") { $0.isEmpty }
        XCTAssertEqual(daemon.acceptedTexts, ["held"])
    }

    func testAMessageTheDaemonRefusesStaysAsNotSentWithItsReasonAndDoesNotBlockTheNext() async throws {
        daemon.failNext("/api/threads/thr_1/queue", status: 409, body: #"{"detail":"the chat is being deleted"}"#)
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        try await outbox.enqueue(message("refused"), id: newMessageKey(), images: [])
        try await outbox.enqueue(message("fine"), id: newMessageKey(), images: [])
        try await items(outbox, "the refused one stays") { $0.count == 1 && $0.first?.phase == .failed }
        XCTAssertEqual(daemon.acceptedTexts, ["fine"])
        let current: [OutboxItem] = await outbox.current
        let held: OutboxItem = try XCTUnwrap(current.first)
        XCTAssertEqual(held.failure, .refused(code: 409, detail: "the chat is being deleted"), "a 409 other than 'being sent' is a refusal")
        XCTAssertEqual(held.text, "refused", "the words stay, for the composer")
        await outbox.retry(held.id)
        try await items(outbox, "sent on retry") { $0.isEmpty }
        XCTAssertEqual(daemon.acceptedTexts, ["fine", "refused"])
    }

    func testAMessageThatWaitedMoreThanADayIsNotSentByItselfAndIsSentAsANewOneWhenAsked() async throws {
        daemon.offline = true
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let key: String = newMessageKey()
        try await outbox.enqueue(message("old"), id: key, images: [])
        try await clock.advancePastSleep(of: 0.5, count: 1, since: 0)
        clock.advance(25 * 3600)
        try await items(outbox, "failed as too old") { $0.first?.phase == .failed }
        let failure: OutboxItem.Failure? = await outbox.current.first?.failure
        XCTAssertEqual(failure, .tooOld)
        daemon.offline = false
        XCTAssertEqual(daemon.acceptedTexts, [], "not sent by itself: the daemon forgot its key")
        await outbox.retry(key)
        try await items(outbox, "sent as a new one") { $0.isEmpty }
        XCTAssertEqual(daemon.acceptedTexts, ["old"])
        let sent: QueueMessage? = daemon.requests.last { $0.path.hasSuffix("/queue") }?.body.flatMap { try? JSONDecoder().decode(QueueMessage.self, from: $0) }
        XCTAssertNotEqual(sent?.key, key, "with a new key")
    }

    func testARenewedVideoUploadsItsExactBytesAndRemovesBothRecordAndMediaAfterDeliveryAndRelease() async throws {
        let bytes: Data = Data((0..<8_000).map { UInt8($0 % 251) })
        let source: URL = folder.appending(path: "renew-movie.mp4")
        try bytes.write(to: source)
        let video: OutgoingAttachment = OutgoingAttachment(name: "Walk.mp4", mediaType: "video/mp4", file: source, byteCount: bytes.count)
        let images: URL = folder.appending(path: "outbox-images")

        daemon.offline = true
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let firstKey: String = newMessageKey()
        try await outbox.enqueue(message("old video"), id: firstKey, attachments: [video])
        try await clock.advancePastSleep(of: 0.5, count: 1, since: 0)
        clock.advance(25 * 3600)
        try await items(outbox, "failed as too old") { $0.first?.phase == .failed && $0.first?.failure == .tooOld }
        daemon.offline = false
        await outbox.retry(firstKey)
        try await items(outbox, "renewed video delivered") { $0.isEmpty }
        let upload: FakeDaemon.Seen = try XCTUnwrap(daemon.requests.last { $0.path == "/api/attachments/stream" })
        XCTAssertEqual(upload.method, "PUT")
        XCTAssertEqual(upload.query, ["name": "Walk.mp4", "media_type": "video/mp4"])
        XCTAssertEqual(upload.body, bytes)
        let post: FakeDaemon.Seen = try XCTUnwrap(daemon.requests.last { $0.path == "/api/threads/thr_1/queue" })
        let sent: QueueMessage = try JSONDecoder().decode(QueueMessage.self, from: XCTUnwrap(post.body))
        XCTAssertNotEqual(sent.key, firstKey)
        XCTAssertEqual(sent.attachments.count, 1)
        XCTAssertEqual((try? FileManager.default.contentsOfDirectory(atPath: images.path)) ?? [], [])

        let sleeps: Int = clock.askedCount
        daemon.offline = true
        let secondKey: String = newMessageKey()
        try await outbox.enqueue(message("released video"), id: secondKey, attachments: [video])
        try await clock.advancePastSleep(of: 0.5, count: 1, since: sleeps)
        clock.advance(25 * 3600)
        try await items(outbox, "second failed as too old") { $0.first?.phase == .failed && $0.first?.failure == .tooOld }
        daemon.offline = false
        daemon.failNext("/api/threads/thr_1/queue", status: 422, body: #"{"detail":"no"}"#)
        await outbox.retry(secondKey)
        try await items(outbox, "renewed video refused") { $0.first?.phase == .failed && $0.first?.id != secondKey }
        let current: [OutboxItem] = await outbox.current
        let renewedId: String = try XCTUnwrap(current.first?.id)
        let released: Bool = await outbox.release(renewedId)
        XCTAssertTrue(released)
        XCTAssertEqual((try? FileManager.default.contentsOfDirectory(atPath: images.path)) ?? [], [])
    }

    func testALegacyRenewedVideoOnDiskUploadsItsExactBytesAndRemovesItsOriginalMediaOnDeliveryAndRelease() async throws {
        let bytes: Data = Data((0..<6_000).map { UInt8($0 % 251) })
        let images: URL = folder.appending(path: "outbox-images", directoryHint: .isDirectory)
        try FileManager.default.createDirectory(at: images, withIntermediateDirectories: true)

        func writeLegacyRenewed(text: String, failed: Bool) throws -> (item: OutboxItem, record: URL, media: URL) {
            let oldKey: String = newMessageKey()
            let newKey: String = newMessageKey()
            let mediaName: String = "\(oldKey)-0.media"
            let recordName: String = "\(newKey)-0.attachment"
            let media: URL = images.appending(path: mediaName)
            let record: URL = images.appending(path: recordName)
            try bytes.write(to: media)
            let stored: OutgoingAttachment = OutgoingAttachment(
                name: "Walk.mp4", mediaType: "video/mp4", file: media, byteCount: bytes.count
            ).kept(as: mediaName)
            try PropertyListEncoder().encode(stored).write(to: record, options: [.atomic])
            var item: OutboxItem = OutboxItem(
                id: newKey,
                action: .message(thread: "thr_1", text: text, images: [recordName], uploaded: [], picks: .none),
                createdAt: clock.now())
            if failed {
                item.phase = .failed
                item.failure = .refused(code: 422, detail: "no")
            }
            return (item, record, media)
        }

        let delivered = try writeLegacyRenewed(text: "legacy deliver", failed: false)
        let released = try writeLegacyRenewed(text: "legacy release", failed: true)
        try JSONEncoder().encode(OutboxFile(items: [delivered.item, released.item]))
            .write(to: folder.appending(path: "outbox.json"), options: [.atomic])

        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        await outbox.start()
        let releasedId: String = released.item.id
        try await items(outbox, "legacy delivered, failed one stays") { $0.map(\.id) == [releasedId] }
        let upload: FakeDaemon.Seen = try XCTUnwrap(daemon.requests.last { $0.path == "/api/attachments/stream" })
        XCTAssertEqual(upload.query, ["name": "Walk.mp4", "media_type": "video/mp4"])
        XCTAssertEqual(upload.body, bytes)
        XCTAssertFalse(FileManager.default.fileExists(atPath: delivered.record.path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: delivered.media.path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: released.media.path))

        let didRelease: Bool = await outbox.release(releasedId)
        XCTAssertTrue(didRelease)
        XCTAssertFalse(FileManager.default.fileExists(atPath: released.record.path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: released.media.path))
        XCTAssertEqual((try? FileManager.default.contentsOfDirectory(atPath: images.path)) ?? [], [])
    }

    func testPhotosAreKeptBesideTheFileUploadedOnceAndLetGoWhenSent() async throws {
        daemon.loseNextAnswers(1)
        let link: LinkWatcher = LinkWatcher(initial: .down)
        let outbox: Outbox = box(link, mayStartChat: { true })
        try await outbox.enqueue(message("(photo)"), id: newMessageKey(), images: [Data("jpeg-bytes".utf8)])
        let images: URL = folder.appending(path: "outbox-images")
        XCTAssertEqual((try? FileManager.default.contentsOfDirectory(atPath: images.path))?.count, 1)
        link.report(.up)
        await outbox.nudge()
        try await clock.advancePastSleep(of: 0.5, count: 1, since: 0)
        try await items(outbox, "sent") { $0.isEmpty }
        XCTAssertEqual(daemon.acceptedTexts, ["(photo)"])
        XCTAssertEqual(daemon.uploadCount, 1, "the photo was kept once though the message was sent twice")
        XCTAssertEqual((try? FileManager.default.contentsOfDirectory(atPath: images.path)) ?? [], [])
    }

    func testAMessageWhosePhotoIsGoneIsKeptWithTheReasonNeverSentShort() async throws {
        let link: LinkWatcher = LinkWatcher(initial: .down)
        let outbox: Outbox = box(link, mayStartChat: { true })
        try await outbox.enqueue(message("two photos"), id: newMessageKey(), images: [Data("a".utf8), Data("b".utf8)])
        let images: URL = folder.appending(path: "outbox-images")
        let first: String = try XCTUnwrap(try FileManager.default.contentsOfDirectory(atPath: images.path).sorted().first)
        try FileManager.default.removeItem(at: images.appending(path: first))
        link.report(.up)
        await outbox.nudge()
        try await items(outbox, "refused") { $0.first?.phase == .failed }
        let left: [OutboxItem] = await outbox.current
        XCTAssertEqual(left.first?.failure, .photoMissing(name: first))
        XCTAssertEqual(daemon.acceptedTexts, [], "not sent short of a photo")
        XCTAssertEqual(daemon.uploadCount, 0)
    }

    func testEditTakesAMessageBackWithItsPhotos() async throws {
        let outbox: Outbox = box(LinkWatcher(initial: .down), mayStartChat: { true })
        let key: String = newMessageKey()
        try await outbox.enqueue(message("words"), id: key, images: [Data("a".utf8), Data("b".utf8)])
        let back: (item: OutboxItem, photos: [Data])? = await outbox.discard(key)
        XCTAssertEqual(back?.photos.map { String(decoding: $0, as: UTF8.self) }, ["a", "b"])
        XCTAssertEqual(back?.item.text, "words")
        let left: [OutboxItem] = await outbox.current
        XCTAssertTrue(left.isEmpty)
        XCTAssertTrue(try onDisk().isEmpty)
    }

    // MARK: Edit keeps what was typed (item 3075)

    /// A refused message's Edit took only the words and the legacy JPEGs, and removed the queued copy with its typed
    /// attachments before the composer held anything: the owner's documents, sounds and videos were gone.
    func testEditOfARefusedSendKeepsItsTypedFilesAndPhotosUntilTheComposerHoldsThemAndReleasesThem() async throws {
        daemon.failNext("/api/threads/thr_1/queue", status: 422, body: #"{"detail":"no"}"#)
        daemon.failNext("/api/threads/thr_1/queue", status: 422, body: #"{"detail":"no"}"#)
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let video: Data = Data((0..<4_000).map { UInt8($0 % 251) })
        let source: URL = folder.appending(path: "composer-movie.mp4")
        try video.write(to: source)
        let typed: String = newMessageKey()
        let legacy: String = newMessageKey()
        try await outbox.enqueue(
            message("typed files"), id: typed,
            attachments: [
                OutgoingAttachment(name: "Notes.txt", mediaType: "text/plain", data: Data("notes".utf8)),
                OutgoingAttachment(name: "Walk.mp4", mediaType: "video/mp4", file: source, byteCount: video.count),
            ])
        try await items(outbox, "the typed one is refused") { $0.first?.phase == .failed }
        try await outbox.enqueue(message("old photos"), id: legacy, images: [Data("a".utf8), Data("b".utf8)])
        try await items(outbox, "both are refused") { $0.count == 2 && $0.allSatisfy { $0.phase == .failed } }

        let taken: RecoveredMessage? = await outbox.recover(typed)
        let back: RecoveredMessage = try XCTUnwrap(taken)
        XCTAssertEqual(back.item.text, "typed files")
        XCTAssertEqual(back.attachments.map(\.name), ["Notes.txt", "Walk.mp4"], "the typed attachments come back, not only the JPEGs")
        XCTAssertEqual(back.attachments.map(\.mediaType), ["text/plain", "video/mp4"])
        XCTAssertEqual(back.attachments.first?.content, .bytes(Data("notes".utf8)))
        guard case .file(let kept)? = back.attachments.last?.content else { return XCTFail("a video comes back as a file") }
        XCTAssertEqual(try Data(contentsOf: kept), video)
        let still: [OutboxItem] = await outbox.current
        XCTAssertEqual(still.map(\.id), [typed, legacy], "nothing left the outbox before the composer held it")
        XCTAssertEqual(try onDisk().map(\.id), [typed, legacy])
        XCTAssertTrue(FileManager.default.fileExists(atPath: kept.path))

        let oldPhotos: RecoveredMessage? = await outbox.recover(legacy)
        let photos: RecoveredMessage = try XCTUnwrap(oldPhotos)
        XCTAssertEqual(photos.attachments.map(\.mediaType), ["image/jpeg", "image/jpeg"], "photos kept by an older build come back too")
        XCTAssertEqual(photos.attachments.map(\.content), [.bytes(Data("a".utf8)), .bytes(Data("b".utf8))])

        let released: Bool = await outbox.release(typed)
        XCTAssertTrue(released)
        let left: [OutboxItem] = await outbox.current
        XCTAssertEqual(left.map(\.id), [legacy])
        XCTAssertEqual(try onDisk().map(\.id), [legacy])
        XCTAssertFalse(FileManager.default.fileExists(atPath: kept.path), "released with its files")
        let none: RecoveredMessage? = await outbox.recover(typed)
        XCTAssertNil(none)
    }

    func testAMessageTheOwnerTriedAgainIsNotReleasedFromUnderItsSending() async throws {
        let outbox: Outbox = box(LinkWatcher(initial: .down), mayStartChat: { true })
        let key: String = newMessageKey()
        try await outbox.enqueue(message("words"), id: key, images: [])
        let released: Bool = await outbox.release(key)
        XCTAssertFalse(released, "only a message that was not sent is let go")
        let left: [OutboxItem] = await outbox.current
        XCTAssertEqual(left.map(\.id), [key])
    }

    /// Two quick taps on Edit both read the message before either released it, so the composer got it twice.
    func testTwoTapsOnEditClaimTheMessageOnceAndTryAgainWaitsForTheComposer() async throws {
        daemon.failNext("/api/threads/thr_1/queue", status: 422, body: #"{"detail":"no"}"#)
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let key: String = newMessageKey()
        try await outbox.enqueue(
            message("words"), id: key, attachments: [OutgoingAttachment(name: "Notes.txt", mediaType: "text/plain", data: Data("notes".utf8))])
        try await items(outbox, "the message is refused") { $0.first?.phase == .failed }

        async let first: RecoveredMessage? = outbox.claim(key)
        async let second: RecoveredMessage? = outbox.claim(key)
        let taps: [RecoveredMessage?] = await [first, second]
        XCTAssertEqual(taps.compactMap { $0 }.count, 1, "of two taps only one gets the message")
        let won: RecoveredMessage = try XCTUnwrap(taps.compactMap { $0 }.first)
        XCTAssertTrue(won.isComplete)
        XCTAssertEqual(won.item.text, "words")
        XCTAssertEqual(won.attachments.map(\.name), ["Notes.txt"])

        // Until the composer holds it, the original is still whole, and nothing sends it.
        let posts: Int = daemon.count("POST", "/queue")
        await outbox.retry(key)
        let held: [OutboxItem] = await outbox.current
        XCTAssertEqual(held.map(\.phase), [.failed], "Try again does nothing on a message the composer is taking")
        XCTAssertEqual(try onDisk().map(\.id), [key])
        let again: RecoveredMessage? = await outbox.claim(key)
        XCTAssertNil(again)

        // The composer could not take all of it: the message is the outbox's again, whole, and can be claimed again.
        await outbox.unclaim(key)
        let retaken: RecoveredMessage? = await outbox.claim(key)
        XCTAssertNotNil(retaken)

        let released: Bool = await outbox.release(key)
        XCTAssertTrue(released)
        XCTAssertEqual(try onDisk(), [])
        let gone: RecoveredMessage? = await outbox.claim(key)
        XCTAssertNil(gone, "a released message cannot be claimed again")
        XCTAssertEqual(daemon.count("POST", "/queue"), posts, "nothing was sent while the composer held it")
    }

    /// A file that cannot be read was skipped with a log line and nothing else: the message looked whole, was released, and
    /// the file was lost.
    func testAFileThatCannotBeReadMakesTheRecoveryIncompleteAndTheMessageIsNotClaimed() async throws {
        daemon.failNext("/api/threads/thr_1/queue", status: 422, body: #"{"detail":"no"}"#)
        daemon.failNext("/api/threads/thr_1/queue", status: 422, body: #"{"detail":"no"}"#)
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let video: Data = Data((0..<2_000).map { UInt8($0 % 251) })
        let source: URL = folder.appending(path: "composer-movie.mp4")
        try video.write(to: source)
        let gone: String = newMessageKey()
        try await outbox.enqueue(
            message("a file is gone"), id: gone,
            attachments: [
                OutgoingAttachment(name: "Notes.txt", mediaType: "text/plain", data: Data("notes".utf8)),
                OutgoingAttachment(name: "Walk.mp4", mediaType: "video/mp4", file: source, byteCount: video.count),
            ])
        try await items(outbox, "the first is refused") { $0.first?.phase == .failed }
        let broken: String = newMessageKey()
        try await outbox.enqueue(
            message("a record is unreadable"), id: broken,
            attachments: [OutgoingAttachment(name: "Notes.txt", mediaType: "text/plain", data: Data("notes".utf8))])
        try await items(outbox, "both are refused") { $0.count == 2 && $0.allSatisfy { $0.phase == .failed } }

        let images: URL = folder.appending(path: "outbox-images")
        try FileManager.default.removeItem(at: images.appending(path: "\(gone)-1.media"))
        try Data("not a record".utf8).write(to: images.appending(path: "\(broken)-0.attachment"))

        let recoveredMedia: RecoveredMessage? = await outbox.recover(gone)
        let lostMedia: RecoveredMessage = try XCTUnwrap(recoveredMedia)
        XCTAssertEqual(lostMedia.attachments.map(\.name), ["Notes.txt"], "the readable file still comes back")
        XCTAssertEqual(lostMedia.skipped, ["\(gone)-1.attachment"], "the file that could not be read is named, not dropped in silence")
        XCTAssertFalse(lostMedia.isComplete)
        let recoveredRecord: RecoveredMessage? = await outbox.recover(broken)
        let lostRecord: RecoveredMessage = try XCTUnwrap(recoveredRecord)
        XCTAssertEqual(lostRecord.skipped, ["\(broken)-0.attachment"])
        XCTAssertFalse(lostRecord.isComplete)

        // Not complete: not claimed (the tap is told, and can be made again), and nothing leaves the outbox.
        let tapped: RecoveredMessage? = await outbox.claim(gone)
        XCTAssertEqual(tapped?.isComplete, false)
        let tappedAgain: RecoveredMessage? = await outbox.claim(gone)
        XCTAssertEqual(tappedAgain?.isComplete, false, "an incomplete message is never held by a claim")
        let left: [OutboxItem] = await outbox.current
        XCTAssertEqual(left.map(\.id), [gone, broken])
        XCTAssertEqual(try onDisk().map(\.id), [gone, broken])
    }

    // MARK: A replaced outbox is quiet before its file is taken over (item 3075)

    private func settleAsync(until holds: () async -> Bool) async throws {
        for _ in 0..<200 {
            if await holds() { return }
            try await Task.sleep(for: .milliseconds(10))
        }
        XCTFail("timed out waiting")
    }

    /// The actor is open while `quiesce` waits for the sending: a `start()` or a `retry()` in that wait cleared the
    /// suspension or started a drain, after which the outbox was not quiet when `quiesce` returned.
    func testAStartInTheWaitOfAQuiesceDoesNotStartTheOutboxAgain() async throws {
        let gate: StuckGate = StuckGate()
        let outbox: Outbox = Outbox(
            directory: folder, api: daemon.api(), link: LinkWatcher(initial: .up), clock: clock, policy: quick, jitter: { 0 },
            maySend: { _ in
                await gate.pass()
                return true
            })
        let key: String = newMessageKey()
        try await outbox.enqueue(message("held"), id: key, images: [])
        try await settleAsync { await gate.waiting == 1 }
        let busyBefore: Bool = await outbox.isBusy
        XCTAssertTrue(busyBefore, "the drain is held inside the check that lets a doing go")

        let quiet: Task<Void, Never> = Task { await outbox.quiesce() }
        try await settleAsync { await outbox.quieting > 0 }
        await outbox.start()
        await outbox.retry(key)
        try await outbox.enqueue(message("meanwhile"), id: newMessageKey(), images: [])
        let stillSuspended: Bool = await outbox.suspended
        XCTAssertTrue(stillSuspended, "a start in the wait does not lift the suspension")

        await gate.open()
        await quiet.value
        let busy: Bool = await outbox.isBusy
        let suspended: Bool = await outbox.suspended
        let quieting: Int = await outbox.quieting
        XCTAssertFalse(busy, "nothing of the outbox runs once quiesce has returned")
        XCTAssertTrue(suspended)
        XCTAssertEqual(quieting, 0)
        XCTAssertEqual(daemon.count("POST", "/queue"), 0, "nothing was sent after the quiet began")
        let left: [OutboxItem] = await outbox.current
        XCTAssertEqual(left.map(\.text), ["held", "meanwhile"], "both messages are kept, waiting, for the next owner")
        XCTAssertEqual(left.map(\.phase), [.waiting, .waiting])

        // The next start is the next owner's, and it sends.
        await outbox.start()
        try await settleAsync { daemon.count("POST", "/queue") == 2 }
        XCTAssertEqual(daemon.count("POST", "/queue"), 2)
    }

    private func settleDisk(until holds: () throws -> Bool) async throws {
        for _ in 0..<50 {
            if try holds() { return }
            try await Task.sleep(for: .milliseconds(10))
        }
    }

    /// The old outbox stopped observing and suspended without waiting for its request on the wire; the answer that came
    /// after the new outbox kept a newer message wrote the old whole file over it.
    func testAReplacementWaitsForTheOldOutboxToBeQuietSoALateAnswerCannotWriteOverANewerEntry() async throws {
        daemon.parkRequests(endingIn: ["/queue"])
        let first: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let held: String = newMessageKey()
        try await first.enqueue(message("held"), id: held, images: [])
        try await settleDisk { daemon.parkedCount == 1 }
        XCTAssertEqual(daemon.parkedCount, 1, "the send is on the wire, its answer not yet heard")

        await first.quiesce()
        let busy: Bool = await first.isBusy
        XCTAssertFalse(busy, "the replacement waited for the old outbox")
        let second: Outbox = box(LinkWatcher(initial: .down), mayStartChat: { true })
        let newer: String = newMessageKey()
        try await second.enqueue(message("newer"), id: newer, images: [])
        daemon.releaseParked()
        // The late answer: it must write nothing over the newer entry (the old outbox recorded it and wrote its file).
        try await settleDisk { try onDisk().map(\.id) != [held, newer] }
        XCTAssertEqual(try onDisk().map(\.id), [held, newer], "the held send waits, the newer message is kept")

        await second.suspend()
        let relaunched: Outbox = box(LinkWatcher(initial: .down), mayStartChat: { true })
        let again: [OutboxItem] = await relaunched.current
        XCTAssertEqual(again.map(\.id), [held, newer])
        XCTAssertEqual(again.map(\.phase), [.waiting, .waiting])
        XCTAssertEqual(again.map(\.text), ["held", "newer"])
    }

    /// The same with a receipt in flight: the wait for the Mac's receipt is stopped, and what it held stays for the next owner.
    func testAReplacementCancelsAHeldReceiptAndTheNextOutboxKeepsTheMessageAndANewerOne() async throws {
        let path: String = "/api/threads/thr_1/queue"
        daemon.failNext(path, status: 409, body: #"{"detail":"the message is being sent already"}"#)
        daemon.parkRequests(endingIn: ["/api/outbox/receipt"])
        let first: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let held: String = newMessageKey()
        try await first.enqueue(message("held"), id: held, images: [])
        try await clock.waitForSleep(of: 5, count: 1, since: 0)
        clock.advance(5)
        try await settleDisk { daemon.parkedCount == 1 }
        XCTAssertEqual(daemon.parkedCount, 1, "the receipt is being asked for")

        await first.quiesce()
        let busy: Bool = await first.isBusy
        XCTAssertFalse(busy)
        let second: Outbox = box(LinkWatcher(initial: .down), mayStartChat: { true })
        let newer: String = newMessageKey()
        try await second.enqueue(message("newer"), id: newer, images: [])
        daemon.releaseParked()
        try await settleDisk { try onDisk().map(\.id) != [held, newer] }
        XCTAssertEqual(try onDisk().map(\.id), [held, newer])

        await second.suspend()
        let relaunched: Outbox = box(LinkWatcher(initial: .down), mayStartChat: { true })
        let again: [OutboxItem] = await relaunched.current
        XCTAssertEqual(again.map(\.id), [held, newer])
        XCTAssertEqual(daemon.acceptedTexts, [], "nothing was posted twice")
    }

    func testAFileThatCannotBeReadIsKeptAsideNotLost() throws {
        try Data("not json".utf8).write(to: folder.appending(path: "outbox.json"))
        XCTAssertEqual(try Outbox.read(folder.appending(path: "outbox.json")), [])
        XCTAssertTrue(FileManager.default.fileExists(atPath: folder.appending(path: "outbox.unreadable.json").path))
    }

    func testUnreadableFilesKeepTheirBytesAndNoticeAcrossRelaunchAndDismissal() async throws {
        let file = folder.appending(path: "outbox.json")
        let one = Data("first broken file".utf8), two = Data("second broken file".utf8)
        let link = LinkWatcher(initial: .down)
        try one.write(to: file)
        let first = box(link, mayStartChat: { true })
        let firstNotice = await first.readNotice
        XCTAssertNotNil(firstNotice)
        try await first.enqueue(message("new"), id: newMessageKey(), images: [])
        await first.suspend()
        let next = box(link, mayStartChat: { true })
        let replay = await next.readNotice
        XCTAssertEqual(replay, firstNotice, "a valid new queue must not hide the warning after relaunch")
        let archive = folder.appending(path: "outbox.unreadable.json")
        XCTAssertEqual(try Data(contentsOf: archive), one)
        try two.write(to: file)
        let third = box(link, mayStartChat: { true })
        let current = await third.readNotice
        let latest = try XCTUnwrap(current)
        XCTAssertNotEqual(latest, firstNotice)
        let stream = await third.readNotices()
        var iterator = stream.makeAsyncIterator()
        let initial = await iterator.next()
        XCTAssertEqual(initial, .some(latest), "a new subscriber gets the warning even with an empty queue")
        try await third.dismissReadNotice(try XCTUnwrap(firstNotice))
        let afterStaleTap = await third.readNotice
        XCTAssertEqual(afterStaleTap, latest, "an older screen cannot dismiss a new incident")
        try await third.dismissReadNotice(latest)
        let relaunched = box(link, mayStartChat: { true })
        let afterDismiss = await relaunched.readNotice
        XCTAssertNil(afterDismiss)
        let archives = try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)
            .filter { $0.lastPathComponent.hasPrefix("outbox.unreadable") }
        XCTAssertEqual(archives.count, 2)
        XCTAssertEqual(Set(try archives.map { try Data(contentsOf: $0) }), [one, two])
    }

    func testNewerSchemaIsNotDecodedAsCorruptAndRejectsBothAttachmentPathsUntilCompatible() async throws {
        let file = folder.appending(path: "outbox.json")
        let bytes = Data(#"{"schema":999,"items":[{"future-only":true}]}"#.utf8)
        try bytes.write(to: file)
        let key = newMessageKey()
        let link = LinkWatcher(initial: .down)
        let first = box(link, mayStartChat: { true })
        let notice = await first.readNotice
        let outbox = box(link, mayStartChat: { true })
        let replay = await outbox.readNotice
        XCTAssertNotNil(notice)
        XCTAssertEqual(replay, notice)
        await outbox.start()
        let image = Data([1, 2])
        do { try await outbox.enqueue(message("one"), id: key, images: [image]); XCTFail("wrote over a newer queue") } catch {}
        let attachment = OutgoingAttachment(name: "sample.bin", mediaType: "application/octet-stream", data: image)
        do { try await outbox.enqueue(message("two"), id: key, attachments: [attachment]); XCTFail("created an attachment for a blocked queue") } catch {}
        XCTAssertEqual(try Data(contentsOf: file), bytes)
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: folder.path), ["outbox.json"])
        try await outbox.dismissReadNotice(try XCTUnwrap(replay))
        let afterDismiss = box(link, mayStartChat: { true })
        let quiet = await afterDismiss.readNotice
        XCTAssertNil(quiet, "dismissal acknowledges this file, not permission to write over it")
        XCTAssertThrowsError(try Outbox.read(file))
        XCTAssertEqual(try Data(contentsOf: file), bytes)
        try JSONEncoder().encode(OutboxFile(items: [])).write(to: file, options: .atomic)
        try await outbox.enqueue(message("three"), id: key, images: [])
        let released = await outbox.readNotice
        XCTAssertNil(released)
        XCTAssertEqual(try onDisk().map(\.text), ["three"])
        await outbox.suspend()
    }

    func testAnOlderSchemaIsKeptAsideAndTheQueueGoesOn() async throws {
        let file = folder.appending(path: "outbox.json")
        let bytes = Data(#"{"schema":1,"items":[{"old-only":true}]}"#.utf8)
        try bytes.write(to: file)
        XCTAssertLessThan(1, OutboxFile.schema)
        let outbox = box(LinkWatcher(initial: .down), mayStartChat: { true })
        let notice = await outbox.readNotice
        XCTAssertNotNil(notice, "the owner is told the old queue was not read")
        XCTAssertEqual(try Data(contentsOf: folder.appending(path: "outbox.unreadable.json")), bytes)
        try await outbox.enqueue(message("after"), id: newMessageKey(), images: [])
        XCTAssertEqual(try onDisk().map(\.text), ["after"])
        await outbox.suspend()
    }

    func testUnarchivableCorruptionDoesNotBecomeAnEmptyWritableQueue() async throws {
        let file = folder.appending(path: "outbox.json")
        let bytes = Data("invalid queue".utf8)
        try bytes.write(to: file)
        try FileManager.default.setAttributes([.posixPermissions: 0o500], ofItemAtPath: folder.path)
        defer { try? FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: folder.path) }
        XCTAssertThrowsError(try Outbox.read(file))
        let outbox = box(LinkWatcher(initial: .down), mayStartChat: { true })
        let warning = await outbox.readNotice
        XCTAssertNotNil(warning)
        do { try await outbox.enqueue(message("blocked"), id: newMessageKey(), images: []); XCTFail("failed archive let a write through") } catch {}
        XCTAssertEqual(try Data(contentsOf: file), bytes)
        try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: folder.path)
        try await outbox.enqueue(message("queued"), id: newMessageKey(), images: [])
        XCTAssertEqual(try Data(contentsOf: folder.appending(path: "outbox.unreadable.json")), bytes)
        XCTAssertEqual(try onDisk().map(\.text), ["queued"])
        await outbox.suspend()
    }

    /// Item 2371: a file iOS keeps closed (data protection before the first unlock, here a file the process may not read)
    /// was taken as empty, and the next write put a new message over the unsent ones it held.
    func testAFileThatCannotBeOpenedIsNeverWrittenOverAndIsTakenInOnceItCanBe() async throws {
        let link: LinkWatcher = LinkWatcher(initial: .down)
        let first: Outbox = box(link, mayStartChat: { true })
        for text in ["one", "two"] { try await first.enqueue(message(text), id: newMessageKey(), images: []) }
        await first.suspend()
        let path: String = folder.appending(path: "outbox.json").path
        try FileManager.default.setAttributes([.posixPermissions: 0o000], ofItemAtPath: path)
        defer { try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: path) }
        let second: Outbox = box(link, mayStartChat: { true })
        let empty: [OutboxItem] = await second.current
        XCTAssertTrue(empty.isEmpty)
        do {
            try await second.enqueue(message("three"), id: newMessageKey(), images: [])
            XCTFail("a message was written over a file that could not be read")
        } catch {}
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: path)
        XCTAssertEqual(try onDisk().map(\.text), ["one", "two"], "the file was not written over")
        try await second.enqueue(message("three"), id: newMessageKey(), images: [])
        let held: [OutboxItem] = await second.current
        XCTAssertEqual(held.map(\.text), ["one", "two", "three"])
        XCTAssertEqual(try onDisk().map(\.text), ["one", "two", "three"])
    }

    /// Item 2435: a `suspend` that came while the outbox waited on its way to a sending let it go on, write its file and
    /// send. The test above lost its file to such a write (the new file came after the chmod, readable again).
    func testASuspendThatComesWhileTheOutboxIsOnItsWayStopsItBeforeItWritesOrSends() async throws {
        let gate: Gate = Gate()
        let outbox: Outbox = Outbox(
            directory: folder, api: daemon.api(), link: LinkWatcher(initial: .up), clock: clock, policy: quick, jitter: { 0 },
            maySend: { _ in await gate.pass() })
        try await outbox.enqueue(message("one"), id: newMessageKey(), images: [])
        await gate.reached()
        await outbox.suspend()
        let path: String = folder.appending(path: "outbox.json").path
        let before: Int = try XCTUnwrap(try FileManager.default.attributesOfItem(atPath: path)[.systemFileNumber] as? Int)
        await gate.open()
        for _ in 0..<500 where await outbox.isBusy { try await Task.sleep(for: .milliseconds(10)) }
        let busy: Bool = await outbox.isBusy
        XCTAssertFalse(busy, "the outbox stopped")
        XCTAssertEqual(daemon.count("POST", "/queue"), 0, "nothing was sent after the suspend")
        let after: Int = try XCTUnwrap(try FileManager.default.attributesOfItem(atPath: path)[.systemFileNumber] as? Int)
        XCTAssertEqual(after, before, "the file was not written after the suspend")
        let left: [OutboxItem] = await outbox.current
        XCTAssertEqual(left.map(\.phase), [.waiting])
    }

    func testWhatIsSentAsTheAppLeavesGoesFirstAndWhatCannotGoIsSaid() async throws {
        let link: LinkWatcher = LinkWatcher(initial: .up)
        let outbox: Outbox = box(link, mayStartChat: { true })
        let nothing: Bool = await outbox.finish(within: 20)
        XCTAssertTrue(nothing, "nothing waits: the app leaves at once")
        try await outbox.enqueue(message("one"), id: newMessageKey(), images: [])
        await outbox.start()
        let arrived: Bool = await outbox.finish(within: 20)
        XCTAssertTrue(arrived)
        XCTAssertEqual(daemon.acceptedTexts, ["one"])

        link.report(.down)
        try await outbox.enqueue(message("two"), id: newMessageKey(), images: [])
        let asked: Int = clock.askedCount
        async let late: Bool = outbox.finish(within: 20)
        try await clock.advancePastSleep(of: 20, count: 1, since: asked)
        let reached: Bool = await late
        XCTAssertFalse(reached, "the time iOS gave ran out before the Mac was reached")
        let kept: [OutboxItem] = await outbox.current
        XCTAssertEqual(kept.map(\.phase), [.waiting], "it stays for the next opening")

        let waits: Task<Bool, Never> = Task { await outbox.finish(within: 20) }
        waits.cancel()
        let cut: Bool = await waits.value
        XCTAssertFalse(cut, "iOS wanted its time back: the wait ends at once")
    }

    /// A Stop leaves nothing behind when the Mac refuses it, and still did not arrive.
    func testAStopRefusedAsTheAppLeavesIsSaid() async throws {
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        daemon.failNext("/api/runs/run_1/cancel", status: 422, body: #"{"detail":"no"}"#)
        try await outbox.enqueue(.stop(run: "run_1", thread: "thr_1"), id: newMessageKey(), images: [])
        let arrived: Bool = await outbox.finish(within: 20)
        XCTAssertFalse(arrived)
        let kept: [OutboxItem] = await outbox.current
        XCTAssertEqual(kept, [])
    }

    /// The Mac is taking the message already: the phone need not stay awake for the receipt.
    func testAMessageTheMacIsTakingDoesNotHoldTheAppThatLeaves() async throws {
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let path: String = "/api/threads/thr_1/queue"
        daemon.failNext(path, status: 409, body: #"{"detail":"the message is being sent already"}"#)
        daemon.failNext("GET", path: "/api/outbox/receipt", status: 200, body: #"{"accepted":false}"#)
        try await outbox.enqueue(message("one"), id: newMessageKey(), images: [])
        await outbox.start()
        let arrived: Bool = await outbox.finish(within: 20)
        XCTAssertTrue(arrived)
        let kept: [OutboxItem] = await outbox.current
        XCTAssertEqual(kept.count, 1, "its receipt is still asked for")
    }

    // MARK: Doings that say the same twice

    func testAnAnswerAlreadyGivenElsewhereIsAnOutcomeNotAFailure() async throws {
        daemon.decideElsewhere("apr_mac", status: "denied")
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let outcomes: Collected = await collect(outbox)
        try await outbox.enqueue(.decision(approval: "apr_ok", run: "run_1", thread: "thr_1", approve: true, note: "", remember: false), id: newMessageKey(), images: [])
        try await outbox.enqueue(.decision(approval: "apr_mac", run: "run_1", thread: "thr_1", approve: true, note: "", remember: false), id: newMessageKey(), images: [])
        try await outcomes.wait { $0.count == 2 }
        guard case .answered(_, "approved") = outcomes.all[0] else { return XCTFail("answered: \(outcomes.all[0])") }
        guard case .expired(_, "denied") = outcomes.all[1] else { return XCTFail("already decided on the Mac: \(outcomes.all[1])") }
    }

    /// Item 4423: the files are on the Mac before the answer names them, also when the app was closed in between.
    func testAnAnswerGoesWithItsFilesAfterAnOfflineRestart() async throws {
        let link: LinkWatcher = LinkWatcher(initial: .down)
        let first: Outbox = box(link, mayStartChat: { true })
        let photo: OutgoingAttachment = OutgoingAttachment(name: "Label.jpg", mediaType: "image/jpeg", data: Data([0xFF, 0xD8, 0xFF]))
        try await first.enqueue(
            .answer(approval: "apr_ok", run: "run_1", thread: "thr_1", note: "This port", images: [], uploaded: []), id: newMessageKey(), attachments: [photo])
        let kept: [OutboxItem] = await first.current
        XCTAssertEqual(pendingChoice("apr_ok", in: kept), "This port")
        await first.suspend()
        let next: Outbox = box(link, mayStartChat: { true })
        let outcomes: Collected = await collect(next)
        link.report(.up)
        await next.start()
        try await outcomes.wait { $0.count == 1 }
        guard case .answered(_, "approved") = outcomes.all[0] else { return XCTFail("answered: \(outcomes.all[0])") }
        XCTAssertEqual(daemon.count("PUT", "/api/attachments/stream"), 1)
        let sent: FakeDaemon.Seen = try XCTUnwrap(daemon.requests.first { $0.path == "/api/approvals/apr_ok/decision" })
        let body: [String: JSONValue] = try JSONDecoder().decode([String: JSONValue].self, from: XCTUnwrap(sent.body))
        XCTAssertEqual(body["attachments"], .array([.string("att_1")]))
        XCTAssertEqual(body["note"], .string("This port"))
        let images: [String] = (try? FileManager.default.contentsOfDirectory(atPath: folder.appending(path: "outbox-images").path)) ?? []
        XCTAssertTrue(images.isEmpty, "the phone keeps no copy: \(images)")
    }

    /// Item 4190: the Mac took the answer and its reply was lost, so the next try finds the card closed by this very answer.
    /// A card closed with other words meanwhile was closed by someone else.
    func testAnAnswerWhoseReplyWasLostIsThisPhonesOwn() async throws {
        for (approve, note, status) in [(true, "Two seats", "approved"), (false, "", "denied")] {
            let card: String = "apr_\(status)"
            daemon.loseNextAnswers(1)
            let slept: Int = clock.askedCount
            let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
            let outcomes: Collected = await collect(outbox)
            try await outbox.enqueue(.decision(approval: card, run: "run_1", thread: "thr_1", approve: approve, note: note, remember: false), id: newMessageKey(), images: [])
            try await clock.advancePastSleep(of: 0.5, count: 1, since: slept)
            try await outcomes.wait { $0.count == 1 }
            guard case .answered(_, status)? = outcomes.all.first else { return XCTFail("the Mac took it: \(outcomes.all)") }
            XCTAssertEqual(daemon.count("POST", "/api/approvals/\(card)/decision"), 2, "one answer lost, one refused")
        }
        let elsewhere: ApprovalRecord = ApprovalRecord(
            id: "a", runId: "r", createdAt: 1, status: "approved", tool: "ask_user", summary: "", severity: "question", args: nil, note: "One seat",
            keptUntil: nil, decidedBy: nil)
        XCTAssertTrue(holdsDecision(elsewhere, approve: true, note: " One seat"))
        XCTAssertFalse(holdsDecision(elsewhere, approve: true, note: "Two seats"))
        XCTAssertFalse(holdsDecision(elsewhere, approve: false, note: ""))
    }

    func testAStopOfARunAlreadyOverIsDoneNotFailed() async throws {
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let outcomes: Collected = await collect(outbox)
        try await outbox.enqueue(.stop(run: "run_gone", thread: "thr_1"), id: newMessageKey(), images: [])
        try await outcomes.wait { $0.count == 1 }
        guard case .done = outcomes.all[0] else { return XCTFail("done: \(outcomes.all[0])") }
    }

    /// Item 3952: what the owner said aloud in a call goes to the Mac as spoken, alone or into the run at work, also after
    /// the app was closed before it left; a typed message says nothing of it.
    func testWordsSaidInACallGoToTheMacAsSpoken() async throws {
        let first: Outbox = box(LinkWatcher(initial: .down), mayStartChat: { true })
        try await first.enqueueSpoken(message("Mail Ayşe"), id: newMessageKey(), attachments: [])
        try await first.enqueueSpoken(.steer(run: "run_1", thread: "thr_1", text: "And Ali", images: [], uploaded: []), id: newMessageKey(), attachments: [])
        try await first.enqueue(message("Typed"), id: newMessageKey(), attachments: [])
        let file: OutboxFile = try JSONDecoder().decode(OutboxFile.self, from: Data(contentsOf: folder.appending(path: "outbox.json")))
        XCTAssertEqual(file.items.map(\.spoken), [true, true, nil])
        XCTAssertEqual(file.items.map { $0.with(uploaded: ["att"]).spoken }, [true, true, nil], "kept as its files go up")
        await first.quiesce()
        let again: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        await again.start()
        try await items(again, "all sent") { $0.isEmpty }
        let sent: [[String: Any]] = try daemon.bodies("POST", "/api/threads/thr_1/queue").map {
            try XCTUnwrap(JSONSerialization.jsonObject(with: $0) as? [String: Any])
        }
        XCTAssertEqual(sent.map { $0["spoken"] as? Bool }, [true, true, nil])
    }

    /// Plan §11 and item 2441: a steer kept by a build before routing keeps its kind. Its run ended meanwhile, so it is
    /// refused as a steer and never goes to the queue under the same key; one made now is routed instead.
    func testASteerKeptByABuildBeforeRoutingStillGoesStraightToItsRun() async throws {
        let made: OutboxItem = OutboxItem(
            id: newMessageKey(), action: .steer(run: "run_gone", thread: "thr_1", text: "Use the second clinic", images: [], uploaded: []),
            createdAt: clock.now())
        XCTAssertEqual(made.routesSteer, true, "a steer made now is routed")
        // The file as the build before wrote it: the same item with no `routesSteer`.
        var file: [String: Any] = try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(OutboxFile(items: [made]))) as? [String: Any])
        var fields: [String: Any] = try XCTUnwrap((file["items"] as? [[String: Any]])?.first)
        fields.removeValue(forKey: "routesSteer")
        file["items"] = [fields]
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try JSONSerialization.data(withJSONObject: file).write(to: folder.appending(path: "outbox.json"))
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let kept: [OutboxItem] = await outbox.current
        XCTAssertEqual(kept.count, 1)
        XCTAssertNil(kept.first?.routesSteer, "kept by the build before")
        await outbox.start()
        try await items(outbox, "refused as a steer") { $0.first?.phase == .failed }
        let held: [OutboxItem] = await outbox.current
        XCTAssertEqual(held.first?.failure, .runEnded(detail: "the run is not active"))
        // The chat draws it as refused, with the reason, for the owner to send as a new message.
        let refused: OutboxItem = try XCTUnwrap(held.first)
        XCTAssertEqual(delivery(of: refused, online: true), .rejected(.runEnded(detail: "the run is not active")))
        XCTAssertEqual(daemon.count("POST", "/api/threads/thr_1/queue"), 0, "never sent to the queue by itself")
        // The owner's Send as a new message: a new item under a new key goes to the queue, never the old key again.
        let fresh: String? = await outbox.sendAsMessage(refused.id)
        XCTAssertNotNil(fresh)
        XCTAssertNotEqual(fresh, refused.id, "a new item with a new key")
        try await items(outbox, "sent as a message") { $0.isEmpty }
        XCTAssertEqual(daemon.count("POST", "/api/threads/thr_1/queue"), 1)
        let body: Data? = daemon.requests.last { $0.path == "/api/threads/thr_1/queue" }?.body
        let sent: QueueMessage? = body.flatMap { try? JSONDecoder().decode(QueueMessage.self, from: $0) }
        XCTAssertEqual(sent?.key, fresh)
        XCTAssertEqual(sent?.text, "Use the second clinic")
    }

    func testANewChatWaitsUntilTheListIsLive() async throws {
        let live: Flag = Flag()
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { live.value })
        try await outbox.enqueue(.newChat(text: "A new chat", images: [], uploaded: [], start: nil, agent: nil), id: newMessageKey(), images: [])
        try await clock.advancePastSleep(of: 5, count: 1, since: 0)
        XCTAssertEqual(daemon.count("POST", "/api/runs"), 0, "not sent onto a list that is not live")
        let kind: SendingKind? = await outbox.current.first?.kind
        XCTAssertEqual(kind, .run)
    }

    /// Item 3639: with the Mac reachable and the list not live, a Stop stood behind the new chat that waits for the list.
    func testAStopPassesANewChatThatWaitsForTheListAndTheMessagesKeepTheirOrder() async throws {
        let live: Flag = Flag()
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { live.value })
        try await outbox.enqueue(.newChat(text: "A new chat", images: [], uploaded: [], start: nil, agent: nil), id: newMessageKey(), images: [])
        try await outbox.enqueue(message("after it"), id: newMessageKey(), images: [])
        try await outbox.enqueue(.stop(run: "run_2", thread: "thr_2"), id: newMessageKey(), images: [])
        try await items(outbox, "the stop went") { items in !items.contains { if case .stop = $0.action { true } else { false } } }
        XCTAssertEqual(daemon.count("POST", "/api/runs/run_2/cancel"), 1)
        XCTAssertEqual(daemon.count("POST", "/queue"), 0, "the message stays behind the new chat")
        let kinds: [SendingKind?] = await outbox.current.map(\.kind)
        XCTAssertEqual(kinds, [.run, .queue], "in the order they were made")
        live.value = true
        await outbox.nudge()
        try await items(outbox, "all sent") { $0.isEmpty }
        let sent: [String] = daemon.requests.filter { $0.method == "POST" }.map(\.path)
        XCTAssertEqual(sent, ["/api/runs/run_2/cancel", "/api/runs", "/api/threads/thr_1/queue"])
    }

    // MARK: The lane of a Stop and an answer (item 3889)

    private func answer(_ approval: String) -> OutboxItem.Action {
        .decision(approval: approval, run: "run_1", thread: "thr_1", approve: true, note: "", remember: false)
    }

    private func parked(_ count: Int) async throws {
        for _ in 0..<500 where daemon.parkedCount < count { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertEqual(daemon.parkedCount, count)
    }

    func testAStopAndAnAnswerLeaveAtOnceWhileAFileUploadHangsAndTheMessagesKeepTheirOrder() async throws {
        daemon.parkRequests(endingIn: ["/api/attachments/stream"])
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        try await outbox.enqueue(message("with a photo"), id: newMessageKey(), images: [Data([0xFF, 0xD8])])
        try await outbox.enqueue(message("after it"), id: newMessageKey(), images: [])
        try await parked(1)
        let pressed: ContinuousClock.Instant = ContinuousClock.now
        try await outbox.enqueue(.stop(run: "run_2", thread: "thr_2"), id: newMessageKey(), images: [])
        try await outbox.enqueue(answer("apr_1"), id: newMessageKey(), images: [])
        for _ in 0..<500 where daemon.count("POST", "/cancel") == 0 { try await Task.sleep(for: .milliseconds(5)) }
        XCTAssertLessThan(ContinuousClock.now - pressed, .seconds(1))
        try await items(outbox, "both left while the upload hangs") { $0.count == 2 && $0.allSatisfy(\.isMessage) }
        XCTAssertEqual(daemon.count("POST", "/api/approvals/apr_1/decision"), 1)
        XCTAssertEqual(daemon.count("POST", "/queue"), 0)
        daemon.releaseParked()
        try await items(outbox, "the messages went") { $0.isEmpty }
        XCTAssertEqual(daemon.acceptedTexts, ["with a photo", "after it"])
        XCTAssertEqual(daemon.count("POST", "/cancel"), 1)
    }

    func testWhatHadNotLeftThePhoneWhenItsChatWasStoppedStaysNotSentUntilTheOwnerTriesAgain() async throws {
        daemon.parkRequests(endingIn: ["/api/attachments/stream"])
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let photo: String = newMessageKey()
        let words: String = newMessageKey()
        try await outbox.enqueue(message("with a photo"), id: photo, images: [Data([0xFF, 0xD8])])
        try await outbox.enqueue(message("after it"), id: words, images: [])
        try await parked(1)
        try await outbox.enqueue(.stop(run: "run_1", thread: "thr_1"), id: newMessageKey(), images: [])
        try await items(outbox, "the Stop left and both messages stay") { $0.map(\.id) == [photo, words] && $0.allSatisfy { $0.failure == .heldByStop } }
        XCTAssertEqual(daemon.count("POST", "/cancel"), 1)
        daemon.releaseParked()
        for _ in 0..<200 where await outbox.isBusy { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertEqual(daemon.count("POST", "/queue"), 0, "nothing starts work after the Stop")
        await outbox.retry(photo)
        try await items(outbox, "the photo's message went") { $0.map(\.id) == [words] }
        await outbox.retry(words)
        try await items(outbox, "both went") { $0.isEmpty }
        XCTAssertEqual(daemon.acceptedTexts, ["with a photo", "after it"])
    }

    func testAQueuedMessageSentNowBeforeTheStopDoesNotStartAfterIt() async throws {
        daemon.parkRequests(endingIn: ["/api/attachments/stream"])
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let other: String = newMessageKey()
        try await outbox.enqueue(message("with a photo"), id: newMessageKey(), images: [Data([0xFF, 0xD8])])
        try await parked(1)
        try await outbox.enqueue(.sendQueuedNow(thread: "thr_1", message: "q_1"), id: newMessageKey(), images: [])
        try await outbox.enqueue(.steerQueued(thread: "thr_1", message: "q_2"), id: newMessageKey(), images: [])
        try await outbox.enqueue(.resumeQueue(thread: "thr_1"), id: newMessageKey(), images: [])
        try await outbox.enqueue(.resumeQueue(thread: "thr_2"), id: other, images: [])
        try await outbox.enqueue(.stop(run: "run_1", thread: "thr_1"), id: newMessageKey(), images: [])
        // The other chat's word may be gone already: it waits for nothing once the Stop took this chat's.
        try await items(outbox, "the Stop took every word of its chat") {
            !$0.contains { $0.phase == .waiting && $0.id != other }
        }
        daemon.releaseParked()
        try await items(outbox, "the other chat's went") { $0.count == 1 && $0[0].isMessage }
        XCTAssertEqual(daemon.count("POST", "/now") + daemon.count("POST", "/steer"), 0)
        XCTAssertEqual(daemon.count("POST", "/api/threads/thr_1/queue/resume"), 0)
        XCTAssertEqual(daemon.count("POST", "/api/threads/thr_2/queue/resume"), 1)
    }

    /// Item 4423: sent after the Stop, the answer would go on with the work the owner just ended.
    func testAnAnswerWhoseFilesWereStillGoingWhenItsChatWasStoppedIsNotSent() async throws {
        daemon.parkRequests(endingIn: ["/api/attachments/stream"])
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let outcomes: Collected = await collect(outbox)
        let photo: OutgoingAttachment = OutgoingAttachment(name: "Label.jpg", mediaType: "image/jpeg", data: Data([0xFF, 0xD8, 0xFF]))
        try await outbox.enqueue(
            .answer(approval: "apr_ok", run: "run_1", thread: "thr_1", note: "This port", images: [], uploaded: []), id: newMessageKey(), attachments: [photo])
        try await parked(1)
        try await outbox.enqueue(.stop(run: "run_1", thread: "thr_1"), id: newMessageKey(), images: [])
        try await items(outbox, "the Stop left and took the answer") { $0.isEmpty }
        daemon.releaseParked()
        try await outcomes.wait { $0.contains { if case .refused(_, .heldByStop) = $0 { true } else { false } } }
        XCTAssertEqual(daemon.count("POST", "/api/approvals/apr_ok/decision"), 0)
        XCTAssertEqual(daemon.count("POST", "/cancel"), 1)
    }

    func testAMessageWhoseUploadFailedBeforeTheStopIsHeldTooAlsoAfterTheAppWasGone() async throws {
        daemon.failNext("/api/attachments/stream", status: 503, body: "{}")
        let first: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let photo: String = newMessageKey()
        try await first.enqueue(message("with a photo"), id: photo, images: [Data([0xFF, 0xD8])])
        try await items(first, "the upload failed once") { $0.first?.phase == .waiting && $0.first?.attempts == 1 }
        await first.quiesce()
        let outbox: Outbox = box(LinkWatcher(initial: .down), mayStartChat: { true })
        try await outbox.enqueue(.stop(run: "run_1", thread: "thr_1"), id: newMessageKey(), images: [])
        try await items(outbox, "the message is held") { $0.first(where: { $0.id == photo })?.failure == .heldByStop }
        XCTAssertEqual(daemon.count("POST", "/queue"), 0)
    }

    func testAMessageThatWasOnItsWayOnceIsLeftToTheMacByAStop() async throws {
        daemon.failNext("/api/threads/thr_1/queue", status: 503, body: "{}")
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let words: String = newMessageKey()
        try await outbox.enqueue(message("maybe there"), id: words, images: [])
        try await items(outbox, "the try failed") { $0.first?.phase == .waiting && $0.first?.attempts == 1 }
        try await outbox.enqueue(.stop(run: "run_1", thread: "thr_1"), id: newMessageKey(), images: [])
        try await items(outbox, "both went") { $0.isEmpty }
        XCTAssertEqual(daemon.acceptedTexts, ["maybe there"])
    }

    /// Item 3918: the Stop can overtake a message whose request is under way, so it names it, and nothing sent later.
    func testAStopNamesTheMessagesOfItsChatThatMayComeAfterIt() async throws {
        daemon.parkRequests(endingIn: ["/api/threads/thr_1/queue"])
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        let words: String = newMessageKey()
        try await outbox.enqueue(message("on its way"), id: words, images: [])
        try await parked(1)
        try await outbox.enqueue(.stop(run: "run_1", thread: "thr_1"), id: newMessageKey(), images: [])
        try await outbox.enqueue(.stop(run: "run_2", thread: "thr_2"), id: newMessageKey(), images: [])
        try await items(outbox, "both Stops left") { $0.map(\.id) == [words] }
        XCTAssertEqual(
            try daemon.bodies("POST", "/cancel").map { try JSONDecoder().decode([String: [String]].self, from: $0) },
            [["on_the_way": [words]], ["on_the_way": []]])
        daemon.releaseParked()
        try await items(outbox, "the message went") { $0.isEmpty }
    }

    func testAMessageMadeAfterAStopDoesNotReachTheMacBeforeIt() async throws {
        daemon.parkRequests(endingIn: ["/cancel"])
        let outbox: Outbox = box(LinkWatcher(initial: .up), mayStartChat: { true })
        try await outbox.enqueue(.stop(run: "run_1", thread: "thr_1"), id: newMessageKey(), images: [])
        try await outbox.enqueue(message("instead"), id: newMessageKey(), images: [])
        try await parked(1)
        try await clock.waitForSleep(of: 30, count: 1, since: 0)
        XCTAssertEqual(daemon.count("POST", "/queue"), 0, "the Mac would stop what was said after the Stop")
        daemon.releaseParked()
        try await items(outbox, "both went") { $0.isEmpty }
        XCTAssertEqual(daemon.requests.filter { $0.method == "POST" }.map(\.path), ["/api/runs/run_1/cancel", "/api/threads/thr_1/queue"])
    }

    func testBothLanesComeBackFromDiskAfterTheLinkAndTheAppWereGoneAndSendOnce() async throws {
        let link: LinkWatcher = LinkWatcher(initial: .down)
        let first: Outbox = box(link, mayStartChat: { true })
        try await first.enqueue(message("typed offline"), id: newMessageKey(), images: [Data([0xFF, 0xD8])])
        try await first.enqueue(.stop(run: "run_2", thread: "thr_2"), id: newMessageKey(), images: [])
        try await first.enqueue(answer("apr_1"), id: newMessageKey(), images: [])
        try await first.enqueue(answer("apr_1"), id: newMessageKey(), images: [])
        await first.quiesce()
        XCTAssertEqual(try onDisk().count, 4)
        daemon.parkRequests(endingIn: ["/api/attachments/stream"])
        link.report(.up)
        let second: Outbox = box(link, mayStartChat: { true })
        let outcomes: Collected = await collect(second)
        await second.start()
        try await outcomes.wait { $0.count == 3 }
        guard case .done = outcomes.all[0], case .answered = outcomes.all[1], case .expired(_, let status) = outcomes.all[2]
        else { return XCTFail("the stop, the answer, then the second answer as already decided: \(outcomes.all)") }
        XCTAssertEqual(status, "approved")
        try await parked(1)
        daemon.releaseParked()
        try await items(second, "the message went") { $0.isEmpty }
        XCTAssertEqual(daemon.acceptedTexts, ["typed offline"])
        XCTAssertEqual(daemon.count("POST", "/cancel"), 1)
        XCTAssertEqual(daemon.count("POST", "/queue"), 1)
    }
}

/// Holds callers until it is opened, and cannot be cancelled out of the wait (a drain stuck where a quiesce cannot reach it).
actor StuckGate {
    private var isOpen: Bool = false
    private var held: [CheckedContinuation<Void, Never>] = []

    var waiting: Int { held.count }

    func pass() async {
        if isOpen { return }
        await withCheckedContinuation { held.append($0) }
    }

    func open() {
        isOpen = true
        for continuation in held { continuation.resume() }
        held = []
    }
}

/// What an outbox told, for the test to read.
final class Collected: @unchecked Sendable {
    private let lock: NSLock = NSLock()
    private var seen: [OutboxOutcome] = []
    private var watchers: [UUID: AsyncStream<Void>.Continuation] = [:]
    var task: Task<Void, Never>?

    deinit { task?.cancel() }

    var all: [OutboxOutcome] { lock.withLock { seen } }

    func add(_ outcome: OutboxOutcome) {
        let tell: [AsyncStream<Void>.Continuation] = lock.withLock {
            seen.append(outcome)
            return Array(watchers.values)
        }
        for one in tell { one.yield() }
    }

    func wait(_ holds: @escaping @Sendable ([OutboxOutcome]) -> Bool) async throws {
        let (stream, continuation): (AsyncStream<Void>, AsyncStream<Void>.Continuation) = AsyncStream.makeStream(of: Void.self)
        let id: UUID = UUID()
        lock.withLock { watchers[id] = continuation }
        defer { lock.withLock { watchers[id] = nil } }
        let ok: Bool = await withTaskGroup(of: Bool.self) { group in
            group.addTask {
                if holds(self.all) { return true }
                for await _ in stream where holds(self.all) { return true }
                return false
            }
            group.addTask {
                try? await Task.sleep(for: .seconds(5))
                return false
            }
            let first: Bool = await group.next() ?? false
            group.cancelAll()
            return first
        }
        if !ok {
            XCTFail("timed out; outcomes=\(all)")
            throw TimedOut(what: "outcomes")
        }
    }
}

/// Holds an outbox's `maySend` until the test lets it go.
actor Gate {
    private var arrived: Bool = false
    private var arrival: CheckedContinuation<Void, Never>?
    private var held: CheckedContinuation<Void, Never>?

    func pass() async -> Bool {
        arrived = true
        arrival?.resume()
        arrival = nil
        await withCheckedContinuation { (continuation: CheckedContinuation<Void, Never>) in held = continuation }
        return true
    }

    func reached() async {
        if arrived { return }
        await withCheckedContinuation { (continuation: CheckedContinuation<Void, Never>) in arrival = continuation }
    }

    func open() {
        held?.resume()
        held = nil
    }
}

final class Flag: @unchecked Sendable {
    private let lock: NSLock = NSLock()
    private var on: Bool = false
    var value: Bool {
        get { lock.withLock { on } }
        set { lock.withLock { on = newValue } }
    }
}

/// A delete the daemon refuses (a chat with a run or a helper at work, 409) is kept in the snapshot for the list to say
/// (item 1800): the outbox drops a refused doing and would otherwise tell nobody.
final class RefusedDeleteTests: XCTestCase {
    /// The review of item 1964: the Mac answered the delete before its notice came on the list's stream (or with the
    /// stream down): the chats stay out of the list, and a read of the list from before does not bring them back.
    func testChatsTheMacDeletedStayOutOfTheListBeforeItsNotice() async throws {
        let folder: URL = scratchFolder()
        defer { try? FileManager.default.removeItem(at: folder) }
        let store: SyncStore = SyncStore(cache: SyncCache(folder: folder, beforeWrite: nil), clock: ManualClock(at: 1_800_000_000))
        let row: (String) -> ThreadRow = { id in
            ThreadRow(
                summary: ThreadSummary(
                    id: id, title: id, source: "ui", createdAt: 1, updatedAt: 1, pinnedAt: nil, runCount: 1, latestRunId: "r",
                    latestStatus: "done", latestCreatedAt: 1, unread: false, actorId: nil, lastMessage: "", lastRole: "user"),
                revision: 4, asks: 0, helpers: 0, background: [])
        }
        let before: ListProjection = ListProjection.drawn(rows: [row("thr_a"), row("thr_b"), row("thr_c")])
        let after: ListProjection = ListReducer.deletedHere(before, threads: ["thr_a", "thr_b"])
        XCTAssertEqual(after.rows.map(\.summary.id), ["thr_c"])
        let stale: ListProjection = ListReducer.loaded(
            ListReducer.asked(after), view: ThreadsView(revision: 5, threads: [row("thr_a"), row("thr_b"), row("thr_c")]), connection: after.marks.connection).0
        XCTAssertEqual(stale.rows.map(\.summary.id), ["thr_c"], "a read from before the deletion does not bring them back")
        // The store's own list: the delete seen in the outbox, the outbox emptied before the outcome is handled.
        let (connection, _): (Int, [ListEffect]) = await store.listOpening()
        await store.listOpened(connection)
        _ = await store.listAsked()
        _ = await store.listLoaded(ThreadsView(revision: 5, threads: [row("thr_a"), row("thr_b"), row("thr_c")]), connection: connection)
        let item: OutboxItem = OutboxItem(id: "k1", action: .deleteChats(threads: ["thr_a", "thr_b"]), createdAt: 1)
        await store.outbox([item])
        await store.outbox([])
        let between: EngineSnapshot = await store.snapshot
        XCTAssertEqual(between.shownList.rows.map(\.summary.id), ["thr_c"], "dropped from the outbox, not yet handled: still hidden")
        await store.outcome(.done(item))
        let answered: EngineSnapshot = await store.snapshot
        XCTAssertEqual(answered.list.rows.map(\.summary.id), ["thr_c"], "the store's list holds them deleted")
        XCTAssertTrue(answered.deletesAwaiting.isEmpty)
    }

    func testARefusedDeleteIsKeptUntilTheListToldIt() async throws {
        let folder: URL = scratchFolder()
        defer { try? FileManager.default.removeItem(at: folder) }
        let store: SyncStore = SyncStore(cache: SyncCache(folder: folder, beforeWrite: nil), clock: ManualClock(at: 1_800_000_000))
        let item: OutboxItem = OutboxItem(id: "k1", action: .delete(thread: "thr_busy"), createdAt: 1)
        await store.outcome(.refused(item, failure: .refused(code: 409, detail: "a run of the chat is at work")))
        let refused: [String: String] = await store.snapshot.refusedDeletes
        XCTAssertEqual(refused, ["thr_busy": "a run of the chat is at work"])
        await store.outcome(.done(OutboxItem(id: "k2", action: .delete(thread: "thr_free"), createdAt: 1)))
        let still: [String: String] = await store.snapshot.refusedDeletes
        XCTAssertEqual(still.keys.sorted(), ["thr_busy"], "a delete that went through is not one")
        await store.forgetRefusedDeletes()
        let after: [String: String] = await store.snapshot.refusedDeletes
        XCTAssertEqual(after, [:])
    }

    /// Item 3639: a queued message whose removal the Mac refused was gone from the queue sheet, and ran all the same.
    func testARefusedRemovalIsToldInItsChatAndTheMessageShowsAgain() async throws {
        let folder: URL = scratchFolder()
        defer { try? FileManager.default.removeItem(at: folder) }
        let daemon: FakeDaemon = FakeDaemon(version: "1.0")
        daemon.failNext("DELETE", path: "/api/queue/q1", status: 409, body: #"{"detail":"the message is starting"}"#)
        let clock: ManualClock = ManualClock(at: 1_800_000_000)
        let outbox: Outbox = Outbox(
            directory: folder, api: daemon.api(), link: LinkWatcher(initial: .up), clock: clock,
            policy: RetryPolicy(attempts: 1, base: 1, cap: 1, budget: 1), jitter: { 0 }, maySend: { _ in true })
        let outcomes: AsyncStream<OutboxOutcome> = await outbox.outcomes()
        try await outbox.enqueue(.removeQueued(thread: "thr_1", message: "q1"), id: newMessageKey(), images: [])
        let store: SyncStore = SyncStore(cache: SyncCache(folder: folder, beforeWrite: nil), clock: clock)
        for await outcome in outcomes {
            await store.outcome(outcome)
            break
        }
        let refused: [RefusedDoing] = await store.snapshot.refusedDoings
        XCTAssertEqual(refused.map(\.keptInQueue), ["q1"])
        XCTAssertEqual(refused.map(\.thread), ["thr_1"])
        XCTAssertEqual(refused.map(\.failure), [.refused(code: 409, detail: "the message is starting")])
        let left: [OutboxItem] = await outbox.current
        let queued: QueuedMessageView = QueuedMessageView(id: "q1", threadId: "thr_1", position: 1, text: "First", createdAt: 1, source: "phone")
        let leaving: Set<String> = Set(["q1"]).subtracting(refused.compactMap(\.keptInQueue))
        XCTAssertEqual(shownQueue([queued], leaving: leaving, outbox: left).map(\.id), ["q1"])
        await store.forgetRefusedDoings(Set(refused.map(\.id)))
        let after: [RefusedDoing] = await store.snapshot.refusedDoings
        XCTAssertEqual(after, [], "told once")
    }
}
