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
        let file = AttachedFile(id: "att_1_ab", name: "API_KEY", kind: "secret", size: 0)
        let chip: ComposerAttachment = try XCTUnwrap(.restored(OutgoingAttachment(secret: file.name, id: file.id)))
        XCTAssertTrue(rewindFilesNotInBox([file], box: [chip]).isEmpty)
        XCTAssertEqual(rewindFilesNotInBox([file], box: []), [file])
    }
}
