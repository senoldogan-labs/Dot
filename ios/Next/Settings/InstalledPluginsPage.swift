import DotEngine
import SwiftUI

private struct PluginRemoval: Sendable {
    let name: String
    let label: String
    let connectedApps: Bool
}

private enum PluginAction: Sendable {
    case install(GalleryPlugin, source: String)
    case revert(GalleryPlugin)
    case remove(PluginRemoval)
}

struct InstalledPluginsPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<InstalledPlugins> = .loading
    @State private var pending: PluginAction?
    @State private var busy: Bool = false
    @State private var readVersion = 0
    @State private var problem: SettingsFailure?

    private var macPlace: String { String(localized: "Settings › Plugins", comment: "Where on the Mac: installed plugins") }

    var body: some View {
        SettingsScroll(title: String(localized: "Installed plugins", comment: "Settings: installed plugins and their versions")) {
            if let problem { FailureBanner(failure: problem, macPlace: macPlace, retry: nil) }
            LoadedPage(state: state, macPlace: macPlace, retry: { Task { await load() } }) { gallery in
                let installed = gallery.plugins.filter(\.installed)
                if installed.isEmpty && gallery.others.isEmpty {
                    GroupedSection(header: nil, footer: nil) {
                        ListRow(systemImage: "puzzlepiece", title: String(localized: "No installed plugins", comment: "Plugins: the list is empty"),
                                description: nil, accessory: .none)
                    }
                }
                ForEach(installed) { plugin in
                    GroupedSection(header: plugin.name, footer: plugin.does) {
                        if plugin.revertible {
                            Button { pending = .revert(plugin) } label: {
                                ListRow(systemImage: "arrow.uturn.backward", title: String(localized: "Revert", comment: "Plugins: restores the earlier version"),
                                        description: nil, accessory: .none)
                            }
                            .buttonStyle(RowPressStyle())
                        }
                        removeRow(PluginRemoval(name: plugin.id, label: plugin.name, connectedApps: false))
                    }
                }
                let notInstalled = gallery.plugins.filter { !$0.installed }
                if !notInstalled.isEmpty {
                    GroupedSection(header: String(localized: "Plugin gallery", comment: "Plugins: plugins not installed on the Mac"), footer: nil) {
                        ForEach(notInstalled) { plugin in
                            galleryRow(plugin)
                        }
                    }
                }
                ForEach(gallery.others) { plugin in
                    GroupedSection(header: plugin.name, footer: plugin.description) {
                        if plugin.own {
                            removeRow(PluginRemoval(name: plugin.name, label: plugin.name, connectedApps: plugin.servers > 0))
                        } else {
                            ListRow(systemImage: "desktopcomputer", title: String(localized: "Managed on your Mac", comment: "Plugins: set up in the Mac's configuration"),
                                    description: nil, accessory: .none)
                        }
                    }
                }
            }
        }
        .disabled(busy)
        .task { await load() }
        .refreshable { await load() }
        .confirmationDialog(
            dialogTitle, isPresented: Binding(get: { pending != nil }, set: { if !$0 { pending = nil } }),
            titleVisibility: .visible, presenting: pending
        ) { action in
            switch action {
            case .install(let plugin, let source):
                Button(String(localized: "Install", comment: "Plugin proposal: installs it")) { Task { await install(plugin, source: source) } }
                    .accessibilityIdentifier("plugins.install.confirm")
                Button(String(localized: "Cancel", comment: "Cancels the confirmation"), role: .cancel) {}
                    .accessibilityIdentifier("plugins.install.cancel")
            case .revert(let plugin):
                Button(String(localized: "Revert", comment: "Plugins: restores the earlier version")) { Task { await revert(plugin) } }
            case .remove(let removal):
                Button(String(localized: "Remove", comment: "Plugins: sends the installed plugin to the Mac's Trash"), role: .destructive) {
                    Task { await remove(removal) }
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
        switch pending {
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

    @ViewBuilder private func galleryRow(_ plugin: GalleryPlugin) -> some View {
        if let source = plugin.installSource {
            Button { pending = .install(plugin, source: source) } label: {
                ListRow(systemImage: "square.and.arrow.down", title: plugin.name, description: plugin.does,
                        accessory: .detail(String(localized: "Install", comment: "Plugin proposal: installs it")))
            }
            .buttonStyle(RowPressStyle())
            .accessibilityIdentifier("plugins.install.\(plugin.id)")
        } else {
            let why = plugin.state == .taken
                ? String(localized: "That name is already in use.", comment: "Plugins: a local plugin occupies this gallery name")
                : String(localized: "The Mac did not provide a source.", comment: "Plugins: cannot confirm where installation would come from")
            ListRow(systemImage: "puzzlepiece", title: plugin.name, description: "\(plugin.does)\n\(why)", accessory: .none)
        }
    }

    private func removeRow(_ removal: PluginRemoval) -> some View {
        Button { pending = .remove(removal) } label: {
            ListRow(systemImage: "trash", title: String(localized: "Remove", comment: "Plugins: sends the installed plugin to the Mac's Trash"),
                    description: nil, accessory: .none)
        }
        .buttonStyle(RowPressStyle())
        .accessibilityIdentifier("plugins.remove.\(removal.name)")
    }

    private func load() async {
        readVersion += 1
        let version = readVersion
        let latest = await model.read { api throws(DaemonRequestError) in try await api.installedPlugins() }
        if readVersion == version { state = latest }
    }

    private func install(_ plugin: GalleryPlugin, source: String) async {
        guard !busy else { return }
        guard let latest = state.value?.plugins.first(where: { $0.id == plugin.id }),
              source == latest.installSource, latest.does == plugin.does, latest.name == plugin.name else {
            problem = .other(String(localized: "The gallery changed. Check the plugin again.", comment: "Plugins: an install confirmation no longer matches the gallery"))
            return
        }
        busy = true
        defer { busy = false }
        switch await model.write({ api throws(DaemonRequestError) in try await api.installGalleryPlugin(plugin.id) }) {
        case .success(let latest): readVersion += 1; state = .loaded(latest); problem = nil
        case .failure(let box): problem = box.failure
        }
    }

    private func revert(_ plugin: GalleryPlugin) async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        switch await model.write({ api throws(DaemonRequestError) in try await api.revertInstalledPlugin(plugin.id) }) {
        case .success(let latest): readVersion += 1; state = .loaded(latest); problem = nil
        case .failure(let box): problem = box.failure
        }
    }

    private func remove(_ removal: PluginRemoval) async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        switch await model.write({ api throws(DaemonRequestError) in try await api.removeInstalledPlugin(removal.name) }) {
        case .success: problem = nil; await load()
        case .failure(let box): problem = box.failure
        }
    }
}
