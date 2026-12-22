import Foundation
import XCTest

@testable import DotEngine

/// What the phone does with notes beyond reading them: add one, pin or unpin it, forget it and bring it back from the
/// trash. Each call reaches the daemon's route with its method and body, and decodes what the daemon answers.
final class MemoryNotesTests: XCTestCase {
    private static let host: String = "memory.test"

    override func setUp() {
        super.setUp()
        ActivityDaemon.reset()
    }

    private func api() -> DaemonAPI {
        let configuration: URLSessionConfiguration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [ActivityDaemon.self]
        let session: URLSession = URLSession(configuration: configuration)
        return DaemonAPI(host: DaemonHost(name: Self.host, origin: URL(string: "https://\(Self.host)")!), key: "k", session: session, streamSession: session)
    }

    private func record(_ id: String, pinned: Double?) -> String {
        let pin: String = pinned.map { String($0) } ?? "null"
        return
            #"{"id":"\#(id)","content":"Invoices live in ~/Documents.","tags":["work","money"],"created_at":1,"updated_at":2,"source_run":null,"agent_id":null,"used_count":0,"last_used_at":null,"expires_at":null,"replaced_by":null,"tainted":false,"merged_into":null,"merged_from":[],"pinned_at":\#(pin),"rested_at":null,"edited_by":null,"proposed":null}"#
    }

