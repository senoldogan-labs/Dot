import PairCore
import SwiftUI

/// "Set up on this Mac" (item 3859): the list, and one short view for each thing on it.
struct SetupScreen: View {
    let setup: SetupModel
    let passwords: PasswordsModel
    let place: SetupPlace

    private var words: SetupWords { setup.words.setup }

    private var title: String {
        switch place {
        case .list: words.title
        case .mail: words.mail
        case .vault: words.vault
        case .messages: words.messages
        case .talk: words.talk
        case .apps: setup.words.apps.title
        case .addApp: setup.words.apps.addAnother
        case .app(let name): setup.apps.flatMap { service(named: name, in: $0)?.name } ?? name
        case .passwords: setup.words.passwords.title
        }
    }

    /// The state of the thing the view is about; the list says each on its row.
    private var state: SetupState? {
        switch place {
        case .list, .apps, .addApp, .app, .passwords: nil
        case .mail: setup.mail.map(mailState)
        case .vault: setup.vault.map(vaultState)
        case .messages: setup.messages.map(messagesState)
        case .talk: setup.talk.map(talkState)
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 10) {
                Button {
                    setup.show(place.parent)
                } label: {
                    Image(systemName: "chevron.left").font(.body.weight(.semibold)).frame(width: 26, height: 26)
                }
                .buttonStyle(.glass)
                .buttonBorderShape(.circle)
                .help(words.back)
                .accessibilityLabel(words.back)
                .accessibilityIdentifier("setup.back")
                Text(title).font(.headline)
                Spacer(minLength: 0)
                if let state { StateLabel(state: state, words: words) }
            }
            switch place {
            case .list: list
            case .mail: MailSetup(setup: setup)
            case .vault: VaultSetup(setup: setup)
            case .messages: MessagesSetup(setup: setup)
            case .talk: TalkSetup(setup: setup)
            case .apps: AppsSetup(setup: setup)
            case .addApp: AddAppSetup(setup: setup)
            case .app(let name): AppSetup(setup: setup, name: name).id(name)
            case .passwords: PasswordsSetup(passwords: passwords)
            }
            if let problem: String = setup.problem ?? setup.readProblem {
                Text(problem)
                    .font(.callout)
                    .foregroundStyle(.orange)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("setup.problem")
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .task(id: place) {
            await setup.read(place)
            while !Task.isCancelled {
                try? await Task.sleep(for: place.pause)
                guard !Task.isCancelled else { return }
                await setup.follow(place)
            }
        }
    }

    private var list: some View {
        VStack(spacing: 10) {
            row(.mail, symbol: "envelope", name: words.mail) { label(setup.mail.map(mailState)) }
            row(.vault, symbol: "key", name: words.vault) { label(setup.vault.map(vaultState)) }
            row(.messages, symbol: "message", name: words.messages) { label(setup.messages.map(messagesState)) }
            row(.talk, symbol: "waveform", name: words.talk) { label(setup.talk.map(talkState)) }
            row(.apps, symbol: "puzzlepiece.extension", name: setup.words.apps.title) {
                label(setup.apps.map(appsState))
            }
            row(.passwords, symbol: "lock", name: setup.words.passwords.title) { EmptyView() }
        }
    }

    private func label(_ state: SetupState?) -> StateLabel { StateLabel(state: state, words: words) }

    private func row(
        _ target: SetupPlace, symbol: String, name: String, @ViewBuilder state: () -> some View
    ) -> some View {
        let says = state()
        return Button {
            setup.show(target)
        } label: {
            HStack(spacing: 10) {
                Image(systemName: symbol).foregroundStyle(.secondary).frame(width: 20)
                Text(name).font(.callout)
                Spacer(minLength: 0)
                says
                Image(systemName: "chevron.right").font(.caption.weight(.semibold)).foregroundStyle(.secondary)
            }
            .padding(12)
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .glassEffect(.regular.interactive(), in: .rect(cornerRadius: 18))
        .accessibilityIdentifier("setup.\(target)")
    }
}

/// A thing's state in a word; a thing that needs the owner stands out.
struct StateLabel: View {
    let state: SetupState?
    let words: SetupWords

    private var text: String {
        switch state {
        case .signedIn: words.signedIn
        case .on: words.on
        case .needsYou: words.needsYou
        case .off: words.off
        case nil: words.reading
        }
    }

    var body: some View {
        Text(text)
            .font(.callout)
            .foregroundStyle(state == .needsYou ? AnyShapeStyle(.orange) : AnyShapeStyle(.secondary))
    }
}

extension View {
    /// The panel's soft card around one thing of a setup view.
    func setupCard() -> some View {
        frame(maxWidth: .infinity, alignment: .leading)
            .padding(12)
            .glassEffect(.regular, in: .rect(cornerRadius: 18))
    }
}

/// A short paragraph that wraps instead of being cut.
struct PlainWords: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.callout)
            .foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
    }
}

