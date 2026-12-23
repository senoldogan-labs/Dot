import Foundation
import Observation
import PairCore

/// The card about a phone's Face ID (item 3947): which keys wait, and the one press that trusts one after macOS asked
/// for the owner.
@MainActor
@Observable
final class FaceKeyModel {
    let words: Words
    private let file: PaymentKeysFile
    private let gate: OwnerGate

    private(set) var card: FaceCard?
    /// The phone whose key was just trusted here, said for a little while.
    private(set) var trustedName: String?
    /// Why the last press trusted nothing.
    private var refusal: String?
    /// Why the file could not be read; gone with the next read that can.
    private var unread: String?
    var problem: String? { refusal ?? unread }
    private(set) var busy: Bool = false
    private var phones: [PairedPhone] = []
    private var saidUntil: Date = .distantPast

    init(file: PaymentKeysFile, words: Words, gate: OwnerGate) {
        self.file = file
        self.words = words
        self.gate = gate
    }

    /// Reads the file beside the phones the engine lists; a file that cannot be read is said, not taken as empty.
    func read(phones: [PairedPhone], now: Date) {
        self.phones = phones
        if now >= saidUntil { trustedName = nil }
        do {
            card = faceCard(keys: try file.read(), phones: phones)
            unread = nil
        } catch {
            card = nil
            unread = "\(words.faces.failed): \(error)"
        }
    }

    /// Asks the Mac's owner, then trusts exactly the key of `offer`; nothing is written when they close the question.
    func trust(_ offer: FaceOffer) async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        refusal = nil
        trustedName = nil
        guard let code: String = offer.code else {
            refusal = words.faces.notAKey
            return
        }
        do {
            let reason: String = words.faces.unlockReason.replacingOccurrences(of: "%1$@", with: offer.name)
                .replacingOccurrences(of: "%2$@", with: code)
            guard try await gate.unlock(reason) else { return }
            let file: PaymentKeysFile = file
            let key: WaitingKey = offer.key
            try await Task.detached { try file.trust(key) }.value
            trustedName = offer.name
            saidUntil = Date().addingTimeInterval(8)
        } catch let refused as FaceKeyError {
            refusal = said(refused)
        } catch {
            refusal = "\(words.faces.failed): \(error)"
        }
        read(phones: phones, now: Date())
    }

    private func said(_ refused: FaceKeyError) -> String {
        switch refused {
        case .alreadyTrusted: words.faces.alreadyTrusted
        case .changed: words.faces.changed
        case .notAKey: words.faces.notAKey
        }
    }
}
