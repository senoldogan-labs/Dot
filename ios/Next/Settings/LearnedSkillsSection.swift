import DotEngine
import SwiftUI

/// Settings › Skills: what Dot and its bots learned from their own work (item 3858). A bot's skill can be shared with
/// the others, a resting one used again, and each deleted. With none learned the section is not there.
struct LearnedSkillsSection: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var skills: [LearnedSkill] = []
    @State private var problem: SettingsFailure?
    @State private var busy: Bool = false
    @State private var deleting: LearnedSkill?

    var body: some View {
        VStack(alignment: .leading, spacing: Space.groupedGutter) {
            if let problem { FailureBanner(failure: problem, retry: { Task { await load() } }) }
            if !skills.isEmpty {
                GroupedSection(
                    header: String(localized: "Learned by Dot", comment: "Skills: the section of the skills Dot wrote from its own work"),
                    footer: String(localized: "Dot wrote these from its own work and reads them in similar tasks.", comment: "Skills: what a learned skill is")
                ) {
                    ForEach(skills) { skill in row(skill) }
                }
            }
        }
        .task { await load() }
        .confirmationDialog(
            String(localized: "Delete the skill “\(deleting?.name ?? "")”?", comment: "Skills: asks before a learned skill is deleted, the argument is its name"),
            isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }), titleVisibility: .visible, presenting: deleting
        ) { skill in
            Button(String(localized: "Delete", comment: "Schedule menu: delete"), role: .destructive) {
                Task {
                    await write { api throws(DaemonRequestError) in
                        // One in use may have the same name.
                        if skill.retired { return try await api.deleteRetiredSkill(skill.name) }
                        return try await api.deleteLearnedSkill(skill.name)
                    }
                }
            }
        } message: { _ in
            Text(String(localized: "Its steps cannot be brought back.", comment: "Skills: what deleting a learned skill does"))
        }
    }

    private func row(_ skill: LearnedSkill) -> some View {
        DetailFold(systemImage: nil, title: skill.name, detail: learnedSkillState(skill, bot: botName(skill)), identifier: "learned.skill.fold") {
            VStack(alignment: .leading, spacing: Space.s) {
                Text(skill.description).textRole(.footnote).foregroundStyle(Tone.secondary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, Space.groupedGutter)
                if skill.agentId != nil, !skill.retired {
                    ToggleRow(
                        systemImage: nil, title: String(localized: "Share with every bot", comment: "Skills: the switch that offers one bot's learned skill to all"),
                        description: nil,
                        isOn: Binding(
                            get: { skill.shared },
                            set: { on in Task { await write { api throws(DaemonRequestError) in try await api.shareLearnedSkill(skill.name, shared: on) } } }),
                        footnote: nil
                    )
                    .accessibilityIdentifier("learned.skill.share")
                }
                HStack(spacing: Space.s) {
                    if skill.resting, !skill.retired {
                        Button(String(localized: "Use again", comment: "Skills: offers a resting learned skill to tasks again")) {
                            Task { await write { api throws(DaemonRequestError) in try await api.wakeLearnedSkill(skill.name) } }
                        }
                        .buttonStyle(SecondaryButtonStyle())
                    }
                    Button(String(localized: "Delete", comment: "Schedule menu: delete")) { deleting = skill }
                        .buttonStyle(DestructiveButtonStyle())
                        .accessibilityIdentifier("learned.skill.delete")
                }
                .padding(.horizontal, Space.groupedGutter)
                .padding(.bottom, Space.groupedGutter)
            }
            .disabled(busy)
        }
    }

    private func botName(_ skill: LearnedSkill) -> String? {
        skill.agentId.flatMap { id in model.agents.first { $0.record.id == id }?.record.name }
    }

    private func load() async {
        switch await model.read({ api throws(DaemonRequestError) in try await api.learnedSkills() }) {
        case .loaded(let found):
            skills = found.items
            problem = nil
        case .failed(let failure): problem = failure
        case .loading: break
        }
    }

    /// Each answer is the list after the change.
    private func write(_ call: (DaemonAPI) async throws(DaemonRequestError) -> LearnedSkills) async {
        busy = true
        defer { busy = false }
        switch await model.write(call) {
        case .success(let found):
            skills = found.items
            problem = nil
        case .failure(let box): problem = box.failure
        }
    }
}

/// What a learned skill's row says at its end: that no task is offered it, or whose it is (pure).
func learnedSkillState(_ skill: LearnedSkill, bot: String?) -> String? {
    if skill.retired { return String(localized: "Not used any more", comment: "Skills: a learned skill Dot put aside for good") }
    if skill.resting { return String(localized: "Resting", comment: "Skills: a learned skill no task is offered for now") }
    return bot
}
