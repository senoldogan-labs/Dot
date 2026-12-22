import CryptoKit
import Foundation
import Security
import UserNotifications

/// The categories of an approval's notification (item 3726). The Mac sends the first (`APPROVAL_CATEGORY` in
/// notify/apns.py), which refuses alone. The notification service extension sets the second, which also allows, once it
/// has put the step's summary on the notification.
enum ApprovalNotice {
    static let refuseCategory: String = "DOT_APPROVAL_REFUSE"
    static let shownCategory: String = "DOT_APPROVAL_SHOWN"
}

/// Make invisible formatting and direction controls visible in an approval's words.
func reviewedApprovalText(_ text: String) -> String {
    text.unicodeScalars.map { scalar in
        let properties: Unicode.Scalar.Properties = scalar.properties
        if properties.isDefaultIgnorableCodePoint || properties.generalCategory == .format {
            return String(format: "<U+%04X>", scalar.value)
        }
        return String(scalar)
    }.joined()
}

struct PreviewEnrollment: Codable, Equatable, Sendable {
    let phone: String
    let key: Data
}

enum PrivateTaskOutcome: String, Decodable, Sendable {
    case done, image, failed, waiting, blocked, partial, unverified

    var words: String {
        switch self {
        case .done: String(localized: "Task finished.", comment: "Private notification: a task completed")
        case .image: String(localized: "Made an image.", comment: "Private notification: a task produced an image")
        case .failed: String(localized: "The task failed.", comment: "Private notification: a task failed")
        case .waiting: String(localized: "Waiting for you", comment: "Live Activity: task needs the owner")
        case .blocked: String(localized: "The task could not continue.", comment: "Private notification: a task was blocked")
        case .partial: String(localized: "Part of the task is done.", comment: "Private notification: a task was partially completed")
        case .unverified: String(localized: "The result could not be verified.", comment: "Private notification: a task outcome was not verified")
        }
    }
}

/// The step of an approval, sealed by the Mac for the notification to show (`ShownStep` in notify/private_preview.py).
struct PrivateTaskStep: Decodable, Sendable {
    let approval: String
    let summary: String
}

struct PrivateTaskPreview: Decodable, Sendable {
    let bot: String
    let outcome: PrivateTaskOutcome
    let step: PrivateTaskStep?

    /// Writes this preview into an alert's `content`. The step goes only on its own approval's alert, as it came from
    /// the Mac (allowing nothing), and only with the step on it does the alert take the category that also allows.
    func write(into content: UNMutableNotificationContent) {
        content.title = bot
        content.body = outcome.words
        guard let step, !step.summary.isEmpty, content.categoryIdentifier == ApprovalNotice.refuseCategory,
            content.userInfo["approval_id"] as? String == step.approval
        else { return }
        // iOS strips what reads as a printf escape from a body, and shows `%%` as `%`: a command or an address must
        // show each of its percent signs.
        content.body = reviewedApprovalText(step.summary).replacingOccurrences(of: "%", with: "%%")
        content.categoryIdentifier = ApprovalNotice.shownCategory
    }

    /// Whether `content` is a notification that shows the step `approval` asks about: the category the extension sets,
    /// and on it the summary sealed for this phone and that approval. Its age was judged as it arrived.
    static func shows(approval: String, on content: UNNotificationContent, enrollment: PreviewEnrollment?) -> Bool {
        guard content.categoryIdentifier == ApprovalNotice.shownCategory, let enrollment,
            let route = content.userInfo["route"] as? String,
            let envelope = PrivatePreviewEnvelope(userInfo: content.userInfo),
            let step = envelope.opened(enrollment: enrollment, route: route, now: envelope.issued)?.step,
            step.approval == approval, !step.summary.isEmpty
        else { return false }
        // Read back, the body may hold `%%` or what iOS shows for it.
        let shown: String = content.body.replacingOccurrences(of: "%%", with: "%")
        return shown == reviewedApprovalText(step.summary).replacingOccurrences(of: "%%", with: "%")
    }
}

struct PrivatePreviewEnvelope: Sendable {
    let version: Int
    let issued: Int
    let box: String

