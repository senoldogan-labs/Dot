import DotEngine
import XCTest

@testable import DotNext

final class PhoneDraftTests: XCTestCase {
    func testOldWordsAndAQuoteOnlyDraftRoundTrip() throws {
        XCTAssertEqual(try PhoneDraft.decode("old words"), PhoneDraft(words: "old words"))
        let draft = PhoneDraft(quote: "the original message")
        XCTAssertEqual(try PhoneDraft.decode(draft.encoded()), draft)
        XCTAssertNil(try PhoneDraft().encoded())
    }

    func testOnlySentFieldsAreRemovedFromANewerDraft() {
        let sent = PhoneDraft.File(id: UUID(), name: "one", type: "text/plain", count: 7, streamed: false)
        let added = PhoneDraft.File(id: UUID(), name: "two", type: "text/plain", count: 7, streamed: false)
        let newer = PhoneDraft(words: "new", quote: "new quote", files: [sent, added])
        XCTAssertEqual(newer.afterSending(words: "old", quote: "old quote", files: [sent.id]),
                       PhoneDraft(words: "new", quote: "new quote", files: [added]))
        XCTAssertEqual(newer.afterSending(words: "new", quote: "new quote", files: [sent.id, added.id]), PhoneDraft())
    }

    func testANewChatsOwnChoicesRideWithItsDraftAndGoWithTheMessage() throws {
        let draft = PhoneDraft(words: "look", mode: "research", model: "claude_code:opus", once: "ultrathink", planFirst: true)
        XCTAssertEqual(try PhoneDraft.decode(draft.encoded()), draft)
        XCTAssertEqual(draft.keepingAvailable { _ in true }, draft)
        let sent = draft.afterSending(words: "look", quote: nil, files: [])
        XCTAssertEqual(sent, PhoneDraft(), "the choice for one message is gone after that message is sent")
        XCTAssertEqual(PhoneDraft(words: "newer", mode: "task").afterSending(words: "look", quote: nil, files: []), PhoneDraft(words: "newer"))
    }

    func testRecoveryBoundsTheNumberAndSizesAndNeverAcceptsAPathAsAName() {
        let limits = (OutgoingAttachment.maximumCount, OutgoingAttachment.maximumBytes)
        func file(_ name: String, _ count: Int) -> PhoneDraft.File {
            .init(id: UUID(), name: name, type: "text/plain", count: count, streamed: false)
        }
        let good = file("notes.txt", limits.1)
        let stored = PhoneDraft(files: [file("/outside/notes.txt", 1), file("too-big.txt", limits.1 + 1), good, good])
        XCTAssertEqual(stored.keepingAvailable { _ in true }.files, [good])
        let many = PhoneDraft(files: (0...limits.0).map { file("p-\($0)", 1) })
        XCTAssertEqual(many.keepingAvailable { _ in true }.files.count, limits.0)
    }

    @MainActor
    func testReadyFileReferencesSurviveReopeningAndMissingOnesDropWithoutLosingTheQuote() throws {
        let suite = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let folder = URL.temporaryDirectory.appending(path: suite)
        defer { if FileManager.default.fileExists(atPath: folder.path) { try? FileManager.default.removeItem(at: folder) } }
        let shelf = PhoneDraftShelf(defaults: defaults, folder: folder)
        let payload = Data(repeating: 0x5a, count: 8192)
        let item = try XCTUnwrap(ComposerAttachment.restored(OutgoingAttachment(name: "report.txt", mediaType: "text/plain", data: payload)))
        let staged = shelf.stage([item])
        let ref = try XCTUnwrap(staged.first)
        let draft = PhoneDraft(words: "read it", quote: "which one?", files: [ref])
        shelf.write(draft, to: "one")
        let manifest = try XCTUnwrap(defaults.data(forKey: "draft.one"))
        XCTAssertLessThan(manifest.count, payload.count)
        XCTAssertNil(manifest.range(of: Data(folder.path.utf8)))
        XCTAssertEqual(shelf.read("other"), PhoneDraft())
        let reopened = PhoneDraftShelf(defaults: defaults, folder: folder)
        let (again, files) = reopened.recover("one")
        XCTAssertEqual(again, draft)
        XCTAssertEqual(files.first?.id, item.id)
        XCTAssertEqual(files.first?.outgoing, item.outgoing)
        try FileManager.default.removeItem(at: folder.appending(path: ref.id.uuidString))
        XCTAssertEqual(reopened.recover("one").0, PhoneDraft(words: "read it", quote: "which one?"))
        XCTAssertTrue(reopened.read("one").files.isEmpty)
    }

