import DotEngine
import XCTest

@testable import DotNext

/// Item 2637: the chat the warm-up draws after launch (`WarmChat`). Its view is the contract's JSON written by hand, read
/// half a second after every launch on the home: a contract that changes under it fails here, not on the owner's phone.
@MainActor
final class ChatWarmUpTests: XCTestCase {
    func testTheWarmUpsStagesDecodeAndDrawTheRowsOfAChat() {
        let stages: [ChatProjection] = WarmChat.stages(now: 1_780_000_000)
        XCTAssertEqual(stages.count, 3)
        let rows: [[TranscriptItem]] = stages.map {
            DotEngine.transcript(of: $0, pending: [], mode: .showAll, streaming: true, context: .none)
        }
        XCTAssertTrue(rows[0].isEmpty, "the first stage is the screen and its composer alone: \(rows[0])")
        XCTAssertTrue(rows[1].contains { if case .owner = $0 { true } else { false } }, "the owner's message: \(rows[1])")
        XCTAssertTrue(rows[1].contains { if case .answer = $0 { true } else { false } }, "the answer: \(rows[1])")
        XCTAssertTrue(rows[2].contains { if case .ended = $0 { true } else { false } }, "the failed run's end: \(rows[2])")
        XCTAssertGreaterThan(rows[2].count, rows[1].count, "the last stage draws every kind of row")
        XCTAssertNotNil(stages[2].view?.helpers.first, "the helper the capsule counts")
    }

    /// Item 4335: a chat the owner opened ends the warm-up, and the warm-up's own screen does not.
    func testAChatThatAppearsEndsTheWarmUpAndItsOwnDoesNot() {
        let before: ChatWarmUp.WarmUpState = ChatWarmUp.state
        defer { ChatWarmUp.state = before }
        ChatWarmUp.state = .warming
        ChatWarmUp.chatAppeared(WarmChat.thread)
        XCTAssertEqual(ChatWarmUp.state, .warming)
        ChatWarmUp.chatAppeared("thr_1")
        XCTAssertEqual(ChatWarmUp.state, .done)
    }
}
