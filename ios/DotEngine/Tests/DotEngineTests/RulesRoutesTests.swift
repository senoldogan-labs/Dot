import Foundation
import XCTest

@testable import DotEngine

final class RulesRoutesTests: XCTestCase {
    func testPhoneReadsDraftsPreviewsAndAddsARule() async throws {
        let daemon = FakeDaemon(version: "1")
        let draftBody = #"{"behavior":"handoff","tool_glob":"shell","match_regex":"rm","description":"Leave deletion to me."}"#
        let savedBody = #"{"id":"rule_1","enabled":true,"behavior":"handoff","tool_glob":"shell","match_regex":"rm","description":"Leave deletion to me.","never_decided_by":null}"#
        daemon.failNext("GET", path: "/api/rules", status: 200, body: "[\(savedBody)]")
        daemon.failNext("GET", path: "/api/rules/usage", status: 200, body: #"{"rules":[{"rule_id":"rule_1","decides":2}],"partial":false,"problem":null}"#)
        daemon.failNext("POST", path: "/api/rules/draft", status: 200, body: draftBody)
        daemon.failNext("POST", path: "/api/rules/preview", status: 200, body: #"{"scanned":5,"fits":3,"would_decide":2,"partial":false,"problem":null}"#)
        daemon.failNext("POST", path: "/api/rules", status: 201, body: savedBody)

        let api: DaemonAPI = daemon.api()
        let rules: [SavedRule] = try await api.rules()
        XCTAssertEqual(rules.first?.matchRegex, "rm")
        let usage: RuleActivity = try await api.ruleActivity(days: 30)
        XCTAssertEqual(usage.rules.first?.ruleId, "rule_1")
        let draft: DraftRule = try await api.draftRule("Leave deletion to me.")
        let preview: RuleTryout = try await api.previewRule(draft, answer: .handoff, days: 30)
        XCTAssertEqual(preview.wouldDecide, 2)
        let saved: SavedRule = try await api.addRule(draft, answer: .handoff)
        XCTAssertEqual(saved.id, "rule_1")

        let body: [String: String] = try JSONDecoder().decode(
            [String: String].self, from: try XCTUnwrap(daemon.bodies("POST", "/api/rules").last))
        XCTAssertEqual(body, ["behavior": "handoff", "tool_glob": "shell", "match_regex": "rm", "description": "Leave deletion to me."])
    }

    private func rule(_ id: String, _ behavior: String, enabled: Bool) -> String {
        #"{"id":"\#(id)","enabled":\#(enabled),"behavior":"\#(behavior)","tool_glob":"shell","match_regex":"","description":""}"#
    }

    func testPhoneSwitchesARuleOffAndDeletesIt() async throws {
        let daemon = FakeDaemon(version: "1")
        daemon.failNext("PATCH", path: "/api/rules/rule_1", status: 200, body: rule("rule_1", "allow", enabled: false))
        daemon.failNext("DELETE", path: "/api/rules/rule_1", status: 200, body: rule("rule_1", "allow", enabled: false))

        let api: DaemonAPI = daemon.api()
        let off: SavedRule = try await api.setRule("rule_1", enabled: false)
        XCTAssertFalse(off.enabled)
        let gone: SavedRule = try await api.deleteRule("rule_1")
        XCTAssertEqual(gone.id, "rule_1")

        let body: [String: Bool] = try JSONDecoder().decode([String: Bool].self, from: try XCTUnwrap(daemon.bodies("PATCH", "/api/rules/rule_1").last))
        XCTAssertEqual(body, ["enabled": false])
    }

    /// What a rule's pattern fits arrives as data for the phone to word (item 4047); an older Mac sends none, and a
    /// `fits` this phone does not know yet reads as `pattern`, shown whole.
    func testPhoneReadsWhatARulesPatternFits() throws {
        let withReads = #"{"id":"rule_1","enabled":true,"behavior":"ask","tool_glob":"shell","match_regex":"\\brm\\b","description":"Mine.","reads":{"fits":"mentions","words":["rm"]},"note":"Mine.","never_decided_by":null}"#
        let rule: SavedRule = try JSONDecoder().decode(SavedRule.self, from: Data(withReads.utf8))
        XCTAssertEqual(rule.reads, RuleReading(fits: .mentions, words: ["rm"]))
        XCTAssertEqual(rule.note, "Mine.")
        let older: SavedRule = try JSONDecoder().decode(
            SavedRule.self,
            from: Data(#"{"id":"rule_1","enabled":true,"behavior":"ask","tool_glob":"shell","match_regex":"rm","description":"Mine."}"#.utf8))
        XCTAssertNil(older.reads)
        XCTAssertNil(older.note)
        let unknown: SavedRule = try JSONDecoder().decode(
            SavedRule.self,
            from: Data(
                #"{"id":"rule_1","enabled":true,"behavior":"ask","tool_glob":"shell","match_regex":"rm","description":"","reads":{"fits":"nearby","words":[]},"note":""}"#
                    .utf8))
        XCTAssertEqual(unknown.reads?.fits, .pattern)
        let draft: DraftRule = try JSONDecoder().decode(
            DraftRule.self,
            from: Data(
                #"{"behavior":"ask","tool_glob":"shell","match_regex":"\\brm\\b","description":"For any shell command that mentions “rm”: Dot asks you first.","reads":{"fits":"mentions","words":["rm"]}}"#
                    .utf8))
        XCTAssertEqual(draft.reads, RuleReading(fits: .mentions, words: ["rm"]))
    }

    /// The daemon takes from a phone only a change that makes Dot ask more (`routes_data.py`, items 678 and 981).
    func testAPhoneReachesOnlyWhatMakesDotAskMore() throws {
        let rules: [SavedRule] = try JSONDecoder().decode(
            [SavedRule].self,
            from: Data(
                "[\(rule("early", "allow", enabled: true)),\(rule("ask", "ask", enabled: true)),\(rule("hand", "handoff", enabled: false)),\(rule("pre", "preapproved", enabled: true)),\(rule("late", "allow", enabled: true))]"
                    .utf8))
        XCTAssertEqual(rules.map { ruleReach($0, among: rules) }, [.shields, .asks, .asks, .lets, .lets])
        let off: [SavedRule] = try JSONDecoder().decode(
            [SavedRule].self, from: Data("[\(rule("early", "allow", enabled: true)),\(rule("pre", "preapproved", enabled: false))]".utf8))
        XCTAssertEqual(ruleReach(off[0], among: off), .lets, "a preapproved rule that is off stands in for nothing")
    }
}