    private static let info = "dot/phone/alert/v1"

    func opened(enrollment: PreviewEnrollment, route: String, now: Int) -> PrivateTaskPreview? {
        guard version == 1, issued > now - 300, issued <= now + 10, route.hasPrefix("#/runs/"),
            route.utf8.count <= 80, enrollment.key.count == 32, box.utf8.count <= 4_096,
            let data = Data(base64Encoded: box),
            let sealed = try? AES.GCM.SealedBox(combined: data)
        else { return nil }
        let key = HKDF<SHA256>.deriveKey(
            inputKeyMaterial: SymmetricKey(data: enrollment.key), info: Data(Self.info.utf8), outputByteCount: 32)
        let fields = [Self.info, enrollment.phone, route, String(issued)]
        let aad: Data = fields.reduce(into: Data()) { bytes, field in
            var length = UInt32(field.utf8.count).bigEndian
            bytes.append(withUnsafeBytes(of: &length) { Data($0) })
            bytes.append(contentsOf: field.utf8)
        }
        guard let clear = try? AES.GCM.open(sealed, using: key, authenticating: aad),
            let preview = try? JSONDecoder().decode(PrivateTaskPreview.self, from: clear),
            !preview.bot.isEmpty, preview.bot.utf8.count <= 160
        else { return nil }
        return preview
    }
}

extension PrivatePreviewEnvelope {
    /// The envelope an alert's payload carries, if it carries one.
    init?(userInfo: [AnyHashable: Any]) {
        guard let payload = userInfo["preview"] as? [String: Any], let version = payload["v"] as? Int,
            let issued = payload["at"] as? Int, let box = payload["box"] as? String
        else { return nil }
        self.init(version: version, issued: issued, box: box)
    }
}

/// A separate group from the pairing bearer; the preview key is available only while unlocked.
enum PreviewKeyStore {
    static let setting = "privateTaskNotificationPreviews"
    static let revocationPending = "privateTaskNotificationRevocationPending"
    /// The Mac answered a device post that carried the key since the switch last changed (item 3725).
    static let confirmed = "privateTaskNotificationConfirmed"
    /// The key of a forgotten Mac could not be removed, which is tried again (item 3725). It says nothing of the switch.
    static let leftKey = "privateTaskNotificationLeftKey"
    /// The unlocked phone could not make its key, so the Mac was told nothing (item 3725).
    static let keyFailed = "privateTaskNotificationKeyFailed"

    /// Whether the switch shows on: a key removal that failed keeps it on (`changePreference`).
    static func readsOn(_ defaults: UserDefaults) -> Bool {
        defaults.bool(forKey: setting) || defaults.bool(forKey: revocationPending)
    }

    /// Whether the switch is on and the Mac has not confirmed it, which the settings page says.
    static func stillSending(on: Bool, revocationPending: Bool, keyFailed: Bool, confirmed: Bool) -> Bool {
        on && !revocationPending && !keyFailed && !confirmed
    }

    // A preference is not proof the old key is gone. Keep the switch on and stop renewing its enrollment if deletion fails.
    static func changePreference(
        _ enabled: Bool, defaults: UserDefaults = .standard, revoke: () -> Bool = PreviewKeyStore.revoke
    ) {
        if enabled {
            guard !defaults.bool(forKey: revocationPending) else { return }
            defaults.set(true, forKey: setting)
        } else {
            let removed = revoke()
            defaults.set(!removed, forKey: revocationPending)
            if removed { defaults.set(false, forKey: setting) }
        }
    }

    /// The Mac is forgotten: its key goes and the choice stays, so that the next pairing starts with the words still
    /// off the lock screen (item 3725). A key that could not be removed is tried again (`removeOwedKey`), as that Mac may
    /// still seal words with it.
    static func forgetMac(defaults: UserDefaults, revoke: () -> Bool) {
        if defaults.bool(forKey: revocationPending) {
            changePreference(false, defaults: defaults, revoke: revoke)
        } else {
            defaults.set(!revoke(), forKey: leftKey)
        }
    }

