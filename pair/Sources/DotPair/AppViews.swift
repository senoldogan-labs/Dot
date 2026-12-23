import AppKit
import PairCore
import SwiftUI

/// "Connected apps" (item 3881): what Dot has, and the services only this Mac can add, with a search.
struct AppsSetup: View {
    @Bindable var setup: SetupModel

    private var words: AppWords { setup.words.apps }

    var body: some View {
        if let listing: AppListing = setup.apps {
            TextField(words.search, text: $setup.appSearch)
                .textFieldStyle(.roundedBorder)
                .accessibilityIdentifier("setup.appSearch")
            Button {
                setup.show(.addApp)
            } label: {
                Label(words.addAnother, systemImage: "plus").frame(maxWidth: .infinity)
            }
            .buttonStyle(.glass)
            .controlSize(.large)
            .accessibilityIdentifier("setup.addApp")
            list(listing)
        } else {
            ProgressView().frame(maxWidth: .infinity)
        }
    }

    private func list(_ listing: AppListing) -> some View {
        let added: [ConnectedApp] = addedApps(listing).filter {
            found(setup.appSearch, in: [$0.name, title($0, listing)])
        }
        let offered: [AppService] = servicesForThisMac(listing).filter {
            found(setup.appSearch, in: [$0.name, $0.does])
        }
        return ScrollView {
            LazyVStack(alignment: .leading, spacing: 8) {
                if !added.isEmpty {
                    heading(words.added)
                    ForEach(added) { app in
                        row(app.name, name: title(app, listing), detail: words.state(app.state, off: setup.words.setup.off), alert: needsOwner(app.state))
                    }
                }
                if !offered.isEmpty {
                    heading(words.onlyHere)
                    ForEach(offered) { service in
                        row(service.id, name: service.name, detail: service.does, alert: false)
                    }
                }
                if added.isEmpty && offered.isEmpty {
                    PlainWords(text: words.nothingFound)
                }
            }
        }
        .frame(height: 380)
    }

    private func title(_ app: ConnectedApp, _ listing: AppListing) -> String {
        service(named: app.name, in: listing)?.name ?? app.name
    }

    private func needsOwner(_ state: AppState) -> Bool { state == .leftOut || state == .signingIn }

    private func heading(_ text: String) -> some View {
        Text(text).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
    }

    private func row(_ id: String, name: String, detail: String, alert: Bool) -> some View {
        Button {
            setup.show(.app(id))
        } label: {
            HStack(spacing: 10) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(name).font(.callout).lineLimit(1)
                    Text(detail)
                        .font(.caption)
                        .foregroundStyle(alert ? AnyShapeStyle(.orange) : AnyShapeStyle(.secondary))
                        .lineLimit(1)
                }
                Spacer(minLength: 0)
                Image(systemName: "chevron.right").font(.caption.weight(.semibold)).foregroundStyle(.secondary)
            }
            .padding(12)
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .glassEffect(.regular.interactive(), in: .rect(cornerRadius: 18))
        .accessibilityIdentifier("setup.app.\(id)")
    }
}

extension AppWords {
    fileprivate func state(_ state: AppState, off: String) -> String {
        switch state {
        case .ready: ready
        case .leftOut: leftOut
        case .disabled: off
        case .trying: trying
        case .signingIn: signingIn
        }
    }
}

/// One app: where it stands with what it can be told to do, and the fields it asks for while it is not connected.
struct AppSetup: View {
    let setup: SetupModel
    let name: String
    /// What each field holds, emptied the moment it is sent.
    @State private var typed: [String: String] = [:]
    @State private var removing: ConnectedApp?

    private var words: AppWords { setup.words.apps }

    var body: some View {
        if let listing: AppListing = setup.apps {
            let app: ConnectedApp? = listing.servers.first { $0.name == name }
            let offered: AppService? = service(named: name, in: listing)
            // An app left out is asked for its values again only when it takes some: Try again is in its card.
            let asked: AppService? = offered.flatMap { service in
                app == nil || (app?.origin == .connected && app?.state == .leftOut && !service.secrets.isEmpty)
                    ? service : nil
            }
            if let offered { PlainWords(text: offered.does) }
            if let app { card(app, showsAddress: asked == nil) }
            if let asked { form(asked) }
            if app == nil && offered == nil { PlainWords(text: words.nothingFound) }
        } else {
            ProgressView().frame(maxWidth: .infinity)
        }
    }

