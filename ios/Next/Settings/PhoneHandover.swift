import DotEngine
import SwiftUI

// MARK: Handing this iPhone over to a task (item 2334)

/// The question of a task that asks for this phone: which chat, how long, whether it read outside content, and Allow
/// after Face ID or Deny. The daemon takes the answer only from this phone's own key.
struct PhoneTakeSheet: View {
    let asked: PhoneAsked
    let answered: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @State private var problem: SettingsFailure?
    @State private var faceProblem: String?
    @State private var busy: Bool = false

    var body: some View {
        NavigationStack {
            SettingsScroll(title: String(localized: "Let Dot use this iPhone?", comment: "Handover sheet: its title")) {
                if let problem { FailureBanner(failure: problem, macPlace: "", retry: nil) }
                GroupedSection(
                    header: String(localized: "A task asks for this iPhone", comment: "Handover sheet: what asks"),
                    footer: String(
                        localized: "Dot taps, types and opens apps for the task. It never opens your password managers, Wallet, Dot Next, Shortcuts or Settings, and every payment still waits for your yes. Lock the phone or switch apps to take it back.",
                        comment: "Handover sheet: what Dot does with the phone and how to take it back"),
                    // Driving the iPhone is experimental (docs/maturity.md): no tap, type or screen of it is on record.
                    experimental: true
                ) {
                    ListRow(systemImage: "bubble.left", title: asked.chat, description: nil, accessory: .none)
                    ListRow(
                        systemImage: "timer", title: String(localized: "For about \(asked.minutes) minutes", comment: "Handover sheet: how long the task holds the phone"),
                        description: nil, accessory: .none)
                    if asked.tainted {
                        ListRow(
                            systemImage: "exclamationmark.triangle",
                            title: String(localized: "This task read web pages or messages others wrote", comment: "Handover sheet: the task read outside content"),
                            description: String(localized: "Allow only if you expected it to use your phone.", comment: "Handover sheet: advice when the task read outside content"),
                            accessory: .none)
                    }
                }
                if let faceProblem { Text(faceProblem).font(.footnote).foregroundStyle(Tone.secondary) }
                Button(String(localized: "Allow", comment: "Handover sheet: hands the phone over after Face ID")) { Task { await answer(true) } }
                    .buttonStyle(PrimaryButtonStyle())
                    .disabled(busy)
                    .accessibilityHint(String(localized: "Asks for Face ID first.", comment: "Handover sheet: Allow asks Face ID"))
                    .accessibilityIdentifier("phoneTake.allow")
                Button(String(localized: "Deny", comment: "Handover sheet: keeps the phone")) { Task { await answer(false) } }
                    .disabled(busy)
                    .accessibilityIdentifier("phoneTake.deny")
            }
        }
    }

    private func answer(_ allow: Bool) async {
        busy = true
        defer { busy = false }
        var signature: String = ""
        if allow {
            // Face ID signs the question with this phone's payment key (item 2342): a paired phone's key alone is not
            // the owner, and WebDriverAgent can never give a face.
            do throws(PaymentFaceError) {
                signature = try PaymentFace.sign(
                    handoverMessage(ask: asked.askId),
                    reason: String(localized: "Let Dot use this iPhone for a task.", comment: "Face ID prompt: why the handover asks"))
            } catch {
                faceProblem = String(localized: "Face ID is needed to allow it; the passcode is not taken here.", comment: "Handover sheet: Face ID failed or is off")
                return
            }
        }
        switch await model.write({ api throws(DaemonRequestError) in try await api.answerPhoneLease(asked.askId, allow: allow, signature: signature) }) {
        case .success(let lease):
            model.phoneLease = lease
            answered()
        case .failure(let box):
            problem = box.failure
        }
    }
}

/// This Mac's page: how a task comes to hold this iPhone, which task holds it now, and Take back.
struct PhoneHandoverSection: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var problem: SettingsFailure?
    @State private var busy: Bool = false

    var body: some View {
        if let lease = model.phoneLease, lease.enabled, let take = lease.take {
            GroupedSection(
                header: String(localized: "Dot on this iPhone", comment: "This Mac section: the phone's handover"),
                footer: String(
                    localized: "A task reads or drives this iPhone only once you hand it over, and gives it back when it ends or when you lock the phone or switch apps.",
                    comment: "This Mac: footer under the handover"),
                experimental: true
            ) {
                Picker(
                    String(localized: "Hand it over", comment: "This Mac: how a task comes to hold the phone"),
                    selection: Binding(get: { take }, set: { rule in Task { await set(rule) } })
                ) {
                    Text(String(localized: "Ask me each time", comment: "Handover rule: ask")).tag(PhoneTakeRule.ask)
                    Text(String(localized: "Allow while charging and idle", comment: "Handover rule: idle_then_ask")).tag(PhoneTakeRule.idleThenAsk)
                    Text(String(localized: "Only while charging and idle, never ask", comment: "Handover rule: idle_only")).tag(PhoneTakeRule.idleOnly)
                }
                .disabled(busy)
                .accessibilityIdentifier("phoneTake.rule")
                if let held = lease.held {
                    Button { Task { await takeBack() } } label: {
                        ListRow(
                            systemImage: "hand.raised", title: String(localized: "Take back", comment: "This Mac: ends the task's hold of the phone"),
                            description: String(localized: "A task holds this iPhone for \(max(1, held.leftS / 60)) more minutes.", comment: "This Mac: how long the task still holds the phone"),
                            accessory: .none)
                    }
                    .buttonStyle(RowPressStyle())
                    .disabled(busy)
                }
            }
            if let problem { FailureBanner(failure: problem, macPlace: "", retry: nil) }
        }
    }

    private func set(_ rule: PhoneTakeRule) async {
        busy = true
        defer { busy = false }
        let at: Int = Int(Date().timeIntervalSince1970)
        let signature: String
        do throws(PaymentFaceError) {
            signature = try PaymentFace.sign(
                takeMessage(rule: rule.rawValue, at: at),
                reason: String(localized: "Change how tasks take this iPhone.", comment: "Face ID prompt: why changing the handover rule asks"))
        } catch {
            return
        }
        switch await model.write({ api throws(DaemonRequestError) in try await api.setPhoneTake(rule, at: at, signature: signature) }) {
        case .success(let lease): model.phoneLease = lease
        case .failure(let box): problem = box.failure
        }
    }

    private func takeBack() async {
        busy = true
        defer { busy = false }
        switch await model.write({ api throws(DaemonRequestError) in try await api.takePhoneBack() }) {
        case .success(let lease): model.phoneLease = lease
        case .failure(let box): problem = box.failure
        }
    }
}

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