    @MainActor
    func testATakenBackMessageIsKeptWholeOrTheOldDraftStays() throws {
        let suite = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let folder = URL.temporaryDirectory.appending(path: suite)
        let shelf = PhoneDraftShelf(defaults: defaults, folder: folder)
        defer { shelf.erase() }
        shelf.write(PhoneDraft(words: "before", quote: "quoted"), to: "chat")
        let good = try XCTUnwrap(ComposerAttachment.restored(OutgoingAttachment(name: "one.txt", mediaType: "text/plain", data: Data([1]))))
        let bad = try XCTUnwrap(ComposerAttachment.restored(OutgoingAttachment(name: "empty.txt", mediaType: "text/plain", data: Data())))
        XCTAssertFalse(shelf.keepTakenBack(words: "before\nrefused", quote: "quoted", files: [good, bad], to: "chat"))
        XCTAssertFalse(FileManager.default.fileExists(atPath: folder.appending(path: good.id.uuidString).path), "no loose copy on retry")
        let reopened = PhoneDraftShelf(defaults: defaults, folder: folder)
        XCTAssertEqual(reopened.read("chat"), PhoneDraft(words: "before", quote: "quoted"), "no half-message on a failed stage")
        XCTAssertTrue(shelf.keepTakenBack(words: "before\nrefused", quote: "quoted", files: [good], to: "chat"))
        let (draft, files) = reopened.recover("chat")
        XCTAssertEqual(draft.words, "before\nrefused")
        XCTAssertEqual(draft.quote, "quoted")
        XCTAssertEqual(files.first?.outgoing, good.outgoing)
    }

    #if DEBUG
        @MainActor
        func testAManifestWriteFailureLeavesTheDraftAndRefusedOutboxEntry() async throws {
            let model = AppModel()
            var shot = ChatFixture.refusedEdit.snapshot(now: 1)
            shot.transport = .offline
            shot.online = false
            model.showFixture(shot, mac: "Fixture", teams: [])
            let fixture = RefusedEditFixture(shot.outbox)
            let suite = UUID().uuidString
            let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
            let folder = URL.temporaryDirectory.appending(path: suite)
            var attempted = false
            let shelf = PhoneDraftShelf(defaults: defaults, folder: folder, writeManifest: { data, _ in
                attempted = true
                XCTAssertFalse(data.isEmpty)
                throw CocoaError(.fileWriteOutOfSpace)
            })
            model.refusedFixture = RefusedEditFixture(outbox: fixture.outbox, shelf: shelf)
            let thread = ChatFixture.thread
            defer { shelf.erase(); defaults.removePersistentDomain(forName: suite); fixture.shelf.erase() }
            shelf.write(PhoneDraft(words: "before", quote: "quoted"), to: thread)
            let key = try XCTUnwrap(shot.outbox.first?.id)
            let result = await model.takeBack(key, into: { words, files in
                model.keepTakenBack(words: "before\n" + words, quote: "quoted", files: files, of: thread)
            })
            guard case .notKept = result else { return XCTFail("The outbox was released without a writable draft") }
            XCTAssertTrue(attempted, "the manifest write itself was refused")
            let reopened = PhoneDraftShelf(defaults: defaults, folder: folder)
            XCTAssertEqual(reopened.read(thread), PhoneDraft(words: "before", quote: "quoted"))
            let held = await fixture.outbox.current
            XCTAssertEqual(held, shot.outbox)
            let disk = fixture.shelf.folder.deletingLastPathComponent().appending(path: "outbox.json")
            XCTAssertEqual(try Outbox.read(disk), shot.outbox)
            let again = await fixture.outbox.claim(key)
            XCTAssertNotNil(again, "the failed keep returned the claim for another Edit")
            await fixture.outbox.unclaim(key)
        }
    #endif

