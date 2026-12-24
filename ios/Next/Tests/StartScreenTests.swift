import XCTest

@testable import DotNext

final class StartScreenTests: XCTestCase {
    private func pick(_ choice: StartScreenChoice, pending: Bool, restoring: Bool, dotChat: Bool) -> StartScreen { startScreen(choice: choice, pendingLink: pending, restoringLastChat: restoring, dotChatExists: dotChat) }
    func testTheChoicePicksItsTarget() { XCTAssertEqual(StartScreenChoice.allCases.map { pick($0, pending: false, restoring: false, dotChat: true) }, [.chats, .dotChat]) }
    func testDotsChatFallsBackAndChoiceDefaultsToChats() {
        XCTAssertEqual(pick(.dotChat, pending: false, restoring: false, dotChat: false), .chats)
        XCTAssertEqual(["", "unknown"].map(StartScreenChoice.chosen), [.chats, .chats])
        XCTAssertEqual(["tasks", "today"].map(StartScreenChoice.chosen), [.chats, .chats], "the root that is gone opens Chats (item 4131)")
        for c in StartScreenChoice.allCases { XCTAssertEqual(StartScreenChoice.chosen(c.rawValue), c) }
    }
    func testPendingLinkAndRestoredLastChatWinOverTheChoice() {
        for c in StartScreenChoice.allCases {
            XCTAssertEqual(pick(c, pending: true, restoring: false, dotChat: true), .chats, c.rawValue)
            XCTAssertEqual(pick(c, pending: true, restoring: true, dotChat: true), .chats, c.rawValue)
            XCTAssertEqual(pick(c, pending: false, restoring: true, dotChat: true), .chats, c.rawValue)
        }
    }
}
