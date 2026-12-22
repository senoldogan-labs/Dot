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
                    header: String(localized: "Passkeys for payments", comment: "This Mac section: the web UI's passkeys that approve payments"),
                    footer: String(
                        localized: "A passkey approves payments in the web UI once you confirm it here with Face ID. Confirm only one you made yourself.",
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
                if let problem { FailureBanner(failure: problem, macPlace: "", retry: nil) }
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
                reason: String(localized: "Let this passkey approve payments in the web UI.", comment: "Face ID prompt: why confirming a passkey asks"))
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

    var body: some View {
        Group {
            if let keys, !keys.pending.isEmpty {
                GroupedSection(
                    header: String(localized: "New devices that ask to approve payments", comment: "This Mac section: payment keys that wait"),
                    footer: String(
                        localized: "Only approve devices you paired. Remove unfamiliar ones in Dot Pair on your Mac.",
                        comment: "This Mac: footer under the waiting payment keys")
                ) {
                    ForEach(keys.pending) { key in
                        Button { Task { await approve(key) } } label: {
                            ListRow(
                                systemImage: "iphone.badge.exclamationmark",
                                title: String(localized: "Device \(key.phoneId)", comment: "This Mac: a paired device by its id"),
                                description: String(
                                    localized: "Paired \(Date(timeIntervalSince1970: key.addedAt).formatted(date: .abbreviated, time: .shortened)). Approve with Face ID.",
                                    comment: "This Mac: when a device's payment key came, and how to approve it"),
                                accessory: .none)
                        }
                        .buttonStyle(RowPressStyle())
                        .disabled(busy)
                    }
                }
                if let problem { FailureBanner(failure: problem, macPlace: "", retry: nil) }
            }
        }
        .task { await load() }
    }

    private func load() async {
        if case .loaded(let found) = await model.read({ api throws(DaemonRequestError) in try await api.paymentKeys() }) { keys = found }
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