    func testOldAndSupersededMemoryRecordsKeepTheirHistory() throws {
        let old = #"{"id":"a","content":"before","updated_at":2,"tags":[],"tainted":false"#
        func note(_ extra: String) throws -> MemoryNote {
            try JSONDecoder().decode(MemoryNote.self, from: Data((old + extra + "}").utf8))
        }
        XCTAssertNil(try note("").restedAt)
        XCTAssertNil(try note("").replacedBy)
        XCTAssertEqual(try note(#","replaced_by":"b","rested_at":3.25"#).replacedBy, "b")
        XCTAssertEqual(try note(#","replaced_by":"b","rested_at":3.25"#).restedAt, 3.25)
    }

    private func body(_ line: String) throws -> [String: Any] {
        let seen: ActivityDaemon.Seen = try XCTUnwrap(ActivityDaemon.seen.last { $0.line == line })
        return try XCTUnwrap(JSONSerialization.jsonObject(with: XCTUnwrap(seen.body)) as? [String: Any])
    }

    func testANoteIsAddedWithItsWordsAndTags() async throws {
        ActivityDaemon.answer("POST /api/memories", 201, #"{"record":\#(record("m1", pinned: nil)),"created":true,"similar":[]}"#)
        let saved: SavedNote = try await api().addMemory(MemoryWrite(content: "Invoices live in ~/Documents.", tags: ["work", "money"]))
        XCTAssertTrue(saved.created)
        XCTAssertEqual(saved.record.tags, ["work", "money"])
        let sent: [String: Any] = try body("POST /api/memories")
        XCTAssertEqual(sent["content"] as? String, "Invoices live in ~/Documents.")
        XCTAssertEqual(sent["tags"] as? [String], ["work", "money"])
    }

    func testAPinIsPutAndTakenOffWithTheBoolTheDaemonRequires() async throws {
        ActivityDaemon.answer("PUT /api/memories/m1/pin", 200, record("m1", pinned: 5))
        let pinned: MemoryNote = try await api().pinMemory("m1", pinned: true)
        XCTAssertEqual(pinned.pinnedAt, 5)
        XCTAssertEqual(try body("PUT /api/memories/m1/pin")["pinned"] as? Bool, true)
        ActivityDaemon.answer("PUT /api/memories/m1/pin", 200, record("m1", pinned: nil))
        let loose: MemoryNote = try await api().pinMemory("m1", pinned: false)
        XCTAssertNil(loose.pinnedAt)
        XCTAssertEqual(try body("PUT /api/memories/m1/pin")["pinned"] as? Bool, false)
    }

    func testAHeldNoteIsListedAndSavedOrDismissedByItsRunAndPlace() async throws {
        let held: String =
            #"{"run_id":"run_1","goal":"Morning brief","origin":"schedule","index":2,"text":"Invoices are due on the fifth.","at":10.5,"tainted":true}"#
        ActivityDaemon.answer("GET /api/memories/waiting", 200, "[\(held)]")
        let waiting: [WaitingNote] = try await api().waitingNotes()
        let note: WaitingNote = try XCTUnwrap(waiting.first)
        XCTAssertEqual(note.id, "run_1:2")
        XCTAssertEqual(note.goal, "Morning brief")
        XCTAssertEqual(note.origin, "schedule")
        XCTAssertTrue(note.tainted)
        ActivityDaemon.answer("POST /api/memories/waiting/run_1/2/save", 200, "[]")
        let left: [WaitingNote] = try await api().saveWaitingNote(note)
        XCTAssertEqual(left, [])
        ActivityDaemon.answer("POST /api/memories/waiting/run_1/2/dismiss", 200, "[\(held)]")
        let after: [WaitingNote] = try await api().dismissWaitingNote(note)
        XCTAssertEqual(after, [note])
    }

    func testTheDefaultModelIsSentAndTheMacsAnswerRead() async throws {
        ActivityDaemon.answer("POST /api/models/main", 200, #"{"main":"claude_code:opus"}"#)
        let kept: ModelsConfig = try await api().setMainModel("claude_code:opus")
        XCTAssertEqual(kept.main, "claude_code:opus")
        XCTAssertEqual(try body("POST /api/models/main")["model"] as? String, "claude_code:opus")
    }

    func testTheTrashDecodesAndANoteComesBackFromIt() async throws {
        ActivityDaemon.answer(
            "GET /api/memories/trash", 200,
            #"{"items":[{"record":\#(record("m2", pinned: nil)),"trashed_at":100.5,"purged_at":2592100.5}],"total":1,"trash_days":30}"#)
        let trash: MemoryTrash = try await api().memoryTrash()
        XCTAssertEqual(trash.total, 1)
        XCTAssertEqual(trash.trashDays, 30)
        XCTAssertEqual(trash.items.first?.id, "m2")
        XCTAssertEqual(trash.items.first?.purgedAt, 2_592_100.5)
        ActivityDaemon.answer("POST /api/memories/trash/m2/restore", 200, record("m2", pinned: nil))
        let back: MemoryNote = try await api().restoreMemory("m2")
        XCTAssertEqual(back.id, "m2")
        ActivityDaemon.answer("DELETE /api/memories/m2", 200, record("m2", pinned: nil))
        let gone: MemoryNote = try await api().forgetMemory("m2")
        XCTAssertEqual(gone.id, "m2")
        XCTAssertTrue(ActivityDaemon.seen.contains { $0.line == "DELETE /api/memories/m2" })
    }

    func testTheNotesAboutYouDecodeAndOneIsSaidToBeRightAsItWasShown() async throws {
        let about: String =
            #"{"id":"m3","content":"The user studies in Oulu.","tags":["user"],"created_at":1,"updated_at":1764570000.123456,"source_run":"run_1","agent_id":null,"used_count":0,"last_used_at":null,"expires_at":null,"replaced_by":null,"tainted":true,"merged_into":null,"merged_from":[],"pinned_at":null,"rested_at":null,"edited_by":null,"proposed":null,"kind":"profile"}"#
        ActivityDaemon.answer("GET /api/memories/about-you", 200, #"{"notes":[\#(about)],"to_check":1}"#)
        let notes: AboutYouNotes = try await api().aboutYou()
        XCTAssertEqual(notes.toCheck, 1)
        XCTAssertEqual(notes.notes.first?.kind, "profile")
        XCTAssertEqual(notes.notes.first?.tainted, true)
        ActivityDaemon.answer("POST /api/memories/m3/vouch", 200, about.replacingOccurrences(of: #""tainted":true"#, with: #""tainted":false"#))
        let vouched: MemoryNote = try await api().vouchMemory("m3", updatedAt: try XCTUnwrap(notes.notes.first).updatedAt)
        XCTAssertFalse(vouched.tainted)
        XCTAssertEqual(try body("POST /api/memories/m3/vouch")["updated_at"] as? Double, 1_764_570_000.123456, "the time as it was shown, every digit")
    }

    func testANotesPageFromADaemonBeforeItem2297HasNoCountToCheck() throws {
        let page: MemoryList = try JSONDecoder().decode(MemoryList.self, from: Data(#"{"total":0,"items":[],"resting":[]}"#.utf8))
        XCTAssertNil(page.toCheck)
        let newer: MemoryList = try JSONDecoder().decode(MemoryList.self, from: Data(#"{"total":0,"items":[],"resting":[],"to_check":2}"#.utf8))
        XCTAssertEqual(newer.toCheck, 2)
    }

    func testMemoryEmbeddingsReadAndSwitchWithRestartState() async throws {
        ActivityDaemon.answer("GET /api/memories/embeddings", 200, #"{"embed_enabled":true,"active":true,"restart_needed":false}"#)
        let current: MemoryEmbeddingsView = try await api().memoryEmbeddings()
        XCTAssertTrue(current.embedEnabled)
        XCTAssertTrue(current.active)
        XCTAssertFalse(current.restartNeeded)

        ActivityDaemon.answer("PUT /api/memories/embeddings", 200, #"{"embed_enabled":false,"active":true,"restart_needed":true}"#)
        let off: MemoryEmbeddingsView = try await api().setMemoryEmbeddings(false)
        XCTAssertFalse(off.embedEnabled)
        XCTAssertTrue(off.active)
        XCTAssertTrue(off.restartNeeded)
        XCTAssertEqual(try body("PUT /api/memories/embeddings")["embed_enabled"] as? Bool, false)

        ActivityDaemon.answer("PUT /api/memories/embeddings", 200, #"{"embed_enabled":true,"active":true,"restart_needed":false}"#)
        let backOn: MemoryEmbeddingsView = try await api().setMemoryEmbeddings(true)
        XCTAssertTrue(backOn.embedEnabled)
        XCTAssertFalse(backOn.restartNeeded)
        XCTAssertEqual(try body("PUT /api/memories/embeddings")["embed_enabled"] as? Bool, true)
    }
}
