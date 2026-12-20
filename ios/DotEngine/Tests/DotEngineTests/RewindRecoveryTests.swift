import Foundation
import XCTest

@testable import DotEngine

/// A rewind whose answer was lost (item 3531, slice 1): the daemon's receipt (`GET /api/runs/{id}/rewind`, item
/// 3073) settles whether the edit or retry landed, and the pure rules say what each answer means. The landed edit
/// gives its words back from the receipt; the one that did not land is only known once the daemon has had time to
/// make a receipt and holds none; anything else stays unknown, never unsent.
final class RewindRecoveryTests: XCTestCase {
    private static let host: String = "rewind.test"

    override func setUp() {
        super.setUp()
        ActivityDaemon.reset()
    }

    private func api() -> DaemonAPI {
        let configuration: URLSessionConfiguration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [ActivityDaemon.self]
        let session: URLSession = URLSession(configuration: configuration)
        return DaemonAPI(host: DaemonHost(name: Self.host, origin: URL(string: "https://\(Self.host)")!), key: "k", session: session, streamSession: session)
    }

    private static let receipt: String = """
        {"thread_id":"thr_a","back_to":null,"text":"Plan the trip again",
         "files":[{"id":"att_1","name":"notes.txt","kind":"text","size":12}],
         "reverted":[],"left":[{"path":"plan.md","state":"cannot","reason":"changed since"}]}
        """

    func testALandedEditIsSettledByItsReceipt() async throws {
        ActivityDaemon.answer("GET /api/runs/run_a/rewind", 200, Self.receipt)
        let receipt: RewindView? = try await api().rewindReceipt(run: "run_a")
        let cut: RewindView = try XCTUnwrap(receipt)
        XCTAssertEqual(cut.threadId, "thr_a")
        XCTAssertNil(cut.backTo, "no run is left in the chat")
        XCTAssertEqual(cut.text, "Plan the trip again", "the words go back to the owner")
        XCTAssertEqual(cut.files.map(\.id), ["att_1"])
        XCTAssertEqual(cut.left.map(\.path), ["plan.md"], "a file left behind still proves the chat was rewound")
        XCTAssertEqual(rewindRecovery(receipt: .success(receipt), askedAt: 1_000, now: 1_001), .landed(cut))
        let seen: ActivityDaemon.Seen = try XCTUnwrap(ActivityDaemon.seen.last)
        XCTAssertEqual(seen.line, "GET /api/runs/run_a/rewind")
        XCTAssertNil(seen.body, "asking rewinds nothing")
    }

