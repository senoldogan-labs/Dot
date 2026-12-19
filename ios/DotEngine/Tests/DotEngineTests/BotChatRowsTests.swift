import Foundation
import XCTest

@testable import DotEngine

/// Item 3125: what a bot's or a group's Chats sheet lists and how each chat stands in it. The cases are in
/// `tests/fixtures/bot_chat_rows.json`, which the web's Node test (`tests/js/botchatwords.test.js`) reads too, so that
/// the phone and the web cannot drift apart on it again: a muted bot's or group's unread stands at rest while its asks
/// still wait, a group's work chats are listed and count unread where a bot's own work does not, and a chat that needs
/// the owner (an ask, or a blocked run) is listed whatever it is, hidden and work chats among them.
final class BotChatRowsTests: XCTestCase {
    private struct Fixture: Decodable {
        let cases: [Case]
    }

    private struct Case: Decodable {
        let name: String
        let group: Bool
        let muted: Bool
        let open: String
        let rows: [Chat]
        let expect: Expect
    }

    private struct Chat: Decodable {
        let id: String
        let source: String
        let unread: Bool
        let unreadTasks: [String]
        let hiddenAt: Double?
        let latestStatus: String
        let asks: Int
        let updatedAt: Double

        enum CodingKeys: String, CodingKey {
            case id, source, unread, asks
            case unreadTasks = "unread_tasks"
            case hiddenAt = "hidden_at"
            case latestStatus = "latest_status"
            case updatedAt = "updated_at"
        }
    }

    private struct Expect: Decodable {
        let ids: [String]
        let stands: [String]
        let attention: Int
    }

    private static func fixture() throws -> Fixture {
        let file: URL = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appending(path: "tests/fixtures/bot_chat_rows.json")
        return try JSONDecoder().decode(Fixture.self, from: try Data(contentsOf: file))
    }

    private func row(_ chat: Chat) -> ThreadRow {
        ThreadRow(
            summary: ThreadSummary(
                id: chat.id, title: chat.id, source: chat.source, createdAt: chat.updatedAt, updatedAt: chat.updatedAt, pinnedAt: nil, runCount: 1,
                latestRunId: "r-\(chat.id)", latestStatus: chat.latestStatus, latestCreatedAt: chat.updatedAt, unread: chat.unread, actorId: nil,
                lastMessage: "Done", lastRole: "assistant", hiddenAt: chat.hiddenAt, unreadTasks: chat.unreadTasks),
            revision: 1, asks: chat.asks, helpers: 0, background: [])
    }

    private func words(_ stand: ChatStand) -> String {
        switch stand {
        case .needsYou: "needs"
        case .working: "working"
        case .unread: "unread"
        case .rest: "rest"
        }
    }

    func testTheSharedCasesHoldOnThePhone() throws {
        let fixture: Fixture = try Self.fixture()
        XCTAssertFalse(fixture.cases.isEmpty)
        for fixtureCase in fixture.cases {
            let chats: [BotChatRow] = botChatRows(
                fixtureCase.rows.map(row), open: fixtureCase.open, group: fixtureCase.group, muted: fixtureCase.muted)
            XCTAssertEqual(chats.map(\.id), fixtureCase.expect.ids, fixtureCase.name)
            XCTAssertEqual(chats.map { words($0.stand) }, fixtureCase.expect.stands, fixtureCase.name)
            XCTAssertEqual(otherChatsAttention(chats), fixtureCase.expect.attention, fixtureCase.name)
            XCTAssertEqual(chats.filter(\.current).map(\.id), [fixtureCase.open], fixtureCase.name)
        }
    }
}
