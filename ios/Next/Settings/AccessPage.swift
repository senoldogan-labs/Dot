import DotEngine
import SwiftUI

/// Access (item 2623, the owner's ask of 2026-12-04): one page that says what Dot can reach, in three groups, each row
/// with its state in plain words and the one step it needs next. The Mac's rows come from `GET /api/access` (item 2622);
/// the iPhone's three are read live from iOS, so the page is never behind iOS Settings, and their Connect is iOS's own
/// question. The web's Settings › Access draws the same rows from the same answer.
struct AccessPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.scenePhase) private var scenePhase: ScenePhase
    @State private var view: Loadable<AccessView> = .loading
    @State private var live: AccessReport = AccessPermissions.now()
    @State private var note: AccessNote?
    @State private var showsApps: Bool = false
    @State private var showsPhoneApps: Bool = false

    var body: some View {
        SettingsScroll(title: String(localized: "Access", comment: "Settings: the page of what Dot can reach (item 2623)")) {
            Text(String(localized: "What Dot can reach on your Mac and iPhone", comment: "Access: the line under its title"))
                .textRole(.footnote).foregroundStyle(Tone.secondary)
                .padding(.horizontal, Space.xs)
            if case .failed(let failure) = view {
                FailureBanner(failure: failure, macPlace: String(localized: "Settings › Access", comment: "Where on the Mac: the Access page"), retry: { Task { await load() } })
            }
            GroupedSection(header: nil, footer: nil) {
                Button { openApps(phone: false) } label: {
                    row(.plugins, "puzzlepiece", String(localized: "Plugins", comment: "Access row: the plugins Dot reads"),
                        String(localized: "Apps Dot can use", comment: "Access: the line under Plugins"))
                }
                .buttonStyle(RowPressStyle())
                NavigationLink(value: SettingsPage.memory) {
                    row(.memory, "brain", String(localized: "Memory", comment: "Settings row"),
                        String(localized: "What Dot remembers about you", comment: "Access: the line under Memory"))
                }
                .buttonStyle(RowPressStyle())
                NavigationLink(value: SettingsPage.rules) {
                    row(.asks, "hand.raised", String(localized: "How Dot asks", comment: "Access row: the approval mode and free mode"),
                        String(localized: "When Dot asks before acting", comment: "Access: the line under How Dot asks"))
                }
                .buttonStyle(RowPressStyle())
            }
            GroupedSection(header: nil, footer: nil) {
                Button { note = .mail } label: {
                    row(.mail, "envelope", String(localized: "Mail", comment: "Access row: the mail accounts signed in on the Mac"),
                        String(localized: "Reads and sends your mail, from your Mac", comment: "Access: the line under Mail"))
                }
                .buttonStyle(RowPressStyle())
                phoneRow(.calendars, "calendar", String(localized: "Calendar", comment: "Access row: the iPhone's calendars"),
                         String(localized: "On your iPhone: sees your events", comment: "Access: the line under Calendar"))
                phoneRow(.contacts, "person.crop.circle", String(localized: "Contacts", comment: "Access row: the iPhone's contacts"),
                         String(localized: "On your iPhone: looks people up when a task needs them", comment: "Access: the line under Contacts"))
                NavigationLink(value: SettingsPage.vault) {
                    row(.passwords, "key", String(localized: "Passwords", comment: "Access row: the logins of Dot's vault"),
                        String(localized: "Logins Dot can fill in", comment: "Access: the line under Passwords"))
                }
                .buttonStyle(RowPressStyle())
            }
            GroupedSection(header: nil, footer: nil) {
                NavigationLink(value: SettingsPage.mac) {
                    row(.devices, "iphone", String(localized: "Devices", comment: "Access row: the phones paired with Dot"),
                        String(localized: "Phones paired with Dot", comment: "Access: the line under Devices"))
                }
                .buttonStyle(RowPressStyle())
                NavigationLink(value: SettingsPage.browser) {
                    row(.browser, "globe", String(localized: "Browser", comment: "Access row: the Chrome Dot works in"),
                        String(localized: "Where Dot browses the web", comment: "Access: the line under Browser"))
                }
                .buttonStyle(RowPressStyle())
                phoneRow(.location, "location", String(localized: "Location", comment: "Access row: the iPhone's location"),
                         String(localized: "On your iPhone, while Dot Next is open", comment: "Access: the line under Location"))
            }
        }
        .task { await load() }
        .sheet(isPresented: $showsApps) { ConnectAppsSheet(opensDetail: nil, opensPhoneApps: showsPhoneApps) }
        .task { await model.tellAccess() }
        .onChange(of: scenePhase) { if scenePhase == .active { live = AccessPermissions.now() } }
        .alert(note?.title ?? "", isPresented: Binding(get: { note != nil }, set: { if !$0 { note = nil } }), presenting: note) { shown in
            if shown == .mail {
                Button(String(localized: "Connect apps", comment: "Home: opens the sheet that connects apps")) { openApps(phone: false) }
            }
            Button(String(localized: "OK", comment: "Access: closes a note"), role: .cancel) {}
        } message: { shown in
            Text(shown.message(mailAccounts: mailAccounts))
        }
    }

    private func openApps(phone: Bool) {
        showsPhoneApps = phone
        showsApps = true
    }

    private var mailAccounts: Int { view.value?.row(.mail)?.count ?? 0 }

    private func load() async {
        live = AccessPermissions.now()
        view = await model.read { api throws(DaemonRequestError) in try await api.access() }
    }

    /// A row the Mac says where it stands: "…" until it answered, and while it cannot.
    private func row(_ id: AccessRowId, _ symbol: String, _ title: String, _ line: String) -> some View {
        let state: AccessRow? = view.value?.row(id)
        let words: String = state.map { accessWords($0.state, count: $0.count, mode: $0.mode) } ?? "…"
        let toCheck: Int = id == .memory ? (view.value?.toCheck ?? 0) : 0
        let shown: String = toCheck == 0 ? words : String(localized: "\(words) · \(toCheck) to check", comment: "Access: Memory's state and the notes about the owner to check (item 2297)")
        return AccessRowView(systemImage: symbol, title: title, line: line, state: shown, step: state?.state.isStep == true)
    }

    private func phoneRow(_ thing: AccessPermissions.Thing, _ symbol: String, _ title: String, _ line: String) -> some View {
        PhoneAppRow(thing: thing, symbol: symbol, title: title, line: line, live: live) { openApps(phone: true) }
    }

}