private struct MailSetup: View {
    let setup: SetupModel

    private var words: SetupWords { setup.words.setup }

    var body: some View {
        PlainWords(text: words.mailWhy)
        if let providers: [MailProvider] = setup.mail {
            ForEach(providers) { provider in card(provider) }
            if mailState(providers) == .signedIn {
                PlainWords(text: words.ranOut)
            }
        } else {
            ProgressView().frame(maxWidth: .infinity)
        }
        if let name: String = setup.waitingFor {
            PlainWords(text: words.sayYes.replacingOccurrences(of: "%@", with: name))
                .accessibilityIdentifier("setup.sayYes")
        }
    }

    private func card(_ provider: MailProvider) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(provider.name).font(.callout.weight(.semibold))
            if !provider.configured {
                PlainWords(
                    text: words.notConfigured
                        .replacingOccurrences(of: "%1$@", with: provider.name)
                        .replacingOccurrences(of: "%2$@", with: provider.clientNames.joined(separator: ", "))
                )
                .textSelection(.enabled)
            }
            ForEach(provider.accounts) { account in
                VStack(alignment: .leading, spacing: 6) {
                    Text(account.address).font(.callout).lineLimit(1).truncationMode(.middle)
                    if account.drafts {
                        Text(words.draftsAllowed).font(.caption).foregroundStyle(.secondary)
                    }
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: 8) { accountButtons(provider, account) }
                        VStack(alignment: .leading, spacing: 6) { accountButtons(provider, account) }
                    }
                }
                Divider()
            }
            if provider.configured {
                Button(provider.accounts.isEmpty ? words.signIn : words.signInAnother) {
                    Task { await setup.signIn(provider) }
                }
                .accessibilityIdentifier("setup.signIn")
            }
        }
        .buttonStyle(.bordered)
        .disabled(setup.busy)
        .setupCard()
    }

    @ViewBuilder private func accountButtons(_ provider: MailProvider, _ account: MailAccount) -> some View {
        if !account.drafts {
            Button(words.allowDrafts) { Task { await setup.allowDrafts(provider, account) } }
                .accessibilityIdentifier("setup.allowDrafts")
        }
        Button(words.signInAgain) { Task { await setup.signInAgain(provider, account) } }
            .accessibilityIdentifier("setup.signInAgain")
    }
}

private struct VaultSetup: View {
    let setup: SetupModel
    /// Emptied the moment it is sent.
    @State private var key: String = ""

    private var words: SetupWords { setup.words.setup }

    var body: some View {
        if let vault: VaultFacts = setup.vault {
            if vaultState(vault) == .signedIn {
                PlainWords(
                    text: words.vaultReads
                        .replacingOccurrences(of: "%1$@", with: vault.vaults.map(\.name).joined(separator: ", "))
                        .replacingOccurrences(of: "%2$@", with: String(vault.vaults.reduce(0) { $0 + $1.logins }))
                )
            } else if vault.cli == nil {
                PlainWords(text: words.vaultInstall)
                Text("brew install 1password-cli").font(.callout.monospaced()).textSelection(.enabled)
            } else {
                connect(vault)
            }
        } else {
            ProgressView().frame(maxWidth: .infinity)
        }
    }

