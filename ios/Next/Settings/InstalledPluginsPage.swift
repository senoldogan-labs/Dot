import DotEngine
import SwiftUI

struct PluginRemoval: Sendable {
    let name: String
    let label: String
    let connectedApps: Bool
}

enum PluginAction: Sendable {
    case install(GalleryPlugin, source: String)
    case revert(GalleryPlugin)
    case remove(PluginRemoval)
}

/// The gallery's read and its install, revert and remove writes, shared by the gallery list and a plugin's page
/// (item 3614): one confirmation dialog and one behaviour, never a second copy.
@MainActor @Observable
final class PluginGalleryStore {
    var state: Loadable<InstalledPlugins> = .loading
    var pending: PluginAction?
    private(set) var problem: SettingsFailure? {
        didSet { problemVersion += 1 }
    }
    @ObservationIgnored private var problemVersion = 0
    private(set) var busy: Bool = false
    private var readVersion = 0
    func load(_ model: AppModel) async {
        readVersion += 1; let version = readVersion
        let problemAtStart = problemVersion
        let latest = await model.read { api throws(DaemonRequestError) in try await api.installedPlugins() }
        guard readVersion == version else { return }
        state = latest
        // A refresh begun before a write failed must not dismiss that newer error.
        if case .loaded = latest, problem != nil, problemAtStart == problemVersion { problem = nil }
    }
    func install(_ plugin: GalleryPlugin, _ model: AppModel) async {
        guard !busy else { return }
        guard let latest = state.value?.plugins.first(where: { $0.id == plugin.id }), plugin.pinnedSource != nil, latest.pinnedSource == plugin.pinnedSource, latest.does == plugin.does, latest.name == plugin.name else {
            problem = .other(String(localized: "The gallery changed. Check the plugin again.", comment: "Plugins: an install confirmation no longer matches the gallery")); return
        }
        busy = true; defer { busy = false }
        switch await model.write({ api throws(DaemonRequestError) in try await api.installGalleryPlugin(plugin.id) }) {
        case .success(let latest): readVersion += 1; state = .loaded(latest); problem = nil
        case .failure(let box): problem = box.failure
        }
    }
    func revert(_ plugin: GalleryPlugin, _ model: AppModel) async {
        guard !busy else { return }
        busy = true; defer { busy = false }
        switch await model.write({ api throws(DaemonRequestError) in try await api.revertInstalledPlugin(plugin.id) }) {
        case .success(let latest): readVersion += 1; state = .loaded(latest); problem = nil
        case .failure(let box): problem = box.failure
        }
    }
    func remove(_ removal: PluginRemoval, _ model: AppModel) async {
        guard !busy else { return }
        busy = true; defer { busy = false }
        switch await model.write({ api throws(DaemonRequestError) in try await api.removeInstalledPlugin(removal.name) }) {
        case .success: problem = nil; await load(model)
        case .failure(let box): problem = box.failure
        }
    }
}

