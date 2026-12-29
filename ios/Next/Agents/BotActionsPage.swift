import DotEngine
import SwiftUI

/// A bot's actions, picked on the phone (item 3628 slice 2), as the web's bot form picks them: All actions over
/// every action the Mac offers, a switch a row, and Save in the toolbar. The picks themselves are the pure
/// `ToolPicks` rule (slice 1); this page only draws them and sends the one update. Save stands enabled whatever
/// is ticked: a saved name the Mac no longer offers keeps its ticked row with the daemon's refusal beside it
/// ("a bot names actions that do not exist here"), so the owner sees to untick it instead of Save going quiet;
/// a grant or a renamed tool the daemon keeps as it is, and only the save itself can tell them apart. Nothing
/// picked says the web's sentence and sends nothing, as an empty list would keep the saved actions.
struct BotActionsPage: View {
    let record: AgentRecordView
    /// The bot page reads itself again after a save, so its Actions row says the new count.
    let saved: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var state: Loadable<ToolPicks> = .loading
    @State private var saving: Bool = false
    @State private var problem: SettingsFailure?

    var body: some View {
        SettingsScroll(title: String(localized: "Actions", comment: "Agents: the tools an agent may use")) {
            if let problem { FailureBanner(failure: problem, retry: nil) }
            LoadedPage(state: state, retry: { Task { await load() } }) { picks in
                GroupedSection(
                    header: nil,
                    footer: String(
                        localized: "Pick the actions it may use, or All actions for every one.",
                        comment: "Bot actions: the section footer, what to pick")
                ) {
                    ToggleRow(
                        systemImage: nil,
                        title: String(localized: "All actions", comment: "Agents: every tool"),
                        description: picks.widens
                            ? String(localized: "Every action, and any added later", comment: "Bot actions: All actions ticked")
                            : String(localized: "\(picks.picked.filter { picks.offered.contains($0) }.count) of \(picks.offered.count)", comment: "Bot actions: how many of the offered actions stand ticked"),
                        // On exactly when a save gives every action, so a named set covering every offered action
                        // opens off and one tap widens it.
                        isOn: Binding(get: { picks.widens }, set: { on in update { $0.setAll(on) } }),
                        footnote: nil
                    )
                    .disabled(saving)
                    .accessibilityIdentifier("agents.actions.all")
                    ForEach(picks.rows) { row in
                        ToggleRow(
                            systemImage: nil, title: row.name, description: nil,
                            isOn: Binding(
                                get: { picks.ticked.contains(row.name) },
                                set: { on in update { $0.setTicked(row.name, on) } }),
                            footnote: row.offered ? nil : legacyWords(row.name, ticked: picks.ticked.contains(row.name), widens: picks.widens)
                        )
                        .disabled(saving)
                        .accessibilityIdentifier("agents.actions.\(row.name)")
                    }
                }
            }
        }
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                Button(String(localized: "Save", comment: "Edit sheet toolbar: keeps the edits")) { Task { await save() } }
                    .disabled(saving || state.value == nil)
                    .accessibilityIdentifier("agents.actions.save")
            }
        }
        .task { await load() }
    }

    /// Under a saved name the Mac no longer offers, as the daemon will read it on save: unticked, only that it is
    /// no longer offered, as nothing is refused then; every action leaves the name behind, grant or not, as no
    /// names are sent; a grant of one action (`memory_save` and its kin), a renamed tool and one that is gone it keeps; otherwise
    /// its refusal and what to do.
    private func legacyWords(_ name: String, ticked: Bool, widens: Bool) -> String {
        if !ticked { return String(localized: "No longer offered", comment: "Bot actions: an action the Mac no longer offers") }
        if widens {
            return String(
                localized: "No longer offered. All actions leaves it behind.",
                comment: "Bot actions: a ticked action no longer offered, left behind by All actions")
        }
        // The names the daemon keeps as they are: ACTION_GRANTS, RENAMED_TOOLS and REMOVED_TOOLS in
        // src/dotagent/tools/registry.py. A name added there must be added here too.
        let kept: Set<String> = [
            "memory_save", "memory_update", "memory_forget", "scope_add", "scope_list", "schedule_watch",
            "web_crawl", "web_extract", "todo_add", "todo_drop", "read_agent_chat",
            "browser_action_run", "browser_action_save", "consult", "track_coding_work", "react",
        ]
        if kept.contains(name) {
            return String(
                localized: "No longer offered. Your Mac keeps it as it is.",
                comment: "Bot actions: a ticked action the Mac no longer offers but keeps, a grant or a renamed tool")
        }
        return String(
            localized: "No longer offered. Your Mac refuses it: it does not exist there. Untick it to save.",
            comment: "Bot actions: a ticked action the Mac no longer offers, and the daemon's refusal")
    }

    private func update(_ change: (inout ToolPicks) -> Void) {
        guard var picks: ToolPicks = state.value else { return }
        change(&picks)
        state = .loaded(picks)
    }

    private func load() async {
        let savedTools: [String] = record.tools
        state = await model.read { api throws(DaemonRequestError) in
            ToolPicks(offered: try await api.tools(), saved: savedTools)
        }
    }

    /// Keeps the picks on the Mac in the one update, every other field exactly as saved. Nothing picked is said,
    /// not sent; a refusal (a ticked name that no longer exists there) stands at the top and the picks stay as
    /// ticked, so the owner unticks that row and saves again.
    private func save() async {
        guard let picks: ToolPicks = state.value, !saving else { return }
        let tools: [String]?
        switch picks.save {
        case .everyTool: tools = nil
        case .named(let names): tools = names
        case .nonePicked:
            // Its own sentence, not the section footer's repeated at the top of the same screen (item 3996).
            problem = .other(String(
                localized: "Nothing is picked. Pick at least one action, or All actions.",
                comment: "Bot actions: saving with nothing picked"))
            return
        }
        saving = true
        let request: AgentRequest = AgentRequest.changing(record, tools: tools)
        switch await model.write({ api throws(DaemonRequestError) in try await api.updateAgent(record.id, request) }) {
        case .success:
            problem = nil
            saved()
            await model.loadAgents()
            dismiss()
        case .failure(let box):
            problem = box.failure
            saving = false
        }
    }
}
