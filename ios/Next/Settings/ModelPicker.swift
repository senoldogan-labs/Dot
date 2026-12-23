import DotEngine
import SwiftUI

/// The levels a model offers, or every level when it names none (the daemon checks the level it is given).
func effortChoices(_ ref: String, in options: [ProviderModels]) -> [String] {
    for provider in options {
        if let model = provider.models.first(where: { $0.ref == ref }), model.efforts.count >= 2 { return model.efforts }
    }
    return ["low", "medium", "high", "xhigh", "max"]
}

/// The models of `options` a run may be given: those that use actions (a run needs them), by provider, providers left
/// empty dropped but the Ollama on the Mac, which keeps its Pull (pure).
func modelCandidates(_ options: [ProviderModels]) -> [ProviderModels] {
    options.compactMap { provider in
        let fit: [ModelOption] = provider.models.filter { $0.tools != false }
        // The Ollama on the Mac stays, though it has no model for the use, with its Pull (item 2203).
        if provider.provider == ollamaProvider, provider.pull == true {
            return ProviderModels(provider: provider.provider, models: fit, error: nil, pull: true, missing: provider.missing)
        }
        return fit.isEmpty ? nil : ProviderModels(provider: provider.provider, models: fit, error: nil)
    }
}

/// The models a task may be started again on: those a run may be given, but the one that declined it (pure).
func otherModels(_ options: [ProviderModels], than declined: String) -> [ProviderModels] {
    modelCandidates(
        options.map { provider in
            ProviderModels(
                provider: provider.provider, models: provider.models.filter { $0.ref != declined }, error: provider.error, pull: provider.pull, missing: provider.missing)
        })
}

/// The label of a model reference, from the daemon's list; the reference itself when the list does not hold it.
func modelLabel(_ ref: String, in options: [ProviderModels]) -> String {
    guard !ref.isEmpty else { return String(localized: "Not set", comment: "Models: no model chosen") }
    for provider in options { if let model = provider.models.first(where: { $0.ref == ref }) { return model.label } }
    return ref
}

/// A choice the picker sheet makes: which model, under which title, and how the Mac takes it.
struct ModelPick: Identifiable {
    let id: String
    let title: String
    let current: String
    /// The level of reasoning chosen with the model; `nil` when the choice has none.
    let effort: String?
    let candidates: [ProviderModels]
    /// The choice that names no model of its own ("Default model"), saved as ""; `nil` when every choice is a
    /// model.
    let none: String?
    /// Where the same choice stands on the Mac, for a refused save.
    let macPlace: String
    let save: @MainActor (String, String?) async -> SettingsFailure?
}

/// Settings' model picker (PLAN §24, owner-refs/ref-model-picker-1/2.png) on the app's one model catalog
/// (`ModelCatalog`, as the chat's settings): the recent models, the providers as folding groups with their marks,
/// Default, ✓ and ★, the search with its filter, hidden models; under them the level of reasoning when the choice has
/// one, the chosen model's own levels as a menu. ✕ drops the pick, ✓ writes it to the Mac.
struct ModelPickerSheet: View {
    let pick: ModelPick
    let defaultRef: String
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var chosen: String = ""
    @State private var effort: String = ""
    @State private var marks: ModelMarks = ModelMarks.read(.standard)
    @State private var query: String = ""
    @State private var filter: ModelFilter = .all
    @State private var saving: Bool = false
    @State private var problem: SettingsFailure?

    var body: some View {
        NavigationStack {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: Space.xl) {
                    if let problem { FailureBanner(failure: problem, macPlace: pick.macPlace, retry: nil) }
                    ModelCatalog(
                        providers: pick.candidates, use: .tools, defaultRef: defaultRef.isEmpty ? nil : defaultRef, chosenRef: chosen.isEmpty ? nil : chosen,
                        query: query, filter: filter, managesHidden: false, marks: $marks, pick: { option in choose(option) }, problem: nil, retry: {}
                    ) {
                        if query.isEmpty, let none = pick.none { noneRow(none) }
                        if query.isEmpty, pick.effort != nil, !chosen.isEmpty { reasoning }
                    }
                }
                .padding(.horizontal, Space.gutter)
                .padding(.top, Space.xs)
                .padding(.bottom, 96)
                .readableColumn()
            }
            .scrollDismissesKeyboard(.interactively)
            .background(Tone.sheet)
            .safeAreaInset(edge: .bottom) { ModelSearchBar(query: $query, scope: .groups($filter)) }
            .navigationTitle(pick.title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button { dismiss() } label: { AppLabel(String(localized: "Cancel", comment: "Edit sheet toolbar: discards the edits"), systemImage: "xmark", textStyle: .body) }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button { Task { await commit() } } label: { AppLabel(String(localized: "Save", comment: "Edit sheet toolbar: keeps the edits"), systemImage: "checkmark", textStyle: .body) }
                        .disabled(saving || !changed)
                }
            }
        }
        .presentationDetents([.large])
        .presentationDragIndicator(.visible)
        .presentationBackground(Tone.sheet)
        .interactiveDismissDisabled(saving)
        .tint(Tone.text)
        .onAppear {
            chosen = pick.current
            effort = pick.effort ?? ""
        }
    }

    private var changed: Bool { chosen != pick.current || (pick.effort != nil && effort != pick.effort) }

    /// A pick keeps the level when the model has it, else takes the model's own default.
    private func choose(_ option: ModelOption) {
        chosen = option.ref
        if pick.effort != nil, !effortChoices(option.ref, in: pick.candidates).contains(effort) { effort = option.defaultEffort ?? "medium" }
    }

    /// The choice of no model of its own, ✓ while it stands.
    private func noneRow(_ title: String) -> some View {
        InsetSection(header: nil) {
            Button { chosen = "" } label: {
                HStack(spacing: Space.s) {
                    Text(title).textRole(.body).foregroundStyle(Tone.text)
                    Spacer(minLength: Space.s)
                    Image(systemName: "checkmark").font(.system(.callout, weight: .semibold)).foregroundStyle(Tone.text)
                        .opacity(chosen.isEmpty ? 1 : 0).accessibilityHidden(true)
                }
                .padding(.horizontal, Space.groupedGutter)
                .frame(minHeight: Metric.row)
                .contentShape(Rectangle())
            }
            .buttonStyle(RowPressStyle())
            .accessibilityAddTraits(chosen.isEmpty ? [.isSelected] : [])
            .accessibilityIdentifier("modelPicker.none")
        }
    }

    /// The level of reasoning: the chosen model's levels as a menu in full words (as the chat's settings).
    private var reasoning: some View {
        InsetSection(header: String(localized: "Options", comment: "Model picker: the options under the models")) {
            MenuPickerRow(
                title: String(localized: "Reasoning", comment: "Model picker: the level of reasoning"),
                choices: effortChoices(chosen, in: pick.candidates).map { MenuChoice(value: $0, title: effortTitle($0)) },
                selection: $effort)
                .accessibilityIdentifier("modelPicker.reasoning")
        }
    }

    private func commit() async {
        saving = true
        problem = await pick.save(chosen, pick.effort == nil ? nil : effort)
        saving = false
        if problem == nil { dismiss() }
    }
}
