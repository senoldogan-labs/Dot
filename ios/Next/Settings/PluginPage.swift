import DotEngine
import SwiftUI

/// One gallery plugin's page (item 3614): mark, name, publisher, marks, stars, category, description, skills, versions, actions and homepage in shared SettingsKit rows.
struct PluginPage: View {
    let id: String
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.openURL) private var openURL: OpenURLAction
    @State private var store: PluginGalleryStore = PluginGalleryStore()
    var body: some View {
        SettingsScroll(title: pageTitle) {
            if let problem = store.problem { FailureBanner(failure: problem, macPlace: macPlace, retry: nil) }
            LoadedPage(state: store.state, macPlace: macPlace, retry: { Task { await store.load(model) } }) { gallery in
                if let plugin = gallery.plugins.first(where: { $0.id == id }) { content(plugin) } else {
                    GroupedSection(header: nil, footer: nil) {
                        ListRow(systemImage: "puzzlepiece", title: String(localized: "The gallery changed. Check the plugin again.", comment: "Plugins: an install confirmation no longer matches the gallery"), description: nil, accessory: .none)
                    }
                }
            }
        }.disabled(store.busy).task { await store.load(model) }.refreshable { await store.load(model) }.pluginActionDialogs(store)
    }
    private var macPlace: String { String(localized: "Settings › Plugins", comment: "Where on the Mac: installed plugins") }
    private var pageTitle: String { store.state.value?.plugins.first(where: { $0.id == id })?.name ?? String(localized: "Plugins", comment: "Settings: the plugin gallery page's title") }
    @ViewBuilder private func content(_ plugin: GalleryPlugin) -> some View {
        header(plugin)
        GroupedSection(header: nil, footer: nil) { ListRow(systemImage: nil, title: plugin.does, description: nil, accessory: .none) }
        actions(plugin); skills(plugin); versions(plugin); homepage(plugin)
    }
    private func header(_ plugin: GalleryPlugin) -> some View {
        HStack(alignment: .top, spacing: Space.m) {
            LogoTile(logo: plugin.logo, glyph: "puzzlepiece.extension", name: plugin.name)
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(plugin.name).dotRole(.profileName).foregroundStyle(Tone.text)
                if let publisher = plugin.publisher, !publisher.isEmpty { Text(publisher).textRole(.footnote).foregroundStyle(Tone.secondary) }
                if plugin.official == true || plugin.isFeatured {
                    HStack(spacing: Space.xs) {
                        if plugin.official == true {
                            mark("checkmark.seal", label: String(localized: "Official", comment: "Plugins: an official gallery plugin, from its publisher"))
                            mark("checkmark.circle", label: String(localized: "Verified", comment: "Plugins: the plugin comes from its maker"))
                        }
                        if plugin.isFeatured { mark("sparkles", label: String(localized: "Featured", comment: "Plugins: the gallery features this plugin")) }
                    }
                }
                HStack(spacing: Space.xs) {
                    if let stars = plugin.stars { Symbol(name: "star.fill", context: .status).frame(width: 12, height: 12); Text(verbatim: "\(stars)") }
                    if let category = pluginCategoryLabel(plugin.category) { Text(category) }
                }.textRole(.footnote).foregroundStyle(Tone.secondary).accessibilityElement(children: .combine)
            }
            Spacer(minLength: 0)
        }.padding(.horizontal, Space.xs)
    }
    private func mark(_ systemImage: String, label: String) -> some View { Symbol(name: systemImage, context: .status).foregroundStyle(Tone.secondary).frame(width: 20, height: 20).accessibilityElement(children: .ignore).accessibilityLabel(label) }
    @ViewBuilder private func actions(_ plugin: GalleryPlugin) -> some View {
        if plugin.installed {
            GroupedSection(header: nil, footer: nil) {
                if plugin.revertible { actionRow("arrow.uturn.backward", String(localized: "Revert", comment: "Plugins: restores the earlier version"), "plugins.page.revert") { store.pending = .revert(plugin) } }
                actionRow("trash", String(localized: "Remove", comment: "Plugins: sends the installed plugin to the Mac's Trash"), "plugins.page.remove") { store.pending = .remove(PluginRemoval(name: plugin.id, label: plugin.name, connectedApps: false)) }
            }
        } else if plugin.state == .available, let source = plugin.installSource {
            GroupedSection(header: nil, footer: nil) { actionRow("square.and.arrow.down", String(localized: "Install", comment: "Plugin proposal: installs it"), "plugins.page.install") { store.pending = .install(plugin, source: source) } }
        } else if plugin.state == .taken {
            GroupedSection(header: nil, footer: nil) { ListRow(systemImage: "lock", title: String(localized: "That name is already in use.", comment: "Plugins: a local plugin occupies this gallery name"), description: nil, accessory: .none) }
        } else if plugin.state == .available {
            GroupedSection(header: nil, footer: nil) { ListRow(systemImage: "questionmark.circle", title: String(localized: "The Mac did not provide a source.", comment: "Plugins: cannot confirm where installation would come from"), description: nil, accessory: .none) }
        }
    }
    private func actionRow(_ systemImage: String, _ title: String, _ identifier: String, action: @escaping () -> Void) -> some View { Button(action: action) { ListRow(systemImage: systemImage, title: title, description: nil, accessory: .none) }.buttonStyle(RowPressStyle()).accessibilityIdentifier(identifier) }
    @ViewBuilder private func skills(_ plugin: GalleryPlugin) -> some View {
        if let names = plugin.skills, !names.isEmpty {
            GroupedSection(header: String(localized: "Skills", comment: "Plugins: the skills a plugin brings"), footer: nil) {
                ForEach(names, id: \.self) { name in ListRow(systemImage: "puzzlepiece", title: name, description: nil, accessory: .none) }
            }
        }
    }
    @ViewBuilder private func versions(_ plugin: GalleryPlugin) -> some View {
        GroupedSection(header: String(localized: "Version", comment: "Plugins: the plugin's version section"), footer: nil) {
            if plugin.installed, let installed = plugin.installedCommit, !installed.isEmpty {
                ListRow(systemImage: nil, title: String(localized: "Installed", comment: "Plugins: the installed plugin's commit"), description: nil, accessory: .detail(String(installed.prefix(7))))
            }
            ListRow(systemImage: nil, title: String(localized: "Gallery", comment: "Plugins: the gallery's pinned commit"), description: nil, accessory: .detail(plugin.commit.map { String($0.prefix(7)) } ?? "—"))
            if plugin.state == .outdated { ListRow(systemImage: "exclamationmark.triangle", title: String(localized: "Older version", comment: "Plugins: the installed plugin is older than the gallery's pin"), description: nil, accessory: .none) }
        }
    }
    @ViewBuilder private func homepage(_ plugin: GalleryPlugin) -> some View {
        if let homepage = plugin.homepage, !homepage.isEmpty, let url = URL(string: homepage), let scheme = url.scheme?.lowercased(), scheme == "http" || scheme == "https" {
            GroupedSection(header: String(localized: "Source", comment: "Plugins: where the plugin comes from"), footer: nil) {
                Button { openURL(url) } label: { ListRow(systemImage: "globe", title: url.host(percentEncoded: false) ?? homepage, description: nil, accessory: .chevron) }.buttonStyle(RowPressStyle()).accessibilityIdentifier("plugins.page.homepage")
            }
        }
    }
}
private func pluginCategoryLabel(_ category: String?) -> String? {
    switch category {
    case "development": String(localized: "Development", comment: "Plugins: the gallery category development")
    case "design": String(localized: "Design", comment: "Plugins: the gallery category design")
    case "product": String(localized: "Product", comment: "Plugins: the gallery category product")
    case "data": String(localized: "Data", comment: "Plugins: the gallery category data")
    case "business": String(localized: "Business", comment: "Plugins: the gallery category business")
    case "writing": String(localized: "plugin.category.writing", defaultValue: "Writing", comment: "Plugins: the gallery category writing")
    default: nil
    }
}
