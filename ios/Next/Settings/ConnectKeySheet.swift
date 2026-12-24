import DotEngine
import SwiftUI
import UIKit

/// Connecting a service that takes a key, or an OAuth client of the owner's, from the phone (item 4010): one thing per
/// step, in order: the page where the key is made, a field for each secret, and Connect. For Google the Mac sends the
/// console's steps and the address to register. When the Mac holds them all (item 4041: a Google client given once), the
/// sheet shows Connect alone, with the steps, the address and the fields folded away. What is typed goes into the add's
/// request and nowhere else: the fields are this sheet's own, emptied once sent and when it closes.
struct ConnectKeySheet: View {
    let name: String
    let service: McpServiceView
    /// The add went through: the server the Mac tries, handed on to sign in when it asks.
    let added: (McpServerView) async -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @Environment(\.openURL) private var openURL: OpenURLAction
    @State private var typed: [String: String] = [:]
    @State private var busy: Bool = false
    @State private var problem: SettingsFailure?
    @State private var showsSetup: Bool = false

    /// A console page or the page that makes a key: an https address alone.
    private func page(_ link: String?) -> URL? {
        guard let link, let url = URL(string: link), url.scheme == "https" else { return nil }
        return url
    }

    /// The pages where the keys are made, each once (a service with two keys has one page for both). Google's steps
    /// carry their own.
    private var keyPages: [URL] {
        guard service.steps.isEmpty else { return [] }
        var found: [URL] = []
        for url in service.secrets.compactMap({ page($0.help) }) where !found.contains(url) { found.append(url) }
        return found
    }

    private var allSet: Bool { !service.secrets.isEmpty && service.secrets.allSatisfy(\.isSet) }

    var body: some View {
        NavigationStack {
            // It scrolls, so each step and the button stay in reach over the keyboard at the largest text.
            ScrollView {
                VStack(alignment: .leading, spacing: Space.groupedGutter) {
                    if allSet {
                        Notice(
                            tone: .info,
                            message: String(localized: "Your Mac already has it. Tap Connect to use it.", comment: "Connect apps key sheet: the Mac holds every key of the service"),
                            dismiss: nil)
                        // Folded, nothing stands between the notice and what it asks for.
                        if !showsSetup { connectPill }
                        DisclosureGroup(String(localized: "It did not work, or use another one", comment: "Connect apps key sheet: opens the steps, the address and the fields when the Mac already holds the keys"), isExpanded: $showsSetup) {
                            VStack(alignment: .leading, spacing: Space.groupedGutter) {
                                if service.secrets.contains(where: \.stays) {
                                    Text(String(localized: "With another Google client, your other Google apps ask you to sign in again.", comment: "Connect apps key sheet: what typing another Google client does to the other Google apps"))
                                        .textRole(.footnote).foregroundStyle(Tone.warn)
                                }
                                setup
                            }
                            .padding(.top, Space.s)
                        }
                        .textRole(.body)
                    } else {
                        setup
                    }
                    if !allSet || showsSetup {
                        connectPill
                        Text(String(localized: "Your Mac keeps what you type here, in a file only you can read. This phone keeps nothing of it.", comment: "Connect apps key sheet: where a key typed on the phone is kept"))
                            .textRole(.footnote).foregroundStyle(Tone.tertiary)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(Space.gutter)
                .readableColumn()
            }
            .scrollDismissesKeyboard(.interactively)
            .background(Tone.sheet)
            .navigationTitle(String(localized: "Connect \(name)", comment: "Connect apps key sheet: its title; the argument is the service"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(role: .close) { dismiss() } label: { AppLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), systemImage: "xmark", textStyle: .body) }
                        .disabled(busy)
                }
            }
        }
        .presentationDragIndicator(.visible)
        .presentationBackground(Tone.sheet)
        .tint(Tone.text)
        .interactiveDismissDisabled(busy)
        .onDisappear { typed = [:] }
    }

    /// Connect, with what went wrong at the last tap over it.
    @ViewBuilder private var connectPill: some View {
        if let problem { FailureBanner(failure: problem, retry: nil) }
        Button { Task { await connect() } } label: {
            WorkingLabel(
                title: String(localized: "Connect", comment: "Connect apps: the pill that starts connecting a service"),
                working: busy ? String(localized: "Connecting", comment: "Connect apps: the pill of a service Dot is connecting or macOS asks about") : nil)
        }
        .buttonStyle(PrimaryButtonStyle())
        .frame(maxWidth: .infinity)
        .disabled(busy || connectSecrets(service.secrets, typed: typed) == nil)
        .accessibilityIdentifier("connect.key.connect")
    }

    /// What to do before Connect when the Mac does not hold the keys: the notice, the steps with the address to register,
    /// and the fields.
    @ViewBuilder private var setup: some View {
        if let notice = service.notice { Notice(tone: .info, message: macWords(notice), dismiss: nil) }
        if let url = page(service.ownClientPage) {
            Button(String(localized: "Open the clients you made", comment: "Connect apps key sheet: opens Google's page of the OAuth clients made before")) { openURL(url) }
                .buttonStyle(SecondaryButtonStyle())
        }
        ForEach(Array(service.steps.enumerated()), id: \.offset) { index, step in consoleStep(index + 1, step) }
        ForEach(Array(keyPages.enumerated()), id: \.offset) { index, url in pageStep(index + 1, url) }
        ForEach(Array(service.secrets.enumerated()), id: \.element.id) { index, secret in
            fieldStep(service.steps.isEmpty ? keyPages.count + index + 1 : nil, secret)
        }
    }

