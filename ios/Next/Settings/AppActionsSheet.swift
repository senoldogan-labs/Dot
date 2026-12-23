import DotEngine
import SwiftUI

/// Connect apps › an app › Choose its actions (item 3858): every action the app has, those that are on offered to Dot's
/// tasks. Save connects the app again with the choice, so the sheet stands still until the Mac answered.
struct AppActionsSheet: View {
    let server: String
    let saved: () async -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var offered: Loadable<OfferedActions> = .loading
    @State private var pick: ActionPick?
    @State private var saving: Bool = false
    @State private var problem: SettingsFailure?

    private var macPlace: String { String(localized: "Settings › Connect apps", comment: "Where on the Mac: the Connect apps page") }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.groupedGutter) {
                if let problem { FailureBanner(failure: problem, macPlace: macPlace, retry: nil) }
                LoadedPage(state: offered, macPlace: macPlace, retry: { Task { await load() } }) { found in
                    if let pick { list(found, pick) }
                }
            }
            .padding(Space.gutter)
            .readableColumn()
        }
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                if saving {
                    ProgressView().accessibilityLabel(String(localized: "Saving…", comment: "A sheet's change is on its way to the Mac"))
                } else {
                    Button { Task { await save() } } label: {
                        AppLabel(String(localized: "Save", comment: "Edit sheet toolbar: keeps the edits"), systemImage: "checkmark", textStyle: .body)
                    }
                    .disabled(pick?.canSave != true)
                    .accessibilityIdentifier("connect.actions.save")
                }
            }
        }
        .fullSheet(title: String(localized: "Actions", comment: "Connect apps: the title of the sheet of an app's actions"), busy: saving) { dismiss() }
        .interactiveDismissDisabled(saving)
        .task { await load() }
    }

    private func list(_ found: OfferedActions, _ pick: ActionPick) -> some View {
        GroupedSection(
            header: nil,
            footer: pick.on.isEmpty
                ? String(localized: "Leave at least one action on. To use none of them, disconnect the app.", comment: "Connect apps: why no action at all cannot be saved")
                : String(localized: "Tasks that start after you save are offered only the actions that are on.", comment: "Connect apps: what the choice of an app's actions does")
        ) {
            ToggleRow(
                systemImage: nil, title: String(localized: "All actions", comment: "Connect apps: the switch over every action of an app"), description: nil,
                isOn: Binding(get: { pick.all }, set: { on in self.pick?.setAll(on) }), footnote: nil
            )
            .accessibilityIdentifier("connect.actions.all")
            ForEach(found.tools) { action in
                ToggleRow(
                    systemImage: nil, title: action.name, description: firstLine(action.description),
                    isOn: Binding(get: { pick.on.contains(action.name) }, set: { on in self.pick?.set(action.name, on) }), footnote: nil)
            }
        }
        .disabled(saving)
    }

    /// An app describes its actions to a model, at length; the first line says what one does.
    private func firstLine(_ words: String) -> String? {
        words.split(whereSeparator: \.isNewline).first.map { String($0.prefix(140)) }
    }

    private func load() async {
        offered = await model.read { api throws(DaemonRequestError) in try await api.offeredActions(of: server) }
        pick = offered.value.map(ActionPick.init)
    }

    private func save() async {
        guard let chosen: [String] = pick?.chosen else { return }
        saving = true
        problem = nil
        defer { saving = false }
        AccessibilityNotification.Announcement(String(localized: "Saving…", comment: "A sheet's change is on its way to the Mac")).post()
        switch await model.write({ api throws(DaemonRequestError) in try await api.chooseActions(chosen, of: server) }) {
        case .success:
            await saved()
            dismiss()
        case .failure(let box): problem = box.failure
        }
    }
}