    @MainActor
    func testARecoveredDraftSurvivesColdReadMoveClearAndTheOrphanSweep() throws {
        let suite = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        let coldDefaults = try XCTUnwrap(UserDefaults(suiteName: suite + "-cold"))
        defer {
            defaults.removePersistentDomain(forName: suite)
            coldDefaults.removePersistentDomain(forName: suite + "-cold")
        }
        let folder = URL.temporaryDirectory.appending(path: suite)
        let shelf = PhoneDraftShelf(defaults: defaults, folder: folder)
        defer { shelf.erase() }
        let other = try XCTUnwrap(ComposerAttachment.restored(OutgoingAttachment(name: "other.txt", mediaType: "text/plain", data: Data([2]))))
        shelf.write(PhoneDraft(words: "unrelated", files: shelf.stage([other])), to: "other")
        let attachment = try XCTUnwrap(ComposerAttachment.restored(OutgoingAttachment(name: "refused.txt", mediaType: "text/plain", data: Data([3, 5]))))
        shelf.write(PhoneDraft(words: "before", quote: "quoted", mode: "task"), to: "chat")
        XCTAssertTrue(shelf.keepTakenBack(words: "before\nrefused", quote: "quoted", files: [attachment], to: "chat"))

        // A separate, empty preferences suite cannot possibly read the first shelf's cached preferences.
        let cold = PhoneDraftShelf(defaults: coldDefaults, folder: folder)
        let (draft, files) = cold.recover("chat")
        XCTAssertEqual(draft.words, "before\nrefused")
        XCTAssertEqual(draft.quote, "quoted")
        XCTAssertEqual(draft.mode, "task")
        XCTAssertEqual(files.first?.outgoing, attachment.outgoing)
        XCTAssertEqual(files.first?.id, attachment.id)

        var edited = draft
        edited.words += " again"
        XCTAssertTrue(shelf.write(edited, to: "chat"))
        shelf.removeOrphans()
        XCTAssertEqual(cold.recover("chat").1.first?.outgoing, attachment.outgoing)
        XCTAssertEqual(cold.read("chat").words, "before\nrefused again")
        XCTAssertEqual(shelf.recover("other").1.first?.outgoing, other.outgoing)
        XCTAssertNotNil(defaults.data(forKey: "draft.other"), "ordinary drafts still use preference storage")

        let another = try XCTUnwrap(ComposerAttachment.restored(OutgoingAttachment(name: "second.txt", mediaType: "text/plain", data: Data([8]))))
        let full = PhoneDraftShelf(defaults: defaults, folder: folder, writeManifest: { _, _ in
            throw CocoaError(.fileWriteOutOfSpace)
        })
        XCTAssertFalse(full.keepTakenBack(words: "before\nrefused again\nsecond", quote: "quoted", files: [attachment, another], to: "chat"))
        XCTAssertEqual(cold.read("chat"), edited)
        XCTAssertEqual(cold.recover("chat").1.first?.outgoing, attachment.outgoing)
        XCTAssertFalse(FileManager.default.fileExists(atPath: folder.appending(path: another.id.uuidString).path))

        // A stale preference left by an interrupted promotion cannot override the file's record.
        defaults.set("stale", forKey: "draft.chat")
        shelf.move("chat", to: "named")
        XCTAssertEqual(cold.read("chat"), PhoneDraft())
        XCTAssertEqual(cold.recover("named").1.first?.outgoing, attachment.outgoing)
        defaults.set("stale too", forKey: "draft.named")
        XCTAssertTrue(shelf.write(PhoneDraft(), to: "named"))
        XCTAssertEqual(cold.read("named"), PhoneDraft())
        XCTAssertEqual(shelf.read("named"), PhoneDraft())
        XCTAssertFalse(FileManager.default.fileExists(atPath: folder.appending(path: attachment.id.uuidString).path))
        XCTAssertEqual(shelf.drafts()?["other"]?.words, "unrelated")
        XCTAssertEqual(shelf.recover("other").1.first?.outgoing, other.outgoing)
        shelf.erase()
        XCTAssertEqual(cold.read("named"), PhoneDraft())
        XCTAssertFalse(FileManager.default.fileExists(atPath: folder.path))
    }

    @MainActor
    func testResetMovesARecoveredDraftIntoTheNewChatBeforeClearingItsOldRecord() throws {
        let suite = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let folder = URL.temporaryDirectory.appending(path: suite)
        let shelf = PhoneDraftShelf(defaults: defaults, folder: folder)
        defer { shelf.erase() }
        shelf.write(PhoneDraft(words: "new chat draft"), to: "new")
        XCTAssertTrue(shelf.keepTakenBack(words: "recovered", quote: nil, files: [], to: "old"))
        let old = ["old": shelf.read("old")]
        let full = PhoneDraftShelf(defaults: defaults, folder: folder, writeManifest: { _, _ in
            throw CocoaError(.fileWriteOutOfSpace)
        })
        XCTAssertFalse(full.rescueWords(["unsent"], into: "new", from: old))
        XCTAssertEqual(shelf.read("old").words, "recovered")
        XCTAssertEqual(shelf.read("new").words, "new chat draft")
        XCTAssertTrue(shelf.rescueWords(["unsent"], into: "new", from: old))
        XCTAssertEqual(shelf.read("old"), PhoneDraft())
        XCTAssertEqual(shelf.read("new").words, "new chat draft\n\nunsent\n\nrecovered")
        XCTAssertNil(defaults.object(forKey: "draft.new"), "the destination is now on disk, not only in preferences")
    }

