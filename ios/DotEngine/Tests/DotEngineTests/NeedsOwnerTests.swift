import Foundation
import XCTest

@testable import DotEngine

/// Item 2843: one rule for what needs the owner and what counts as unread. The cases are in
/// `tests/fixtures/needs_owner.json`: hidden and muted chats never add an ordinary unread count, and an
/// ask always shows, in a hidden chat, a muted bot's, a bot's own work, or a chat a task's or a helper's run asked in.
final class NeedsOwnerTests: XCTestCase {
    private struct Fixture: Decodable {
        let cases: [Case]
    }

    private struct Case: Decodable {
        let name: String
        let muted: [String]
        let bots: [String: [Chat]]
        let groups: [String: [Chat]]
        let except: String?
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
        let needsOwner: [String]
        let ordinaryUnread: [String]
        let phoneUnread: [String]
        let badges: [String: Badge]
    }

    private struct Badge: Decodable {
        let unread: Int
        let needs: Bool
    }

    private static func fixture() throws -> Fixture {
        let file: URL = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appending(path: "tests/fixtures/needs_owner.json")
        return try JSONDecoder().decode(Fixture.self, from: try Data(contentsOf: file))
    }

    private let dot: AgentRecord = AgentRecord(
        id: "dot", name: "Dot", role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0, look: nil,
        pausedAt: nil, refuses: nil)

    private func row(_ chat: Chat, actor: String?) -> ThreadRow {
        ThreadRow(
            summary: ThreadSummary(
                id: chat.id, title: chat.id, source: chat.source, createdAt: chat.updatedAt, updatedAt: chat.updatedAt, pinnedAt: nil, runCount: 1,
                latestRunId: "r-\(chat.id)", latestStatus: chat.latestStatus, latestCreatedAt: chat.updatedAt, unread: chat.unread, actorId: actor,
                lastMessage: "Done", lastRole: "assistant", hiddenAt: chat.hiddenAt, unreadTasks: chat.unreadTasks),
            revision: 1, asks: chat.asks, helpers: 0, background: [])
    }

    func testTheSharedCasesHoldOnThePhone() throws {
        let fixture: Fixture = try Self.fixture()
        XCTAssertFalse(fixture.cases.isEmpty)
        for fixtureCase in fixture.cases {
            let rows: [ThreadRow] =
                fixtureCase.bots.flatMap { $0.value.map { row($0, actor: nil) } } + fixtureCase.groups.flatMap { group in group.value.map { row($0, actor: group.key) } }
            let teams: [TeamSummary] = fixtureCase.groups.keys.sorted().map {
                TeamSummary(record: NamedRecord(id: $0, name: $0, role: nil, purpose: nil), members: nil, home: nil, main: .unread)
            }
            let built: [Bot] = bots(agents: [], rows: rows, pinned: [], fallbackDot: dot, gone: [], teams: Set(teams.map(\.record.id)))
            let groups: [GroupChat] = groupChats(teams: teams, rows: rows, gone: [], pinned: [])
            let muted: Set<String> = Set(fixtureCase.muted)
            let name: String = fixtureCase.name

            XCTAssertEqual(needsOwnerChats(bots: built, groups: groups, except: fixtureCase.except).map(\.id), fixtureCase.expect.needsOwner, name)
            XCTAssertEqual(
                ordinaryUnreadChats(bots: built, groups: groups, muted: muted, except: fixtureCase.except).map(\.id), fixtureCase.expect.ordinaryUnread, name)
            XCTAssertEqual(
                unreadChats(bots: built, groups: groups, muted: muted, except: fixtureCase.except).map(\.id), fixtureCase.expect.phoneUnread, name)
            for (owner, badge) in fixtureCase.expect.badges {
                if let bot = built.first(where: { $0.id == owner }) {
                    XCTAssertEqual(bot.unread, badge.unread, "\(name): \(owner)'s unread")
                    XCTAssertEqual(botState(bot) == .needsYou, badge.needs, "\(name): \(owner) needs you")
                } else if let group = groups.first(where: { $0.id == owner }) {
                    XCTAssertEqual(group.unread, badge.unread, "\(name): \(owner)'s unread")
                    XCTAssertEqual(groupState(group) == .needsYou, badge.needs, "\(name): \(owner) needs you")
                } else {
                    XCTFail("\(name): no owner \(owner)")
                }
            }
        }
    }

    /// The counts of the home's marks follow the same rule: a muted bot's ask still counts, its unread does not.
    func testAMutedOwnerCountsItsAskAndNotItsUnread() throws {
        let unread: Bot = Bot(record: dot, chats: [], main: .unread, canStartFresh: true, unread: 2, asks: 0, load: nil)
        let asking: Bot = Bot(record: dot, chats: [], main: .unread, canStartFresh: true, unread: 0, asks: 1, load: nil)
        XCTAssertEqual(unreadBots([unread], except: nil, muted: ["dot"]), 0)
        XCTAssertEqual(unreadBots([asking], except: nil, muted: ["dot"]), 1)
        XCTAssertEqual(unreadBots([unread], except: nil, muted: []), 1)
    }
}
