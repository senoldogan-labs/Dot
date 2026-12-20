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
        // Times near the clock: `answered` and `end` read the notes as of now, so a note asked long ago is let go.
        let asked: Double = Date().timeIntervalSince1970
        XCTAssertFalse(shelf.begin(run: "run", thread: "chat", now: asked))
        shelf.answered(run: "run", cut: try cut("my words"))
        let reopened = RewindNoteShelf(defaults: defaults)
        XCTAssertEqual(reopened.notes(for: "chat", now: asked + 100).first?.cut?.text, "my words")
        XCTAssertTrue(reopened.notes(for: "other", now: asked + 100).isEmpty)
        reopened.end(run: "run")
        XCTAssertTrue(reopened.notes(now: asked + 100).isEmpty)
    }

    @MainActor
    func testBeginningAgainKeepsTheAnswerAndOnlyAnUnansweredNoteDrops() throws {
        let suite = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let shelf = RewindNoteShelf(defaults: defaults)
        let asked: Double = Date().timeIntervalSince1970
        shelf.begin(run: "answered", thread: "chat", now: asked)
        shelf.answered(run: "answered", cut: try cut("kept"))
        XCTAssertTrue(shelf.begin(run: "answered", thread: "chat", now: asked + 200))
        XCTAssertEqual(shelf.notes(now: asked + 200).first?.askedAt, asked)
        shelf.dropUnanswered(run: "answered")
        XCTAssertEqual(shelf.notes(now: asked + 200).first?.cut?.text, "kept")
        shelf.begin(run: "refused", thread: "chat", now: asked + 200)
        shelf.dropUnanswered(run: "refused")
        XCTAssertEqual(shelf.notes(now: asked + 200).map(\.runId), ["answered"])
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