    /// `showsAddress` is off while the fields under the card show what would run.
    private func card(_ app: ConnectedApp, showsAddress: Bool) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(words.state(app.state, off: setup.words.setup.off))
                .font(.callout.weight(.semibold))
                .foregroundStyle(app.state == .leftOut || app.state == .signingIn ? AnyShapeStyle(.orange) : AnyShapeStyle(.primary))
                .accessibilityIdentifier("setup.appState")
            if let error: String = app.error {
                Text(error)
                    .font(.callout)
                    .foregroundStyle(.orange)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("setup.appError")
            }
            if app.state == .ready {
                PlainWords(text: words.actions.replacingOccurrences(of: "%@", with: String(app.tools.count)))
            }
            if showsAddress {
                Text(app.address)
                    .font(.caption.monospaced())
                    .foregroundStyle(.secondary)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if app.state == .signingIn, let link: String = app.link {
                Button(words.openSignIn) { Task { await setup.openSignInPage(link) } }
                    .accessibilityIdentifier("setup.openSignIn")
            }
            if reconnectable(app) {
                Button(app.state == .leftOut ? words.tryAgain : words.connectAgain) {
                    Task { await setup.connectApp(app.name) }
                }
                .accessibilityIdentifier("setup.connectAgain")
            }
            if removable(app) {
                Button(setup.words.remove, role: .destructive) { removing = app }
                    .accessibilityIdentifier("setup.removeApp")
            } else {
                PlainWords(text: words.setElsewhere)
            }
        }
        .buttonStyle(.bordered)
        .disabled(setup.busy)
        .setupCard()
        .confirmationDialog(
            removing.map { "\(setup.words.remove) \($0.name)?" } ?? "",
            isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }),
            presenting: removing
        ) { app in
            Button(setup.words.remove, role: .destructive) { Task { await setup.removeApp(app.name) } }
            Button(setup.words.cancel, role: .cancel) {}
        } message: { app in
            Text(app.origin == .elsewhere ? words.removeElsewhereAsk : words.removeAsk)
        }
    }

    private func form(_ service: AppService) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            if let command: String = service.command {
                CommandWords(why: words.runsOnMac, command: command)
            } else if let url: String = service.url {
                Text(url).font(.caption.monospaced()).foregroundStyle(.secondary).textSelection(.enabled)
            }
            if let how: String = service.setup {
                PlainWords(text: how).textSelection(.enabled)
                if service.signsIn { RedirectAddress(setup: setup) }
            }
            ForEach(service.secrets, id: \.name) { secret in
                VStack(alignment: .leading, spacing: 4) {
                    Text(secret.label).font(.caption.weight(.semibold)).fixedSize(horizontal: false, vertical: true)
                    SecureField(secret.label, text: binding(secret.name), prompt: Text(verbatim: ""))
                        .labelsHidden()
                        .textFieldStyle(.roundedBorder)
                        .onSubmit { connect(service) }
                        .accessibilityIdentifier("setup.secret.\(secret.name)")
                    if let help: String = secret.help, let page: URL = signInPage(help) {
                        Link(words.whereToGet, destination: page).font(.caption)
                    }
                }
            }
            Button {
                connect(service)
            } label: {
                Text(words.connect)
                    .opacity(setup.busy ? 0 : 1)
                    .overlay { if setup.busy { ProgressView().controlSize(.small) } }
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.glassProminent)
            .controlSize(.large)
            .disabled(setup.busy || !filled(service))
            .accessibilityIdentifier("setup.connectApp")
            if !service.secrets.isEmpty { PlainWords(text: words.keptOnMac) }
        }
        .setupCard()
    }

    private func binding(_ secret: String) -> Binding<String> {
        Binding(get: { typed[secret] ?? "" }, set: { typed[secret] = $0 })
    }

    private func filled(_ service: AppService) -> Bool {
        service.secrets.allSatisfy { !(typed[$0.name] ?? "").trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
    }

    private func connect(_ service: AppService) {
        guard !setup.busy, filled(service) else { return }
        let sent: [String: String] = typed
        typed = [:]
        Task { await setup.addService(service.id, secrets: sent) }
    }
}

