import AuthenticationServices
import DotEngine
import DotLook
import SwiftUI
import UIKit

/// Connect apps (item 1862, PLAN §27, the owner's grok-connect-apps.png in Dot's words): every service of the Mac's
/// Connectors catalogue in one sheet. ✕, the title and an "N connected" pill that lists the connected ones alone; the
/// catalogue's sections as chips (All first); Featured (the web's Popular, at most eight), then each section; a row per
/// service with its logo, name, one line and its pill (Connect, Start setup, How to set up on the Mac, Connecting,
/// Needs setup, Connected or Authorize, items 2460, 4136 and 4147); a
/// floating search over apps, skills and plugins. A row opens the service's detail. Connect takes the daemon's own
/// step: a service the daemon lets a phone add is added here, with its key or the owner's OAuth client typed in the
/// key sheet when it takes one (item 4010), and signed in to in the system's sign-in sheet when it signs in, whose
/// code comes back to the daemon, which keeps the sign-in (item 2459); one whose sign-in ran out is authorized again
/// the same way; a Mac application's step is started from here (Start setup) and answered on the Mac; a service that
/// runs on the Mac, moves money or signs in there alone, an official sign-in and 1Password's token are taken on the Mac
/// (item 678), so the pill says How to set up on the Mac and the detail gives the steps to copy. When Google says the
/// owner's client lacks the address the sign-in comes back to, the service's detail shows what to add in place of
/// Google's page, and keeps it one tap away otherwise (item 4135). "For you" is not shown: the daemon gives no
/// suggestion for services.
struct ConnectAppsSheet: View {
    /// The service whose detail opens at once (screenshot fixtures); `nil` opens the list.
    let opensDetail: String?
    var opensPhoneApps: Bool = false
    /// The service whose key sheet opens at once (screenshot fixtures).
    var opensKey: String? = nil
    /// The draft Try on a skill puts its example in (item 2865): the new chat's, or the one of the chat the sheet opened from.
    var draftKey: String = AppModel.newChatDraft
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @Environment(\.webAuthenticationSession) private var webAuthenticationSession: WebAuthenticationSession
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @State private var sources: Loadable<ConnectSources> = .loading
    @State private var reads = PageReads()
    /// The plugins installed on the Mac, which the search lists too (item 2460); empty until read.
    @State private var plugins: [GalleryPlugin] = []
    @State private var hasPhoneSection: Bool = false
    /// The services whose sign-in this phone is starting or showing now (item 2459).
    @State private var signingIn: Set<String> = []
    /// The sign-in page of a service whose sheet was closed before it came back, to open it again while Dot waits.
    @State private var signInLinks: [String: URL] = [:]
    @State private var refreshProblem: SettingsFailure?
    @State private var section: String?
    @State private var onlyConnected: Bool = false
    @State private var query: String = ""
    @State private var shown: ConnectApp?
    /// The service whose key sheet a row's Connect opened (item 4010).
    @State private var keying: ConnectApp?
    @State private var openedKey: Bool = false
    /// The services whose step the owner started here and finishes on the Mac.
    @State private var finishing: Set<String> = []
    @State private var stepProblem: SettingsFailure?
    @State private var switchingBuiltin: Bool = false
    @State private var builtinProblem: SettingsFailure?
    @State private var showsAddByAddress: Bool = false
    @FocusState private var searching: Bool

