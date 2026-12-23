import CryptoKit
import Foundation
import Testing
@testable import DotPair
import PairCore

private func newPoint() -> String {
    P256.Signing.PrivateKey().publicKey.x963Representation.base64EncodedString()
}

/// The keys file as the engine writes it: one trusted passkey-free file with the waiting keys of `waiting`.
private func keysFile(phones: [String: String], waiting: [(id: String, key: String)]) -> String {
    let trusted: String = phones.map { #""\#($0.key)": "\#($0.value)""# }.joined(separator: ",")
    let pending: String = waiting.map {
        #"{"phone_id": "\#($0.id)", "public_key": "\#($0.key)", "added_at": 1766500000.25}"#
    }.joined(separator: ",")
    let passkey: String = #"""
    {"id": "pk_1", "credential_id": "cred", "public_key": "spki", "rp_id": "mac.ts.net",
     "origin": "https://mac.ts.net", "label": "Mac", "created_at": 1766400000.5, "confirmed_by": null}
    """#
    return #"{"phones": {\#(trusted)}, "passkeys": [\#(passkey)], "pending": [\#(pending)], "established": true}"#
}

@MainActor private final class Owner {
    var unlocks = true
    var asked: [String] = []
    var whileAsked: () -> Void = {}

    var gate: OwnerGate {
        OwnerGate(
            unlock: { reason in
                self.asked.append(reason)
                self.whileAsked()
                return self.unlocks
            },
            frontmost: { true }
        )
    }
}

@Suite @MainActor struct FaceKeyTests {
    private let home: URL
    private let owner = Owner()
    private let phones: [PairedPhone] = [
        PairedPhone(id: "new", name: "iPhone", pairedAt: 1, lastUsedAt: nil),
        PairedPhone(id: "old", name: "Old iPhone", pairedAt: 0, lastUsedAt: nil),
    ]
    private let point: String = newPoint()

    init() throws {
        home = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: home, withIntermediateDirectories: false)
    }

    private var file: URL { home.appendingPathComponent("payment_keys.json") }

    private func write(_ text: String) throws {
        try text.write(to: file, atomically: true, encoding: .utf8)
    }

    private func model() -> FaceKeyModel {
        let model = FaceKeyModel(file: PaymentKeysFile(home: home), words: englishWords, gate: owner.gate)
        model.read(phones: phones, now: Date())
        return model
    }

    private func offer(_ model: FaceKeyModel) throws -> FaceOffer {
        guard case .trust(let offers) = model.card else {
            throw FaceKeyError.changed
        }
        return try #require(offers.first)
    }

    @Test func noCardWhileNothingWaitsOrThePhoneThatWaitsIsNotPaired() throws {
        #expect(model().card == nil)
        try write(keysFile(phones: [:], waiting: [(id: "removed", key: point)]))
        #expect(model().card == nil)
    }

    /// The vector Dot Next's tests hold too (`PaymentProofTests`): both must show the owner the same code.
    @Test func theCodeIsTheKeysAlone() throws {
        let point = Data([4] + (0..<64).map { UInt8($0) })
        #expect(comparisonCode(point: point) == "6BCD A99D 58E5 962B")
        #expect(comparisonCode(publicKey: point.base64EncodedString()) == "6BCD A99D 58E5 962B")
        #expect(comparisonCode(publicKey: "not base64!") == nil)
    }

    @Test func theOffersKeepTheOrderOfThePhoneIdsWhateverTheFilesOrder() throws {
        let other = newPoint()
        for waiting in [[(id: "old", key: other), (id: "new", key: point)], [(id: "new", key: point), (id: "old", key: other)]] {
            try write(keysFile(phones: [:], waiting: waiting))
            guard case .trust(let offers) = model().card else {
                Issue.record("expected the waiting keys to be offered")
                return
            }
            #expect(offers.map(\.key.phoneId) == ["new", "old"])
            #expect(offers.map(\.code) == [comparisonCode(publicKey: point), comparisonCode(publicKey: other)])
        }
    }

    @Test func aTrustedKeyOfNoPairedPhoneIsSaidWithoutAnApprover() throws {
        try write(keysFile(phones: ["gone": newPoint()], waiting: [(id: "new", key: point)]))
        guard case .noApprover(let waiting) = model().card else {
            Issue.record("expected the card to say nothing can approve")
            return
        }
        #expect(waiting.map(\.name) == ["iPhone"])
    }

    @Test func aFileThatCannotBeReadIsSaid() throws {
        try write("{")
        let model = model()
        #expect(model.card == nil)
        #expect(model.problem?.hasPrefix(englishFaceWords.failed) == true)
    }

    @Test func whileNoPhoneIsTrustedTheWaitingKeyIsOfferedAndTrustedAfterTheOwner() async throws {
        try write(keysFile(phones: [:], waiting: [(id: "new", key: point), (id: "removed", key: newPoint())]))
        let model = model()
        let offered = try offer(model)
        #expect(offered.name == "iPhone")
        #expect(offered.key.addedAt == 1766500000.25)

        await model.trust(offered)

        let code: String = try #require(offered.code)
        #expect(owner.asked == ["trust the Face ID of iPhone with the code \(code)"])
        #expect(model.problem == nil)
        #expect(model.trustedName == "iPhone")
        #expect(model.card == nil)
        let now = try faceKeys(file: Data(contentsOf: file))
        #expect(now.registered == ["new"])
        #expect(now.waiting.map(\.phoneId) == ["removed"])
        let written = try String(contentsOf: file, encoding: .utf8)
        #expect(written.contains(point))
        #expect(written.contains("pk_1"))
        #expect(written.contains("1766400000.5"))
        #expect(written.contains(#""confirmed_by" : null"#))
        #expect(written.contains(#""established" : true"#))
        let mode = try FileManager.default.attributesOfItem(atPath: file.path)[.posixPermissions] as? Int
        #expect(mode == 0o600)
    }

    @Test func nothingIsWrittenWhenTheOwnerClosesMacosQuestion() async throws {
        try write(keysFile(phones: [:], waiting: [(id: "new", key: point)]))
        let before = try Data(contentsOf: file)
        owner.unlocks = false
        let model = model()

        await model.trust(try offer(model))

        #expect(try Data(contentsOf: file) == before)
        #expect(model.trustedName == nil)
        #expect(model.problem == nil)
    }

    @Test func aKeyThatChangedWhileMacosAskedIsNotTrusted() async throws {
        try write(keysFile(phones: [:], waiting: [(id: "new", key: point)]))
        let swapped = keysFile(phones: [:], waiting: [(id: "new", key: newPoint())])
        owner.whileAsked = { try? swapped.write(to: self.file, atomically: true, encoding: .utf8) }
        let model = model()

        await model.trust(try offer(model))

        #expect(try String(contentsOf: file, encoding: .utf8) == swapped)
        #expect(model.problem == englishFaceWords.changed)
        #expect(model.trustedName == nil)
    }

    @Test func nothingIsTrustedOnceAPhoneIsAndTheCardSendsTheOwnerThere() async throws {
        try write(keysFile(phones: [:], waiting: [(id: "new", key: point)]))
        let model = model()
        let offered = try offer(model)
        let trusted = keysFile(phones: ["old": newPoint()], waiting: [(id: "new", key: point)])
        try write(trusted)

        await model.trust(offered)

        #expect(try String(contentsOf: file, encoding: .utf8) == trusted)
        #expect(model.problem == englishFaceWords.alreadyTrusted)
        guard case .approveOnPhone(let waiting, let approvers) = model.card else {
            Issue.record("expected the card to name the phone that approves")
            return
        }
        #expect(waiting.map(\.name) == ["iPhone"])
        #expect(approvers == ["Old iPhone"])
    }

    @Test func aPhoneWhoseOnlyTrustedKeyIsItsOwnOldOneIsPairedAgain() throws {
        try write(keysFile(phones: ["new": newPoint()], waiting: [(id: "new", key: point)]))
        guard case .pairAgain(let waiting) = model().card else {
            Issue.record("expected the card to say pair again")
            return
        }
        #expect(waiting.map(\.name) == ["iPhone"])
    }

    /// The phone keeps its key and gets a new id, and the record of before stands beside it (the review of #3367).
    @Test func aPhonePairedAgainBesideItsOldRecordIsTrustedHere() async throws {
        try write(keysFile(phones: ["old": point], waiting: [(id: "new", key: point)]))
        let model = model()

        await model.trust(try offer(model))

        #expect(owner.asked.count == 1)
        #expect(model.trustedName == "iPhone")
        let now = try faceKeys(file: Data(contentsOf: file))
        #expect(now.trusted == ["old": point, "new": point])
        #expect(now.waiting.isEmpty)
        #expect(try String(contentsOf: file, encoding: .utf8).contains("pk_1"))
    }

    @Test func anotherPhonesKeyStillWaitsForTheTrustedPhoneBesideOneThatIsPairedAgain() throws {
        let other = newPoint()
        try write(keysFile(phones: ["gone": point], waiting: [(id: "new", key: point), (id: "old", key: other)]))
        guard case .trust(let offers) = model().card else {
            Issue.record("expected the phone paired again to be offered")
            return
        }
        #expect(offers.map(\.key.phoneId) == ["new"])
        #expect(throws: FaceKeyError.alreadyTrusted) {
            try trusting(WaitingKey(phoneId: "old", publicKey: other, addedAt: 0), file: Data(contentsOf: file))
        }
    }

    @Test func whatIsNotAP256KeyIsNotTrusted() async throws {
        try write(keysFile(phones: [:], waiting: [(id: "new", key: Data("not a point".utf8).base64EncodedString())]))
        let before = try Data(contentsOf: file)
        let model = model()

        await model.trust(try offer(model))

        #expect(try Data(contentsOf: file) == before)
        #expect(model.problem == englishFaceWords.notAKey)
    }
}
