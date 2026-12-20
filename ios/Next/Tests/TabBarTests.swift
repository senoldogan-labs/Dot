import XCTest

@testable import DotNext

/// The floating bar's roots (item 3615, slice 1): Chats, Today and Settings, and where a chat opened by a
/// notification, a push or a link leaves the owner.
final class TabBarTests: XCTestCase {
    /// The bar holds exactly the three roots, in order; there is no Bots root.
    func testTheBarHoldsChatsTodayAndSettings() {
        XCTAssertEqual(HomeTab.allCases, [.chats, .today, .settings])
    }

    /// A notification read while on Settings opens its chat with Chats behind it, as from every other root.
    func testANotificationWhileOnSettingsOpensTheChatOverChats() {
        XCTAssertEqual(homeTabAfterChatOpens(.settings), .chats)
        XCTAssertEqual(homeTabAfterChatOpens(.today), .chats)
        XCTAssertEqual(homeTabAfterChatOpens(.chats), .chats)
    }

    /// The bar hides over a pushed chat and while the keyboard is up, and stands otherwise.
    func testTheBarHidesOverAChatAndTheKeyboard() {
        XCTAssertTrue(homeTabBarShows(chatPushed: false, keyboardUp: false))
        XCTAssertFalse(homeTabBarShows(chatPushed: true, keyboardUp: false))
        XCTAssertFalse(homeTabBarShows(chatPushed: false, keyboardUp: true))
        XCTAssertFalse(homeTabBarShows(chatPushed: true, keyboardUp: true))
    }
}
