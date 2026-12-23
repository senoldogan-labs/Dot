import DotEngine
import SwiftUI

/// The composer's model catalog and per-chat options. Selection is a draft until Done; model favourites and
/// hidden rows are phone preferences and are saved immediately.
struct ChatSettingsSheet: View {
    /// Off, developer mode (item 3020) leaves out How Dot works (the mode, goal mode, plan first) and the reasoning level,
    /// the choice for one message and fast mode: the sheet keeps the models and the approvals.
    @Environment(AppModel.self) private var app: AppModel
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    let initial: ChatSettingsDraft
    let providers: [ProviderModels]
    /// The daemon's main model, approval mode and goal mode (`GET /api/status`), what "Default" means; `nil` until read.
    let defaults: ChatDefaults?
    /// A new chat's standing choices (item 3582): a model picked here opens on its kept level and the standing
    /// speed. `nil` in an existing chat, whose choices are its own.
    let standing: StandingChoices?
    /// Why the models could not be read, and how to read them again.
    let problem: String?
    let retry: () -> Void
    let confirm: (ChatSettingsDraft) -> Void
    let cancel: () -> Void
    @State private var draft: ChatSettingsDraft
    @State private var marks: ModelMarks = ModelMarks.read(.standard)
    @State private var query: String = ""
    @State private var lane: ComposerModelLane?
    @State private var managesHidden: Bool = false
    /// Latched at the first layout: whether this sheet is too short for the card and a filling panel together.
    /// Latched, so the keyboard shrinking the sheet does not flip the layout under the search.
    @State private var shortSheet: Bool?

