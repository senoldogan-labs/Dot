import DotEngine
import XCTest

@testable import DotNext

/// Item 4421: a secret added to a message is named as its commands will read it, and goes with the message by its id.
@MainActor
final class AddSecretTests: XCTestCase {
    func testALineOfAnEnvFileNamesItselfAndAPasswordKeepsItsSign() {
        XCTAssertEqual(pastedSecret(" export STRIPE_KEY='abc def' \n").name, "STRIPE_KEY")
        XCTAssertEqual(pastedSecret("export STRIPE_KEY='abc def'").value, "abc def")
        XCTAssertEqual(pastedSecret("sk-ant-api03-x=").name, "ANTHROPIC_API_KEY")
        XCTAssertEqual(pastedSecret("sk-ant-api03-x=").value, "sk-ant-api03-x=")
        for whole in ["Blue=Horse7", "HUNTER=2", "dGVzdA=="] {
            XCTAssertNil(pastedSecret(whole).name, whole)
            XCTAssertEqual(pastedSecret(whole).value, whole)
        }
    }

    func testANameIsMadeOneACommandCanRead() {
        XCTAssertEqual(secretName("api key-2ş"), "API_KEY_2")
        XCTAssertTrue(isSecretName("API_KEY_2"))
        XCTAssertFalse(isSecretName("2_KEYS"))
        XCTAssertFalse(isSecretName("A"))
    }

    func testTheChipShowsTheNameAndADraftKeepsTheIdAlone() throws {
        let sent = OutgoingAttachment(secret: "API_KEY", id: "att_1_ab")
        let chip: ComposerAttachment = try XCTUnwrap(.restored(sent))
        XCTAssertEqual([chip.name, chip.size, chip.icon], ["API_KEY", secretWords(), "lock"])
        XCTAssertNil(chip.photoBytes)

        let folder: URL = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        let suite: String = UUID().uuidString
        let defaults: UserDefaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer {
            try? FileManager.default.removeItem(at: folder)
            defaults.removePersistentDomain(forName: suite)
        }
        let shelf = PhoneDraftShelf(defaults: defaults, folder: folder)
        shelf.write(PhoneDraft(words: "Deploy", files: shelf.stage([chip])), to: "t1")
        XCTAssertEqual(shelf.recover("t1").1.map(\.outgoing), [sent])
    }

    func testARewoundSecretInTheBoxIsNotPutBackTwice() throws {
        let cut: RewindView = try JSONDecoder().decode(
            RewindView.self,
            from: Data(#"{"thread_id":"t1","back_to":null,"text":"","files":[{"id":"att_1_ab","name":"API_KEY","kind":"secret","size":0}],"reverted":[],"left":[]}"#.utf8))
        let file: AttachedFile = try XCTUnwrap(cut.files.first)
        let chip: ComposerAttachment = try XCTUnwrap(.restored(OutgoingAttachment(secret: file.name, id: file.id)))
        XCTAssertTrue(rewindFilesNotInBox([file], box: [chip]).isEmpty)
        XCTAssertEqual(rewindFilesNotInBox([file], box: []), [file])

        let sent: OutgoingAttachment = try XCTUnwrap(chip.outgoing)
        let kept = PhoneDraft(files: [PhoneDraft.File(id: chip.id, name: sent.name, type: sent.mediaType, count: sent.byteCount, streamed: false)])
        XCTAssertTrue(AppModel().missingRewindFiles(cut, in: kept).isEmpty, "a draft that holds the secret has it back already")
        XCTAssertEqual(AppModel().missingRewindFiles(cut, in: PhoneDraft()), cut.files)
    }

    /// Item 4422: a pasted key is offered as a secret, and an ordinary paste is not asked about.
    func testAKeyPastedIntoTheWordsIsFoundWhereItLandedAndNothingElseIs() throws {
        let key: String = "sk-ant-api03-Ab3" + String(repeating: "xY7", count: 12)
        let found: PastedKey = try XCTUnwrap(keyPasted(into: "use  here", giving: "use \(key) here"))
        XCTAssertEqual([found.name, found.value], ["ANTHROPIC_API_KEY", key])
        // Taken out once the Mac holds it, also of words written on meanwhile.
        XCTAssertEqual(found.takenOut(of: "use \(key) here"), "use  here")
        XCTAssertEqual(found.takenOut(of: "please use \(key) here now"), "please use  here now")
        XCTAssertEqual(found.takenOut(of: "something else"), "something else")
        XCTAssertEqual(keyPasted(into: "", giving: "CLAUDE_KEY=\(key)\n")?.name, "CLAUDE_KEY")
        for ordinary in [
            "https://example.com/a/very/long/address/that/goes/on?x=1", "Read \(key) and tell me what it opens", "sk-learn-is-a-library-I-want-to-use-here",
            "NEXT_PUBLIC_SITE_NAME=a-long-value-that-is-no-key-at-all",
        ] {
            XCTAssertNil(keyPasted(into: "see ", giving: "see " + ordinary), ordinary)
        }
        XCTAssertNil(keyPasted(into: "another text that was here", giving: key + key), "the words were replaced, not added to")
        XCTAssertEqual(freeSecretName("K_A", taken: ["K_A", "K_A_2"]), "K_A_3")
    }
}
