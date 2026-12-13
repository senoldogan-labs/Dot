import DotEngine
import SwiftUI

/// The chat's settings (PLAN §24, owner-refs/ref-model-picker-1/2.png), opened from the composer's model chip and
/// before a new chat's first message, as inset groups the way iOS draws its settings (the owner's report of
/// 2026-11-27): How Dot works on top (the mode as a menu with what each does, goal mode and plan first, which a chat
/// has neither of; item 2204; developer mode's, item 3020), the recent models, Options (reasoning level as a menu, a choice for this message only
/// when the model offers one, fast mode only for a model that has it, approval mode), the providers as groups that fold (their mark, a count when folded), each model a row with its
/// provider's mark, "Default" under the daemon's main, a ✓ on the chosen one and a quiet ★ on a favourite (a long press
/// stars it; favourites float up); a floating "Find a model" search with a filter button; the switch to manage hidden
/// models. ✕ leaves the chat's picks as they were; ✓ keeps them (the stars and hidden models are the phone's, kept
/// at once).
struct ChatSettingsSheet: View {
    /// Off, developer mode (item 3020) leaves out How Dot works (the mode, goal mode, plan first) and the reasoning level,
    /// the choice for one message and fast mode: the sheet keeps the models and the approvals.
    @Environment(AppModel.self) private var app: AppModel
    let initial: ChatSettingsDraft
    let providers: [ProviderModels]
    /// The daemon's main model, approval mode and goal mode (`GET /api/status`), what "Default" means; `nil` until read.
    let defaults: ChatDefaults?
    /// Why the models could not be read, and how to read them again.
    let problem: String?
    let retry: () -> Void
    let confirm: (ChatSettingsDraft) -> Void
    let cancel: () -> Void
    @State private var draft: ChatSettingsDraft
    @State private var marks: ModelMarks = ModelMarks.read(.standard)
    @State private var query: String = ""
    @State private var filter: ModelFilter = .all
    @State private var managesHidden: Bool = false

    init(
        initial: ChatSettingsDraft, providers: [ProviderModels], defaults: ChatDefaults?, problem: String?, retry: @escaping () -> Void,
        confirm: @escaping (ChatSettingsDraft) -> Void, cancel: @escaping () -> Void
    ) {
        self.initial = initial
        self.providers = providers
        self.defaults = defaults
        self.problem = problem
        self.retry = retry
        self.confirm = confirm
        self.cancel = cancel
        _draft = State(initialValue: initial)
    }

    private var chosenRef: String? { effectiveModel(draft.choices, defaultRef: defaults?.model) }
    private var chosen: ModelOption? { providers.flatMap(\.models).first { $0.ref == chosenRef } }

