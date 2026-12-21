import XCTest

@testable import DotNext

/// The floating bar's roots (item 3615, slice 1): Chats, Tasks and Settings, and where a chat opened by a
/// notification, a push or a link leaves the owner.
final class TabBarTests: XCTestCase {
    func testRootEndPaysOnlyThePartItsViewportDoesNotAlreadyReserve() {
        XCTAssertEqual(homeBarGap(viewportBottom: 780, barTop: nil, gap: 10), 0)
        XCTAssertEqual(homeBarGap(viewportBottom: 780, barTop: 720, gap: 10), 70)
        XCTAssertEqual(homeBarGap(viewportBottom: 720, barTop: 720, gap: 10), 10)
        XCTAssertEqual(homeBarGap(viewportBottom: 714, barTop: 720, gap: 10), 4)
        XCTAssertEqual(homeBarGap(viewportBottom: 700, barTop: 720, gap: 10), 0)
    }

    /// The bar holds exactly the three roots, in order; there is no Bots root.
    func testTheBarHoldsChatsTasksAndSettings() {
        XCTAssertEqual(HomeTab.allCases, [.chats, .tasks, .settings])
    }

    /// A notification read while on Settings opens its chat with Chats behind it, as from every other root.
    func testANotificationWhileOnSettingsOpensTheChatOverChats() {
        XCTAssertEqual(homeTabAfterChatOpens(.settings), .chats)
        XCTAssertEqual(homeTabAfterChatOpens(.tasks), .chats)
        XCTAssertEqual(homeTabAfterChatOpens(.chats), .chats)
    }

    /// The bar hides over a pushed chat and while the keyboard is up, and stands otherwise.
    func testTheBarHidesOverAChatAndTheKeyboard() {
        XCTAssertTrue(homeTabBarShows(chatPushed: false, keyboardUp: false))
        XCTAssertFalse(homeTabBarShows(chatPushed: true, keyboardUp: false))
        XCTAssertFalse(homeTabBarShows(chatPushed: false, keyboardUp: true))
        XCTAssertFalse(homeTabBarShows(chatPushed: true, keyboardUp: true))
    }

    /// A chat pushed inside Settings notes itself in and out (item 3669): nested chats keep the bar hidden until the
    /// last one goes, and an appearance or disappearance SwiftUI repeats (a cancelled swipe back) never leaves the bar
    /// hidden over no chat nor shown over one that stands.
    @MainActor func testSettingsChatsNoteThemselvesInAndOut() {
        let push: SettingsChatPush = SettingsChatPush()
        let chat: UUID = UUID()
        let helper: UUID = UUID()
        XCTAssertFalse(push.chatPushed)
        push.chatAppeared(chat)
        XCTAssertTrue(push.chatPushed)
        push.chatAppeared(helper)
        push.chatDisappeared(helper)
        XCTAssertTrue(push.chatPushed, "the chat under the helper's still stands")
        push.chatAppeared(chat)
        push.chatDisappeared(chat)
        XCTAssertFalse(push.chatPushed, "a repeated appearance leaves no chat standing once it goes")
        push.chatDisappeared(chat)
        XCTAssertFalse(push.chatPushed)
        push.chatAppeared(chat)
        push.chatDisappeared(helper)
        XCTAssertTrue(push.chatPushed, "a stray disappearance of another chat keeps this one standing")
        push.reset()
        XCTAssertFalse(push.chatPushed, "a torn-down Settings root starts again")
    }

    /// A page a first step or ⌥⌘A named is forgotten once the owner leaves Settings, so the bar's Settings tab opens
    /// on Settings' own page next time; staying on Settings or moving between Chats and Tasks keeps the start.
    func testLeavingSettingsForgetsTheNamedPage() {
        let root: SettingsStart = SettingsStart(path: [], query: "", editsFirstSchedule: false, connectApps: .closed)
        let named: SettingsStart = SettingsStart(path: [.appearance], query: "", editsFirstSchedule: false, connectApps: .closed)
        XCTAssertEqual(settingsStartAfterSwitch(from: .settings, to: .chats, start: named), root)
        XCTAssertEqual(settingsStartAfterSwitch(from: .settings, to: .tasks, start: named), root)
        XCTAssertEqual(settingsStartAfterSwitch(from: .chats, to: .settings, start: named), named)
        XCTAssertEqual(settingsStartAfterSwitch(from: .chats, to: .tasks, start: named), named)
    }
}