struct InstalledPluginsPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var store: PluginGalleryStore = PluginGalleryStore()
    @State private var filter: GalleryFilter
    @State private var query: String = ""
    @State private var searching: Bool = false
    @FocusState private var searchFocused: Bool
    init(startsOn: GalleryFilter) { _filter = State(initialValue: startsOn) }
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.groupedGutter) {
                if let problem = store.problem { FailureBanner(failure: problem, retry: nil) }
                if searching { searchField }
                LoadedPage(state: store.state, retry: { Task { await store.load(model) } }) { gallery in
                    galleryList(gallery)
                }
            }
            .padding(.horizontal, Space.gutter).padding(.vertical, Space.groupedGutter).readableColumn()
        }
        .scrollEdgeEffectStyle(.hard, for: .top).background(Tone.ground)
        .navigationTitle(String(localized: "Plugins", comment: "Settings: the plugin gallery page's title")).navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button(action: toggleSearch) {
                    AppLabel(String(localized: "Search plugins", comment: "Plugins: the search button and the search field of the gallery"), systemImage: "magnifyingglass", textStyle: .body)
                }
                .labelStyle(.iconOnly).accessibilityLabel(String(localized: "Search plugins", comment: "Plugins: the search button and the search field of the gallery"))
                .accessibilityIdentifier("plugins.search")
            }
        }
        .disabled(store.busy)
        // Read on every appearance, the first and each return from a plugin's page, whose own store may have
        // installed, reverted or removed it (item 3614): the rows never show the state from before.
        .onAppear { Task { await store.load(model) } }
        .pullsToRefresh { await store.load(model) }
        .pluginActionDialogs(store)
    }

    @ViewBuilder private func galleryList(_ gallery: InstalledPlugins) -> some View {
        let plugins: [GalleryPlugin] = galleryPlugins(gallery.plugins, filter: filter, order: .popular, query: query, categoryLabels: pluginCategoryLabels)
        let others: [OtherPlugin] = filter == .installed ? galleryOthers(gallery.others, query: query) : []
        filterChips
        if plugins.isEmpty && others.isEmpty && query.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            GroupedSection(header: nil, footer: nil) { ListRow(systemImage: "puzzlepiece", title: String(localized: "No installed plugins", comment: "Plugins: the list is empty"), description: nil, accessory: .none) }
        } else if plugins.isEmpty && others.isEmpty { SearchEmptyState(query: query) }
        if !plugins.isEmpty {
            GroupedSection(header: nil, footer: nil) { ForEach(plugins) { plugin in pluginRow(plugin) } }
        }
        if !others.isEmpty {
            GroupedSection(header: String(localized: "Not from the gallery", comment: "Plugins: the plugins Dot reads that are not the gallery's"), footer: nil) {
                ForEach(others) { other in otherRow(other) }
            }
        }
    }
    private var filterChips: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: Space.xs) {
                Chip(title: String(localized: "Featured", comment: "Plugins: the filter of the featured plugins"), systemImage: nil, isSelected: filter == .featured) { filter = .featured }
                Chip(title: String(localized: "All", comment: "Plugins: the filter of every gallery plugin"), systemImage: nil, isSelected: filter == .all) { filter = .all }
                Chip(title: String(localized: "Installed", comment: "Plugins: the filter of the installed plugins and the others Dot reads"), systemImage: nil, isSelected: filter == .installed) { filter = .installed }
            }
        }
    }
    private var searchField: some View {
        HStack(spacing: Space.xs) {
            Image(systemName: "magnifyingglass").font(.system(.body, weight: .medium)).foregroundStyle(Tone.glyph)
            TextField(String(localized: "Search plugins", comment: "Plugins: the search button and the search field of the gallery"), text: $query)
                .textRole(.body).focused($searchFocused).submitLabel(.search).autocorrectionDisabled().textInputAutocapitalization(.never)
                .accessibilityIdentifier("plugins.search.field")
            if !query.isEmpty {
                Button { query = "" } label: { Symbol(name: "xmark.circle.fill", context: .tool).foregroundStyle(Tone.glyph).frame(width: Metric.hit, height: Metric.hit) }
                    .buttonStyle(.plain).accessibilityLabel(String(localized: "Clear search", comment: "Plugins: clears the search"))
            }
        }
        .padding(.horizontal, Space.m).frame(minHeight: 50).interactiveGlass(in: Capsule()).onAppear { searchFocused = true }
    }
    private func toggleSearch() { searching.toggle(); if !searching { query = ""; searchFocused = false } }
    private func pluginRow(_ plugin: GalleryPlugin) -> some View {
        GalleryRow(
            logo: plugin.logo, title: plugin.name, verified: plugin.official == true, subtitle: pluginSubtitle(plugin), standing: standing(of: plugin),
            destination: .plugin(plugin.id), identifier: "plugins.row.\(plugin.id)"
        ) {
            if plugin.installed {
                actionsMenu(name: plugin.name, identifier: "plugins.actions.\(plugin.id)") {
                    if plugin.revertible {
                        Button { store.pending = .revert(plugin) } label: { AppMenuLabel(String(localized: "Revert", comment: "Plugins: restores the earlier version"), systemImage: "arrow.uturn.backward") }
                            .accessibilityIdentifier("plugins.revert.\(plugin.id)")
                    }
                    removeButton(PluginRemoval(name: plugin.id, label: plugin.name, connectedApps: false))
                }
            } else if plugin.state == .available, let source = plugin.installSource {
                Button(String(localized: "Install", comment: "Plugin proposal: installs it")) { store.pending = .install(plugin, source: source) }
                    .buttonStyle(ChipButtonStyle()).accessibilityIdentifier("plugins.install.\(plugin.id)")
            }
        }
    }
    private func otherRow(_ other: OtherPlugin) -> some View {
        GalleryRow(
            logo: nil, title: other.name, verified: false, subtitle: other.description,
            standing: other.own ? nil : Standing(words: String(localized: "Managed on your Mac", comment: "Plugins: set up in the Mac's configuration"), ink: Tone.secondary),
            destination: nil, identifier: nil
        ) {
            if other.own {
                actionsMenu(name: other.name, identifier: "plugins.actions.\(other.name)") {
                    removeButton(PluginRemoval(name: other.name, label: other.name, connectedApps: other.servers > 0))
                }
            }
        }
    }
    private func pluginSubtitle(_ plugin: GalleryPlugin) -> String { plugin.publisher.flatMap { $0.isEmpty ? nil : $0 } ?? plugin.does }
    /// How a plugin stands, in words under its name (item 3967); an available one with a source says it by its Install.
    private func standing(of plugin: GalleryPlugin) -> Standing? {
        switch plugin.state {
        case .installed, .updated: Standing(words: String(localized: "Installed", comment: "Plugins: the plugin is installed on the Mac"), ink: Tone.secondary)
        case .outdated: Standing(words: String(localized: "Older version", comment: "Plugins: the installed plugin is older than the gallery's pin"), ink: Tone.warn)
        case .taken: Standing(words: String(localized: "That name is already in use.", comment: "Plugins: a local plugin occupies this gallery name"), ink: Tone.secondary)
        case .available:
            plugin.installSource == nil
                ? Standing(words: String(localized: "The Mac did not provide a source.", comment: "Plugins: cannot confirm where installation would come from"), ink: Tone.secondary) : nil
        }
    }
    private func removeButton(_ removal: PluginRemoval) -> some View {
        Button(role: .destructive) { store.pending = .remove(removal) } label: { AppMenuLabel(String(localized: "Remove", comment: "Plugins: sends the installed plugin to the Mac's Trash"), systemImage: "trash") }
            .accessibilityIdentifier("plugins.remove.\(removal.name)")
    }
    private func actionsMenu<Items: View>(name: String, identifier: String, @ViewBuilder items: () -> Items) -> some View {
        Menu(content: items) {
            Image(systemName: "ellipsis").font(.body.weight(.medium)).foregroundStyle(Tone.secondary).frame(width: Metric.hit, height: Metric.hit).contentShape(Rectangle())
        }
        .accessibilityLabel(String(localized: "Actions for \(name)", comment: "VoiceOver: the menu of a plugin's row; the argument is the plugin's name")).accessibilityIdentifier(identifier)
    }
}