    /// Tries again to remove a key that could not be removed: the one of a switch turned off, which is then off, or that of
    /// a forgotten Mac, which leaves the switch as it is. Called on each return to the app, paired or not, and
    /// at each pairing.
    static func removeOwedKey(defaults: UserDefaults, revoke: () -> Bool) {
        if defaults.bool(forKey: revocationPending) { changePreference(false, defaults: defaults, revoke: revoke) }
        guard defaults.bool(forKey: leftKey), revoke() else { return }
        defaults.set(false, forKey: leftKey)
    }

    static var wantsEnrollment: Bool {
        let defaults = UserDefaults.standard
        return defaults.bool(forKey: setting) && !defaults.bool(forKey: revocationPending)
    }
    private static let service = "dev.dotagent.phone.previews"

    private static func query(_ service: String, _ account: String? = nil) -> [CFString: Any]? {
        guard let group = Bundle.main.object(forInfoDictionaryKey: "DotPreviewAccessGroup") as? String else { return nil }
        var values: [CFString: Any] = [
            kSecClass: kSecClassGenericPassword, kSecAttrAccessGroup: group,
            kSecAttrService: service, kSecUseDataProtectionKeychain: true,
        ]
        if let account { values[kSecAttrAccount] = account }
        return values
    }

    static func read() -> PreviewEnrollment? {
        guard var values = query(service, "key") else { return nil }
        values[kSecReturnData] = true
        values[kSecMatchLimit] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(values as CFDictionary, &item) == errSecSuccess, let bytes = item as? Data else {
            return nil
        }
        return try? JSONDecoder().decode(PreviewEnrollment.self, from: bytes)
    }

    static func enroll(_ phone: String) -> PreviewEnrollment? {
        if let existing = read(), existing.phone == phone { return existing }
        guard var values = query(service, "key") else { return nil }
        let key = SymmetricKey(size: .bits256)
        let enrolled = PreviewEnrollment(phone: phone, key: key.withUnsafeBytes { Data($0) })
        guard let bytes = try? JSONEncoder().encode(enrolled) else { return nil }
        guard revoke() else { return nil }
        // A forgotten Mac's key went with it, and a later try must not take this one.
        UserDefaults.standard.set(false, forKey: leftKey)
        values[kSecValueData] = bytes
        values[kSecAttrAccessible] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        return SecItemAdd(values as CFDictionary, nil) == errSecSuccess ? enrolled : nil
    }

    static func revoke() -> Bool {
        guard let values = query(service, "key") else { return false }
        let status = SecItemDelete(values as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else { return false }
        // Old replay marks are harmless once the key is gone. The extension also prunes them as they expire.
        if let seen = query(service + ".seen") { SecItemDelete(seen as CFDictionary) }
        return true
    }

    /// The insert is atomic across invocations. Forget expired entries; when full, show the generic alert.
    static func accept(_ envelope: PrivatePreviewEnvelope, now: Int) -> Bool {
        let service = service + ".seen"
        guard let base = query(service), let box = Data(base64Encoded: envelope.box) else { return false }
        let digest = SHA256.hash(data: box).map { String(format: "%02x", $0) }.joined()
        var scan = base
        scan[kSecReturnAttributes] = true
        scan[kSecMatchLimit] = kSecMatchLimitAll
        var found: CFTypeRef?
        let status = SecItemCopyMatching(scan as CFDictionary, &found)
        guard status == errSecSuccess || status == errSecItemNotFound else { return false }
        let entries = found as? [[String: Any]] ?? []
        let before = Date(timeIntervalSince1970: TimeInterval(now - 320))
        var recent = 0
        for item in entries {
            if let date = item[kSecAttrCreationDate as String] as? Date, date < before,
                let account = item[kSecAttrAccount as String] as? String, let expired = query(service, account) {
                SecItemDelete(expired as CFDictionary)
            } else {
                recent += 1
            }
        }
        guard recent < 512, var mark = query(service, digest) else { return false }
        mark[kSecAttrAccessible] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        mark[kSecValueData] = Data()
        return SecItemAdd(mark as CFDictionary, nil) == errSecSuccess
    }
}