/// The iPhone's permission controls share the catalogue with the Mac's apps. iOS still owns each permission.
struct PhoneAppAccess: View {
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.scenePhase) private var scenePhase: ScenePhase
    @State private var live: AccessReport = AccessPermissions.now()
    @State private var note: AccessNote?

    var body: some View {
        GroupedSection(header: String(localized: "iPhone apps", comment: "Connect apps: permissions the iPhone manages"), footer: nil) {
            phoneRow(.calendars, "calendar", String(localized: "Calendar", comment: "Access row: the iPhone's calendars"),
                     String(localized: "On your iPhone: sees your events", comment: "Access: the line under Calendar"))
            phoneRow(.contacts, "person.crop.circle", String(localized: "Contacts", comment: "Access row: the iPhone's contacts"),
                     String(localized: "On your iPhone: looks people up when a task needs them", comment: "Access: the line under Contacts"))
            phoneRow(.location, "location", String(localized: "Location", comment: "Access row: the iPhone's location"),
                     String(localized: "On your iPhone, while Dot Next is open", comment: "Access: the line under Location"))
        }
        .onChange(of: scenePhase) { if scenePhase == .active { live = AccessPermissions.now() } }
        .alert(note?.title ?? "", isPresented: Binding(get: { note != nil }, set: { if !$0 { note = nil } }), presenting: note) { shown in
            if shown.opensSettings {
                Button(String(localized: "Open iPhone Settings", comment: "Access: opens Dot Next's page of iOS Settings")) { AccessPermissions.openSettings() }
            }
            Button(String(localized: "OK", comment: "Access: closes a note"), role: .cancel) {}
        } message: { shown in
            Text(shown.message(mailAccounts: 0))
        }
    }

    private func phoneRow(_ thing: AccessPermissions.Thing, _ symbol: String, _ title: String, _ line: String) -> some View {
        PhoneAppRow(thing: thing, symbol: symbol, title: title, line: line, live: live) {
            Task { await tapped(thing, phonePermission(thing, live: live)) }
        }
    }

    private func tapped(_ thing: AccessPermissions.Thing, _ permission: PhonePermission) async {
        switch permission {
        case .notAsked:
            _ = await AccessPermissions.ask(thing)
            live = AccessPermissions.now()
            await model.tellAccess()
        case .denied:
            AccessPermissions.openSettings()
        case .restricted:
            note = .restricted
        case .allowed, .writeOnly, .limited, .approximate:
            note = .given(thing, permission)
        }
    }
}

