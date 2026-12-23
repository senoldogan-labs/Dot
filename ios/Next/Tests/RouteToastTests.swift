import DotEngine
import XCTest

@testable import DotNext

/// Item 3693: the notices of several routed messages come one after the other, each with its Open and Move.
final class RouteToastTests: XCTestCase {
    func testTheNextNoticeWaitsForTheOneOnScreen() {
        func send(_ thread: String) -> RoutedSend {
            RoutedSend(id: UUID(), thread: thread, notice: .stoppedAll, tasks: TasksView(chatId: thread, chatTitle: "", cap: 1, tasks: []))
        }
        let first: RoutedSend = send("thr_1")
        let other: RoutedSend = send("thr_2")
        let second: RoutedSend = send("thr_1")
        XCTAssertEqual(nextRouted([other, first, second], shown: nil, thread: "thr_1"), first, "the oldest of this chat")
        XCTAssertNil(nextRouted([other, second], shown: first, thread: "thr_1"), "one at a time")
        XCTAssertEqual(nextRouted([other, second], shown: nil, thread: "thr_1"), second)
        XCTAssertNil(nextRouted([other], shown: nil, thread: "thr_1"), "another chat's is not this one's")
    }
}
