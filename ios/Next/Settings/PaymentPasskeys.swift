import DotEngine
import SwiftUI

// MARK: Passkeys that approve payments (item 2339)

/// This Mac's page: the web UI's passkeys that wait for this phone, each confirmed with Face ID. A passkey made with
/// the Mac's token answers no payment until a phone confirms it, so a task that reads that token makes none that does.
struct PaymentPasskeysSection: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var keys: PaymentKeysView?
    @State private var problem: SettingsFailure?
    @State private var faceProblem: String?
    @State private var busy: Bool = false

    var body: some View {
        // This stack exists before there are any rows, so its task loads the first keys.
        VStack(alignment: .leading, spacing: 0) {
            if let keys, !keys.passkeys.isEmpty {
                GroupedSection(
                    header: String(localized: "Passkeys for payments", comment: "This Mac section: the passkeys that approve payments"),
                    footer: String(
                        localized: "A passkey approves payments once you confirm it here with Face ID. Confirm only one you made yourself.",
                        comment: "This Mac: footer under the passkeys")
                ) {
                    ForEach(keys.passkeys) { passkey in
                        if passkey.confirmedBy == nil {
                            Button { Task { await confirm(passkey) } } label: {
                                // What the owner needs to spot one they did not make (item 2347): where it was made,
                                // its name and when.
                                ListRow(
                                    systemImage: "person.badge.key", title: passkey.label,
                                    description: String(
                                        localized: "Made at \(passkey.origin), \(addedWords(passkey.createdAt)). Confirm with Face ID only if you made it.",
                                        comment: "This Mac: a passkey that waits for this phone: its origin and when it was added"),
                                    accessory: .none)
                            }
                            .buttonStyle(RowPressStyle())
                            .disabled(busy)
                        } else {
                            ListRow(
                                systemImage: "checkmark.seal", title: passkey.label,
                                description: String(localized: "Approves payments", comment: "This Mac: a confirmed passkey"), accessory: .none)
                        }
                    }
                }
                if let faceProblem { Text(faceProblem).font(.footnote).foregroundStyle(Tone.secondary) }
                if let problem { FailureBanner(failure: problem, retry: nil) }
            }
        }
        .task { await load() }
    }

    private func load() async {
        if case .loaded(let found) = await model.read({ api throws(DaemonRequestError) in try await api.paymentKeys() }) { keys = found }
    }

    private func addedWords(_ at: Double) -> String {
        Date(timeIntervalSince1970: at).formatted(date: .abbreviated, time: .shortened)
    }

    private func confirm(_ passkey: PaymentPasskey) async {
        busy = true
        defer { busy = false }
        let signature: String
        do throws(PaymentFaceError) {
            signature = try PaymentFace.sign(
                passkeyMessage(passkey: passkey.id),
                reason: String(localized: "Let this passkey approve payments.", comment: "Face ID prompt: why confirming a passkey asks"))
        } catch {
            faceProblem = String(localized: "Face ID is needed to confirm it; the passcode is not taken here.", comment: "This Mac: Face ID failed or is off")
            return
        }
        switch await model.write({ api throws(DaemonRequestError) in try await api.confirmPasskey(passkey.id, signature: signature) }) {
        case .success: await load()
        case .failure(let box): problem = box.failure
        }
    }
}

// MARK: A new device's payment key (item 2342)