/// How a row of the gallery stands: a few words and their ink.
private struct Standing {
    let words: String
    let ink: Color
}

struct PluginActionDialogs: ViewModifier {
    let store: PluginGalleryStore
    @Environment(AppModel.self) private var model: AppModel
    func body(content: Content) -> some View {
        content.confirmationDialog(
            dialogTitle, isPresented: Binding(get: { store.pending != nil }, set: { if !$0 { store.pending = nil } }),
            titleVisibility: .visible, presenting: store.pending
        ) { action in
            switch action {
            case .install(let plugin, _):
                Button(String(localized: "Install", comment: "Plugin proposal: installs it")) { Task { await store.install(plugin, model) } }
                    .accessibilityIdentifier("plugins.install.confirm")
                Button(String(localized: "Cancel", comment: "Cancels the confirmation"), role: .cancel) {}
                    .accessibilityIdentifier("plugins.install.cancel")
            case .revert(let plugin):
                Button(String(localized: "Revert", comment: "Plugins: restores the earlier version")) { Task { await store.revert(plugin, model) } }
            case .remove(let removal):
                Button(String(localized: "Remove", comment: "Plugins: sends the installed plugin to the Mac's Trash"), role: .destructive) {
                    Task { await store.remove(removal, model) }
                }
            }
        } message: { action in
            switch action {
            case .install(let plugin, let source):
                Text(String(localized: "\(plugin.does)\n\nSource: \(source)", comment: "Plugins: explains what the plugin adds and identifies its pinned source"))
            case .revert:
                Text(String(localized: "The updated version goes to the Trash.", comment: "Plugins: explains reverting"))
            case .remove(let removal):
                if removal.connectedApps {
                    Text(String(localized: "Its connected apps stop now and its skills leave new tasks.", comment: "Plugins: explains removing a connected plugin"))
                } else {
                    Text(String(localized: "Its skills leave new tasks.", comment: "Plugins: explains removing a plugin"))
                }
            }
        }
    }
    private var dialogTitle: String {
        switch store.pending {
        case .install(let plugin, _):
            String(localized: "Install \(plugin.name) on your Mac?", comment: "Plugins: confirms installing this plugin on the paired Mac")
        case .revert(let plugin):
            String(localized: "Put back the earlier version of \(plugin.name)?", comment: "Plugins: confirmation of a revert; the argument is the plugin name")
        case .remove(let removal):
            String(localized: "Remove \(removal.label) from Dot?", comment: "Plugins: confirmation of removal; the argument is the plugin name")
        case nil:
            String(localized: "Installed plugins", comment: "Settings: installed plugins and their versions")
        }
    }
}

