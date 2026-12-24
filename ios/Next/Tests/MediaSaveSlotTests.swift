import AVFoundation
import XCTest

@testable import DotNext

@MainActor
final class MediaSaveSlotTests: XCTestCase {
    private let copy = URL(fileURLWithPath: "/tmp/media-export-fixture/clip.mp4")

    func testOneCopyAtATimeAndShareOwnsTheCopyUntilDismissed() async throws {
        var removed: [URL] = []
        let export = MediaExport(photos: .init(authorize: { true }, save: { _ in .saved }), remove: { removed.append($0) })
        let (gate, release) = AsyncStream<Void>.makeStream()
        let job = try XCTUnwrap(export.start(.share) {
            for await _ in gate { break }
            return .success(self.copy)
        })
        XCTAssertEqual(export.working, .share)
        XCTAssertTrue(export.canCancel)
        XCTAssertNil(export.start(.files) { XCTFail("second copy began"); return .success(self.copy) })
        release.yield()
        await job.value
        let shown = try XCTUnwrap(export.presentation)
        XCTAssertEqual(shown.url, copy)
        XCTAssertEqual(shown.action, .share)
        XCTAssertEqual(removed, [])
        XCTAssertTrue(export.acquire(shown))
        export.close()
        XCTAssertEqual(removed, [], "the share sheet still owns the file")
        export.dismissed(shown)
        export.dismissed(shown)
        XCTAssertEqual(removed, [copy], "dismissal removes exactly the held temporary copy")
        XCTAssertFalse(export.isBusy)
    }

    func testClosingBeforeAnyControllerAcquiresTheCopyRemovesIt() async throws {
        var removed: [URL] = []
        let export = MediaExport(photos: .init(authorize: { true }, save: { _ in .saved }), remove: { removed.append($0) })
        let job = try XCTUnwrap(export.start(.share) { .success(self.copy) })
        await job.value
        let requested = try XCTUnwrap(export.presentation)
        export.close()
        XCTAssertEqual(removed, [copy], "no controller acquired the requested copy")
        XCTAssertNil(export.presentation)
        XCTAssertFalse(export.acquire(requested), "a delayed sheet cannot take the removed copy")
        let next = try XCTUnwrap(export.start(.files) { .success(self.copy) })
        await next.value
        let later = try XCTUnwrap(export.presentation)
        export.presentationWillDismiss(requested)
        export.dismissed(requested)
        XCTAssertEqual(export.presentation, later, "a delayed dismissal cannot remove a new request")
        XCTAssertEqual(removed, [copy])
        export.presentationWillDismiss(later)
        XCTAssertEqual(removed, [copy, copy])
    }

    func testCancelledLateCopyCannotPresentOrClearNewWork() async throws {
        var removed: [URL] = []
        let export = MediaExport(photos: .init(authorize: { true }, save: { _ in .saved }), remove: { removed.append($0) })
        let (entered, tellEntered) = AsyncStream<Void>.makeStream()
        var releaseLate: CheckedContinuation<Void, Never>?
        var sawCancellation = false
        let first = try XCTUnwrap(export.start(.share) {
            await withCheckedContinuation { continuation in
                releaseLate = continuation
                tellEntered.yield()
            }
            sawCancellation = Task.isCancelled
            return .success(self.copy)
        })
        for await _ in entered { break }
        export.cancelCopy()
        let (secondGate, releaseSecond) = AsyncStream<Void>.makeStream()
        let next = try XCTUnwrap(export.start(.files) {
            for await _ in secondGate { break }
            return .failure(FileFailure(words: "Not on your Mac"))
        })
        try XCTUnwrap(releaseLate).resume()
        await first.value
        XCTAssertTrue(sawCancellation, "cancel actually cancelled the transfer task")
        XCTAssertNil(export.presentation)
        XCTAssertEqual(removed, [copy])
        XCTAssertEqual(export.working, .files, "the obsolete copy does not end the new one")
        releaseSecond.yield()
        await next.value
        XCTAssertFalse(export.isBusy)
        XCTAssertEqual(export.notice?.words, "Not on your Mac")
    }

    func testPhotosDenialDoesNotCopyAndNextAttemptCanSave() async throws {
        var allowed = false
        var copies = 0
        var removed: [URL] = []
        let export = MediaExport(photos: .init(authorize: { allowed }, save: { _ in .saved }), remove: { removed.append($0) })
        let denied = try XCTUnwrap(export.start(.photos) { copies += 1; return .success(self.copy) })
        await denied.value
        XCTAssertEqual(copies, 0)
        XCTAssertNotNil(export.notice)
        allowed = true
        let accepted = try XCTUnwrap(export.start(.photos) { copies += 1; return .success(self.copy) })
        await accepted.value
        XCTAssertEqual(copies, 1)
        XCTAssertEqual(removed, [copy])
        XCTAssertNil(export.presentation)
    }