/// This Mac's page: the Face ID keys of devices paired since, which approve nothing until this phone's Face ID approves
/// them. A device paired with the Mac's token, as a task could, shows up here and nowhere else.
struct PendingPaymentKeysSection: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var keys: PaymentKeysView?
    @State private var problem: SettingsFailure?
    @State private var busy: Bool = false
    /// The code of this phone's own key, read from the phone while its key waits (item 3947).
    @State private var ownCode: String?

    private var thisPhone: String? { model.settingsAPI.flatMap { phoneId(ofKey: $0.key) } }

    var body: some View {
        // As in the section above: a Group without rows is never on screen, so its task never asked for the keys.
        VStack(alignment: .leading, spacing: 0) {
            if let keys, !keys.pending.isEmpty {
                GroupedSection(
                    header: String(localized: "New devices that ask to approve payments", comment: "This Mac section: payment keys that wait"),
                    footer: String(
                        localized: "Only approve devices you paired. Remove unfamiliar ones in Dot Pair on your Mac.",
                        comment: "This Mac: footer under the waiting payment keys")
                ) {
                    ForEach(keys.pending) { key in
                        if key.phoneId == thisPhone {
                            // This phone's own key: its Face ID cannot approve itself. The owner compares the code with
                            // the one shown where the key is approved: another trusted phone, else Dot Pair.
                            ownRow(key)
                        } else if let code = comparisonCode(publicKey: key.publicKey) {
                            Button { Task { await approve(key) } } label: {
                                ListRow(
                                    systemImage: "iphone.badge.exclamationmark",
                                    title: String(localized: "Device \(key.phoneId)", comment: "This Mac: a paired device by its id"),
                                    description: String(
                                        localized: "Code \(code). Paired \(Date(timeIntervalSince1970: key.addedAt).formatted(date: .abbreviated, time: .shortened)). Approve with Face ID only if that device shows the same code.",
                                        comment: "This Mac: the code of a device's payment key, when it came, and how to approve it"),
                                    accessory: .none)
                            }
                            .buttonStyle(RowPressStyle())
                            .disabled(busy)
                        } else {
                            unreadRow(key)
                        }
                    }
                }
                .padding(.bottom, Space.groupedGutter)
                if let problem { FailureBanner(failure: problem, retry: nil).padding(.bottom, Space.groupedGutter) }
            }
        }
        .task { await load() }
    }

    private func ownRow(_ key: PendingPaymentKey) -> ListRow {
        if let ownCode {
            return ListRow(
                systemImage: "iphone.badge.exclamationmark", title: ownCode,
                description: String(
                    localized: "Compare this phone's code with the one on the phone that approves your payments, or in Dot Pair on your Mac if no other phone does.",
                    comment: "This Mac: under the code of this phone's Face ID key that the Mac does not trust yet"),
                accessory: .none)
        }
        return unreadRow(key)
    }

    private func unreadRow(_ key: PendingPaymentKey) -> ListRow {
        ListRow(
            systemImage: "iphone.badge.exclamationmark",
            title: String(localized: "Device \(key.phoneId)", comment: "This Mac: a paired device by its id"),
            description: String(
                localized: "This device's code could not be read, so do not trust it yet.",
                comment: "This Mac: a device's Face ID key waits and its code cannot be shown"),
            accessory: .none)
    }

    private func load() async {
        if case .loaded(let found) = await model.read({ api throws(DaemonRequestError) in try await api.paymentKeys() }) { keys = found }
        if keys?.pending.contains(where: { $0.phoneId == thisPhone }) == true { readOwnCode() }
    }

    /// From this phone's own key, never from the daemon's answer: the code tells the owner which key is this phone's.
    private func readOwnCode() {
        do throws(PaymentFaceError) {
            ownCode = comparisonCode(publicKey: try PaymentFace.publicKey())
        } catch {
            PaymentFace.log.warning("no code of the Face ID key error=\(String(describing: error), privacy: .public)")
        }
    }

    private func approve(_ key: PendingPaymentKey) async {
        busy = true
        defer { busy = false }
        let signature: String
        do throws(PaymentFaceError) {
            signature = try PaymentFace.sign(
                keyMessage(phone: key.phoneId, publicKey: key.publicKey),
                reason: String(localized: "Let a new device approve payments.", comment: "Face ID prompt: why approving a device's payment key asks"))
        } catch {
            return
        }
        switch await model.write({ api throws(DaemonRequestError) in try await api.approvePaymentKey(phone: key.phoneId, signature: signature) }) {
        case .success(let found): keys = found
        case .failure(let box): problem = box.failure
        }
    }
}
