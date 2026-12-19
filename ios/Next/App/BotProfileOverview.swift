import DotEngine
import SwiftUI

struct BotProfileStatusLabel: View {
    let status: BotProfileStatus

    var body: some View {
        Text(words).textRole(.footnote).foregroundStyle(Tone.secondary)
            .accessibilityIdentifier("profile.status")
    }

    private var words: String {
        switch status {
        case .offline: String(localized: "Offline", comment: "Bot profile: the Mac connection is down")
        case .waiting: String(localized: "Waiting for you", comment: "Bot profile: a chat needs your answer")
        case .working: String(localized: "Working", comment: "Bot profile: a chat is at work")
        case .connected: String(localized: "Connected", comment: "Bot profile: the Mac is reachable and the bot is idle")
        }
    }
}

struct BotProfileAbilities: View {
    let bot: String
    let tools: [String]
    /// Settings already read the detail; the chat's profile has only the agent summary.
    var learned: ProfileLearning? = nil
    @Environment(AppModel.self) private var model: AppModel
    @State private var palette: Loadable<PaletteView> = .loading
    @State private var ownSkills: [String] = []

    var body: some View {
        GroupedSection(header: String(localized: "What it can do", comment: "Bot profile: available apps and skills"), footer: nil) {
            LoadedPage(state: palette, macPlace: String(localized: "Agents", comment: "Where on the Mac: the Agents page"), retry: { Task { await load() } }) { value in
                let abilities = BotProfileCapabilities(allowed: tools, palette: value)
                let skills = abilities.skills + ownSkills.filter { !abilities.skills.contains($0) }
                AbilityFold(
                    systemImage: "square.grid.2x2", title: String(localized: "Connected apps", comment: "Bot profile: apps it can reach"),
                    names: abilities.apps, identifier: "profile.apps")
                AbilityFold(
                    systemImage: "sparkles", title: String(localized: "Skills", comment: "Bot profile: skills it can use"),
                    names: skills, identifier: "profile.skills")
            }
        }
        .task(id: model.transport == .up) { await load() }
    }

    private func load() async {
        palette = await model.read { api throws(DaemonRequestError) in try await api.palette() }
        if let learned {
            ownSkills = learned.activeNames
        } else if case .loaded(let detail) = await model.read({ api throws(DaemonRequestError) in try await api.agent(bot) }) {
            ownSkills = detail.learned?.activeNames ?? []
        }
    }
}

/// What a folded list of the profile's apps or skills says while it is closed (item 3268): how many there are, or that
/// there are none yet. Pure, so the words are tested without a screen.
func abilityFoldCount(_ names: [String]) -> String {
    names.isEmpty ? String(localized: "None yet", comment: "Bot profile: no apps or skills yet") : "\(names.count)"
}

/// One of the profile's lists (its connected apps, its skills), folded to its title and count; a tap opens the names,
/// one row each (item 3268: the comma-joined line grew past the screen with many apps or skills).
struct AbilityFold: View {
    let systemImage: String
    let title: String
    let names: [String]
    let identifier: String
    @State private var open: Bool = false

    var body: some View {
        if names.isEmpty {
            ListRow(systemImage: systemImage, title: title, description: abilityFoldCount(names), accessory: .none)
                .accessibilityIdentifier(identifier)
        } else {
            DisclosureGroup(isExpanded: $open) {
                ForEach(names, id: \.self) { name in
                    ListRow(systemImage: nil, title: name, description: nil, accessory: .none)
                }
            } label: {
                ListRow(systemImage: systemImage, title: title, description: abilityFoldCount(names), accessory: .none)
            }
            .padding(.trailing, Space.groupedGutter)
            .accessibilityIdentifier(identifier)
        }
    }
}
