import XCTest

@testable import DotEngine

/// The contract of the Settings pages made native in items 1770-1774 (PLAN §26's part): the daemon's JSON (as its routes answer, keys
/// the phone does not read included) decodes, and the bodies the phone sends carry every key the daemon requires.
final class SettingsDetailTests: XCTestCase {
    private func decode<T: Decodable>(_ type: T.Type, _ json: String) throws -> T { try JSONDecoder().decode(type, from: Data(json.utf8)) }

    private func object(_ value: some Encodable) throws -> [String: Any] {
        try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(value)) as? [String: Any])
    }

    func testReactionSettingsSendOneTypedKeyAndValue() async throws {
        let daemon = FakeDaemon(version: "1")
        let api: DaemonAPI = daemon.api()
        let path: String = "/api/reactions/settings"
        let answer: String = #"{"follow_ups":true,"good":"feedback","love":"feedback","wrong":"follow_up","again":"follow_up","explain":"follow_up","hold":"follow_up"}"#
        XCTAssertEqual(ReactionSettingsKey.allCases.map(\.rawValue), ["good", "love", "wrong", "again", "explain", "hold"])
        daemon.failNext("POST", path: path, status: 200, body: answer)
        let saved: ReactionsConfig = try await api.setReactionSetting(.love, value: .followUp)
        XCTAssertEqual(saved.hold, "follow_up", "the response is the full config")
        daemon.failNext("POST", path: path, status: 200, body: answer)
        _ = try await api.setReactionSetting(.hold, value: .feedback)
        daemon.failNext("POST", path: path, status: 200, body: answer)
        _ = try await api.setReactionsFollowUps(false)
        let writes: [[String: JSONValue]] = try daemon.requests.filter { $0.method == "POST" && $0.path == path }.map {
            try JSONDecoder().decode([String: JSONValue].self, from: XCTUnwrap($0.body))
        }
        XCTAssertEqual(writes, [
            ["key": .string("love"), "value": .string("follow_up")],
            ["key": .string("hold"), "value": .string("feedback")],
            ["key": .string("follow_ups"), "value": .bool(false)],
        ])
    }

    func testFreeModeOnSaysItWasConfirmedAndOffDoesNot() throws {
        let on: [String: Any] = try object(FreeModeSwitch(free: true, confirmed: true))
        XCTAssertEqual(Set(on.keys), ["free", "confirmed"])
        XCTAssertEqual(on["confirmed"] as? Bool, true)
        let off: [String: Any] = try object(FreeModeSwitch(free: false, confirmed: false))
        XCTAssertEqual(off["free"] as? Bool, false)
        XCTAssertEqual(off["confirmed"] as? Bool, false)
    }

    func testANotesPageDecodesAndAnEditSendsWordsAndTags() throws {
        let record: String =
            #"{"id":"m1","content":"Short answers.","tags":["owner"],"created_at":1,"updated_at":2,"source_run":"run_1","agent_id":null,"used_count":4,"last_used_at":3,"expires_at":null,"replaced_by":null,"tainted":false,"merged_into":null,"merged_from":[],"pinned_at":null,"rested_at":null,"edited_by":null,"proposed":null}"#
        let page: MemoryList = try decode(MemoryList.self, #"{"total":1,"items":[\#(record)],"resting":[],"rested":{},"scores":{},"agents":{}}"#)
        XCTAssertEqual(page.items.first?.content, "Short answers.")
        XCTAssertEqual(page.total, 1)
        XCTAssertEqual(Set(try object(MemoryWrite(content: "x", tags: [])).keys), ["content", "tags"])
    }

    func testTheMemoryDocumentGroupsTheMacsNotesAndKeepsRestingNotesApart() throws {
        let page: MemoryList = try decode(MemoryList.self, #"""
        {"total":3,"items":[
          {"id":"fact","content":"The garden has roses.","tags":[],"updated_at":2,"tainted":false},
          {"id":"preference","content":"Short replies.","tags":[],"updated_at":2,"tainted":false},
          {"id":"promise","content":"Send the list on Monday.","tags":[],"updated_at":2,"tainted":false}
        ],"resting":["fact"],"sections":{"fact":"facts","preference":"preferences","promise":"commitments"}}
        """#)
        let sections = try XCTUnwrap(page.sections)
        for (section, expected) in [(MemorySection.facts, []), (.preferences, ["preference"]), (.commitments, ["promise"]), (.resting, ["fact"])] {
            XCTAssertEqual(section.notes(in: page.items, sections: sections, resting: Set(page.resting)).map(\.id), expected)
        }
        // Older daemons have no grouping field and the same notes still open.
        XCTAssertEqual(MemorySection.facts.notes(in: page.items, sections: [:], resting: []).count, 3)
    }

    func testAnAgentDecodesWithItsLook() throws {
        let agent: String =
            #"{"id":"ag","name":"Scout","role":"","instructions":"","effort":null,"approvals":null,"tools":[],"created_at":0,"updated_at":0,"made_by":null,"look":{"shape":"pebble","expression":"happy","colour":"teal"},"paused_at":null,"refuses":""}"#
        let list: [AgentListItem] = try decode(
            [AgentListItem].self,
            #"[{"record":\#(agent),"latest":null,"latest_title":null,"home":{"id":"thr_1","title":"Hello","source":"ui","created_at":0,"updated_at":5,"pinned_at":null,"run_count":1,"latest_run_id":"r","latest_status":"done","latest_mode":"task","latest_created_at":0,"unread":false,"actor_id":"ag","last_message":"","last_role":"agent","loop_cron":null,"loop_next_at":null,"team":null}}]"#)
        XCTAssertEqual(list.first?.home?.id, "thr_1")
        let record: AgentRecordView = try XCTUnwrap(list.first?.record)
        XCTAssertEqual(record.look?.colour, "teal")
    }
}
