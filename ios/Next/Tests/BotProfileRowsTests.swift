import DotEngine
import XCTest

@testable import DotNext

/// Item 3647 slice 2: a bot's profile draws the same sections wherever it was opened from, as what differs between
/// profiles is read from the bot alone (`BotProfileRows`). That every entry opens that one page is held by
/// `tests/unit/test_phone_one_profile.py`.
final class BotProfileRowsTests: XCTestCase {
    private func bot(_ id: String, main: BotMain, chats: [ThreadRow]) -> Bot {
        let record: AgentRecord = AgentRecord(
            id: id, name: id, role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0, look: nil,
            pausedAt: nil, refuses: nil)
        return Bot(record: record, chats: chats, main: main, canStartFresh: true, unread: 0, asks: 0, load: nil)
    }

    private func chat() throws -> ThreadRow {
        let json: String = #"{"summary":{"id":"thr_a","title":"Leads","source":"phone","created_at":1,"updated_at":1,"pinned_at":null,"run_count":1,"latest_run_id":"run_a","latest_status":"done","latest_created_at":1,"unread":false,"actor_id":"ag_scout","last_message":"","last_role":"assistant"},"revision":1,"asks":0}"#
        return try JSONDecoder().decode(ThreadRow.self, from: Data(json.utf8))
    }

    func testAnAgentHasItsSettingsAndDotHasNone() throws {
        XCTAssertTrue(BotProfileRows(bot("ag_scout", main: .chat("thr_a"), chats: [try chat()])).agentSettings)
        XCTAssertFalse(BotProfileRows(bot("dot", main: .chat("thr_a"), chats: [try chat()])).agentSettings, "the Mac changes none for Dot")
    }

    func testChatStandsWhileThereIsAChatToOpen() throws {
        XCTAssertTrue(BotProfileRows(bot("ag_scout", main: .chat("thr_a"), chats: [try chat()])).chat, "its main chat")
        XCTAssertTrue(BotProfileRows(bot("ag_scout", main: .unread, chats: [try chat()])).chat, "a Mac that names no main chat")
        XCTAssertTrue(BotProfileRows(bot("ag_scout", main: .none, chats: [])).chat, "an agent not met yet greets the owner")
        XCTAssertFalse(BotProfileRows(bot("ag_scout", main: .none, chats: [try chat()])).chat, "after Start fresh nobody is greeted twice")
        XCTAssertFalse(BotProfileRows(bot("dot", main: .none, chats: [])).chat, "Dot has no first meeting")
    }
}
