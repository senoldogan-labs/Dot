import DotEngine
import XCTest

@testable import DotNext

/// The Saved pages (item 2870): the words of a revision by how it came to be, what Restore is offered for, and the 409 of
/// a restore that came too late.
final class SavedTests: XCTestCase {
    private let english: Locale = Locale(identifier: "en_US")
    private let page: String = "page_" + String(repeating: "a", count: 24)

    private func revision(_ number: Int, _ source: String) -> SavedRevision {
        SavedRevision(outputId: "saved_1", revision: number, pageId: page, runId: nil, source: source, createdAt: 1_800_000_000)
    }

    func testOldReadsCannotPublishAfterAnABASearchOrRemovalRefresh() {
        var reads = SavedReads()
        let first = reads.begin("A")
        reads.changedSearch()
        XCTAssertFalse(reads.accepts(first, search: "B"))
        _ = reads.begin("B")
        reads.changedSearch()
        XCTAssertFalse(reads.accepts(first, search: "A"), "even before the second A read starts")
        XCTAssertEqual(reads.searchVersion, 2, "even coalesced edits reschedule the search task")
        let next = reads.begin("A")
        XCTAssertTrue(reads.accepts(next, search: " A "))
        let afterRemoval = reads.begin("A")
        XCTAssertFalse(reads.accepts(next, search: "A"), "neither an old result nor an old error may replace this read")
        XCTAssertTrue(reads.accepts(afterRemoval, search: "A"))
    }

    func testOnlyTheMissingSavedCopyIsAlreadyRemoved() {
        let path = "/api/saved/saved_plan"
        XCTAssertNil(savedRemovalFailure(.status(path: path, code: 404, body: #"{"message":"saved output not found"}"#)))
        XCTAssertEqual(savedRemovalFailure(.status(path: path, code: 404, body: #"{"detail":"Not Found"}"#)), .daemonTooOld)
        XCTAssertEqual(savedRemovalFailure(.status(path: path, code: 503, body: #"{"message":"Removal unavailable"}"#)), .other("Removal unavailable"))
    }

    func testPinAndDeleteCannotOverlapOrEraseEachOthersFailure() {
        var write = SavedWrite()
        XCTAssertTrue(write.claim("saved_file"))
        XCTAssertFalse(write.claim("saved_plan"), "pinning must not hide a pending delete's result")
        XCTAssertFalse(write.claim("saved_file"), "a second confirmation cannot repeat the write")
        write.finish()
        XCTAssertTrue(write.claim("saved_plan"))
        XCTAssertFalse(write.claim("saved_file"), "deletion waits for a pin and its refresh to finish")
    }

    func testFixtureDeletesTheExactIDOnceAndFiltersFreshReads() async throws {
        let api = SettingsFixture.saved.api()
        let pages = try await api.savedOutputs(matching: "pLaN")
        XCTAssertEqual(pages.map(\.id), ["saved_plan"])
        try await api.deleteSaved("saved_plan")
        do {
            try await api.deleteSaved("saved_plan")
            XCTFail("the second deletion must not report success")
        } catch { XCTAssertEqual(error.statusCode, 404) }
        let remaining = try await api.savedOutputs()
        XCTAssertEqual(remaining.map(\.id), ["saved_file"])
    }

    func testARevisionSaysHowItCameToBeAndTheCurrentOneSaysSo() {
        let saved: String = savedRevisionWords(revision(1, "save"), current: 3, locale: english)
        let updated: String = savedRevisionWords(revision(2, "update"), current: 3, locale: english)
        let restored: String = savedRevisionWords(revision(3, "restore"), current: 3, locale: english)
        let earlier: String = savedRevisionWords(revision(3, "restore"), current: 4, locale: english)
        XCTAssertEqual(Set([saved, updated, earlier]).count, 3, "each source has its own words")
        XCTAssertTrue(saved.contains("1") && updated.contains("2") && restored.contains("3"), "the number is said")
        XCTAssertNotEqual(restored, earlier, "the current revision says so")
        XCTAssertTrue(restored.hasPrefix(earlier), "and says nothing else of it")
    }

    func testTheBookmarkSavesThenUnsavesAndASecondTapWhileWorkingDoesNothing() {
        XCTAssertEqual(SaveState.unsaved.tapped(), .saving)
        XCTAssertEqual(SaveState.saving.finished(true), .saved)
        XCTAssertEqual(SaveState.saving.finished(false), .unsaved, "a failed save can be tried again")
        XCTAssertEqual(SaveState.saved.tapped(), .removing, "a second tap on the filled bookmark unsaves")
        XCTAssertEqual(SaveState.removing.finished(true), .unsaved)
        XCTAssertEqual(SaveState.removing.finished(false), .saved, "a failed removal stays saved")
        XCTAssertNil(SaveState.unknown.tapped())
        XCTAssertNil(SaveState.saving.tapped())
        XCTAssertNil(SaveState.removing.tapped())
    }

    func testRestoreIsOfferedForAnEarlierRevisionOnly() {
        XCTAssertTrue(savedCanRestore(viewing: 1, current: 3))
        XCTAssertFalse(savedCanRestore(viewing: 3, current: 3), "restoring the current one would change nothing")
    }

    func testOnlyA409IsThePageChangingMeanwhile() {
        func status(_ code: Int) -> DaemonRequestError { .status(path: "/api/saved/saved_1/restore", code: code, body: "") }
        XCTAssertTrue(savedRestoreWasStale(status(409)))
        XCTAssertFalse(savedRestoreWasStale(status(404)), "a page that is gone is not a change meanwhile")
        XCTAssertFalse(savedRestoreWasStale(status(500)))
    }

    func testTheListLineSaysTheRevisionAndWhenItChanged() {
        let output: SavedOutput = SavedOutput(
            id: "saved_1", threadId: "thr_1", title: "Plan", pinnedAt: nil, createdAt: 1_800_000_000, updatedAt: 1_800_000_000,
            revision: 4, pageId: page)
        XCTAssertTrue(savedMeta(output, locale: english).contains("4"))
        XCTAssertEqual(savedQuery("  plan \n"), "plan", "a search is read without the spaces round it")
    }

    func testTheWireShapeDecodes() throws {
        let json: String = """
            {"id":"saved_1","thread_id":"thr_1","title":"Plan","kind":"page","pinned_at":1800000200.5,"created_at":1800000000,"updated_at":1800000100,"revision":2,"page_id":"\(page)"}
            """
        let decoded: SavedOutput = try JSONDecoder().decode(SavedOutput.self, from: Data(json.utf8))
        XCTAssertEqual(decoded.threadId, "thr_1")
        XCTAssertTrue(decoded.pinned)
        XCTAssertEqual(decoded.revision, 2)
    }
}