private func phonePermission(_ thing: AccessPermissions.Thing, live: AccessReport) -> PhonePermission {
    switch thing {
    case .calendars: live.calendars
    case .contacts: live.contacts
    case .location: live.location
    }
}

private struct PhoneAppRow: View {
    let thing: AccessPermissions.Thing
    let symbol: String
    let title: String
    let line: String
    let live: AccessReport
    let open: () -> Void

    var body: some View {
        let permission = phonePermission(thing, live: live)
        let state: AccessState = AccessState.of(permission, given: thing == .location ? .whileOpen : .connected)
        return Button(action: open) {
            AccessRowView(systemImage: symbol, title: title, line: line, state: accessWords(state, count: nil, mode: nil), step: state.isStep)
        }
        .buttonStyle(RowPressStyle())
        .accessibilityIdentifier("access.\(String(describing: thing))")
    }
}

/// A row of Access, read as the iOS Settings list the owner pointed to: the title and the state on one line, the state at
/// the right, and the line under them cut to one line with an ellipsis, as the web cuts it. When the title and the state
/// do not fit side by side (a long Turkish state, a large text size), the state goes under the title instead, so neither
/// is ever cut; at the accessibility sizes the line under them may take two lines. A step the owner can take is in the
/// action's ink, a state in the secondary one. VoiceOver reads one sentence, the whole line in it.
struct AccessRowView: View {
    let systemImage: String
    let title: String
    let line: String
    let state: String
    let step: Bool
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    /// One width for every row's symbol, as wide as the widest (the puzzle piece) and scaled as the symbols' body font
    /// is, so the titles of the page stand in one column at every text size.
    @ScaledMetric(relativeTo: .body) private var symbolSlot: CGFloat = 28

    var body: some View {
        HStack(spacing: Space.s) {
            Symbol(name: systemImage, context: .row)
                .foregroundStyle(Tone.text)
                .frame(width: symbolSlot)
            VStack(alignment: .leading, spacing: Space.xxs) {
                ViewThatFits(in: .horizontal) {
                    HStack(alignment: .firstTextBaseline, spacing: 0) {
                        titleText.lineLimit(1)
                        Spacer(minLength: Space.s)
                        stateText.lineLimit(1)
                    }
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        titleText.fixedSize(horizontal: false, vertical: true)
                        stateText.fixedSize(horizontal: false, vertical: true)
                    }
                }
                Text(line).textRole(.footnote).foregroundStyle(Tone.secondary)
                    .lineLimit(dynamicTypeSize.isAccessibilitySize ? 2 : 1)
                    .truncationMode(.tail)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Symbol(name: "chevron.right", context: .chevron).foregroundStyle(Tone.glyph)
        }
        .padding(.horizontal, Space.groupedGutter)
        .padding(.vertical, Space.s)
        .frame(minHeight: Metric.rowWithDescription)
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel([title, state, line].joined(separator: ", "))
    }

    private var titleText: some View {
        Text(title).textRole(.body).foregroundStyle(Tone.text)
    }

    private var stateText: some View {
        Text(state).textRole(.footnote).fontWeight(step ? .semibold : .regular).foregroundStyle(step ? Tone.action : Tone.secondary).tabularNumbers()
    }
}

/// The note a tap on a row of Access shows: what Dot does with it and where it is changed.
enum AccessNote: Equatable {
    case mail
    case restricted
    case given(AccessPermissions.Thing, PhonePermission)

    var opensSettings: Bool {
        if case .given = self { return true }
        return false
    }

    var title: String {
        switch self {
        case .mail: String(localized: "Mail", comment: "Access row: the mail accounts signed in on the Mac")
        case .restricted: String(localized: "Not allowed here", comment: "Access state: the iPhone's restrictions forbid it")
        case .given(let thing, _): thingName(thing)
        }
    }

    func message(mailAccounts: Int) -> String {
        switch self {
        case .mail:
            mailAccounts == 0
                ? String(localized: "Mail accounts are signed in on your Mac, in Settings › Connect apps. iPhones let no app read the Mail app.", comment: "Access: the note of Mail with no account")
                : String(localized: "Dot reads and sends mail from the accounts signed in on your Mac. Open Connect apps here to disconnect an account. Add accounts in Settings › Connect apps on your Mac.", comment: "Access: Mail can be disconnected on this phone, but account sign-in is done on the Mac")
        case .restricted:
            String(localized: "This iPhone's restrictions (Screen Time or a profile) keep Dot Next from it. Only whoever set them can change that.", comment: "Access: the note of a restricted permission")
        case .given(let thing, let permission):
            [givenWords(thing, permission), String(localized: "To turn it off or change it, open iPhone Settings › Apps › Dot Next.", comment: "Access: where a given permission is changed")]
                .joined(separator: " ")
        }
    }