extension View {
    func pluginActionDialogs(_ store: PluginGalleryStore) -> some View { modifier(PluginActionDialogs(store: store)) }
}

private struct GalleryRow<Trailing: View>: View {
    let logo: String?
    let title: String
    let verified: Bool
    let subtitle: String?
    let standing: Standing?
    let destination: SettingsPage?
    let identifier: String?
    @Environment(\.listDensity) private var density
    @Environment(\.dynamicTypeSize) private var textSize: DynamicTypeSize
    private var lines: Int? { textSize.isAccessibilitySize ? nil : 2 }
    @ViewBuilder let trailing: () -> Trailing
    var body: some View {
        let row: ListRowMetrics = density.metrics
        // At the accessibility sizes the mark or the button stands under the words, so that none of them is cut.
        Group {
            if textSize.isAccessibilitySize {
                VStack(alignment: .leading, spacing: Space.xs) { opener; HStack(spacing: Space.xs) { trailing() } }
            } else {
                HStack(spacing: Space.xs) { opener; trailing() }
            }
        }
        .padding(.horizontal, Space.groupedGutter).padding(.vertical, row.padding).frame(minHeight: row.describedHeight)
    }
    @ViewBuilder private var opener: some View {
        if let destination {
            NavigationLink(value: destination) { label }.buttonStyle(RowPressStyle()).accessibilityIdentifier(identifier ?? "")
        } else { label }
    }
    private var label: some View {
        HStack(alignment: textSize.isAccessibilitySize ? .top : .center, spacing: Space.s) {
            LogoTile(logo: logo, glyph: nil, name: title, ground: Tone.nested)
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: Space.xxs) {
                    Text(title).textRole(.body).foregroundStyle(Tone.text).lineLimit(lines)
                    if verified {
                        Symbol(name: "checkmark.seal", context: .status).foregroundStyle(Tone.secondary)
                            .accessibilityElement(children: .ignore).accessibilityLabel(String(localized: "Verified", comment: "Plugins: an official plugin, from its publisher"))
                    }
                }
                if let subtitle { Text(subtitle).textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(lines) }
                if let standing { Text(standing.words).textRole(.footnote).foregroundStyle(standing.ink).lineLimit(lines) }
            }.accessibilityElement(children: .combine)
            Spacer(minLength: Space.s)
        }.frame(minHeight: Metric.hit).contentShape(Rectangle())
    }
}
