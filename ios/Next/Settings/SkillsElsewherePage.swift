import DotEngine
import SwiftUI

struct SkillsElsewherePage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<FoundElsewhere> = .loading
    @State private var problem: SettingsFailure?
    @State private var busy: Bool = false
    /// Which read is the newest asked for, so an older answer never lands over a newer one, nor over a change
    /// that has just been saved: a change that lands lets go of every read asked for before it.
    @State private var reads = PageReads()
    /// Opens the first skill's fold as the page loads, for the scene that shows a shut fold and an open one together
    /// (item 3564).
    var opensFirstFold: Bool = false

    var body: some View {
        SettingsScroll(title: String(localized: "Skills", comment: "Skills elsewhere: skills section")) {
            if let problem { FailureBanner(failure: problem, retry: nil) }
            LearnedSkillsSection()
            LoadedPage(state: state, retry: { Task { await load() } }) { found in
                GroupedSection(
                    header: String(localized: "From other AI apps", comment: "Skills: the section of the skills the Mac's other agents have"),
                    footer: found.skills.isEmpty
                        ? String(localized: "No other AI app on your Mac has a skill Dot does not.", comment: "Skills elsewhere: none found")
                        : String(localized: "An added skill is copied into Dot's skills and offered to its tasks from their next look.", comment: "Skills elsewhere: what adding a skill does")
                ) {
                    ForEach(found.skills) { skill in
                        DetailFold(
                            systemImage: nil, title: skill.name,
                            detail: skill.added || skill.used
                                ? String(localized: "In Dot", comment: "Skills elsewhere: Dot has it already") : skill.agent,
                            startsOpen: opensFirstFold && skill.id == found.skills.first?.id,
                            identifier: "elsewhere.skill.fold"
                        ) {
                            VStack(alignment: .leading, spacing: 0) {
                                Text(skillWords(skill)).textRole(.footnote).foregroundStyle(Tone.secondary)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                    .padding(.horizontal, Space.groupedGutter)
                                ToggleRow(
                                    systemImage: nil,
                                    title: String(localized: "Add to Dot", comment: "Skills elsewhere: the switch that adds a skill to Dot or takes it back"),
                                    description: nil,
                                    isOn: Binding(get: { skill.added || skill.used }, set: { on in Task { await change(skill, added: on) } }), footnote: nil
                                )
                                .disabled(busy || skill.used || (!skill.added && skill.refusal != nil))
                                .accessibilityIdentifier("elsewhere.skill")
                            }
                        }
                    }
                }
                if !found.servers.isEmpty {
                    GroupedSection(
                        header: String(localized: "Connected apps", comment: "Skills elsewhere: the MCP servers of other agents"),
                        footer: String(
                            localized: "A connected app is added on your Mac, as Dot runs its command outside the safe box. One you added can be taken back here.",
                            comment: "Skills elsewhere: why a server is added on the Mac alone")
                    ) {
                        ForEach(found.servers) { server in
                            if server.added {
                                ToggleRow(
                                    systemImage: nil, title: server.name, description: "\(server.agent) · \(server.reaches)",
                                    isOn: Binding(get: { true }, set: { on in if !on { Task { await takeBack(server) } } }), footnote: nil
                                )
                                .disabled(busy)
                            } else {
                                ListRow(
                                    systemImage: nil, title: server.name, description: server.refusal ?? "\(server.agent) · \(server.reaches)",
                                    accessory: .detail(server.used ? String(localized: "In Dot", comment: "Skills elsewhere: Dot has it already") : String(localized: "On your Mac", comment: "Skills elsewhere: added on the Mac alone")))
                            }
                        }
                    }
                }
            }
        }
        .task { await load() }
        .pullsToRefresh { await load() }
    }

    private func skillWords(_ skill: FoundSkill) -> String {
        if skill.used { return String(localized: "\(skill.agent) · Dot reads it already", comment: "Skills elsewhere: a skill whose folder Dot reads; the argument is the agent") }
        if let refusal = skill.refusal, !skill.added { return refusal }
        return skill.description.isEmpty ? skill.agent : "\(skill.agent) · \(skill.description)"
    }

    private func load() async {
        guard let fresh = await $reads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.skillsElsewhere() }
        }) else { return }
        state = fresh
    }

    private func change(_ skill: FoundSkill, added: Bool) async {
        await write { api throws(DaemonRequestError) in try await api.setSkillElsewhere(agent: skill.agent, name: skill.name, added: added) }
    }

    private func takeBack(_ server: FoundServer) async {
        await write { api throws(DaemonRequestError) in try await api.removeServerElsewhere(agent: server.agent, name: server.name) }
    }

    private func write(_ call: (DaemonAPI) async throws(DaemonRequestError) -> FoundElsewhere) async {
        guard !busy else { return }
        busy = true
        switch await model.write(call) {
        case .success(let found):
            state = .loaded(found)
            _ = reads.begin()
            problem = nil
        case .failure(let box): problem = box.failure
        }
        busy = false
    }
}