    private func givenWords(_ thing: AccessPermissions.Thing, _ permission: PhonePermission) -> String {
        switch (thing, permission) {
        case (.calendars, .writeOnly):
            String(localized: "Dot cannot read your calendars with add-only access: Dot Next needs full access to read your events.", comment: "Access: the calendars given add-only")
        case (.calendars, _):
            String(localized: "Dot reads your calendars when you ask it to or a task needs them.", comment: "Access: the calendars given")
        case (.contacts, .limited):
            String(localized: "Dot looks up only the contacts you chose, while Dot Next is open.", comment: "Access: the contacts given in part")
        case (.contacts, _):
            String(localized: "Dot looks people up in your contacts, while Dot Next is open, when a task needs a number, an email or an address.", comment: "Access: the contacts given")
        case (.location, .approximate):
            String(localized: "Dot sees roughly where this iPhone is, only while Dot Next is open.", comment: "Access: the location given approximate")
        case (.location, _):
            String(localized: "Dot sees where this iPhone is, only while Dot Next is open.", comment: "Access: the location given")
        }
    }
}

/// The name of one of the iPhone's things, as its row on Access says it.
func thingName(_ thing: AccessPermissions.Thing) -> String {
    switch thing {
    case .calendars: String(localized: "Calendar", comment: "Access row: the iPhone's calendars")
    case .contacts: String(localized: "Contacts", comment: "Access row: the iPhone's contacts")
    case .location: String(localized: "Location", comment: "Access row: the iPhone's location")
    }
}

/// A row's state in words (roadmap item 2623's catalogue): the web's `access.js` says the same.
func accessWords(_ state: AccessState, count: Int?, mode: String?) -> String {
    let n: Int = count ?? 0
    switch state {
    case .added: return String(localized: "\(n) added", comment: "Access state: how many plugins or phones")
    case .none: return String(localized: "None yet", comment: "Access state: nothing of it yet")
    case .notes: return String(localized: "\(n) notes", comment: "Access state: how many notes Dot keeps")
    case .mode: return mode.flatMap { ApprovalChoice(rawValue: $0)?.title } ?? "—"
    case .freeMode: return String(localized: "Free mode", comment: "Access state: free mode is on, no task asks anything but a payment")
    case .accounts: return String(localized: "\(n) accounts", comment: "Access state: how many mail accounts are signed in")
    case .onMac: return String(localized: "Set up on your Mac", comment: "Access step: mail accounts are signed in on the Mac")
    case .connected: return String(localized: "Connected", comment: "Access state: iOS lets Dot Next reach it")
    case .whileOpen: return String(localized: "While open", comment: "Access state: the location, while Dot Next is open")
    case .writeOnly: return String(localized: "Add only", comment: "Access state: the calendars, add-only access")
    case .approximate: return String(localized: "Approximate", comment: "Access state: the location, reduced accuracy")
    case .limited: return String(localized: "Limited access", comment: "Access state: the contacts the owner picked")
    case .connect: return String(localized: "Connect", comment: "Access step: asks iOS's permission question")
    case .offInSettings: return String(localized: "Off in iPhone Settings", comment: "Access step: the owner refused it; it is given back in iOS Settings")
    case .restricted: return String(localized: "Not allowed here", comment: "Access state: the iPhone's restrictions forbid it")
    case .unknown: return String(localized: "Open Dot Next to check", comment: "Access step: the iPhone has not told the Mac lately")
    case .noPhone: return String(localized: "No iPhone paired", comment: "Access step: no phone is paired with Dot")
    case .items: return String(localized: "\(n) items", comment: "Access state: how many logins the vault holds")
    case .ownChrome: return String(localized: "Dot's own Chrome", comment: "Access state: Dot works in a Chrome of its own")
    case .yourChrome: return String(localized: "Your Chrome", comment: "Access state: Dot works in the owner's own Chrome")
    case .browserOff: return String(localized: "Off", comment: "Access state: Dot's browser is switched off")
    case .other: return "—"
    }
}