    /// One step's card: its number (when it has one), what to do, and what to do it with.
    private func card(_ number: Int?, _ words: String, @ViewBuilder _ content: () -> some View) -> some View {
        VStack(alignment: .leading, spacing: Space.s) {
            HStack(alignment: .firstTextBaseline, spacing: Space.s) {
                if let number { Text(verbatim: "\(number).").textRole(.body).fontWeight(.medium).foregroundStyle(Tone.secondary) }
                Text(words).textRole(.body).foregroundStyle(Tone.text).frame(maxWidth: .infinity, alignment: .leading)
            }
            .accessibilityElement(children: .combine)
            content()
        }
        .padding(Space.groupedGutter)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Tone.card, in: rounded(Radius.section))
    }

    private func consoleStep(_ number: Int, _ step: McpServiceStep) -> some View {
        card(number, macWords(step.text)) {
            if let url = page(step.link) {
                Button(String(localized: "Open this page", comment: "Connect apps key sheet: opens the page of a step in the browser")) { openURL(url) }
                    .buttonStyle(SecondaryButtonStyle())
                    .accessibilityLabel(String(localized: "Open the page of step \(number)", comment: "VoiceOver: opens the page of a numbered step; the argument is the number"))
            }
            if step.redirect { redirectAddress }
        }
    }

    @ViewBuilder private var redirectAddress: some View {
        if let redirect = service.redirect {
            CopyableAddress(address: redirect)
        } else {
            Text(String(localized: "Your Mac did not say the address. Update Dot on your Mac.", comment: "Connect apps key sheet: no sign-in address came from the Mac"))
                .textRole(.footnote).foregroundStyle(Tone.warn)
        }
    }

    private func pageStep(_ number: Int, _ url: URL) -> some View {
        card(number, String(localized: "Make a key on \(name)'s page.", comment: "Connect apps key sheet: the step that makes the key; the argument is the service")) {
            Button(String(localized: "Open \(name)'s page", comment: "Connect apps key sheet: opens the page that makes a key; the argument is the service")) { openURL(url) }
                .buttonStyle(SecondaryButtonStyle())
        }
    }

    private func fieldStep(_ number: Int?, _ secret: McpSecretView) -> some View {
        let label: String = macWords(secret.label)
        let value: String = typed[secret.name] ?? ""
        return card(number, label) {
            SecureField(
                String(localized: "Paste it here", comment: "Connect apps key sheet: the placeholder of a key's field"),
                text: Binding(get: { typed[secret.name] ?? "" }, set: { typed[secret.name] = $0 }))
                .textRole(.body).autocorrectionDisabled().textInputAutocapitalization(.never).privacySensitive()
                .padding(.horizontal, Space.m).frame(minHeight: Metric.row)
                .background(Tone.nested, in: rounded(Radius.inner))
                .disabled(busy)
                .accessibilityLabel(label)
                .accessibilityIdentifier("connect.key.\(secret.name)")
            if !trimmedKey(value).isEmpty && !isSendableKey(value) {
                Text(String(localized: "A key has no spaces or line breaks inside.", comment: "AI services: the pasted key holds a space or a character a key never has"))
                    .textRole(.footnote).foregroundStyle(Tone.warn)
            }
        }
    }

    private func connect() async {
        guard !busy, let secrets = connectSecrets(service.secrets, typed: typed) else { return }
        busy = true
        problem = nil
        switch await model.write({ api throws(DaemonRequestError) in try await api.addMcpService(service.id, secrets: secrets) }) {
        case .success(let started):
            typed = [:]
            dismiss()
            await added(started)
        case .failure(let box):
            problem = box.failure
        }
        busy = false
    }
}

/// The address a sign-in comes back to, to select or copy.
private struct CopyableAddress: View {
    let address: String
    @State private var copied: Bool = false

    var body: some View {
        Text(verbatim: address).textRole(.footnote).foregroundStyle(Tone.secondary).textSelection(.enabled)
        Button(copied ? String(localized: "Copied", comment: "Connect apps key sheet: the address was copied") : String(localized: "Copy the address", comment: "Connect apps key sheet: copies the address a sign-in comes back to")) {
            UIPasteboard.general.string = address
            copied = true
            AccessibilityNotification.Announcement(String(localized: "Copied", comment: "Connect apps key sheet: the address was copied")).post()
        }
        .buttonStyle(SecondaryButtonStyle())
    }
}

/// What to do at Google before its sign-in goes through (item 4135): the address to add to the owner's client, and the
/// page of the clients they made.
struct GoogleReturnStep: View {
    let google: McpGoogleReturn
    @Environment(\.openURL) private var openURL: OpenURLAction

    var body: some View {
        VStack(alignment: .leading, spacing: Space.s) {
            Text(String(localized: "Open the clients you made, choose yours, add this address under Authorized redirect URIs and choose Save. Google can take a few minutes to take it in.", comment: "Connect apps: how to add the sign-in's return address to the owner's Google client"))
                .textRole(.body).foregroundStyle(Tone.text)
            CopyableAddress(address: google.address)
            if let url = URL(string: google.clientsPage), url.scheme == "https" {
                Button(String(localized: "Open the clients you made", comment: "Connect apps key sheet: opens Google's page of the OAuth clients made before")) { openURL(url) }
                    .buttonStyle(SecondaryButtonStyle())
            }
        }
        .padding(Space.groupedGutter)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Tone.card, in: rounded(Radius.section))
    }
}
