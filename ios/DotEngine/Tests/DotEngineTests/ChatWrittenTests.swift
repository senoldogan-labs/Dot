import XCTest

@testable import DotEngine

/// Words that only go on are told apart from every other change of a chat (item 4457): the phone draws their row for them,
/// and its whole screen for anything else.
final class ChatWrittenTests: XCTestCase {
    private var chat: ChatProjection = ChatProjection(threadId: "thr_1")

    /// Whether the chat after `kind` is the one before with its words gone on, and nothing else.
    private func wroteOn(_ kind: String, id: Int, at: Double, _ data: [String: JSONValue]) -> Bool {
        let event: EventRecord = EventRecord(id: id, runId: "run_1", ts: at, kind: kind, data: data)
        let before: ChatProjection = chat
        chat = ChatReducer.frame(chat, id == 0 ? .delta(event) : .event(event), connection: chat.marks.connection).0
        XCTAssertNotEqual(chat, before, "\(kind) changes the chat")
        return before.isOnlyWrittenOn(in: chat)
    }

    private func word(_ text: String, kind: String = "text", step: Int = 1, at: Double) -> Bool {
        wroteOn("delta", id: 0, at: at, ["kind": .string(kind), "text": .string(text), "step": .int(step)])
    }

    func testOnlyWordsThatGoOnAreTheirRowsAlone() {
        XCTAssertFalse(wroteOn("run_started", id: 1, at: 1, [:]))
        XCTAssertFalse(word("Let me", kind: "thinking", at: 2), "the first thought: the run thinks now")
        XCTAssertTrue(word(" see", kind: "thinking", at: 3))
        XCTAssertTrue(word(" ", at: 4), "a blank shows nothing yet")
        XCTAssertFalse(word("Two", at: 5), "the first word one can see: the run writes now")
        XCTAssertTrue(word(" invoices", at: 6))
        XCTAssertFalse(word(" of November have no payment yet.", at: 7), "past forty characters the mascot writes")
        XCTAssertTrue(word(" I check the bank next.", at: 8))
        XCTAssertEqual(chat.written.text(of: "w:run_1"), " Two invoices of November have no payment yet. I check the bank next.")
        XCTAssertEqual(chat.written.text(of: "th:run_1:1"), "Let me see")
        XCTAssertNil(chat.written.text(of: "th:run_1:2"), "another step's thought")
        XCTAssertFalse(wroteOn("model_waiting", id: 9, at: 9, ["step": .int(1)]), "a wait is told")
        XCTAssertFalse(word(" Then", at: 10), "and so is its end, by the first word after it")
        XCTAssertTrue(word(" the ledger.", at: 11))
        XCTAssertFalse(wroteOn("assistant", id: 12, at: 12, ["step": .int(1), "text": .string("Two invoices")]), "the reply they became")
        XCTAssertNil(chat.written.text(of: "w:run_1"))
    }

    func testWordsBesideAnyOtherChangeAreMoreThanWords() {
        XCTAssertFalse(word("One", at: 1))
        XCTAssertTrue(word(" more", at: 2))
        let before: ChatProjection = chat
        XCTAssertTrue(word(" word", at: 3))
        XCTAssertTrue(word(" and another", at: 4))
        XCTAssertTrue(before.isOnlyWrittenOn(in: chat), "the picture a screen holds stands some words behind")
        var ended: ChatProjection = chat
        ended.freshness = .deleted
        XCTAssertFalse(before.isOnlyWrittenOn(in: ended))
    }
}