    func testPhotosFailureOffersTheSameOriginalCopyToFiles() async throws {
        var removed: [URL] = []
        let export = MediaExport(photos: .init(authorize: { true }, save: { _ in .failed }), remove: { removed.append($0) })
        let job = try XCTUnwrap(export.start(.photos) { .success(self.copy) })
        await job.value
        XCTAssertTrue(export.offersFiles)
        XCTAssertEqual(removed, [])
        export.saveInstead()
        let shown = try XCTUnwrap(export.presentation)
        XCTAssertEqual(shown.url, copy)
        XCTAssertEqual(shown.action, .files)
        XCTAssertTrue(export.acquire(shown))
        export.presentationWillDismiss(shown)
        XCTAssertEqual(removed, [], "the controller is still using the copy")
        export.dismissed(shown)
        XCTAssertEqual(removed, [copy])
    }

    func testClosingWhilePhotosWritesWaitsForItsResultBeforeRemovingTheCopy() async throws {
        var removed: [URL] = []
        let (entered, tellEntered) = AsyncStream<Void>.makeStream()
        let (gate, release) = AsyncStream<Void>.makeStream()
        let export = MediaExport(photos: .init(authorize: { true }, save: { _ in
            tellEntered.yield()
            for await _ in gate { break }
            return .saved
        }), remove: { removed.append($0) })
        let job = try XCTUnwrap(export.start(.photos) { .success(self.copy) })
        for await _ in entered { break }
        XCTAssertFalse(export.canCancel, "Photos is already using the full file")
        export.close()
        XCTAssertEqual(removed, [])
        XCTAssertNil(export.start(.photos) { XCTFail("Photos is still writing"); return .success(self.copy) })
        release.yield()
        await job.value
        XCTAssertEqual(removed, [copy])
        XCTAssertNil(export.notice)
        XCTAssertFalse(export.isBusy)
    }

    func testPlayerOnlyReportsFailureOfTheCurrentItemAndCanTryAgain() {
        let playback = MediaPlayback()
        let asset = AVURLAsset(url: copy)
        playback.start(asset)
        let first = playback.generation
        playback.statusChanged(.unknown, for: first)
        XCTAssertFalse(playback.failed, "buffering is not failure")
        playback.statusChanged(.failed, for: first)
        XCTAssertTrue(playback.failed)
        playback.start(asset)
        let second = playback.generation
        XCTAssertNotEqual(first, second)
        XCTAssertFalse(playback.failed)
        playback.statusChanged(.failed, for: first)
        XCTAssertFalse(playback.failed, "old item cannot fail a retry")
        playback.itemFailed(second)
        XCTAssertTrue(playback.failed)
        playback.stop()
        XCTAssertNil(playback.item)
    }

    /// The item's own observer reports the failure of a file that cannot be read; the test above calls `statusChanged` by
    /// hand, which says nothing of whether the player ever does.
    func testARealItemThatCannotBeReadIsReportedByItsObserver() async throws {
        let playback = MediaPlayback()
        playback.start(AVURLAsset(url: URL(fileURLWithPath: "/nonexistent/clip.mp4")))
        let deadline = ContinuousClock.now + .seconds(20)
        while !playback.failed, ContinuousClock.now < deadline { try await Task.sleep(for: .milliseconds(50)) }
        XCTAssertTrue(playback.failed, "the player reports the item it could not load")
        playback.stop()
    }

    func testFailedReloadShowsItsReasonAndCanBeTriedAgain() async throws {
        let playback = MediaPlayback()
        playback.start(AVURLAsset(url: copy))
        playback.statusChanged(.failed, for: playback.generation)
        let retry = try XCTUnwrap(playback.retry { .failure(FileFailure(words: "Not on your Mac")) })
        XCTAssertNil(playback.retry { XCTFail("second retry began"); return .failure(FileFailure(words: "")) })
        await retry.value
        XCTAssertTrue(playback.failed)
        XCTAssertEqual(playback.detail, "Not on your Mac")
        XCTAssertFalse(playback.trying)
        let again = try XCTUnwrap(playback.retry { .failure(FileFailure(words: "Mac is offline")) })
        await again.value
        XCTAssertEqual(playback.detail, "Mac is offline")
        playback.stop()
    }
}