    func testAnEditThatDidNotLandIsKnownOnlyAfterTheWait() async throws {
        ActivityDaemon.answer(
            "GET /api/runs/run_a/rewind", 404,
            #"{"message":"the chat was not rewound to before this message","context":{"run_id":"run_a"}}"#)
        let receipt: RewindView? = try await api().rewindReceipt(run: "run_a")
        XCTAssertNil(receipt)
        XCTAssertEqual(
            rewindRecovery(receipt: .success(receipt), askedAt: 1_000, now: 1_000 + rewindWaitForAnswer), .waiting,
            "the daemon may still be making the receipt")
        XCTAssertEqual(
            rewindRecovery(receipt: .success(receipt), askedAt: 1_000, now: 1_001 + rewindWaitForAnswer), .notLanded,
            "past the wait, no receipt means the chat was never rewound")
        XCTAssertFalse(rewindNeverMade(askedAt: 1_000, now: 1_000 + rewindWaitForAnswer))
        XCTAssertTrue(rewindNeverMade(askedAt: 1_000, now: 1_001 + rewindWaitForAnswer))
    }

    func testAnyOtherAnswerStaysUnknownAndIsNeverAnAbsence() async throws {
        // A daemon from before the receipt has no such route, and a run that is gone is not a rewind that did not
        // land: both throw, so the note is kept and the receipt asked for again.
        for body: String in [#"{"detail":"Not Found"}"#, #"{"message":"no such run","context":{}}"#] {
            ActivityDaemon.answer("GET /api/runs/run_a/rewind", 404, body)
            do {
                _ = try await api().rewindReceipt(run: "run_a")
                XCTFail("a 404 that is not the daemon's not-rewound word throws")
            } catch {
                XCTAssertEqual(error.statusCode, 404)
                XCTAssertEqual(rewindRecovery(receipt: .failure(error), askedAt: 1_000, now: 9_999), .unknown(error))
            }
        }
        ActivityDaemon.answer("GET /api/runs/run_a/rewind", 503, #"{"message":"the daemon is restarting"}"#)
        do {
            _ = try await api().rewindReceipt(run: "run_a")
            XCTFail("a fault of the daemon's throws")
        } catch {
            XCTAssertEqual(rewindRecovery(receipt: .failure(error), askedAt: 1_000, now: 9_999), .unknown(error))
        }
    }

    func testWhichFailuresOfTheAskLeaveTheOutcomeUnknown() {
        let path: String = "/api/runs/run_a/rewind"
        XCTAssertTrue(unknownWhetherRewound(.transport(path: path, underlying: URLError(.networkConnectionLost))), "no answer at all")
        XCTAssertTrue(unknownWhetherRewound(.undecodable(path: path, detail: "words")), "a 2xx arrived: it landed")
        XCTAssertTrue(unknownWhetherRewound(.status(path: path, code: 408, body: "")), "a timeout")
        XCTAssertTrue(unknownWhetherRewound(.status(path: path, code: 500, body: "")), "a fault of the daemon's")
        XCTAssertFalse(unknownWhetherRewound(.status(path: path, code: 409, body: "")), "rewound already: the daemon's word")
        XCTAssertFalse(unknownWhetherRewound(.status(path: path, code: 422, body: "")), "a refusal")
        XCTAssertFalse(unknownWhetherRewound(.status(path: path, code: 429, body: "")), "refused for now, as the web reads it")
        XCTAssertFalse(unknownWhetherRewound(.daemonTooOld(host: Self.host)), "the proof stopped it: nothing was sent")
        XCTAssertFalse(unknownWhetherRewound(.unproven(host: Self.host)))
        XCTAssertFalse(unknownWhetherRewound(.proofUnanswered(host: Self.host, detail: "words")))
    }

    func testRecoveredWordsGoAheadOfTheDraftAndNeverTwice() {
        XCTAssertEqual(joinedRewindWords(held: "", cut: "my words"), "my words")
        XCTAssertEqual(joinedRewindWords(held: "  my words\n", cut: "my words"), "my words")
        XCTAssertEqual(joinedRewindWords(held: "newer draft", cut: "my words"), "my words\n\nnewer draft")
        XCTAssertEqual(joinedRewindWords(held: "my words\n\nnewer draft", cut: "my words"), "my words\n\nnewer draft")
        XCTAssertEqual(joinedRewindWords(held: "newer draft\nmy words", cut: "my words"), "newer draft\nmy words")
        XCTAssertEqual(joinedRewindWords(held: "newer draft", cut: ""), "newer draft")
    }

    /// Item 3578: every held note is settled, not only the open chat's, and the pure rule says where its words go.
    func testWhereAHeldNotesWordsGo() {
        func place(open: String?, gone: Bool = false, emptied: Bool = false, delivered: Bool = false) -> RewindNotePlace {
            rewindNotePlace(thread: "thr_a", openThread: open, chatGone: gone, emptied: emptied, alreadyDelivered: delivered)
        }
        XCTAssertEqual(place(open: "thr_a"), .openChat, "the open chat's screen owns its note")
        XCTAssertEqual(place(open: "thr_b"), .chatDraft, "another chat's words wait in its draft")
        XCTAssertEqual(place(open: nil), .chatDraft)
        XCTAssertEqual(place(open: nil, gone: true), .newChatDraft, "a chat that no longer exists")
        XCTAssertEqual(place(open: nil, emptied: true), .newChatDraft, "a chat the rewind emptied")
        XCTAssertEqual(place(open: "thr_a", gone: true), .newChatDraft, "gone wins over open: no composer to give back to")
        XCTAssertEqual(place(open: "thr_a", delivered: true), .alreadyDelivered, "kept for good already: the note ends")
        XCTAssertEqual(place(open: nil, gone: true, delivered: true), .alreadyDelivered, "delivered wins over gone")
    }
}