    @ViewBuilder private func connect(_ vault: VaultFacts) -> some View {
        if vault.connected {
            PlainWords(text: vault.error ?? words.vaultReadsNothing)
        }
        PlainWords(text: vault.app ? words.vaultWhy : words.vaultNoApp)
        if vault.app {
            Button {
                Task { await setup.connectVault() }
            } label: {
                Text(setup.busy ? words.vaultWaiting : words.vaultConnect).frame(maxWidth: .infinity)
            }
            .buttonStyle(.glassProminent)
            .controlSize(.large)
            .disabled(setup.busy)
            .accessibilityIdentifier("setup.vaultConnect")
            PlainWords(text: words.vaultOrKey)
        }
        SecureField(words.vaultKey, text: $key)
            .textFieldStyle(.roundedBorder)
            .onSubmit(useKey)
            .accessibilityIdentifier("setup.vaultKey")
        Button(words.vaultUseKey, action: useKey)
            .disabled(setup.busy || key.isEmpty)
            .accessibilityIdentifier("setup.vaultUseKey")
    }

    private func useKey() {
        let typed: String = key.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !typed.isEmpty, !setup.busy else { return }
        key = ""
        Task { await setup.useVaultKey(typed) }
    }
}

private struct MessagesSetup: View {
    let setup: SetupModel
    @State private var handle: String = ""
    /// Emptied the moment it is sent.
    @State private var code: String = ""
    @State private var removing: String?

    private var words: SetupWords { setup.words.setup }

    var body: some View {
        PlainWords(text: words.messagesWhy)
        if let messages: MessagesFacts = setup.messages {
            Toggle(isOn: Binding(get: { messages.on }, set: { on in Task { await setup.switchMessages(on: on) } })) {
                Text(words.messagesSwitch).font(.callout).frame(maxWidth: .infinity, alignment: .leading)
            }
            .toggleStyle(.switch)
            .disabled(setup.busy)
            .accessibilityIdentifier("setup.messagesSwitch")
            if let problem: String = messages.problem {
                Text(problem).font(.callout).foregroundStyle(.orange).fixedSize(horizontal: false, vertical: true)
            }
            numbers(messages)
            grants(messages)
        } else {
            ProgressView().frame(maxWidth: .infinity)
        }
    }

