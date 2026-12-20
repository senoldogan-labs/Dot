import DotEngine
import XCTest

@testable import DotNext

final class RewindNoteTests: XCTestCase {
    private func cut(_ text: String) throws -> RewindView {
        let json = #"{"thread_id":"chat","back_to":null,"text":"\#(text)","files":[],"reverted":[],"left":[]}"#
        return try JSONDecoder().decode(RewindView.self, from: Data(json.utf8))
    }

    @MainActor
    func testANoteKeptBeforeTheAskSurvivesReopeningWithItsAnswer() throws {
        let suite = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let shelf = RewindNoteShelf(defaults: defaults)
        XCTAssertFalse(shelf.begin(run: "run", thread: "chat", now: 100))
        shelf.answered(run: "run", cut: try cut("my words"))
        let reopened = RewindNoteShelf(defaults: defaults)
        XCTAssertEqual(reopened.notes(for: "chat", now: 200).first?.cut?.text, "my words")
        XCTAssertTrue(reopened.notes(for: "other", now: 200).isEmpty)
        reopened.end(run: "run")
        XCTAssertTrue(reopened.notes(now: 200).isEmpty)
    }

    @MainActor
    func testBeginningAgainKeepsTheAnswerAndOnlyAnUnansweredNoteDrops() throws {
        let suite = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let shelf = RewindNoteShelf(defaults: defaults)
        shelf.begin(run: "answered", thread: "chat", now: 100)
        shelf.answered(run: "answered", cut: try cut("kept"))
        XCTAssertTrue(shelf.begin(run: "answered", thread: "chat", now: 300))
        XCTAssertEqual(shelf.notes(now: 300).first?.askedAt, 100)
        shelf.dropUnanswered(run: "answered")
        XCTAssertEqual(shelf.notes(now: 300).first?.cut?.text, "kept")
        shelf.begin(run: "refused", thread: "chat", now: 300)
        shelf.dropUnanswered(run: "refused")
        XCTAssertEqual(shelf.notes(now: 300).map(\.runId), ["answered"])
    }

    @MainActor
    func testOldAndUnreadableNotesAreLetGo() throws {
        let suite = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let shelf = RewindNoteShelf(defaults: defaults)
        shelf.begin(run: "old", thread: "chat", now: 0)
        XCTAssertTrue(shelf.notes(now: 8 * 24 * 60 * 60).isEmpty)
        defaults.set(Data([1, 2, 3]), forKey: "rewindNotes")
        XCTAssertTrue(shelf.notes(now: 0).isEmpty)
        shelf.erase()
        XCTAssertNil(defaults.object(forKey: "rewindNotes"))
    }
}