    var body: some View {
        NavigationStack {
            content
                .background(Tone.sheet)
                .navigationTitle(String(localized: "Connect apps", comment: "Title of the Connect apps sheet"))
                .navigationBarTitleDisplayMode(.inline)
                .sheet(isPresented: $showsAddByAddress) {
                    AddByAddressSheet { started in await addedByAddress(started) }
                }
                .sheet(item: $keying) { app in
                    if let service = listed(app) {
                        ConnectKeySheet(name: app.name, service: service) { started in await addedWithKey(app, started) }
                    }
                }
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button(role: .close) { dismiss() } label: { AppLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), systemImage: "xmark", textStyle: .body) }
                    }
                    // The connected pill leaves the inline title little room; the title wraps rather than being cut.
                    ToolbarItem(placement: .principal) {
                        Text(String(localized: "Connect apps", comment: "Title of the Connect apps sheet"))
                            .textRole(.headline).foregroundStyle(Tone.text)
                            .multilineTextAlignment(.center)
                            .lineLimit(2)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityAddTraits(.isHeader)
                    }
                    if let apps = sources.value.map(directory) {
                        ToolbarItem(placement: .primaryAction) { connectedPill(apps.filter(\.isConnected).count) }
                    }
                }
                .navigationDestination(for: SettingsPage.self) { page in
                    SettingsDestination(page: page, start: SettingsStart(path: [], query: "", editsFirstSchedule: false, connectApps: .closed))
                }
        }
        .environment(\.clearNestedPushes, false)
        .presentationDragIndicator(.visible)
        .presentationBackground(Tone.sheet)
        .tint(Tone.text)
        .task { await load() }
        // The timer runs only while something waits on the Mac: an idle sheet wakes nothing.
        .task(id: waitsOnTheMac) { if waitsOnTheMac { await keepReading() } }
        .sheet(item: $shown) { app in
            ConnectAppDetail(
                app: current(app), finishing: finishing.contains(app.id), signingIn: signingIn.contains(app.id),
                signInLink: waitingOnGoogle(app)?.link.flatMap { URL(string: $0) } ?? signInLinks[app.id],
                google: waitingOnGoogle(app)?.googleReturn, problem: stepProblem,
                service: listed(app), failure: failure(app), customAddress: customAddress(app),
                continueSignIn: { link in await openSignIn(current(app), link: link) },
                connect: { action in await connect(current(app), action) },
                addedWithKey: { started in await addedWithKey(current(app), started) },
                disconnect: { await disconnect(current(app)) },
                setReadOnly: { found, on in await setReadOnly(found, on) },
                pickedServer: pickedServer(app), reload: { await load() })
        }
    }

    // MARK: States

    @ViewBuilder private var content: some View {
        switch sources {
        case .loading:
            if opensPhoneApps {
                ScrollView { PhoneAppAccess().padding(Space.gutter) }
            } else {
                LoadingState(message: String(localized: "Reading your Mac…", comment: "Settings: a page waits for its first read"))
            }
        case .failed(let failure):
            ScrollView {
                if failure == .unreachable {
                    EmptyState(
                        title: String(localized: "Can't reach your Mac", comment: "Connect apps: no answer from the Mac and nothing to show"),
                        systemImage: "wifi.slash",
                        detail: String(localized: "The apps Dot works with are listed on your Mac. Check the connection and try again.", comment: "Connect apps: the offline state's line"),
                        actionTitle: String(localized: "Try again", comment: "Settings: repeats a read or write that failed")
                    ) { Task { await load() } }
                } else {
                    FailureBanner(failure: failure, retry: { Task { await load() } }).padding(Space.gutter)
                }
                PhoneAppAccess().padding(.horizontal, Space.gutter)
            }
        case .loaded(let loaded):
            list(directory(loaded), servers: loaded.servers.servers, waiting: loaded.servers.waiting)
        }
    }

    private var builtinHeader: String { String(localized: "Built in", comment: "Connect apps: section header for capabilities included with Dot") }
    private var builtinTitle: String { String(localized: "Web research", comment: "Connect apps: switch for the built-in web research connection") }

    private func list(_ apps: [ConnectApp], servers: [McpServerView], waiting: [McpWaitingView]) -> some View {
        let words: String = query.trimmingCharacters(in: .whitespaces)
        let skills: [PaletteSkill] = filterSkills(model.palette?.skills ?? [], query: words)
        let found: [GalleryPlugin] = filterPlugins(plugins, query: words)
        let builtin: BuiltinServerSwitch? = builtinWebResearchSwitch(servers)
        return ScrollView {
            LazyVStack(alignment: .leading, spacing: 0, pinnedViews: []) {
                Button { showsAddByAddress = true } label: {
                    ListRow(systemImage: "plus",
                            title: String(localized: "Add an app by address", comment: "Connect apps: opens the form for adding a custom connection by its address"),
                            description: String(localized: "Use a connection address", comment: "Connect apps: a custom app starts with its connection address"),
                            accessory: .chevron)
                }
                .buttonStyle(RowPressStyle())
                .accessibilityIdentifier("connect.addByAddress")
                .background(Tone.card, in: rounded(Radius.section))
                .padding(.horizontal, Space.gutter)
                .padding(.bottom, Space.xs)
                if words.isEmpty {
                    WaitingPluginServers(servers: waiting) { await load() }
                        .padding(.horizontal, Space.gutter).padding(.vertical, Space.xs)
                }
                chips(connectSections(apps))
                if let refreshProblem {
                    FailureBanner(failure: refreshProblem, retry: { Task { await load() } })
                        .padding(.horizontal, Space.gutter).padding(.bottom, Space.xs)
                }
                if words.isEmpty && !onlyConnected && (section == nil || section == phoneAppsSection) {
                    PhoneAppAccess().padding(.horizontal, Space.gutter).padding(.top, Space.xs)
                }
                if !words.isEmpty || onlyConnected || (section != nil && section != phoneAppsSection) {
                    let filteredBuiltin: BuiltinServerSwitch? =
                        matchesBuiltinWebResearch(builtin, section: section, onlyConnected: onlyConnected, query: words, extraWords: [builtinHeader, builtinTitle])
                        ? builtin : nil
                    filtered(
                        filterConnectApps(apps, section: section, onlyConnected: onlyConnected, query: words),
                        skills: skills, plugins: found, builtin: filteredBuiltin, words: words)
                } else if section != phoneAppsSection {
                    NavigationLink(value: SettingsPage.plugins) {
                        ListRow(systemImage: "puzzlepiece", title: String(localized: "Manage plugins", comment: "Connect apps: opens plugin management"),
                                description: nil, accessory: .chevron)
                    }
                    .buttonStyle(RowPressStyle())
                    .accessibilityIdentifier("connect.managePlugins")
                    .background(Tone.card, in: rounded(Radius.section))
                    .padding(.horizontal, Space.gutter)
                    .padding(.top, Space.groupedGutter)
                    whole(apps, builtin: builtin)
                    mcpCatalogues(servers)
                }
            }
            .padding(.bottom, 64)
            .readableColumn()
        }
        .scrollDismissesKeyboard(.interactively)
        .pullsToRefresh { await load() }
        .safeAreaInset(edge: .bottom) { searchCapsule.modifier(FloatingFootGround(ground: Tone.sheet)) }
    }

    @ViewBuilder private func builtinSection(_ builtin: BuiltinServerSwitch) -> some View {
        VStack(alignment: .leading, spacing: Space.s) {
            if let builtinProblem {
                FailureBanner(failure: builtinProblem, retry: nil)
            }
            GroupedSection(
                header: builtinHeader,
                footer: String(
                    localized: "Turning this off stops built-in web research now, removes its page-reading and site-crawling actions from new tasks, and skips it in web search.",
                    comment: "Connect apps: what turning off built-in web research does"
                )
            ) {
                ToggleRow(
                    systemImage: "globe",
                    title: builtinTitle,
                    description: builtin.error ?? String(
                        localized: "Comes with Dot: searches the web, reads pages and maps sites.",
                        comment: "Connect apps: what built-in web research does"
                    ),
                    isOn: Binding(
                        get: { builtin.isOn },
                        set: { on in Task { await switchBuiltin(builtin, on) } }), footnote: nil
                )
                .disabled(switchingBuiltin || builtin.isBusy)
                .accessibilityIdentifier("connect.webResearch")
            }
        }
        .padding(.horizontal, Space.gutter)
        .padding(.vertical, Space.xs)
    }

    @ViewBuilder private func mcpCatalogues(_ servers: [McpServerView]) -> some View {
        let ready = servers.filter { $0.state == "ready" && $0.resources != nil && $0.prompts != nil }
        if !ready.isEmpty {
            GroupedSection(header: String(localized: "What connected services offer", comment: "Connect apps: resource and prompt catalogs"), footer: nil) {
                ForEach(ready, id: \.name) { server in
                    let resources = server.resources ?? []
                    let prompts = server.prompts ?? []
                    DisclosureGroup(server.name) {
                        HStack(spacing: Space.xs) {
                            Text(String(localized: "Files and data (\(resources.count))", comment: "MCP server resource count")).fontWeight(.medium)
                            ExperimentalBadge()
                        }
                        ForEach(resources, id: \.uri) { resource in Text(resource.name) }
                        Text(String(localized: "Prompts (\(prompts.count))", comment: "MCP server prompt count")).fontWeight(.medium)
                        ForEach(prompts, id: \.name) { prompt in Text(prompt.name) }
                    }
                    .padding(Space.m)
                }
            }
            .padding(.horizontal, Space.gutter)
        }
    }

    /// No chip, no search: Featured, Dot's built-in web research switch, then every section of the catalogue but Featured's.
    @ViewBuilder private func whole(_ apps: [ConnectApp], builtin: BuiltinServerSwitch?) -> some View {
        let featured: [ConnectApp] = Array(apps.filter { $0.section == featuredSection }.prefix(featuredLimit))
        if apps.isEmpty && builtin == nil {
            EmptyState(
                title: String(localized: "No apps listed", comment: "Connect apps: the Mac lists no service"),
                systemImage: "square.grid.2x2",
                detail: String(localized: "Your Mac's Dot lists no app to connect. Update Dot on the Mac.", comment: "Connect apps: the empty state's line"),
                actionTitle: nil
            ) {}
            .padding(.top, 24)
        }
        if !featured.isEmpty {
            group(featuredSection, apps: featured)
        }
        if let builtin {
            builtinSection(builtin)
        }
        ForEach(connectSections(apps).filter { $0 != featuredSection }, id: \.self) { one in
            group(one, apps: apps.filter { $0.section == one })
        }
    }

    @ViewBuilder private func filtered(_ apps: [ConnectApp], skills: [PaletteSkill], plugins: [GalleryPlugin], builtin: BuiltinServerSwitch?, words: String) -> some View {
        if apps.isEmpty && skills.isEmpty && plugins.isEmpty && builtin == nil {
            if words.isEmpty && onlyConnected {
                EmptyState(
                    title: String(localized: "Nothing connected yet", comment: "Connect apps: no service is connected"),
                    systemImage: "powerplug",
                    detail: String(localized: "Connect an app and Dot can use it in its tasks.", comment: "Connect apps: the empty state of the connected list"),
                    actionTitle: String(localized: "Show all apps", comment: "Connect apps: leaves the connected list")
                ) { onlyConnected = false }
                .padding(.top, 24)
            } else {
                EmptyState(
                    title: words.isEmpty
                        ? String(localized: "No apps here", comment: "Connect apps: a chip lists nothing")
                        : String(localized: "No results for “\(words)”", comment: "Search: nothing matches the words; the argument is what was searched"),
                    systemImage: "magnifyingglass",
                    detail: String(localized: "Try another word or another section.", comment: "Connect apps: the search empty state's line"),
                    actionTitle: String(localized: "Clear search", comment: "Connect apps: clears the search and the filters")
                ) {
                    query = ""
                    section = nil
                    onlyConnected = false
                }
                .padding(.top, 24)
            }
        } else {
            if !apps.isEmpty {
                header(
                    words.isEmpty && !onlyConnected
                        ? sectionTitle(section ?? featuredSection)
                        : String(localized: "Apps", comment: "Connect apps: the header of the apps a search or a filter found"),
                    opens: nil)
                ForEach(apps) { app in row(app) }
            }
            if let builtin {
                builtinSection(builtin)
            }
            if !skills.isEmpty {
                header(String(localized: "Skills", comment: "Composer picker header: the skills a run can use"), opens: nil)
                ForEach(skills, id: \.name) { skill in skillRow(skill) }
            }
            if !plugins.isEmpty {
                header(String(localized: "Plugins", comment: "Connect apps: the header of the installed plugins a search found"), opens: nil)
                ForEach(plugins) { plugin in pluginRow(plugin) }
            }
        }
    }

    private func group(_ id: String, apps: [ConnectApp]) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            header(sectionTitle(id), opens: id)
            ForEach(apps) { app in row(app) }
        }
    }

    // MARK: Parts

    private func connectedPill(_ count: Int) -> some View {
        Button {
            onlyConnected.toggle()
            section = nil
        } label: {
            Text(String(localized: "\(count) connected", comment: "Connect apps: the pill that lists the connected services alone; the argument is how many"))
                .textRole(.body).fontWeight(.medium)
                .foregroundStyle(onlyConnected ? Tone.onAction : Tone.text)
                .lineLimit(1)
                // The toolbar would otherwise cut the count at the accessibility sizes ("6 b…").
                .fixedSize(horizontal: true, vertical: false)
                .padding(.horizontal, ConnectMetric.inset)
                .frame(minHeight: 36)
                .background(onlyConnected ? Tone.action : Color.clear, in: Capsule())
                .frame(minHeight: Metric.hit)
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(onlyConnected ? [.isSelected] : [])
        .accessibilityHint(String(localized: "Lists the connected apps alone", comment: "VoiceOver: the hint of the connected pill"))
        .haptic(.selection, trigger: onlyConnected)
    }

    private func chips(_ sections: [String]) -> some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: Space.xs) {
                Chip(title: String(localized: "All", comment: "Connect apps: the chip of every section"), systemImage: nil, isSelected: section == nil && !onlyConnected) {
                    section = nil
                    onlyConnected = false
                }
                ForEach([phoneAppsSection] + sections, id: \.self) { one in
                    Chip(title: sectionTitle(one), systemImage: nil, isSelected: section == one) {
                        section = section == one ? nil : one
                        onlyConnected = false
                    }
                }
            }
            .padding(.horizontal, Space.gutter)
        }
        .accessibilityIdentifier("connect.chips")
        .haptic(.selection, trigger: section)
    }

    private func header(_ title: String, opens: String?) -> some View {
        Group {
            if let opens {
                Button {
                    section = opens
                } label: {
                    HStack(spacing: ConnectMetric.lineGap) {
                        Text(title).textRole(.headline).fontWeight(.regular).foregroundStyle(Tone.text)
                        Symbol(name: "chevron.right", context: .chevron).foregroundStyle(Tone.glyph)
                    }
                    .frame(minHeight: Metric.hit)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(.isHeader)
            } else {
                Text(title).textRole(.headline).fontWeight(.regular).foregroundStyle(Tone.text)
                    .frame(minHeight: Metric.hit)
                    .accessibilityAddTraits(.isHeader)
            }
        }
        .padding(.horizontal, ConnectMetric.inset)
        .padding(.top, ConnectMetric.lineGap)
    }

    private func row(_ app: ConnectApp) -> some View {
        ConnectAppRow(
            app: app, finishing: finishing.contains(app.id) || (app.action == .waiting && waitingOnGoogle(app) == nil),
            needsSetup: needsSetup(app), signingIn: signingIn.contains(app.id),
            open: { shown = app }, connect: { Task { await connect(app, app.action) } })
    }

    private func pluginRow(_ plugin: GalleryPlugin) -> some View {
        HStack(spacing: ConnectMetric.gap) {
            LogoTile(logo: plugin.logo, glyph: nil, name: plugin.name, ground: Tone.card)
            VStack(alignment: .leading, spacing: 2) {
                Text(plugin.name).textRole(.body).foregroundStyle(Tone.text)
                // At the accessibility sizes the line wraps whole: two lines cut the words on a small phone.
                Text(plugin.does).textRole(.footnote).foregroundStyle(Tone.secondary)
                    .lineLimit(dynamicTypeSize.isAccessibilitySize ? nil : 2)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, ConnectMetric.inset)
        .padding(.vertical, ConnectMetric.rowPadding)
        .accessibilityElement(children: .combine)
    }

    private func skillRow(_ skill: PaletteSkill) -> some View {
        HStack(spacing: ConnectMetric.gap) {
            LogoTile(logo: nil, glyph: nil, name: skill.name, ground: Tone.card)
            VStack(alignment: .leading, spacing: 2) {
                Text(sentence(skill.name)).textRole(.body).foregroundStyle(Tone.text)
                Text(skill.description).textRole(.footnote).foregroundStyle(Tone.secondary)
                    .lineLimit(dynamicTypeSize.isAccessibilitySize ? nil : 2)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
            if let example = skillExample(skill) {
                Button(String(localized: "Try", comment: "Skills: puts the skill's example in the new chat's box as a draft, to read, change and send")) { tryExample(example) }
                    .textRole(.footnote).buttonStyle(.bordered)
                    .accessibilityLabel(String(localized: "Try \(sentence(skill.name))", comment: "VoiceOver: Try on a skill; the argument is its name"))
            }
        }
        .padding(.horizontal, ConnectMetric.inset)
        .padding(.vertical, ConnectMetric.rowPadding)
        // A row with Try keeps the button its own VoiceOver element, so it can be pressed; one without reads as one.
        .accessibilityElement(children: skillExample(skill) == nil ? .combine : .contain)
    }

    /// Try (item 2865): the example goes into the draft as it is typed, after the words already there, and the sheet closes
    /// on a box that holds it. Nothing is sent.
    private func tryExample(_ example: String) {
        model.keep(draft: draftWithExample(model.draft(of: draftKey), example: example), of: draftKey)
        dismiss()
    }

    private var searchCapsule: some View {
        HStack(spacing: ConnectMetric.gap) {
            Image(systemName: "magnifyingglass").font(.system(.body, weight: .medium)).foregroundStyle(Tone.glyph)
            TextField(String(localized: "Search apps and skills", comment: "Connect apps: the search field's placeholder"), text: $query)
                .textRole(.body)
                .focused($searching)
                .submitLabel(.search)
                .autocorrectionDisabled()
                .textInputAutocapitalization(.never)
            if !query.isEmpty {
                Button {
                    query = ""
                } label: {
                    Image(systemName: "xmark.circle.fill").foregroundStyle(Tone.glyph).frame(width: Metric.hit, height: Metric.hit)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(String(localized: "Clear search", comment: "Connect apps: clears the search and the filters"))
            }
        }
        .padding(.leading, ConnectMetric.inset)
        .padding(.trailing, query.isEmpty ? ConnectMetric.inset : ConnectMetric.lineGap)
        .frame(minHeight: 50)
        .interactiveGlass(in: Capsule())
        .padding(.horizontal, Space.gutter)
        .padding(.bottom, Space.xs)
    }

    // MARK: Reads and writes

    /// The service `app` as the latest read has it (a step or a Disconnect changes where it stands).
    private func current(_ app: ConnectApp) -> ConnectApp {
        sources.value.flatMap { loaded in directory(loaded).first { $0.id == app.id } } ?? app
    }

    private func customAddress(_ app: ConnectApp) -> String? {
        guard app.section == "other-apps" else { return nil }
        return sources.value?.servers.servers.first { $0.name == app.name && $0.service == nil }?.address
    }

    /// The list's entry of `app`'s connected app, as the Mac describes it to this phone.
    private func listed(_ app: ConnectApp) -> McpServiceView? {
        let ref: String? = app.ways.first { $0.kind == "mcp" }?.ref
        return sources.value?.servers.services.first { $0.id == ref }
    }

    /// Why `app`'s connected app did not connect, when the Mac left it out.
    private func failure(_ app: ConnectApp) -> String? {
        let ref: String? = app.ways.first { $0.kind == "mcp" }?.ref
        return sources.value?.servers.servers.first { $0.service != nil && $0.service == ref && $0.state == "left_out" }?.error
    }

    /// The server of `app` whose sign-in waits on Google's page, with what it needs of the owner's client (item 4135).
    private func waitingOnGoogle(_ app: ConnectApp) -> McpServerView? {
        let ref: String? = app.ways.first { $0.kind == "mcp" }?.ref
        return sources.value?.servers.servers.first { $0.service != nil && $0.service == ref && $0.state == "signing_in" && $0.googleReturn != nil }
    }

    /// Google said the owner's client lacks the address the sign-in comes back to: the row says so, not Connecting.
    private func needsSetup(_ app: ConnectApp) -> Bool {
        app.action == .waiting && waitingOnGoogle(app)?.googleReturn?.refused == true
    }

    /// The server of `app` whose actions the owner may choose (item 3858).
    private func pickedServer(_ app: ConnectApp) -> String? {
        let own: [String] = current(app).removals.compactMap { if case .server(let name) = $0 { name } else { nil } }
        return sources.value?.servers.servers.first { own.contains($0.name) && $0.picksTools == true }?.name
    }

    private func directory(_ sources: ConnectSources) -> [ConnectApp] {
        let custom = sources.servers.servers.filter { $0.service == nil && $0.origin != "builtin" }.map { server in
            let action: ConnectAction = switch server.state {
            case "ready": .connected
            case "trying", "signing_in": .waiting
            default: .nothing
            }
            let canRemove = server.origin == "connected" || server.origin == "elsewhere"
            return ConnectApp(
                id: "server:\(server.name)", name: server.name, section: "other-apps",
                does: String(localized: "Use actions from this app.", comment: "Connect apps: the line under a custom connection"),
                logo: nil, glyph: "puzzlepiece.extension", ways: [], action: action, offer: nil, accounts: [],
                removals: canRemove ? [.server(server.name)] : [], readOnly: nil)
        }
        return connectApps(sources, words: macWords) + custom
    }

    private func load() async {
        let mine: Int = reads.begin()
        if opensPhoneApps && !hasPhoneSection {
            section = phoneAppsSection
            hasPhoneSection = true
        }
        await model.loadPalette()
        // The plugins are what the search lists beside apps and skills; a read that fails leaves them out of it, as the
        // palette's skills are, and the apps are shown all the same.
        if case .loaded(let installed) = await model.read({ api throws(DaemonRequestError) in try await api.installedPlugins() }), reads.accepts(mine) {
            plugins = installed.plugins
        }
        let read: Loadable<ConnectSources> = await model.read { api throws(DaemonRequestError) in try await api.connectSources() }
        guard reads.accepts(mine) else { return }
        switch (read, sources) {
        case (.failed(let failure), .loaded):
            // A refresh that fails keeps what was read and says why above it (STATES-TEMPLATE row 12).
            refreshProblem = failure
        default:
            refreshProblem = nil
            sources = read
        }
        guard reads.accepts(mine) else { return }
        if let opensDetail, shown == nil, let found = sources.value.flatMap({ connectApps($0, words: macWords).first { $0.id == opensDetail } }) { shown = found }
        if let opensKey, !openedKey, let found = sources.value.flatMap({ connectApps($0, words: macWords).first { $0.id == opensKey } }) {
            openedKey = true
            keying = found
        }
    }

    /// Takes `action` for `app`: its own step, or the other one it offers.
    private func connect(_ app: ConnectApp, _ action: ConnectAction) async {
        stepProblem = nil
        switch action {
        case .stepOnMac(let id):
            switch await model.write({ api throws(DaemonRequestError) in try await api.takeConnectionStep(app: id) }) {
            case .success:
                finishing.insert(app.id)
                await load()
            case .failure(let box):
                stepProblem = box.failure
                shown = app
            }
        case .signInHere(let service):
            await signIn(app) { api throws(DaemonRequestError) in try await api.addMcpService(service, secrets: [:]) }
        case .authorizeHere(let server):
            await signIn(app) { api throws(DaemonRequestError) in try await api.connectMcpServerAgain(server) }
        case .keyHere:
            keying = app
        case .onMacOnly, .connected, .waiting, .nothing:
            // A guide starts nothing on the Mac, so nothing is marked and nothing is read again for it (item 4147).
            shown = app
        }
    }

    /// Item 3511: a server added by address is tried as a catalogue service is, sign-in sheet included.
    private func addedByAddress(_ started: McpServerView) async {
        showsAddByAddress = false
        await load()
        if let waiting = await signInPage(started),
           let app = sources.value.flatMap({ directory($0).first { $0.id == "server:\(started.name)" } }) {
            await openSignIn(app, link: waiting.link)
        }
        await load()
    }

    /// Item 4010: the key sheet added `app`'s server, which the daemon tries; its sign-in page opens when it asks.
    private func addedWithKey(_ app: ConnectApp, _ started: McpServerView) async {
        keying = nil
        stepProblem = nil
        finishing.remove(app.id)
        signInLinks[app.id] = nil
        signingIn.insert(app.id)
        defer { signingIn.remove(app.id) }
        await load()
        await openWaitingSignIn(app, started)
        await load()
        showWhyItFailed(app)
    }

    /// A server the Mac could not connect opens the service's page, which says why.
    private func showWhyItFailed(_ app: ConnectApp) {
        if failure(app) != nil { shown = current(app) }
    }

    /// Item 2459: the daemon adds or tries `app`'s server again (`start`); once its server asks for a sign-in, the
    /// authorization server's page opens in the system's sign-in sheet, which comes back to the daemon, which trades
    /// the code and keeps the tokens, and then to the app's own address, which ends the sheet. A server that needs no
    /// sign-in is connected at once.
    private func signIn(_ app: ConnectApp, start: (DaemonAPI) async throws(DaemonRequestError) -> McpServerView) async {
        stepProblem = nil
        // The page of an earlier try is stale once a new one starts.
        signInLinks[app.id] = nil
        signingIn.insert(app.id)
        defer { signingIn.remove(app.id) }
        switch await model.write(start) {
        case .success(let started):
            await openWaitingSignIn(app, started)
            await load()
            showWhyItFailed(app)
        case .failure(let box):
            stepProblem = box.failure
            shown = app
        }
    }

    /// Opens the sign-in page `started` waits on, unless Google said its client lacks the address it comes back to
    /// (item 4135): then the service's detail shows what to add, and its Try again opens the page.
    private func openWaitingSignIn(_ app: ConnectApp, _ started: McpServerView) async {
        guard let waiting = await signInPage(started) else { return }
        guard waiting.server.googleReturn?.refused == true else {
            await openSignIn(app, link: waiting.link)
            return
        }
        signInLinks[app.id] = waiting.link
        await load()
        shown = current(app)
    }

    /// The page `started` waits on, and the server as read with it: in the add's answer, or read again while Dot is still
    /// finding it (the daemon answers after a few seconds whatever it found); `nil` once the server is connected or left
    /// out without one.
    private func signInPage(_ started: McpServerView) async -> (server: McpServerView, link: URL)? {
        var now: McpServerView = started
        for _ in 0..<signInReads {
            if now.state == "signing_in", let word = now.link, let link = URL(string: word) { return (now, link) }
            guard now.state == "trying" else { return nil }
            do {
                try await Task.sleep(for: .seconds(1))
            } catch {
                return nil
            }
            let read: Loadable<McpServersView> = await model.read { api throws(DaemonRequestError) in try await api.mcpServers() }
            guard let found = read.value?.servers.first(where: { $0.name == started.name }) else { return nil }
            now = found
        }
        return nil
    }

    /// Opens `link` in the system's sign-in sheet, which shares Safari's sign-ins; a sheet closed before it came back
    /// keeps the link, so that the detail opens it again while Dot waits for the sign-in.
    private func openSignIn(_ app: ConnectApp, link: URL) async {
        signingIn.insert(app.id)
        defer { signingIn.remove(app.id) }
        do {
            _ = try await webAuthenticationSession.authenticate(
                using: link, callback: .customScheme(signInReturnScheme), preferredBrowserSession: .shared, additionalHeaderFields: [:])
            signInLinks[app.id] = nil
        } catch let error as ASWebAuthenticationSessionError where error.code == .canceledLogin {
            signInLinks[app.id] = link
        } catch {
            signInLinks[app.id] = link
            stepProblem = .other(error.localizedDescription)
            shown = app
        }
        await load()
        // The sheet closed on a page of Google's that may have shown an error: what to add is one tap away (item 4135).
        if signInLinks[app.id] != nil && waitingOnGoogle(app) != nil { shown = current(app) }
    }

    /// Takes away every connection of `app` Dot can take back; the first refusal stops and is shown. A sign-in the
    /// provider did not end comes back with the daemon's words of where to end it (item 1312).
    private func disconnect(_ app: ConnectApp) async -> DisconnectOutcome {
        var notices: [String] = []
        for removal in app.removals {
            let outcome: Result<String?, SettingsFailureBox> = await model.write { api throws(DaemonRequestError) in
                switch removal {
                case .server(let name):
                    _ = try await api.removeMcpServer(name)
                    return nil
                case .vault:
                    _ = try await api.disconnectVault()
                    return nil
                case .account(let provider, let address):
                    let signedOut: SignedOutView = try await api.signOut(provider: provider, address: address)
                    return signedOut.revoked ? nil : signedOut.notice
                }
            }
            switch outcome {
            case .success(let notice):
                if let notice { notices.append(notice) }
            case .failure(let box):
                await load()
                return DisconnectOutcome(failure: box.failure, notices: notices)
            }
        }
        finishing.remove(app.id)
        signInLinks[app.id] = nil
        stepProblem = nil
        await load()
        if app.section == "other-apps", let loaded = sources.value, !directory(loaded).contains(where: { $0.id == app.id }) { shown = nil }
        return DisconnectOutcome(failure: nil, notices: notices)
    }

    /// Switches GitHub's server to its read tools alone, or back (item 2113); the daemon refuses a phone the way back.
    private func setReadOnly(_ found: ReadOnlySwitch, _ on: Bool) async -> SettingsFailure? {
        let outcome: Result<McpServerView, SettingsFailureBox> = await model.write { api throws(DaemonRequestError) in
            try await api.setMcpReadOnly(found.server, on: on)
        }
        await load()
        switch outcome {
        case .success: return nil
        case .failure(let box): return box.failure
        }
    }

    /// Switches Dot's built-in server on or off (`PUT /api/mcp/servers/{name}/switch`, items 583 and 3397).
    private func switchBuiltin(_ builtin: BuiltinServerSwitch, _ on: Bool) async {
        switchingBuiltin = true
        builtinProblem = nil
        defer { switchingBuiltin = false }
        switch await model.write({ api throws(DaemonRequestError) in try await api.setMcpServerSwitch(builtin.server, on: on) }) {
        case .success(let updated):
            if let loaded = sources.value {
                // The switch's answer is the newest word on the list: a read asked before it must not land over it.
                _ = reads.begin()
                sources = .loaded(ConnectSources(
                    plugins: loaded.plugins, connections: loaded.connections, servers: updated,
                    vault: loaded.vault, providers: loaded.providers))
            }
            // The switch's answer says no sign-in address; the read does.
            await load()
        case .failure(let box):
            builtinProblem = box.failure
            await load()
        }
    }

    /// Whether a service waits on the Mac, so the sheet reads again by itself: the daemon says it waits (macOS asks,
    /// Dot tries a server or waits for its sign-in), or the owner started its step here and it is not connected yet,
    /// so that "Finish on your Mac" turns into Connected without a pull to refresh. The web asks again then too.
    private var waitsOnTheMac: Bool {
        guard let loaded = sources.value else { return false }
        let builtinWaiting: Bool = builtinWebResearchSwitch(loaded.servers.servers)?.isBusy == true
        return !signingIn.isEmpty || builtinWaiting || directory(loaded).contains { $0.action == .waiting || (finishing.contains($0.id) && !$0.isConnected) }
    }

    /// Reads again every five seconds while a service waits on the Mac; the task ends with the sheet.
    private func keepReading() async {
        while !Task.isCancelled {
            do {
                try await Task.sleep(for: .seconds(5))
            } catch {
                return
            }
            await load()
        }
    }
}

/// How many times, a second apart, the sheet reads a server Dot is still trying before it gives up looking for its
/// sign-in page (item 2459); the daemon gives up on the sign-in itself after ten minutes.
private let signInReads: Int = 20
private let phoneAppsSection: String = "phone-apps"

/// Adding a connected app by its address from the phone (item 3511): a name and an https address, a challenge from
/// the daemon for that add, and Face ID signing it; the daemon's refusal is shown with its reason. An address no
/// phone can add is said before Face ID, and the sheet stands still until the Mac answered: closing it would not take the
/// add back (item 3695).
private struct AddByAddressSheet: View {
    let added: (McpServerView) async -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var name: String = ""; @State private var address: String = ""
    @State private var busy: Bool = false; @State private var problem: SettingsFailure?
    var body: some View {
        NavigationStack {
            // It scrolls, so the button stays in reach over the keyboard at the largest text.
            ScrollView {
                VStack(alignment: .leading, spacing: Space.groupedGutter) {
                    GroupedSection(header: String(localized: "Name", comment: "Schedule edit: the name"), footer: nil) {
                        TextField(String(localized: "Name, like my-app", comment: "Connect apps: the name of a custom connection"), text: $name)
                            .autocorrectionDisabled().textInputAutocapitalization(.never).textRole(.body).padding(Space.groupedGutter)
                            .disabled(busy).accessibilityIdentifier("connect.addByAddress.name")
                    }
                    GroupedSection(header: String(localized: "Address", comment: "Sign-in: where to go"), footer: nil) {
                        TextField(String(localized: "Address, like https://example.com/mcp", comment: "Connect apps: the address of a custom connection"), text: $address)
                            .keyboardType(.URL).autocorrectionDisabled().textInputAutocapitalization(.never).textRole(.body).padding(Space.groupedGutter)
                            .disabled(busy).accessibilityIdentifier("connect.addByAddress.address")
                    }
                    if appAddress(address) == .wrong {
                        Notice(
                            tone: .info,
                            message: String(
                                localized: "The address has to start with https:// and name a server, like https://example.com/mcp.",
                                comment: "Connect apps: why the typed address of a custom connection cannot be added"),
                            dismiss: nil)
                    }
                    if let problem { FailureBanner(failure: problem, retry: nil) }
                    Button { Task { await add() } } label: {
                        WorkingLabel(
                            title: String(localized: "Add with Face ID", comment: "Connect apps: adds the custom connection after Face ID"),
                            working: busy ? String(localized: "Adding…", comment: "Connect apps: a custom connection is being added") : nil)
                    }
                    .buttonStyle(PrimaryButtonStyle()).accessibilityIdentifier("connect.addByAddress.add")
                    .disabled(busy || name.trimmingCharacters(in: .whitespaces).isEmpty || appAddress(address) != .good)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(Space.gutter)
            }
            .scrollDismissesKeyboard(.interactively)
            .navigationTitle(String(localized: "Add an app by address", comment: "Connect apps: opens the form for adding a custom connection by its address"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(role: .close) { dismiss() } label: { AppLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), systemImage: "xmark", textStyle: .body) }
                        .disabled(busy)
                }
            }
        }
        .presentationDragIndicator(.visible)
        .interactiveDismissDisabled(busy)
    }
    private func add() async {
        busy = true; defer { busy = false }; problem = nil
        AccessibilityNotification.Announcement(String(localized: "Adding…", comment: "Connect apps: a custom connection is being added")).post()
        let wantedName: String = name.trimmingCharacters(in: .whitespaces)
        let wantedAddress: String = address.trimmingCharacters(in: .whitespaces)
        let challenge: McpAddChallenge
        switch await model.write({ api throws(DaemonRequestError) in try await api.mcpAddChallenge(name: wantedName, address: wantedAddress) }) {
        case .success(let issued): challenge = issued
        case .failure(let box): problem = box.failure; return
        }
        let signature: String
        do throws(PaymentFaceError) {
            signature = try PaymentFace.sign(
                Data(challenge.message.utf8),
                reason: String(localized: "Add this connected app.", comment: "Face ID prompt: why adding a connected app asks"))
        } catch {
            problem = .other(String(localized: "Face ID is needed to add it; the passcode is not taken here.", comment: "Connect apps: Face ID failed or is off"))
            return
        }
        switch await model.write({ api throws(DaemonRequestError) in
            try await api.addMcpServer(name: wantedName, address: wantedAddress, challenge: challenge, signature: signature)
        }) {
        case .success(let started): await added(started)
        case .failure(let box): problem = box.failure
        }
    }
}

/// Whether a typed address can be a connected app's: `unfinished` while it may still become one, so nobody is told off
/// for the first letters.
enum AppAddress: Equatable {
    case unfinished, wrong, good
}

/// Reads `typed` as the Mac does before it issues a challenge: an https address with a server in it (pure).
func appAddress(_ typed: String) -> AppAddress {
    let address: String = typed.trimmingCharacters(in: .whitespaces)
    let scheme: String = "https://"
    if scheme.hasPrefix(address) { return .unfinished }
    guard address.hasPrefix(scheme), let host: String = URLComponents(string: address, encodingInvalidCharacters: false)?.host, !host.isEmpty else { return .wrong }
    return .good
}

/// What a Disconnect came to: the refusal that stopped it, and the providers' notices of a grant they kept.
struct DisconnectOutcome: Sendable {
    let failure: SettingsFailure?
    let notices: [String]
}

/// The words of a section of the catalogue (`views/connectors.js` SECTIONS); a section a newer daemon adds is shown by
/// its id.
func sectionTitle(_ id: String) -> String {
    switch id {
    case featuredSection: String(localized: "Featured", comment: "Connect apps: the section of the most used services")
    case "passwords": String(localized: "Password managers", comment: "Connect apps: a section of services")
    case "code": String(localized: "Code", comment: "Connect apps: a section of services")
    case "design": String(localized: "Design", comment: "Connect apps: a section of services")
    case "data": String(localized: "Data", comment: "Connect apps: a section of services")
    case "research": String(localized: "Research", comment: "Connect apps: a section of services")
    case "communication": String(localized: "Communication", comment: "Connect apps: a section of services")
    case "productivity": String(localized: "Productivity", comment: "Connect apps: a section of services")
    case "business": String(localized: "Business", comment: "Connect apps: a section of services")
    case "support": String(localized: "Support", comment: "Connect apps: a section of services")
    case phoneAppsSection: String(localized: "iPhone apps", comment: "Connect apps: permissions the iPhone manages")
    case "other-apps": String(localized: "Other connected apps", comment: "Connect apps: connections outside the catalogue")
    case "mac": String(localized: "This Mac", comment: "Settings row: the paired Mac")
    default: id.capitalized
    }
}

// The services listed as unproven in docs/maturity.md, also marked in the web's experimental.js.
private let experimentalConnectors: Set<String> = [
]

/// One service: its logo, name and one line, and its pill.
private struct ConnectAppRow: View {
    let app: ConnectApp
    /// The owner started its step here, or Dot waits on the Mac: the line says to finish there.
    let finishing: Bool
    /// Its sign-in cannot go on until the owner adds to the Google client; the pill opens what to add (item 4147).
    let needsSetup: Bool
    /// This phone is starting or showing its sign-in (item 2459).
    let signingIn: Bool
    let open: () -> Void
    let connect: () -> Void
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    /// The logo tile's width, as `LogoTile` grows it: a pill under the words starts where they do.
    @ScaledMetric(relativeTo: .body) private var tile: CGFloat = 44

    var body: some View {
        // At the accessibility sizes, and under the long words of a service of the Mac alone, the pill stands under the
        // words, so neither the name nor the line is cut.
        Group {
            if dynamicTypeSize.isAccessibilitySize {
                VStack(alignment: .leading, spacing: ConnectMetric.gap) {
                    opener
                    pill
                }
            } else if app.action == .onMacOnly && !signingIn {
                VStack(alignment: .leading, spacing: ConnectMetric.lineGap) {
                    opener
                    pill.padding(.leading, min(tile, 64) + ConnectMetric.gap)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            } else {
                HStack(spacing: ConnectMetric.gap) {
                    opener
                    pill
                }
            }
        }
        .padding(.horizontal, ConnectMetric.inset)
        .padding(.vertical, ConnectMetric.rowPadding)
    }

    private var opener: some View {
        Button(action: open) {
            // At the accessibility sizes the tile stands by the name, as Apple's own lists set an icon on the first line.
            HStack(alignment: dynamicTypeSize.isAccessibilitySize ? .top : .center, spacing: ConnectMetric.gap) {
                LogoTile(logo: app.logo, glyph: app.glyph, name: app.name, ground: Tone.card)
                VStack(alignment: .leading, spacing: ConnectMetric.lineGap) {
                    Text(app.name).textRole(.body).foregroundStyle(Tone.text).lineLimit(dynamicTypeSize.isAccessibilitySize ? nil : 1)
                    if experimentalConnectors.contains(app.id) { ExperimentalBadge() }
                    Text(line).textRole(.footnote).foregroundStyle(waitsForTheMac ? Tone.warn : Tone.secondary)
                        .lineLimit(dynamicTypeSize.isAccessibilitySize ? nil : 2)
                        // A nil line limit still truncated on a small phone at AX3 ("etkinliklerini g…").
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(RowPressStyle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(([app.name] + (experimentalConnectors.contains(app.id) ? [ExperimentalBadge.label] : []) + [line]).joined(separator: ", "))
        .accessibilityHint(String(localized: "Shows what it can do", comment: "VoiceOver: a Connect apps row opens the service's detail"))
    }

    /// Something was started that the owner answers on the Mac; reading how to set a service up there starts nothing.
    private var waitsForTheMac: Bool { finishing && !app.isConnected && app.action != .onMacOnly }

    private var line: String {
        waitsForTheMac && !signingIn ? String(localized: "Finish on your Mac", comment: "Connect apps: the step of this service is answered on the Mac") : app.does
    }

    @ViewBuilder private var pill: some View {
        if signingIn {
            ConnectPill(title: connectingWord, style: .working, action: open)
        } else {
            switch app.action {
            case .connected:
                ConnectPill(title: String(localized: "Connected", comment: "Connect apps: the pill of a connected service"), style: .quiet, action: open)
            case .waiting:
                if needsSetup {
                    ConnectPill(title: needsSetupWord, style: .ink, action: open)
                } else {
                    ConnectPill(title: connectingWord, style: .working, action: open)
                }
            case .authorizeHere:
                ConnectPill(title: authorizeWord, style: .accent, action: connect)
            case .signInHere, .keyHere:
                ConnectPill(title: String(localized: "Connect", comment: "Connect apps: the pill that starts connecting a service"), style: .ink, action: connect)
            case .stepOnMac:
                ConnectPill(title: startSetupWord, style: .ink, action: connect)
            case .onMacOnly:
                MacStepsPill(action: connect)
            case .nothing:
                EmptyView()
            }
        }
    }
}

/// The sheet's measures, on the design bar's 4 pt scale: one inset on both sides, one gap between a row's parts.
private enum ConnectMetric {
    static let inset: CGFloat = 16
    static let gap: CGFloat = 12
    static let rowPadding: CGFloat = 12
    static let lineGap: CGFloat = 4
    /// The pill's visible height inside its 44 pt target.
    static let pill: CGFloat = 32
}

/// The word of a service Dot is connecting: its server is tried or waits for a sign-in, or macOS asks on the Mac.
private var connectingWord: String { String(localized: "Connecting", comment: "Connect apps: the pill of a service Dot is connecting or macOS asks about") }
/// The word of a service whose sign-in ran out and is signed in to again (item 2460).
private var authorizeWord: String { String(localized: "Authorize", comment: "Connect apps: the pill of a service whose sign-in ran out; signs in to it again") }

/// The words of a service whose sign-in waits on something the owner has to add first (item 4147).
private var needsSetupWord: String { String(localized: "Needs setup", comment: "Connect apps: the pill and notice of a service whose sign-in waits until the owner adds its return address to their Google client") }

/// The word of a step this phone starts and the Mac finishes (item 4136).
private var startSetupWord: String { String(localized: "Start setup", comment: "Connect apps: the pill and button of a step the phone starts and the Mac finishes") }
/// The words of a service only the Mac can set up (item 4136): its pill, and the heading of its steps.
private var macStepsWord: String { String(localized: "How to set up on the Mac", comment: "Connect apps: the pill and heading of a service only the Mac can set up") }

/// The pill of a service only the Mac sets up: a `ConnectPill`'s look, whose longer words wrap instead of being cut.
private struct MacStepsPill: View {
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(macStepsWord).textRole(.footnote).fontWeight(.medium)
                .foregroundStyle(Tone.text)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, ConnectMetric.inset)
                .padding(.vertical, ConnectMetric.lineGap)
                .frame(minHeight: ConnectMetric.pill)
                .background(Tone.nested, in: Capsule())
                .frame(minHeight: Metric.hit)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}

/// How a row's pill looks (the chat's action cards wear it too, item 2942): Connect in ink, Authorize in the accent, Connected quiet, Connecting quiet with a spinner.
enum PillStyle {
    case ink
    case accent
    case quiet
    case working
}

/// The trailing pill of a row.
struct ConnectPill: View {
    let title: String
    let style: PillStyle
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: ConnectMetric.lineGap) {
                if style == .working { ProgressView().controlSize(.mini) }
                Text(title).textRole(.footnote).fontWeight(.medium)
            }
            .foregroundStyle(ink)
            .padding(.horizontal, ConnectMetric.inset)
            .frame(minHeight: ConnectMetric.pill)
            .background(style == .accent ? Tone.action : Tone.nested, in: Capsule())
            .frame(minHeight: Metric.hit)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .fixedSize()
    }

    private var ink: Color {
        switch style {
        case .ink: Tone.text
        case .accent: Tone.onAction
        case .quiet, .working: Tone.tertiary
        }
    }
}

/// A service's mark on its tile: the web's logo in the theme's ink, else its glyph, else its initial.
struct LogoTile: View {
    let logo: String?
    let glyph: String?
    let name: String
    /// One step above what the tile stands on: `card` on a page, `nested` in a card.
    let ground: Color
    @ScaledMetric(relativeTo: .body) private var scaled: CGFloat = 44
    /// Grows with the text up to 64 pt, so the words keep the row's width at the accessibility sizes.
    private var size: CGFloat { min(scaled, 64) }

    var body: some View {
        mark
            .foregroundStyle(Tone.text)
            .frame(width: size, height: size)
            .background(ground, in: rounded(Radius.inner))
            .accessibilityHidden(true)
    }

    @ViewBuilder private var mark: some View {
        if let asset = logoAsset(logo) {
            Image(asset).renderingMode(.template).resizable().scaledToFit().frame(width: size * 0.58, height: size * 0.58)
        } else if let symbol = glyphSymbol(glyph) {
            AppGlyph(name: symbol, size: size * 0.42, font: .system(size: size * 0.42, weight: .regular))
        } else {
            Text(String(name.prefix(1)).uppercased()).font(.system(size: size * 0.42, weight: .semibold))
        }
    }
}

/// The asset of a logo file of the web (`slack-icon.svg` → `plugin-slack-icon`), or `nil` when the app does not carry it
/// (`scripts/sync_plugin_logos.py`).
private func logoAsset(_ logo: String?) -> String? {
    guard let logo, logo.hasSuffix(".svg") else { return nil }
    let name: String = "plugin-" + logo.dropLast(4)
    return UIImage(named: name) == nil ? nil : name
}

/// The SF Symbol of an icon name of the web (`directory.py` glyphs, the skill's puzzle piece).
private func glyphSymbol(_ glyph: String?) -> String? {
    switch glyph {
    case "calendar": "calendar"
    case "clock": "clock"
    case "file": "doc"
    case "globe": "globe"
    case "list": "list.bullet"
    case "mail": "envelope"
    case "message": "message"
    case "pencil": "pencil"
    case "search": "magnifyingglass"
    case "users": "person.2"
    case "puzzlepiece.extension": "puzzlepiece.extension"
    default: nil
    }
}

/// A service's detail: what it can do and how each way connects, who it is connected as, Connect or Disconnect.
private struct ConnectAppDetail: View {
    let app: ConnectApp
    let finishing: Bool
    let signingIn: Bool
    /// The sign-in page this phone opened and closed before it came back (item 2459).
    let signInLink: URL?
    /// What the sign-in that waits needs of the owner's Google client (item 4135).
    let google: McpGoogleReturn?
    let problem: SettingsFailure?
    /// The list's entry of its connected app (item 4010), and why that did not connect.
    let service: McpServiceView?
    let failure: String?
    let customAddress: String?
    let continueSignIn: (URL) async -> Void
    let connect: (ConnectAction) async -> Void
    let addedWithKey: (McpServerView) async -> Void
    let disconnect: () async -> DisconnectOutcome
    let setReadOnly: (ReadOnlySwitch, Bool) async -> SettingsFailure?
    /// The server whose actions the owner may choose, and what reads the services again once they did (item 3858).
    let pickedServer: String?
    let reload: () async -> Void
    @State private var choosesActions: Bool = false
    @State private var typesKey: Bool = false
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var asksDisconnect: Bool = false
    @State private var working: Bool = false
    @State private var disconnectProblem: SettingsFailure?
    @State private var disconnectNotices: [String] = []
    @State private var readOnlyProblem: SettingsFailure?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.groupedGutter) {
                HStack(spacing: ConnectMetric.gap) {
                    LogoTile(logo: app.logo, glyph: app.glyph, name: app.name, ground: Tone.card)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(app.name).dotRole(.profileName).foregroundStyle(Tone.text).accessibilityAddTraits(.isHeader)
                        if experimentalConnectors.contains(app.id) { ExperimentalBadge() }
                        Text(sectionTitle(app.section)).textRole(.footnote).foregroundStyle(Tone.secondary)
                    }
                }
                Text(app.does).textRole(.body).foregroundStyle(Tone.text)
                stateBlock
                if !app.accounts.isEmpty {
                    GroupedSection(header: String(localized: "Connected as", comment: "Connect apps detail: the accounts and vaults of a connected service"), footer: nil) {
                        ForEach(app.accounts, id: \.self) { account in ListRow(systemImage: "person.crop.circle", title: account, description: nil, accessory: .none) }
                    }
                }
                if let readOnly = app.readOnly {
                    readOnlySection(readOnly)
                }
                if pickedServer != nil {
                    GroupedSection(header: nil, footer: nil) {
                        Button { choosesActions = true } label: {
                            ListRow(
                                systemImage: "checklist", title: String(localized: "Choose its actions", comment: "Connect apps detail: opens the actions of the app Dot is offered"),
                                description: nil, accessory: .chevron)
                        }
                        .buttonStyle(.plain)
                        .disabled(working)
                        .accessibilityIdentifier("connect.actions")
                    }
                }
                if !app.ways.isEmpty {
                    GroupedSection(header: String(localized: "What it can do", comment: "Connect apps detail: the ways Dot reaches the service"), footer: nil) {
                        ForEach(app.ways, id: \.self) { way in
                            ListRow(systemImage: wayGlyph(way.kind), title: wayName(way.kind), description: whatItDoes(way), accessory: .none)
                        }
                    }
                }
                if let customAddress {
                    DisclosureGroup(String(localized: "Details", comment: "Connect apps: shows the connection's address or command")) {
                        Text(customAddress).textRole(.footnote).foregroundStyle(Tone.secondary).textSelection(.enabled)
                    }
                }
                actions
            }
            .padding(Space.gutter)
            .readableColumn()
        }
        // The name stands once, over the description: the bar carries Close alone (item 4136).
        .modifier(SheetChrome(title: "", close: { dismiss() }))
        .sheet(isPresented: $choosesActions) {
            if let pickedServer { AppActionsSheet(server: pickedServer, saved: reload) }
        }
        .sheet(isPresented: $typesKey) {
            if let service { ConnectKeySheet(name: app.name, service: service, added: addedWithKey) }
        }
        .confirmationDialog(
            String(localized: "Disconnect \(app.name)?", comment: "Connect apps detail: confirmation of Disconnect; the argument is the service"),
            isPresented: $asksDisconnect, titleVisibility: .visible
        ) {
            Button(String(localized: "Disconnect", comment: "Connect apps detail: takes a service's connection away"), role: .destructive) {
                Task {
                    working = true
                    let outcome: DisconnectOutcome = await disconnect()
                    disconnectProblem = outcome.failure
                    disconnectNotices = outcome.notices
                    working = false
                }
            }
        } message: {
            if service?.secrets.contains(where: \.stays) == true {
                Text(String(localized: "Its actions leave the tasks that start after, and your Mac forgets its sign-in and keeps your Google client for next time.", comment: "Connect apps detail: what Disconnect does for a Google app, whose client stays"))
            } else if service?.secrets.isEmpty == false {
                Text(String(localized: "Its actions leave the tasks that start after, and your Mac forgets its sign-in and the key it kept.", comment: "Connect apps detail: what Disconnect does for a service with a key"))
            } else {
                Text(String(localized: "Its actions leave the tasks that start after, and Dot forgets its sign-in.", comment: "Connect apps detail: what Disconnect does"))
            }
        }
    }

    /// GitHub's read-only switch (item 2113): switched on here, switched off on the Mac alone (item 678).
    private func readOnlySection(_ readOnly: ReadOnlySwitch) -> some View {
        GroupedSection(
            header: String(localized: "Access", comment: "Connect apps detail: the section of GitHub's read-only switch"),
            footer: readOnly.on
                ? String(localized: "Dot can look but not change anything there. To let it change things again, disconnect it and connect it again in Dot Pair on your Mac, under Set up on this Mac.", comment: "Connect apps detail: GitHub's read-only switch is on")
                : String(localized: "On, GitHub offers its read tools alone: Dot can look but not change anything there.", comment: "Connect apps detail: GitHub's read-only switch is off")
        ) {
            ToggleRow(
                systemImage: "eye", title: String(localized: "Read only", comment: "Connect apps detail: GitHub's switch that leaves its read tools alone"), description: nil,
                isOn: Binding(
                    get: { readOnly.on },
                    set: { on in
                        Task {
                            working = true
                            readOnlyProblem = await setReadOnly(readOnly, on)
                            working = false
                        }
                    }), footnote: nil
            )
            .disabled(working || readOnly.on)
        }
    }

    @ViewBuilder private var stateBlock: some View {
        if let problem {
            FailureBanner(failure: problem, retry: nil)
        }
        if let disconnectProblem {
            FailureBanner(failure: disconnectProblem, retry: nil)
        }
        if let readOnlyProblem {
            FailureBanner(failure: readOnlyProblem, retry: nil)
        }
        ForEach(disconnectNotices, id: \.self) { notice in Notice(tone: .warn, message: notice, dismiss: nil) }
        switch app.action {
        case .connected:
            Notice(tone: .info, message: String(localized: "Connected: Dot can use it in its tasks.", comment: "Connect apps detail: the service is connected"), dismiss: nil)
        case .waiting:
            if let google, google.refused {
                Notice(tone: .warn, message: "\(needsSetupWord): " + String(localized: "Google does not have the address this sign-in comes back to yet.", comment: "Connect apps detail: Google said the owner's client lacks the sign-in's return address"), dismiss: nil)
                GoogleReturnStep(google: google)
            } else if signInLink != nil {
                Notice(tone: .info, message: String(localized: "Dot waits for your sign-in. Continue it here.", comment: "Connect apps detail: a sign-in this phone started waits"), dismiss: nil)
            } else if signingIn {
                Notice(tone: .info, message: String(localized: "Dot is connecting it.", comment: "Connect apps detail: the server is being tried"), dismiss: nil)
            } else {
                Notice(tone: .warn, message: String(localized: "Finish on your Mac: Dot waits for your answer there.", comment: "Connect apps detail: Dot is connecting or macOS asks on the Mac"), dismiss: nil)
            }
            if let google, !google.refused {
                DisclosureGroup(String(localized: "Google shows an error?", comment: "Connect apps detail: opens what to add to the owner's Google client when its sign-in page shows an error")) {
                    GoogleReturnStep(google: google)
                }
            }
        case .signInHere:
            Notice(
                tone: .info,
                message: service?.signsIn == false
                    ? String(localized: "Connect \(app.name) here. It needs no sign-in.", comment: "Connect apps detail: a service open to all is added from the phone; the argument is the service")
                    : String(localized: "Sign in to \(app.name) here. Your Mac keeps the sign-in; this phone keeps nothing of it.", comment: "Connect apps detail: the service is signed in to from the phone; the argument is the service"),
                dismiss: nil)
        case .keyHere:
            // Nothing is typed when the Mac holds it all (item 4041), so neither is said how to make it.
            let held: Bool = service?.secrets.allSatisfy(\.isSet) == true
            Notice(
                tone: .info,
                message: held
                    ? String(localized: "Connect \(app.name) here. Your Mac already has what it needs.", comment: "Connect apps detail: the Mac holds every key of the service; the argument is the service")
                    : String(localized: "Connect \(app.name) here. Your Mac keeps what you type; this phone keeps nothing of it.", comment: "Connect apps detail: the service takes a key typed on the phone; the argument is the service"),
                dismiss: nil)
            if !held, let notice = service?.notice { Notice(tone: .info, message: macWords(notice), dismiss: nil) }
        case .authorizeHere:
            Notice(tone: .warn, message: String(localized: "Its sign-in ran out. Authorize Dot again to use it.", comment: "Connect apps detail: the service's sign-in ran out"), dismiss: nil)
        case .onMacOnly:
            GroupedSection(header: macStepsWord, footer: nil) {
                Text(macSteps).textRole(.body).foregroundStyle(Tone.text).textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading).padding(Space.groupedGutter)
                Button { UIPasteboard.general.string = macSteps } label: {
                    ListRow(systemImage: "doc.on.doc", title: String(localized: "Copy steps", comment: "Connect apps detail: copies the steps of setting a service up on the Mac"), description: nil, accessory: .none)
                }
                .buttonStyle(RowPressStyle())
                .accessibilityIdentifier("connect.detail.copySteps")
            }
        case .stepOnMac:
            if finishing {
                Notice(
                    tone: .warn,
                    message: String(localized: "Finish on your Mac: answer macOS there, or sign in on the page that opened in Dot's browser.", comment: "Connect apps detail: the step started from the phone is answered on the Mac"),
                    dismiss: nil)
            }
        case .nothing:
            Notice(tone: .info, message: String(localized: "Nothing to connect from here: on your Mac, its app may not be installed or its folder may not sync.", comment: "Connect apps detail: no way of the service has a step"), dismiss: nil)
        }
        if let failure, app.action != .connected, app.action != .waiting {
            Notice(tone: .warn, message: String(localized: "It did not connect. Check what you entered and try again.", comment: "Connect apps detail: the Mac could not connect the service"), dismiss: nil)
            DisclosureGroup(String(localized: "Details", comment: "Connect apps: shows the connection's address or command")) {
                Text(verbatim: failure).textRole(.footnote).foregroundStyle(Tone.secondary).textSelection(.enabled)
            }
        }
    }

    /// How to set up a service the Mac alone adds, and why it is added there.
    private var macSteps: String {
        let reason: String
        switch service?.macOnly {
        case "runs_on_mac":
            reason = String(localized: "It runs a program on your Mac, so it is added there.", comment: "Connect apps detail: why the Mac alone adds it")
        case "moves_money":
            reason = String(localized: "It can move your money, so it is added on your Mac.", comment: "Connect apps detail: why the Mac alone adds it")
        case "signs_in_on_mac":
            reason = String(localized: "Its sign-in only comes back to your Mac, so it is connected there.", comment: "Connect apps detail: why the Mac alone adds it")
        default:
            reason = String(localized: "Your Mac takes a sign-in, a key or an access code there, not from a phone.", comment: "Connect apps detail: why the Mac alone adds it")
        }
        let place: String = String(localized: "In Dot Pair on your Mac, open Set up on this Mac and connect \(app.name).", comment: "Connect apps detail: the steps of setting up a service of the Mac alone; the argument is the service")
        return "\(place) \(reason)"
    }

    /// What a way does, for "What it can do", without the description over it said again (item 4136): a connected app's
    /// long connecting words stand on its own steps.
    private func whatItDoes(_ way: PluginWayView) -> String? {
        if way.does == app.does { return way.kind == "mcp" ? nil : way.how }
        return way.kind == "mcp" ? way.does : "\(way.does) \(way.how)"
    }

    /// The words of the other step the service offers.
    private func offerWords(_ offer: ConnectAction) -> String {
        switch app.action {
        case .authorizeHere:
            String(localized: "Type the key again", comment: "Connect apps detail: replaces the key the Mac holds")
        default:
            String(localized: "Also connect the \(app.name) app", comment: "Connect apps detail: connects its connected app beside another way; the argument is the service")
        }
    }

    @ViewBuilder private var actions: some View {
        if signingIn {
            HStack(spacing: ConnectMetric.gap) {
                ProgressView()
                Text(connectingWord).textRole(.body).foregroundStyle(Tone.secondary)
            }
            .frame(maxWidth: .infinity, minHeight: Metric.hit)
        } else if app.action == .waiting, let signInLink {
            Button(google?.refused == true
                ? String(localized: "Try again", comment: "Settings: repeats a read or write that failed")
                : String(localized: "Continue signing in", comment: "Connect apps detail: opens the sign-in page this phone closed again")) {
                Task { await continueSignIn(signInLink) }
            }
            .buttonStyle(PrimaryButtonStyle())
            .frame(maxWidth: .infinity)
        }
        if !signingIn, case .signInHere = app.action {
            Button(String(localized: "Connect", comment: "Connect apps: the pill that starts connecting a service")) { Task { await connect(app.action) } }
                .buttonStyle(PrimaryButtonStyle())
                .frame(maxWidth: .infinity)
        }
        if !signingIn, case .keyHere = app.action {
            Button(String(localized: "Connect", comment: "Connect apps: the pill that starts connecting a service")) { typesKey = true }
                .buttonStyle(PrimaryButtonStyle())
                .frame(maxWidth: .infinity)
                .accessibilityIdentifier("connect.detail.key")
        }
        if !signingIn, case .authorizeHere = app.action {
            Button(authorizeWord) { Task { await connect(app.action) } }
                .buttonStyle(PrimaryButtonStyle())
                .frame(maxWidth: .infinity)
        }
        if !signingIn, let offer = app.offer {
            Button(offerWords(offer)) {
                if case .keyHere = offer { typesKey = true } else { Task { await connect(offer) } }
            }
            .buttonStyle(SecondaryButtonStyle())
            .frame(maxWidth: .infinity)
            .accessibilityIdentifier("connect.detail.offer")
        }
        if case .stepOnMac = app.action {
            Button(finishing ? String(localized: "Start again on the Mac", comment: "Connect apps detail: takes the Mac's step once more") : startSetupWord) {
                Task {
                    working = true
                    await connect(app.action)
                    working = false
                }
            }
            .buttonStyle(PrimaryButtonStyle())
            .frame(maxWidth: .infinity)
            .disabled(working)
        }
        if !app.removals.isEmpty {
            Button(String(localized: "Disconnect", comment: "Connect apps detail: takes a service's connection away"), role: .destructive) { asksDisconnect = true }
                .buttonStyle(DestructiveButtonStyle())
                .frame(maxWidth: .infinity)
                .disabled(working)
        }
    }
}

/// The name of a way's kind (`catalogue.js` WAY_NAMES).
private func wayName(_ kind: String) -> String {
    switch kind {
    case "mcp": String(localized: "Connected app", comment: "Connect apps detail: a way Dot reaches a service, through its MCP server")
    case "mac": String(localized: "Mac app", comment: "Connect apps detail: a way Dot reaches a service, by driving its app on the Mac")
    case "web": String(localized: "Dot's browser", comment: "Connect apps detail: a way Dot reaches a service, in its own browser")
    case "folder": String(localized: "Synced folder", comment: "Connect apps detail: a way Dot reaches a service, through a folder it keeps in sync")
    case "vault": String(localized: "Password manager", comment: "Connect apps detail: a way Dot reaches a service, through 1Password's command line")
    default: kind
    }
}

/// The SF Symbol of a way's kind.
private func wayGlyph(_ kind: String) -> String {
    switch kind {
    case "mcp": "powerplug"
    case "mac": "desktopcomputer"
    case "folder": "folder"
    case "web": "globe"
    case "vault": "lock"
    default: "link"
    }
}
