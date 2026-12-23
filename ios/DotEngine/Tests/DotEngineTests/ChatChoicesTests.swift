import Foundation
import XCTest

@testable import DotEngine

/// A chat's choices as the phone keeps them (`PATCH /api/threads/{id}`, item 199) and the choice for one message (item
/// 251): the mode and goal mode picked in the chat's settings (item 2204), every field written (item 2169).
final class ChatChoicesTests: XCTestCase {
    private func object(_ value: some Encodable) throws -> [String: JSONValue] {
        try JSONDecoder().decode([String: JSONValue].self, from: JSONEncoder().encode(value))
    }

    func testAModeAndGoalModeAreKeptWithEveryFieldWritten() throws {
        let picked: ChatChoices = ChatChoices.daemons.with(mode: "research").with(goalMode: false)
        let sent: [String: JSONValue] = try object(picked)
        XCTAssertEqual(sent["mode"]?.string, "research")
        XCTAssertEqual(sent["goal_mode"]?.bool, false)
        // The daemon's ChatChoices requires every field: a left-out one is refused with 422 (item 2169).
        XCTAssertEqual(Set(sent.keys), ["mode", "model", "effort", "speed", "approvals", "goal_mode"])
        XCTAssertEqual(sent["model"], .null)
        XCTAssertEqual(sent["approvals"], .null)
    }

    func testAChatHasNoGoalMode() throws {
        let task: ChatChoices = ChatChoices.daemons.with(mode: "task").with(goalMode: true)
        XCTAssertEqual(task.goalMode, true)
        // The daemon refuses a chat with goal mode on; a chat leaves it to the daemon, as the web sends it.
        let chat: ChatChoices = task.with(mode: "chat")
        XCTAssertNil(chat.goalMode)
        XCTAssertNil(chat.with(goalMode: true).goalMode, "a chat takes no goal mode")
        XCTAssertEqual(try object(chat)["goal_mode"], .null)
        XCTAssertEqual(chat.with(mode: "auto").with(goalMode: false).goalMode, false, "out of a chat, goal mode can be chosen again")
    }

    func testTheOtherChoicesSurviveAModeChange() {
        let picked: ChatChoices = ChatChoices(mode: "auto", model: "claude_code:opus", effort: "high", speed: "fast", approvals: "yolo", goalMode: nil)
        let research: ChatChoices = picked.with(mode: "research")
        XCTAssertEqual(research, ChatChoices(mode: "research", model: "claude_code:opus", effort: "high", speed: "fast", approvals: "yolo", goalMode: nil))
    }

    func testTheOutboxKeepsTheChoicesOfAChat() async throws {
        let folder: URL = scratchFolder()
        defer { try? FileManager.default.removeItem(at: folder) }
        let daemon: FakeDaemon = FakeDaemon(version: "1.0")
        let outbox: Outbox = Outbox(
            directory: folder, api: daemon.api(), link: LinkWatcher(initial: .up), clock: ManualClock(at: 1_800_000_000),
            policy: RetryPolicy(attempts: 1, base: 1, cap: 1, budget: 1), jitter: { 0 }, maySend: { _ in true })
        let outcomes: AsyncStream<OutboxOutcome> = await outbox.outcomes()
        let picked: ChatChoices = ChatChoices.daemons.with(mode: "task").with(goalMode: false)
        try await outbox.enqueue(.choices(thread: "thr_1", choices: picked), id: newMessageKey(), images: [])
        for await _ in outcomes { break }
        let body: Data = try XCTUnwrap(daemon.bodies("PATCH", "/api/threads/thr_1").last)
        let sent: [String: JSONValue] = try JSONDecoder().decode([String: JSONValue].self, from: body)
        guard case .object(let choices) = sent["choices"] else { return XCTFail("the body names the choices: \(sent)") }
        XCTAssertEqual(choices["mode"]?.string, "task")
        XCTAssertEqual(choices["goal_mode"]?.bool, false)
        XCTAssertEqual(choices.count, 6, "every field")
    }

    func testAChoiceForOneMessageGoesWithTheMessageAlone() throws {
        let armed: [String: JSONValue] = try object(
            QueueMessage(text: "go", key: "k", attachments: [], skills: [], accounts: [], planFirst: false, once: OneMessage.ultrathink.rawValue, spoken: nil))
        XCTAssertEqual(armed["once"]?.string, "ultrathink")
        let plain: [String: JSONValue] = try object(QueueMessage(text: "go", key: "k", attachments: [], skills: [], accounts: [], planFirst: false, once: nil, spoken: nil))
        XCTAssertNil(plain["once"], "left out: the daemon's own level")
    }

    func testAMessageKeptByAnEarlierBuildReadsWithNoChoiceForOneMessage() throws {
        let kept: Data = Data(#"{"skills":[],"accounts":[],"planFirst":true}"#.utf8)
        XCTAssertEqual(try JSONDecoder().decode(MessagePicks.self, from: kept), MessagePicks(skills: [], accounts: [], planFirst: true, once: nil))
    }

    func testTheChoicesForOneMessageAModelOffersAndTheWordsThatArmThem() {
        XCTAssertEqual(OneMessage.offered(efforts: ["low", "medium", "high", "xhigh", "max"]), [.ultrathink, .ultracode])
        XCTAssertEqual(OneMessage.offered(efforts: ["low", "high"]), [])
        XCTAssertEqual(OneMessage.offered(efforts: ["high", "xhigh"]), [.ultracode])
        XCTAssertEqual(OneMessage.typed(in: "please UltraThink about it"), .ultrathink)
        XCTAssertEqual(OneMessage.typed(in: "ultracode then ultrathink"), .ultracode, "the first of the two")
        XCTAssertNil(OneMessage.typed(in: "ultrathinking is not the word"))
        XCTAssertNil(OneMessage.typed(in: "my_ultrathink stays words"))
        XCTAssertEqual(OneMessage.typed(in: "(ultrathink)"), .ultrathink)
    }
}
