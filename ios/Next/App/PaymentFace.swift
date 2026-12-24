import DotEngine
import Foundation
import LocalAuthentication
import Security
import os

// MARK: The owner's Face ID as proof of a payment's yes (item 2339)

/// What went wrong with this phone's Face ID key, in Dot's words.
enum PaymentFaceError: Error, Equatable {
    /// The phone has no Secure Enclave to hold it (a simulator), or Face ID is not set up.
    case unavailable(String)
    /// The owner cancelled Face ID, or it did not match.
    case notConfirmed(String)
}

/// This phone's Secure Enclave key, which iOS uses only after Face ID or Touch ID (`biometryCurrentSet`: a face or a
/// finger added later makes a new key necessary) and never lets out of the phone. The daemon takes a payment's yes only
/// with its signature over the card's own message, so neither a tap that a program makes on the screen nor a run that
/// holds the phone's key approves one.
enum PaymentFace {
    static let tag: Data = Data("dev.dotagent.phone.next.payment-face".utf8)
    nonisolated static let log: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "payment-face")

    /// What stands before each use of the key: Face ID or Touch ID as it is set up now.
    static func access() throws(PaymentFaceError) -> SecAccessControl {
        var failure: Unmanaged<CFError>?
        guard
            let access: SecAccessControl = SecAccessControlCreateWithFlags(
                nil, kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly, [.privateKeyUsage, .biometryCurrentSet], &failure)
        else {
            throw .unavailable(String(describing: failure?.takeRetainedValue()))
        }
        return access
    }

    /// The key, made the first time.
    static func key() throws(PaymentFaceError) -> SecKey {
        let query: [CFString: Any] = [
            kSecClass: kSecClassKey, kSecAttrApplicationTag: tag, kSecAttrKeyType: kSecAttrKeyTypeECSECPrimeRandom, kSecReturnRef: true,
        ]
        var found: CFTypeRef?
        if SecItemCopyMatching(query as CFDictionary, &found) == errSecSuccess, let found {
            // Security returns a SecKey for kSecReturnRef of a key class.
            return found as! SecKey  // swiftlint:disable:this force_cast
        }
        let access: SecAccessControl = try access()
        var failure: Unmanaged<CFError>?
        let attributes: [CFString: Any] = [
            kSecAttrKeyType: kSecAttrKeyTypeECSECPrimeRandom, kSecAttrKeySizeInBits: 256, kSecAttrTokenID: kSecAttrTokenIDSecureEnclave,
            kSecPrivateKeyAttrs: [kSecAttrIsPermanent: true, kSecAttrApplicationTag: tag, kSecAttrAccessControl: access] as [CFString: Any],
        ]
        guard let made: SecKey = SecKeyCreateRandomKey(attributes as CFDictionary, &failure) else {
            throw .unavailable(String(describing: failure?.takeRetainedValue()))
        }
        return made
    }

    /// The public key as the daemon registers it: base64 of its X9.63 point.
    static func publicKey() throws(PaymentFaceError) -> String {
        let secret: SecKey = try key()
        guard let open: SecKey = SecKeyCopyPublicKey(secret) else { throw .unavailable("no public key") }
        var failure: Unmanaged<CFError>?
        guard let point: Data = SecKeyCopyExternalRepresentation(open, &failure) as Data? else {
            throw .unavailable(String(describing: failure?.takeRetainedValue()))
        }
        return point.base64EncodedString()
    }

    /// The signature over `message` (base64 of DER), after Face ID with `reason` on its prompt.
    static func sign(_ message: Data, reason: String) throws(PaymentFaceError) -> String {
        let context: LAContext = LAContext()
        context.localizedReason = reason
        context.localizedFallbackTitle = ""
        return try sign(message, in: context)
    }

    /// The signature over `message` (base64 of DER) with the Face ID of `context`: asked now, unless it was already.
    static func sign(_ message: Data, in context: LAContext) throws(PaymentFaceError) -> String {
        let secret: SecKey = try key()
        let query: [CFString: Any] = [
            kSecClass: kSecClassKey, kSecAttrApplicationTag: tag, kSecReturnRef: true, kSecUseAuthenticationContext: context,
        ]
        var found: CFTypeRef?
        let signer: SecKey = SecItemCopyMatching(query as CFDictionary, &found) == errSecSuccess && found != nil ? (found as! SecKey) : secret  // swiftlint:disable:this force_cast
        var failure: Unmanaged<CFError>?
        guard let signature: Data = SecKeyCreateSignature(signer, .ecdsaSignatureMessageX962SHA256, message as CFData, &failure) as Data? else {
            throw .notConfirmed(String(describing: failure?.takeRetainedValue()))
        }
        return signature.base64EncodedString()
    }
}

/// What a Face ID yes, and the Mac's page, say while the Mac does not trust this phone's key (item 3947).
func faceNotTrustedWords() -> String {
    String(
        localized: "This phone's Face ID is not trusted yet; its code is under Settings, Devices. Approve it on the phone that approves your payments, or in Dot Pair on your Mac if no other phone does, and only where you see the same code.",
        comment: "A Face ID yes the Mac refused because it does not trust this phone's Face ID key yet; Dot Pair is the Mac's pairing app")
}

/// Whether the paired Mac took this phone's Face ID key. A key it did not hear of, or that the phone could not make, is
/// told again at the next return to the app (item 3741); one it answered is not sent again.
@MainActor
final class PaymentFaceRegistration {
    /// The key the Mac answered: registered, or kept until a registered phone's Face ID confirms it (item 2342).
    private var told: String?
    private var telling: Bool = false
    private var askedMeanwhile: Bool = false

    func tell(
        key: @Sendable () async throws(PaymentFaceError) -> String,
        send: @Sendable (String) async throws(DaemonRequestError) -> PaymentKeysView
    ) async {
        guard !telling else {
            // The request under way may be one of before the app was away: it is made again when that one fails.
            askedMeanwhile = true
            return
        }
        telling = true
        defer { telling = false }
        repeat {
            askedMeanwhile = false
            if await tellOnce(key: key, send: send) { return }
        } while askedMeanwhile
    }

    /// Whether the Mac has the key, now or from before.
    private func tellOnce(
        key: @Sendable () async throws(PaymentFaceError) -> String,
        send: @Sendable (String) async throws(DaemonRequestError) -> PaymentKeysView
    ) async -> Bool {
        let mine: String
        do throws(PaymentFaceError) {
            mine = try await key()
        } catch {
            PaymentFace.log.warning("no Face ID key error=\(String(describing: error), privacy: .public)")
            return false
        }
        guard mine != told else { return true }
        do throws(DaemonRequestError) {
            let answer: PaymentKeysView = try await send(mine)
            told = mine
            if answer.sent == "pending" { PaymentFace.log.info("Face ID key waits for a registered phone's approval") }
            return true
        } catch {
            PaymentFace.log.warning("Face ID key not registered error=\(String(describing: error), privacy: .public)")
            return false
        }
    }
}
