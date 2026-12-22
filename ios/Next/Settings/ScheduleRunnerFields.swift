import DotEngine
import SwiftUI

/// The editable identity does not depend on either catalog loading.
struct ScheduleRunner: Equatable {
    var agentId: String?
    var mode: String = "task"
    var modelRef: String?
    var effort: String?
}

struct ScheduleRunnerFields: View {
    @Binding var runner: ScheduleRunner
    let savedAgentId: String?
    let savedAgentName: String?
    @Environment(AppModel.self) private var model: AppModel
    @State private var agents: Loadable<[AgentSummary]> = .loading
    @State private var models: Loadable<[ProviderModels]> = .loading
    @State private var picking: ModelPick?

    private var problem: SettingsFailure? {
        if case .failed(let failure) = agents { return failure }
        if case .failed(let failure) = models { return failure }
        return nil
    }

    private func load() async {
        agents = await model.read { api throws(DaemonRequestError) in try await api.agents() }
        models = await model.read { api throws(DaemonRequestError) in try await api.models() }
    }

    /// Who runs it and how: the agent, task or research, the model and its reasoning.
    var body: some View {
        GroupedSection(
            header: String(localized: "How its tasks run", comment: "New schedule: the agent, mode and model its runs take"),
            footer: String(localized: "What is left on Default takes your Mac's setting, or the agent's, when it runs.", comment: "New schedule: what Default means")
        ) {
            Picker(String(localized: "Agent", comment: "New schedule: the agent its runs run as"), selection: $runner.agentId) {
                Text(verbatim: "Dot").tag(nil as String?)
                let available: [AgentSummary] = (agents.value ?? []).filter { $0.record.id != dotAgentId }
                if let id = savedAgentId, !available.contains(where: { $0.record.id == id }) {
                    Text(verbatim: savedAgentName ?? id).tag(Optional(id))
                }
                ForEach(available, id: \.record.id) { summary in Text(verbatim: summary.record.name).tag(Optional(summary.record.id)) }
            }
            .pickerRow()
            .accessibilityIdentifier("schedule.agent")
            .disabled(agents.value == nil)
            RadioRow(title: String(localized: "Task", comment: "New schedule mode: do the job"), description: String(localized: "Does the job", comment: "New schedule mode: what a task does"), isSelected: runner.mode == "task") { runner.mode = "task" }
            RadioRow(
                title: String(localized: "Research", comment: "New schedule mode: look things up"),
                description: String(localized: "Looks things up, changes nothing", comment: "New schedule mode: what research does"), isSelected: runner.mode == "research"
            ) { runner.mode = "research" }
            Button { pickModel() } label: {
                ListRow(
                    systemImage: nil, title: String(localized: "Model", comment: "New schedule: the model its runs use"), description: nil,
                    accessory: .detailAndChevron(modelDetail))
            }
            .buttonStyle(RowPressStyle())
            .accessibilityIdentifier("schedule.model")
            .disabled((models.value ?? []).isEmpty)
            if let problem {
                FailureBanner(failure: problem, macPlace: String(localized: "Settings › Scheduled tasks", comment: "Where on the Mac: the schedules"), retry: { Task { await load() } })
            }
        }
        .sheet(item: $picking) { pick in ModelPickerSheet(pick: pick, defaultRef: "") }
        .task { await load() }
    }

    private var modelDetail: String {
        guard let modelRef = runner.modelRef, !modelRef.isEmpty else { return String(localized: "Default", comment: "New schedule: the model or level left to the Mac") }
        let label: String = modelLabel(modelRef, in: models.value ?? [])
        return runner.effort.map { "\(label) · \(effortTitle($0))" } ?? label
    }

    private func pickModel() {
        picking = ModelPick(
            id: "schedule", title: String(localized: "Model", comment: "New schedule: the model its runs use"), current: runner.modelRef ?? "", effort: runner.effort ?? "",
            candidates: modelCandidates(models.value ?? []), none: String(localized: "Default model", comment: "New schedule: no model of its own"),
            macPlace: String(localized: "Settings › Scheduled tasks", comment: "Where on the Mac: the schedules")
        ) { ref, level in
            runner.modelRef = ref.isEmpty ? nil : ref
            // A level belongs to a model: with Default there is none to keep.
            runner.effort = ref.isEmpty || level?.isEmpty != false ? nil : level
            return nil
        }
    }
}