    init(
        initial: ChatSettingsDraft, providers: [ProviderModels], defaults: ChatDefaults?, standing: StandingChoices?,
        problem: String?, retry: @escaping () -> Void, confirm: @escaping (ChatSettingsDraft) -> Void, cancel: @escaping () -> Void
    ) {
        self.initial = initial
        self.providers = providers
        self.defaults = defaults
        self.standing = standing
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
            // Item 3568 slice 2: the panel fills the height the Options card and the search leave, and the rail and
            // the list scroll inside it; the draft stays behind Done in the title bar. At an accessibility size or on
            // a short sheet the card alone can outgrow the sheet, so the whole sheet scrolls and the panel keeps its
            // ideal height instead of squeezing the card off the foot.
            GeometryReader { _ in
                if query.isEmpty, dynamicTypeSize >= .xxxLarge || shortSheet == true {
                    ScrollView { sheetContent }
                } else {
                    sheetContent.frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                }
            }
            .onGeometryChange(for: CGFloat.self, of: { $0.size.height }) { height in
                if shortSheet == nil { shortSheet = height < (app.developerMode ? 720 : 420) }
            }
            // Item 3623: the first typed character swaps the layout above and builds the browser again, so the rule
            // that a new search starts across routes lives on the sheet, whose state stands through the swap.
            .onChange(of: query) { old, new in
                if old.isEmpty, !new.isEmpty, lane != .favourites, lane != .free { lane = .all }
            }
            .scrollDismissesKeyboard(.interactively)
            .background(Tone.sheet)
            .safeAreaInset(edge: .bottom) { ModelSearchBar(query: $query, scope: .composer($lane)).modifier(FloatingFootGround(ground: Tone.sheet)) }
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

    private var sheetContent: some View {
        VStack(alignment: .leading, spacing: Space.m) {
            ModelCatalog(
                providers: providers, use: RunModels.of(draft.choices), defaultRef: defaults?.model, chosenRef: chosenRef, query: query,
                filter: lane?.filter ?? .all, managesHidden: managesHidden, marks: $marks,
                pick: { option in
                    draft.choices = picking(option, in: draft.choices)
                    if let standing { draft.choices = standing.applying(to: draft.choices, model: option) }
                    draft.once = fittingOnce(draft.once, efforts: option.efforts)
                }, problem: problem, retry: retry, composerLane: $lane
            ) {
                // The options remain available if the model list cannot be loaded.
                if query.isEmpty { options }
            }
        }
        .padding(.horizontal, Space.gutter)
        .padding(.top, Space.xs)
        .padding(.bottom, Space.s)
        .readableColumn()
    }

    // MARK: How Dot works, options and catalog

    private var mode: ChatModeChoice { ChatModeChoice.of(draft.choices) }

    /// Changing the mode also controls whether a goal and a plan can be chosen.
    @ViewBuilder private var howDotWorks: some View {
        Group {
            ChoiceMenuRow(
                title: String(localized: "Mode", comment: "Chat settings row: the chat's mode (Auto, Task, Chat, Research)"),
                choices: ChatModeChoice.allCases.map { ChoiceMenuItem(value: $0, title: $0.title, hint: $0.hint, systemImage: $0.systemImage) },
                selection: Binding(
                    get: { mode },
                    set: { picked in
                        let before: String? = draft.choices.model
                        let goalBefore: Bool? = draft.choices.goalMode
                        draft.choices = choosing(picked, in: draft.choices, providers: providers)
                        // A model that only chats went back to the daemon's main: its kept level and speed stand.
                        if let standing, before != nil, draft.choices.model == nil, let option = chosen {
                            draft.choices = standing.applying(to: draft.choices, model: option)
                        }
                        // The model may have gone back to the Mac's main: a choice for one message it lacks is put away.
                        draft.once = fittingOnce(draft.once, efforts: chosen?.efforts ?? [])
                        // A chat writes no plan: the web hides plan first for it and sends none. A new chat's kept
                        // plan first and goal mode stand through a chat pick, for another mode (item 3582); a chat
                        // sends neither.
                        if picked == .chat, standing == nil { draft.planFirst = false }
                        if picked == .chat, standing != nil, let goalBefore {
                            let held: ChatChoices = draft.choices
                            draft.choices = ChatChoices(
                                mode: held.mode, model: held.model, effort: held.effort, speed: held.speed,
                                approvals: held.approvals, goalMode: goalBefore)
                        }
                    }))
                .accessibilityIdentifier("chatSettings.mode")
            if mode != .chat {
                ToggleRow(
                    systemImage: nil, title: String(localized: "Goal mode", comment: "Chat settings row: Dot keeps working until the goal is reached"),
                    description: String(localized: "Keep working until the goal is reached", comment: "Chat settings: what goal mode does"),
                    isOn: Binding(get: { goalModeShown }, set: { draft.choices = draft.choices.with(goalMode: $0) }), footnote: nil)
                    .accessibilityIdentifier("chatSettings.goalMode")
                ToggleRow(
                    systemImage: nil, title: String(localized: "Plan first", comment: "Chat settings row: the next message writes its plan and asks before it changes anything"),
                    description: String(localized: "The next message writes its plan and asks before it changes anything.", comment: "Chat settings: what plan first does"),
                    isOn: $draft.planFirst, footnote: nil)
                    .accessibilityIdentifier("chatSettings.planFirst")
            }
        }
    }

    /// Goal mode as the switch shows it: the chat's own, else the Mac's (`[agent] goal_mode`), and before the Mac's is
    /// read the packaged default, on, as the web's switch shows it (`GOAL_MODE_DEFAULT`, runmodes.js). Left to the Mac, the
    /// choice stays `nil`, so a later change of the Mac's default still applies.
    private var goalModeShown: Bool { draft.choices.goalMode ?? defaults?.goalMode ?? true }

    /// The options as one card under the panel (item 3568 slice 2): only what the chosen model has. The level and the
    /// approvals are inline menu rows — a tap opens the menu in place, nothing is pushed — fast mode shows only for a
    /// model that has it, and managing the hidden models is the card's last row, not a card of its own.
    @ViewBuilder private var options: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            InsetSection(header: String(localized: "Options", comment: "Chat settings section: reasoning, fast mode, approvals, plan first")) {
                if app.developerMode {
                    modelOptions
                    howDotWorks
                }
                ChoiceMenuRow(
                    title: String(localized: "Approvals", comment: "Chat settings row: the approval mode the run works under"),
                    choices: [ChoiceMenuItem(value: String?.none, title: approvalWords(nil), hint: macApprovalWords, systemImage: nil)]
                        + ApprovalChoice.allCases.map { ChoiceMenuItem(value: String?.some($0.rawValue), title: $0.title, hint: $0.hint, systemImage: nil) },
                    selection: Binding(get: { draft.choices.approvals }, set: { draft.choices = draft.choices.with(approvals: $0) }))
                    .accessibilityIdentifier("chatSettings.approvals")
                ToggleRow(
                    systemImage: nil, title: String(localized: "Manage hidden models", comment: "Chat settings row: shows every model with a switch to hide it"),
                    description: managesHidden
                        ? String(localized: "Tap the eye of a model to hide it from this list or show it again.", comment: "Chat settings: how hiding a model works")
                        : nil,
                    isOn: $managesHidden, footnote: nil)
                    .accessibilityIdentifier("chatSettings.manageHidden")
            }
            Text(String(localized: "Free mode is switched for all of Dot in Settings › Access › How Dot asks.", comment: "Chat settings: free mode is not a chat's choice"))
                .textRole(.footnote).foregroundStyle(Tone.secondary)
                .padding(.horizontal, Space.groupedGutter)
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
                isOn: Binding(get: { draft.choices.speed == "fast" }, set: { draft.choices = draft.choices.with(speed: $0 ? "fast" : "standard") }), footnote: nil)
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

    /// The Mac's own approval mode by name, under "Dot's setting" in the Approvals menu; `nil` until it is read.
    private var macApprovalWords: String? {
        defaults.flatMap { ApprovalChoice(rawValue: $0.approvals) }?.title
    }

    private func approvalWords(_ approvals: String?) -> String {
        if let approvals, let choice = ApprovalChoice(rawValue: approvals) { return choice.title }
        // The Mac's own mode is named under this choice in the menu; the row keeps to two words, so it is never cut.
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