    private func numbers(_ messages: MessagesFacts) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(words.numbers).font(.callout.weight(.semibold))
            ForEach(messages.handles, id: \.self) { paired in
                HStack(spacing: 10) {
                    Text(paired).font(.callout).lineLimit(1).truncationMode(.middle)
                    Spacer(minLength: 0)
                    Button {
                        removing = paired
                    } label: {
                        Image(systemName: "minus.circle")
                    }
                    .buttonStyle(.borderless)
                    .help(setup.words.remove)
                    .accessibilityLabel(setup.words.remove)
                }
            }
            PlainWords(text: words.ownOnly)
            TextField(words.handlePlaceholder, text: $handle)
                .textFieldStyle(.roundedBorder)
                .onSubmit(send)
                .accessibilityIdentifier("setup.handle")
            Button(words.sendCode, action: send)
                .disabled(handle.isEmpty)
                .accessibilityIdentifier("setup.sendCode")
            if let waiting: Verifying = messages.verifying {
                PlainWords(text: words.codeSent.replacingOccurrences(of: "%@", with: waiting.handle))
                HStack(spacing: 8) {
                    SecureField(words.codeField, text: $code)
                        .textFieldStyle(.roundedBorder)
                        .onSubmit(confirm)
                        .accessibilityIdentifier("setup.code")
                    Button(words.confirmCode, action: confirm)
                        .disabled(code.isEmpty)
                        .accessibilityIdentifier("setup.confirmCode")
                }
            }
        }
        .buttonStyle(.bordered)
        .disabled(setup.busy)
        .setupCard()
        .confirmationDialog(
            removing.map { "\(setup.words.remove) \($0)?" } ?? "",
            isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }),
            presenting: removing
        ) { paired in
            Button(setup.words.remove, role: .destructive) { Task { await setup.removeHandle(paired) } }
            Button(setup.words.cancel, role: .cancel) {}
        } message: { _ in
            Text(words.removeHandleAsk)
        }
    }

    private func send() {
        guard !handle.isEmpty, !setup.busy else { return }
        let typed: String = handle
        Task {
            await setup.sendCode(to: typed)
            if setup.problem == nil { handle = "" }
        }
    }

    private func confirm() {
        let typed: String = code.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !typed.isEmpty, !setup.busy else { return }
        code = ""
        Task { await setup.confirmCode(typed) }
    }

    private func grants(_ messages: MessagesFacts) -> some View {
        let program: String = messages.program ?? words.theProgram
        return VStack(alignment: .leading, spacing: 10) {
            Text(words.grants).font(.callout.weight(.semibold))
            grant(words.fullDisk, state: diskWord(messages.database), good: messages.database == .granted)
            if messages.database == .missing {
                PlainWords(text: words.fullDiskWhy.replacingOccurrences(of: "%@", with: program))
                HStack(spacing: 8) {
                    Button(words.openSettings) { Task { await setup.openPane("full_disk_access") } }
                        .accessibilityIdentifier("setup.openFullDisk")
                    Button(setup.words.restartEngine) { Task { await setup.restartEngine() } }
                        .accessibilityIdentifier("setup.restart")
                }
            }
            if messages.database == .noDatabase {
                PlainWords(text: words.noDatabaseWhy)
            }
            Divider()
            grant(words.automation, state: automationWord(messages.automation), good: messages.automation == .allowed)
            if messages.automation != .allowed {
                PlainWords(text: words.automationWhy.replacingOccurrences(of: "%@", with: program))
                if messages.automation == .refused {
                    Button(words.openSettings) { Task { await setup.openPane("automation") } }
                        .accessibilityIdentifier("setup.openAutomation")
                } else {
                    Button(words.askMacOS) { Task { await setup.askAutomation() } }
                        .accessibilityIdentifier("setup.askAutomation")
                }
                if setup.askingMacOS {
                    PlainWords(text: words.answerMacOS)
                }
            }
        }
        .buttonStyle(.bordered)
        .disabled(setup.busy)
        .setupCard()
    }

    private func grant(_ name: String, state: String, good: Bool) -> some View {
        HStack(spacing: 8) {
            Text(name).font(.callout)
            Spacer(minLength: 0)
            Text(state).font(.callout).foregroundStyle(good ? AnyShapeStyle(.secondary) : AnyShapeStyle(.orange))
        }
    }

    private func diskWord(_ access: MessagesAccess) -> String {
        switch access {
        case .granted: words.granted
        case .missing: words.missing
        case .noDatabase: words.noDatabase
        }
    }

    private func automationWord(_ answer: AutomationAnswer) -> String {
        switch answer {
        case .allowed: words.allowed
        case .notAsked: words.notAsked
        case .refused: words.refused
        case .notOpen: words.notOpen
        case .unknown: words.unknown
        }
    }
}

private struct TalkSetup: View {
    let setup: SetupModel

    private var words: SetupWords { setup.words.setup }

    var body: some View {
        Text(words.experimental).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
        if let talk: TalkFacts = setup.talk {
            if talk.refusal == .unavailable { PlainWords(text: words.talkUnavailable) }
            // Switched on while the voice cannot run here, it can still be switched off.
            if talk.refusal != .unavailable || talk.live {
                Toggle(isOn: Binding(get: { talk.live }, set: { on in Task { await setup.switchTalk(live: on) } })) {
                    Text(words.talk).font(.callout).frame(maxWidth: .infinity, alignment: .leading)
                }
                .toggleStyle(.switch)
                .disabled(setup.busy)
                .accessibilityIdentifier("setup.talkSwitch")
                PlainWords(text: words.talkWhy)
                if talk.refusal == .missingKey {
                    Text(words.talkMissingKey).font(.callout).foregroundStyle(.orange)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if talk.refusal == .unsafeEnvironment {
                    Text(words.talkUnsafe).font(.callout).foregroundStyle(.orange)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        } else {
            ProgressView().frame(maxWidth: .infinity)
        }
    }
}