    var body: some View {
        NavigationStack {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: Space.xl) {
                    // The mode, goal mode and plan first need no model: on top, at once, whatever the models' read does.
                    if query.isEmpty, app.developerMode { howDotWorks }
                    ModelCatalog(
                        providers: providers, use: RunModels.of(draft.choices), defaultRef: defaults?.model, chosenRef: chosenRef, query: query,
                        filter: filter, managesHidden: managesHidden, marks: $marks,
                        pick: { option in
                            draft.choices = picking(option, in: draft.choices)
                            draft.once = fittingOnce(draft.once, efforts: option.efforts)
                        }, problem: problem, retry: retry
                    ) {
                        // The approvals do not wait on the models.
                        if query.isEmpty { options }
                    }
                    if query.isEmpty { catalog }
                }
                .padding(.horizontal, Space.gutter)
                .padding(.top, Space.xs)
                .padding(.bottom, 96)
                .readableColumn()
            }
            .scrollDismissesKeyboard(.interactively)
            .background(Tone.sheet)
            .safeAreaInset(edge: .bottom) { ModelSearchBar(query: $query, filter: $filter) }
            .navigationTitle(String(localized: "Chat settings", comment: "Title of the chat's settings sheet: model, reasoning, approvals"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(role: .cancel, action: cancel) { AppLabel(String(localized: "Cancel", comment: "Edit sheet toolbar: discards the edits"), systemImage: "xmark", textStyle: .body) }
                        .accessibilityIdentifier("chatSettings.cancel")
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(role: .confirm) {
                        if let picked = draft.choices.model {
                            UserDefaults.standard.set(RecentModels.adding(picked, to: RecentModels.read(.standard)), forKey: RecentModels.key)
                        }
                        confirm(draft)
                    } label: { AppLabel(String(localized: "Done", comment: "Chat settings toolbar: keeps the picks"), systemImage: "checkmark", textStyle: .body) }
                        .accessibilityIdentifier("chatSettings.done")
                }
            }
        }
        .presentationDetents([.large])
        .presentationDragIndicator(.visible)
        .presentationBackground(Tone.sheet)
        .interactiveDismissDisabled(draft != initial)
        .tint(Tone.text)
    }

    // MARK: How Dot works, options and catalog

    private var mode: ChatModeChoice { ChatModeChoice.of(draft.choices) }

    /// How Dot works (the web's group of that name, item 2204): the mode as a menu of the four with what each does (the
    /// web's words), then, for any mode but a chat, goal mode and plan first as switches with what they do under them.
    @ViewBuilder private var howDotWorks: some View {
        InsetSection(header: String(localized: "How Dot works", comment: "Chat settings section: the mode, goal mode and plan first")) {
            ChoiceMenuRow(
                title: String(localized: "Mode", comment: "Chat settings row: the chat's mode (Auto, Task, Chat, Research)"),
                choices: ChatModeChoice.allCases.map { ChoiceMenuItem(value: $0, title: $0.title, hint: $0.hint, systemImage: $0.systemImage) },
                selection: Binding(
                    get: { mode },
                    set: { picked in
                        draft.choices = choosing(picked, in: draft.choices, providers: providers)
                        // The model may have gone back to the Mac's main: a choice for one message it lacks is put away.
                        draft.once = fittingOnce(draft.once, efforts: chosen?.efforts ?? [])
                        // A chat writes no plan: the web hides plan first for it and sends none.
                        if picked == .chat { draft.planFirst = false }
                    }))
                .accessibilityIdentifier("chatSettings.mode")
            if mode != .chat {
                ToggleRow(
                    systemImage: nil, title: String(localized: "Goal mode", comment: "Chat settings row: Dot keeps working until the goal is reached"),
                    description: String(localized: "Keep working until the goal is reached", comment: "Chat settings: what goal mode does"),
                    isOn: Binding(get: { goalModeShown }, set: { draft.choices = draft.choices.with(goalMode: $0) }))
                    .accessibilityIdentifier("chatSettings.goalMode")
                ToggleRow(
                    systemImage: nil, title: String(localized: "Plan first", comment: "Chat settings row: the next message writes its plan and asks before it changes anything"),
                    description: String(localized: "The next message writes its plan and asks before it changes anything.", comment: "Chat settings: what plan first does"),
                    isOn: $draft.planFirst)
                    .accessibilityIdentifier("chatSettings.planFirst")
            }
        }
    }

    /// Goal mode as the switch shows it: the chat's own, else the Mac's (`[agent] goal_mode`), and before the Mac's is
    /// read the packaged default, on, as the web's switch shows it (`GOAL_MODE_DEFAULT`, runmodes.js). Left to the Mac, the
    /// choice stays `nil`, so a later change of the Mac's default still applies.
    private var goalModeShown: Bool { draft.choices.goalMode ?? defaults?.goalMode ?? true }

    /// The options as one inset group (the owner's report of 2026-11-27): only what the chosen model has. The level is a
    /// menu of its own levels in full words; a choice for this message only when the model has its level; fast mode shows
    /// only for a model that has it; the approvals open their page.
    @ViewBuilder private var options: some View {
        InsetSection(header: String(localized: "Options", comment: "Chat settings section: reasoning, fast mode, approvals, plan first")) {
            if app.developerMode { modelOptions }
            NavigationLink {
                approvalsPage
            } label: {
                ListRow(
                    systemImage: nil, title: String(localized: "Approvals", comment: "Chat settings row: the approval mode the run works under"), description: nil,
                    accessory: .detailAndChevron(approvalWords(draft.choices.approvals)))
            }
            .buttonStyle(RowPressStyle())
            .accessibilityIdentifier("chatSettings.approvals")
        }
    }

    /// The chosen model's own options (developer mode's, item 3020): the reasoning level, the choice for one message and
    /// fast mode, each only when the model has it.
    @ViewBuilder private var modelOptions: some View {
        if let chosen, chosen.efforts.count >= 2 {
            MenuPickerRow(
                title: String(localized: "Reasoning", comment: "Chat settings row: the model's reasoning level"),
                choices: [MenuChoice(value: String?.none, title: defaultLevelWords(chosen))]
                    + chosen.efforts.map { MenuChoice(value: String?.some($0), title: effortTitle($0)) },
                selection: effortBinding(chosen))
                .accessibilityIdentifier("chatSettings.reasoning")
        } else if chosen == nil, let effort = draft.choices.effort {
            // The models could not be read: the level held is shown, to change once they are.
            ListRow(systemImage: nil, title: String(localized: "Reasoning", comment: "Chat settings row: the model's reasoning level"), description: nil, accessory: .detail(effortTitle(effort)))
        }
        if let chosen, !OneMessage.offered(efforts: chosen.efforts).isEmpty {
            ChoiceMenuRow(
                title: String(localized: "This message only", comment: "Chat settings row: a choice for the next message alone (Ultrathink, Ultracode)"),
                choices: [ChoiceMenuItem(value: String?.none, title: String(localized: "Off", comment: "Chat settings: no choice for one message"), hint: nil, systemImage: nil)]
                    + OneMessage.offered(efforts: chosen.efforts).map {
                        ChoiceMenuItem(value: String?.some($0.rawValue), title: oneMessageTitle($0), hint: oneMessageHint($0), systemImage: oneMessageSymbol($0))
                    },
                selection: $draft.once)
                .accessibilityIdentifier("chatSettings.once")
        }
        if chosen?.fastMode == true {
            ToggleRow(
                systemImage: nil, title: String(localized: "Fast mode", comment: "Chat settings row: the model's fast mode"), description: nil,
                isOn: Binding(get: { draft.choices.speed == "fast" }, set: { draft.choices = draft.choices.with(speed: $0 ? "fast" : "standard") }))
                .accessibilityIdentifier("chatSettings.fast")
        }
    }

    /// The icon of a choice for one message, the web's (`sparkle`, `branch`).
    private func oneMessageSymbol(_ choice: OneMessage) -> String {
        switch choice {
        case .ultrathink: "sparkle"
        case .ultracode: "arrow.triangle.branch"
        }
    }

    @ViewBuilder private var catalog: some View {
        InsetSection(header: nil) {
            ToggleRow(
                systemImage: nil, title: String(localized: "Manage hidden models", comment: "Chat settings row: shows every model with a switch to hide it"),
                description: managesHidden
                    ? String(localized: "Tap the eye of a model to hide it from this list or show it again.", comment: "Chat settings: how hiding a model works")
                    : nil,
                isOn: $managesHidden)
                .accessibilityIdentifier("chatSettings.manageHidden")
        }
    }

    /// The level left to the model: its own default named when the daemon says it ("Default (High)").
    private func defaultLevelWords(_ option: ModelOption) -> String {
        guard let level = option.defaultEffort else {
            return String(localized: "Default level", comment: "Chat settings: the reasoning segment that leaves the level to the model's default")
        }
        return String(localized: "Default (\(effortTitle(level)))", comment: "Chat settings: the reasoning choice that leaves the level to the model; the argument is the model's own level")
    }

    /// The chosen model's level: the one picked, or `nil` for Default level (the configured level on it).
    private func effortBinding(_ option: ModelOption) -> Binding<String?> {
        Binding(
            get: { draft.choices.effort },
            set: { draft.choices = draft.choices.with(model: draft.choices.model ?? option.ref, effort: $0) })
    }

    private var approvalsPage: some View {
        SettingsScroll(title: String(localized: "Approvals", comment: "Chat settings row: the approval mode the run works under")) {
            GroupedSection(header: nil, footer: String(localized: "Free mode is switched for all of Dot in Settings › Permissions.", comment: "Chat settings: free mode is not a chat's choice")) {
                RadioRow(title: approvalWords(nil), description: macApprovalWords, isSelected: draft.choices.approvals == nil) {
                    draft.choices = draft.choices.with(approvals: nil)
                }
                ForEach(ApprovalChoice.allCases, id: \.self) { choice in
                    RadioRow(title: choice.title, description: choice.hint, isSelected: draft.choices.approvals == choice.rawValue) {
                        draft.choices = draft.choices.with(approvals: choice.rawValue)
                    }
                    .accessibilityIdentifier("chatSettings.approval.\(choice.rawValue)")
                }
            }
        }
        .background(Tone.sheet)
    }

    /// The Mac's own approval mode by name, under "Dot's setting" on the Approvals page; `nil` until it is read.
    private var macApprovalWords: String? {
        defaults.flatMap { ApprovalChoice(rawValue: $0.approvals) }?.title
    }

    private func approvalWords(_ approvals: String?) -> String {
        if let approvals, let choice = ApprovalChoice(rawValue: approvals) { return choice.title }
        // The Mac's own mode is named on the Approvals page; the row keeps to two words, so it is never cut.
        return String(localized: "Dot's setting", comment: "Chat settings: the approval mode configured on the Mac")
    }
}