    @MainActor
    func testTheFilesOfAnEarlierVersionAreTakenOverOnce() throws {
        let suite = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let root = URL.temporaryDirectory.appending(path: suite)
        defer { try? FileManager.default.removeItem(at: root) }
        let old = PhoneDraftShelf(defaults: defaults, folder: root.appending(path: "Caches/Files"))
        let item = try XCTUnwrap(ComposerAttachment.restored(OutgoingAttachment(name: "report.txt", mediaType: "text/plain", data: Data([1]))))
        old.write(PhoneDraft(words: "read it", files: old.stage([item])), to: "one")
        let shelf = PhoneDraftShelf(defaults: defaults, folder: root.appending(path: "Support/Files"))
        XCTAssertEqual(shelf.adopt(old.folder), shelf.folder)
        XCTAssertEqual(shelf.adopt(old.folder), shelf.folder)
        XCTAssertEqual(shelf.recover("one").1.map(\.id), [item.id])
        XCTAssertFalse(FileManager.default.fileExists(atPath: old.folder.path))
    }

    /// A move that failed loses nothing: the files are used where they stand, and a later start moves them.
    @MainActor
    func testFilesThatCannotBeMovedAreUsedWhereTheyStand() throws {
        let suite = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let root = URL.temporaryDirectory.appending(path: suite)
        defer { try? FileManager.default.removeItem(at: root) }
        let old = PhoneDraftShelf(defaults: defaults, folder: root.appending(path: "Caches/Files"))
        let item = try XCTUnwrap(ComposerAttachment.restored(OutgoingAttachment(name: "report.txt", mediaType: "text/plain", data: Data([1]))))
        old.write(PhoneDraft(words: "read it", files: old.stage([item])), to: "one")
        // A file stands where the new folder's parent goes, so nothing can be moved there.
        let blocked = root.appending(path: "Support")
        try Data().write(to: blocked)
        let shelf = PhoneDraftShelf(defaults: defaults, folder: blocked.appending(path: "Files"))
        XCTAssertEqual(shelf.adopt(old.folder), old.folder)
        XCTAssertEqual(old.recover("one").1.map(\.id), [item.id])
        try FileManager.default.removeItem(at: blocked)
        XCTAssertEqual(shelf.adopt(old.folder), shelf.folder)
        XCTAssertEqual(shelf.recover("one").1.map(\.id), [item.id])
    }

    @MainActor
    func testNamingAChatDoesNotReplaceItsNewerDraftAndReleasesDiscardedFiles() throws {
        let suite = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let shelf = PhoneDraftShelf(defaults: defaults, folder: URL.temporaryDirectory.appending(path: suite))
        defer { shelf.erase() }
        let file = try XCTUnwrap(ComposerAttachment.restored(OutgoingAttachment(name: "old.txt", mediaType: "text/plain", data: Data([1]))))
        shelf.write(PhoneDraft(words: "pending", files: shelf.stage([file])), to: "pending")
        shelf.move("pending", to: "named")
        XCTAssertEqual(shelf.recover("named").1.count, 1)
        XCTAssertEqual(shelf.read("pending"), PhoneDraft())
        shelf.write(PhoneDraft(words: "newer"), to: "other")
        shelf.move("named", to: "other")
        XCTAssertEqual(shelf.read("other").words, "newer")
        XCTAssertEqual(shelf.recover("named").1.count, 1)
        shelf.write(PhoneDraft(), to: "named")
        XCTAssertTrue(try FileManager.default.contentsOfDirectory(atPath: shelf.folder.path).isEmpty)
        let orphan = shelf.folder.appending(path: UUID().uuidString)
        try Data([1]).write(to: orphan)
        shelf.removeOrphans()
        XCTAssertFalse(FileManager.default.fileExists(atPath: orphan.path))
    }
}
