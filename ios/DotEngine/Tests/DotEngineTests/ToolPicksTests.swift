import Foundation
import XCTest

@testable import DotEngine

/// The actions a bot may use, picked on the phone (item 3628): the pure rule behind the page, following the web's
/// checkboxes (item 512) — an unchanged named set stays named, ticking All actions widens to every action, and a
/// saved name the Mac no longer offers is kept until the owner unticks it.
final class ToolPicksTests: XCTestCase {
    private let offered: [String] = ["message_agent", "read_file", "web_fetch"]

    func testABotWithEveryActionOpensWithEveryBoxTickedAndSavesEveryAction() {
        let picks: ToolPicks = ToolPicks(offered: offered, saved: [])
        XCTAssertEqual(picks.rows.map(\.name), offered)
        XCTAssertTrue(picks.rows.allSatisfy(\.offered))
        XCTAssertTrue(picks.allOfferedTicked)
        XCTAssertFalse(picks.someOfferedTicked)
        XCTAssertEqual(picks.save, .everyTool, "every action, so actions added later are the bot's too")
    }

    func testAnUnchangedNamedSetStaysNamedEvenWhenItCoversEveryOfferedAction() {
        // The saved list is now a superset of every current tool: a save that changed nothing stays named, not nil.
        let saved: [String] = ["message_agent", "read_file", "web_fetch", "memory_save"]
        let picks: ToolPicks = ToolPicks(offered: offered, saved: saved)
        XCTAssertTrue(picks.allOfferedTicked)
        XCTAssertFalse(picks.widens)
        XCTAssertEqual(picks.save, .named(saved), "the legacy name stays among the named actions")
        // The same without a legacy name: naming every offered action is still a named set, not every action.
        let exact: ToolPicks = ToolPicks(offered: offered, saved: offered)
        XCTAssertEqual(exact.save, .named(offered))
    }

    func testTickingAllActionsWidensANamedSetToEveryAction() {
        var picks: ToolPicks = ToolPicks(offered: offered, saved: offered)
        picks.setAll(true)
        XCTAssertTrue(picks.widens, "ticking All actions always lifts the bounds")
        XCTAssertEqual(picks.save, .everyTool)
        // Unticking a row afterwards lets go of the All actions tick, as on the web.
        picks.setTicked("web_fetch", false)
        XCTAssertFalse(picks.allTicked)
        XCTAssertEqual(picks.save, .named(["message_agent", "read_file"]))
        picks.setTicked("web_fetch", true)
        XCTAssertEqual(picks.save, .named(offered), "re-ticking by hand is the unchanged named set again")
    }

    func testANamedSetCoveringEveryOfferedActionShowsAllActionsOffAndOneTickWidens() {
        // The All actions switch reads `widens`: off for a full named set, so one tap gives every action, not none.
        var picks: ToolPicks = ToolPicks(offered: offered, saved: offered)
        XCTAssertFalse(picks.widens, "the switch stands off")
        picks.setAll(true)
        XCTAssertTrue(picks.widens, "one tap turns it on")
        XCTAssertEqual(picks.save, .everyTool)
    }

    func testUntickingALegacyRowKeepsAllActions() {
        var picks: ToolPicks = ToolPicks(offered: offered, saved: offered + ["old_action"])
        XCTAssertFalse(picks.widens)
        picks.setAll(true)
        XCTAssertEqual(picks.save, .everyTool)
        picks.setTicked("old_action", false)
        XCTAssertTrue(picks.allTicked, "every action never named the legacy row, so letting it go keeps All actions")
        XCTAssertTrue(picks.widens)
        XCTAssertEqual(picks.save, .everyTool)
    }

    func testTickingTheLastUntickedActionByHandWidens() {
        var picks: ToolPicks = ToolPicks(offered: offered, saved: ["read_file"])
        XCTAssertEqual(picks.save, .named(["read_file"]))
        XCTAssertTrue(picks.someOfferedTicked)
        picks.setTicked("message_agent", true)
        picks.setTicked("web_fetch", true)
        XCTAssertEqual(picks.save, .everyTool, "all boxes newly ticked name an action the bot did not")
    }

    func testASubsetSavesNamedInRowOrderAndNothingPickedIsRefused() {
        var picks: ToolPicks = ToolPicks(offered: offered, saved: [])
        picks.setAll(false)
        XCTAssertEqual(picks.save, .nonePicked, "never an empty list, which would keep the saved actions")
        picks.setTicked("web_fetch", true)
        picks.setTicked("message_agent", true)
        XCTAssertEqual(picks.save, .named(["message_agent", "web_fetch"]), "row order, not tick order")
    }

    func testALegacyNameStaysATickedRowUntilTheOwnerUnticksIt() {
        var picks: ToolPicks = ToolPicks(offered: offered, saved: ["read_file", "memory_save"])
        XCTAssertEqual(picks.rows.map(\.name), offered + ["memory_save"], "the legacy row stands after the offered ones")
        XCTAssertEqual(picks.rows.last?.offered, false, "shown as no longer offered")
        XCTAssertEqual(picks.save, .named(["read_file", "memory_save"]), "a save never drops it unasked")
        // All actions is not the legacy row's to drop either.
        picks.setAll(false)
        XCTAssertEqual(picks.save, .named(["memory_save"]))
        picks.setTicked("memory_save", false)
        XCTAssertEqual(picks.save, .nonePicked)
        picks.setTicked("read_file", true)
        XCTAssertEqual(picks.save, .named(["read_file"]), "unticked, the legacy name is let go")
    }

    func testThePhoneReadsTheOfferedActionsInTheDaemonsOrder() async throws {
        let daemon = FakeDaemon(version: "1")
        let names: [String] = try await daemon.api().tools()
        XCTAssertEqual(names, offered)
        XCTAssertEqual(daemon.requests.filter { $0.path == "/api/tools" }.map(\.method), ["GET"])
    }

    func testChangingToolsLeavesEveryOtherFieldByteIdentical() throws {
        let saved: AgentRecordView = AgentRecordView(
            id: "a1", name: "Scout", role: "Watch", instructions: "Watch it.", effort: "high", approvals: "ask",
            tools: ["read_file", "memory_save"], madeBy: "owner", pausedAt: nil, refuses: "Never pays",
            look: AgentLook(shape: "pebble", expression: "happy", colour: "teal"))
        func body(_ request: AgentRequest) throws -> [String: Any] {
            try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(request)) as? [String: Any])
        }
        var before: [String: Any] = try body(AgentRequest.changing(saved, tools: saved.tools))
        var after: [String: Any] = try body(AgentRequest.changing(saved, tools: ["web_fetch"]))
        XCTAssertEqual(before["tools"] as? [String], ["read_file", "memory_save"])
        XCTAssertEqual(after["tools"] as? [String], ["web_fetch"])
        before["tools"] = nil
        after["tools"] = nil
        XCTAssertEqual(
            try JSONSerialization.data(withJSONObject: before, options: [.sortedKeys]),
            try JSONSerialization.data(withJSONObject: after, options: [.sortedKeys]),
            "byte-identical but for the actions")
        // Every action is nil, left out of the body as the daemon reads it; the rest still goes back as saved.
        let every: [String: Any] = try body(AgentRequest.changing(saved, tools: nil))
        XCTAssertNil(every["tools"])
        XCTAssertEqual(every["effort"] as? String, "high")
        XCTAssertEqual(every["approvals"] as? String, "ask")
        XCTAssertEqual(every["refuses"] as? String, "Never pays")
    }
}