/// A server of the owner's own, by its web address or a command line; the command is shown whole before Add.
struct AddAppSetup: View {
    let setup: SetupModel
    @State private var name: String = ""
    @State private var address: String = ""
    @State private var usesClient: Bool = false
    /// The client's id and secret are emptied the moment they are sent.
    @State private var clientID: String = ""
    @State private var clientSecret: String = ""
    @State private var scopes: String = ""

    private var words: AppWords { setup.words.apps }
    private var typedName: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var typedAddress: String { address.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var withClient: Bool { isWebAddress(address) && usesClient }
    private var complete: Bool {
        !typedName.isEmpty && !typedAddress.isEmpty && (!withClient || !clientID.isEmpty)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            TextField(words.name, text: $name)
                .textFieldStyle(.roundedBorder)
                .autocorrectionDisabled()
                .accessibilityIdentifier("setup.appName")
            PlainWords(text: words.nameRule)
            if let listing: AppListing = setup.apps, replacesAnApp(typedName, in: listing) {
                PlainWords(text: words.replaces.replacingOccurrences(of: "%@", with: typedName))
                    .accessibilityIdentifier("setup.replacesApp")
            }
            TextField(words.address, text: $address, axis: .vertical)
                .textFieldStyle(.roundedBorder)
                .autocorrectionDisabled()
                .accessibilityIdentifier("setup.appAddress")
            if !typedAddress.isEmpty && !isWebAddress(address) {
                CommandWords(why: words.runsOnMac, command: typedAddress)
            }
            if isWebAddress(address) {
                Toggle(isOn: $usesClient) {
                    Text(words.ownClient).font(.callout).frame(maxWidth: .infinity, alignment: .leading)
                }
                .toggleStyle(.switch)
                .accessibilityIdentifier("setup.ownClient")
            }
            if withClient {
                RedirectAddress(setup: setup)
                SecureField(words.clientID, text: $clientID)
                    .textFieldStyle(.roundedBorder)
                    .accessibilityIdentifier("setup.clientID")
                SecureField(words.clientSecret, text: $clientSecret)
                    .textFieldStyle(.roundedBorder)
                    .accessibilityIdentifier("setup.clientSecret")
                TextField(words.scopes, text: $scopes)
                    .textFieldStyle(.roundedBorder)
                    .autocorrectionDisabled()
                    .accessibilityIdentifier("setup.scopes")
            }
            Button(action: add) {
                Text(words.add)
                    .opacity(setup.busy ? 0 : 1)
                    .overlay { if setup.busy { ProgressView().controlSize(.small) } }
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.glassProminent)
            .controlSize(.large)
            .disabled(setup.busy || !complete)
            .accessibilityIdentifier("setup.addServer")
        }
        .setupCard()
    }

    private func add() {
        guard !setup.busy, complete else { return }
        let secret: String = clientSecret.trimmingCharacters(in: .whitespacesAndNewlines)
        let own: OwnClient? = withClient
            ? OwnClient(
                id: clientID.trimmingCharacters(in: .whitespacesAndNewlines),
                secret: secret.isEmpty ? nil : secret,
                scopes: scopes.split(whereSeparator: \.isWhitespace).map(String.init)
            )
            : nil
        let (called, at): (String, String) = (typedName, typedAddress)
        clientID = ""
        clientSecret = ""
        Task { await setup.addServer(name: called, address: at, client: own) }
    }
}

/// A command this Mac will run, every character of it in view.
private struct CommandWords: View {
    let why: String
    let command: String

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(why).font(.caption.weight(.semibold)).foregroundStyle(.orange).fixedSize(horizontal: false, vertical: true)
            Text(command)
                .font(.callout.monospaced())
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("setup.command")
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

private struct RedirectAddress: View {
    let setup: SetupModel

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(setup.words.apps.redirect).font(.caption.weight(.semibold))
            HStack(spacing: 8) {
                Text(setup.redirectAddress)
                    .font(.caption.monospaced())
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
                Button(setup.words.apps.copy) {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(setup.redirectAddress, forType: .string)
                }
                .buttonStyle(.bordered)
                .controlSize(.small)
            }
        }
    }
}