/// What "Default" means in the chat's settings: the daemon's main model, approval mode and goal mode.
struct ChatDefaults: Equatable, Sendable {
    let model: String
    let approvals: String
    let goalMode: Bool
}

/// One choice of a `ChoiceMenuRow`: its value, its name, what it does (`nil` for nothing to say) and its icon.
struct ChoiceMenuItem<Value: Hashable>: Identifiable {
    let value: Value
    let title: String
    let hint: String?
    let systemImage: String?
    var id: Value { value }
}

/// A row whose value is one of a few choices that each need a word of what they do (the chat's mode, a choice for one
/// message): drawn as `MenuPickerRow` (the title, the chosen value and ↕; at the accessibility sizes the value under the
/// title), and a tap opens the system's menu, each choice with its icon, its name and what it does under it, ✓ on the
/// chosen one. One tap picks: no page is pushed and nothing in the sheet moves while the menu is open.
struct ChoiceMenuRow<Value: Hashable>: View {
    let title: String
    let choices: [ChoiceMenuItem<Value>]
    @Binding var selection: Value
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize

    var body: some View {
        Menu {
            // Toggles, not a Picker: a Picker's items drop the second line, and what each choice does is the point here.
            ForEach(choices) { choice in
                Toggle(isOn: Binding(get: { selection == choice.value }, set: { on in if on { selection = choice.value } })) {
                    // The system menu's item: its icon and name, then its second line (the Label and a Text after it).
                    if let systemImage = choice.systemImage {
                        AppMenuLabel(choice.title, systemImage: systemImage)
                    } else {
                        Text(choice.title)
                    }
                    if let hint = choice.hint { Text(hint) }
                }
            }
        } label: {
            HStack(spacing: Space.s) {
                if dynamicTypeSize.isAccessibilitySize {
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        Text(title).textRole(.body).foregroundStyle(Tone.text)
                        Text(chosenTitle).textRole(.footnote).foregroundStyle(Tone.secondary)
                    }
                    Spacer(minLength: 0)
                } else {
                    Text(title).textRole(.body).foregroundStyle(Tone.text)
                    Spacer(minLength: Space.s)
                    Text(chosenTitle).textRole(.body).foregroundStyle(Tone.secondary).lineLimit(1)
                }
                Symbol(name: "chevron.up.chevron.down", context: .chevron).foregroundStyle(Tone.glyph)
            }
            .padding(.horizontal, Space.groupedGutter)
            .padding(.vertical, Space.s)
            .frame(minHeight: Metric.row)
            .contentShape(Rectangle())
        }
        .buttonStyle(RowPressStyle())
        .accessibilityLabel(title)
        .accessibilityValue(chosenTitle)
    }

    private var chosenTitle: String { choices.first { $0.value == selection }?.title ?? "" }
}
