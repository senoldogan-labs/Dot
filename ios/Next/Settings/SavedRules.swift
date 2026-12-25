import DotEngine
import SwiftUI

private let ruleHistoryDays: Int = 30

func ruleAnswerWords(_ answer: RuleAnswer) -> String {
    switch answer {
    case .allow: String(localized: "Goes ahead without asking", comment: "Rules: an action the rule lets Dot do without asking")
    case .preapproved: String(localized: "Goes ahead, whatever it has read", comment: "Rules: a preapproved action, even after outside content was read")
    case .ask: String(localized: "Ask me first", comment: "Rules: ask before doing the matching action")
    case .handoff: String(localized: "Leave it to me", comment: "Rules: hand the matching action back to the owner")
    }
}

/// The scope of a rule in words, from what its pattern fits (item 4047), the answer standing under it
/// (`ruleAnswerWords`); nil when an older Mac sent no reading, where the stored description stands in. A pattern
/// that cannot be put in words is shown whole.
func ruleScopeWords(tool: String, pattern: String, reads: RuleReading?) -> String? {
    guard let reads else { return nil }
    let words: String = reads.words.map { "“\($0)”" }.formatted(.list(type: .or))
    switch reads.fits {
    case .every:
        return switch tool {
        case "shell": String(localized: "Every command", comment: "Rules: a rule that fits every shell command")
        case "*": String(localized: "Everything Dot does", comment: "Rules: a rule that fits every use of every tool")
        default: String(localized: "Every use of \(tool)", comment: "Rules: a rule that fits every use of the tool named")
        }
    case .runs:
        return String(localized: "\(words), run alone, with other options too", comment: "Rules: the commands named, run alone, whatever other options stand beside them")
    case .mentions:
        return switch tool {
        case "shell": String(localized: "Commands that mention \(words)", comment: "Rules: shell commands that mention the words named, whole")
        case "*": String(localized: "Anything that mentions \(words)", comment: "Rules: whatever Dot does that mentions the words named, whole")
        default: String(localized: "\(tool) that mentions \(words)", comment: "Rules: uses of the tool named that mention the words named, whole")
        }
    case .contains:
        return switch tool {
        case "shell": String(localized: "Commands that contain \(words)", comment: "Rules: shell commands that contain the letters named, anywhere")
        case "*": String(localized: "Anything that contains \(words)", comment: "Rules: whatever Dot does that contains the letters named, anywhere")
        default: String(localized: "\(tool) that contains \(words)", comment: "Rules: uses of the tool named that contain the letters named, anywhere")
        }
    case .pattern:
        return String(localized: "Cannot be put in words: \(pattern)", comment: "Rules: a pattern that cannot be put in words, shown whole")
    }
}

struct SavedRulesSection: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var rules: Loadable<[SavedRule]> = .loading
    @State private var reads = PageReads()
    @State private var adding: Bool = false

    var body: some View {
        GroupedSection(header: String(localized: "Rules", comment: "Settings row: what Dot may do without asking"), footer: nil) {
            LoadedPage(state: rules, retry: { Task { await load() } }) { saved in
                if saved.isEmpty {
                    ListRow(systemImage: nil, title: String(localized: "No rules yet", comment: "Rules: empty list"), description: nil, accessory: .none)
                }
                ForEach(saved) { rule in
                    NavigationRow(
                        systemImage: "shield",
                        title: ruleScopeWords(tool: rule.toolGlob, pattern: rule.matchRegex, reads: rule.reads)
                            ?? (rule.description.isEmpty ? ruleAnswerWords(rule.behavior) : rule.description),
                        description: !rule.enabled ? String(localized: "Off", comment: "Rules: a rule is switched off") : rule.neverDecidedBy == nil
                            ? ruleAnswerWords(rule.behavior) : String(localized: "Never used", comment: "Rules: another rule always decides first"),
                        detail: nil
                    ) { SavedRulePage(rule: rule, reach: ruleReach(rule, among: saved), changed: load) }
                }
                Button { adding = true } label: {
                    ListRow(systemImage: "plus", title: String(localized: "Add rule", comment: "Rules: add a rule from the owner’s words"), description: nil, accessory: .none)
                }
                .buttonStyle(.plain)
            }
        }
        .task { await load() }
        .pullsToRefresh { await load() }
        .sheet(isPresented: $adding) { AddRuleSheet(added: load) }
    }

    private func load() async {
        guard let fresh: Loadable<[SavedRule]> = await $reads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.rules() }
        }) else { return }
        rules = fresh
    }
}

/// What this phone cannot do with a rule of `reach` as it stands, and why.
private func ruleReachWords(_ reach: RuleReach, enabled: Bool) -> String {
    switch (reach, enabled) {
    case (.asks, true):
        String(localized: "This phone can't switch it off or delete it: Dot would then do more without asking.", comment: "Rules detail: a phone cannot loosen a rule that asks")
    case (.asks, false):
        String(localized: "This phone can switch it on, but not off again or delete it.", comment: "Rules detail: an off rule that asks, on a phone")
    case (.lets, true):
        String(localized: "Once it is off, this phone can't switch it on again.", comment: "Rules detail: switching off an allow rule cannot be undone on a phone")
    case (.lets, false):
        String(localized: "This phone can't switch it on: Dot would then do more without asking.", comment: "Rules detail: a phone cannot switch on an allow rule")
    case (.shields, _):
        String(
            localized: "This phone can't change it: a later rule could then let Dot go ahead even after reading outside content.",
            comment: "Rules detail: an allow rule that holds back a later preapproved rule")
    }
}

private struct SavedRulePage: View {
    let reach: RuleReach
    let changed: () async -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var rule: SavedRule
    @State private var activity: Loadable<RuleActivity> = .loading
    @State private var reads = PageReads()
    @State private var problem: SettingsFailure?
    @State private var busy: Bool = false
    @State private var confirmingDelete: Bool = false

    init(rule: SavedRule, reach: RuleReach, changed: @escaping () async -> Void) {
        _rule = State(initialValue: rule)
        self.reach = reach
        self.changed = changed
    }

    var body: some View {
        SettingsScroll(title: String(localized: "Details", comment: "Waiting line: opens the run inspector")) {
            if let problem { FailureBanner(failure: problem, retry: nil) }
            GroupedSection(header: nil, footer: ruleReachWords(reach, enabled: rule.enabled)) {
                if let shown = ruleScopeWords(tool: rule.toolGlob, pattern: rule.matchRegex, reads: rule.reads)
                    ?? (rule.description.isEmpty ? nil : rule.description)
                {
                    ListRow(systemImage: nil, title: shown, description: nil, accessory: .none)
                }
                if let note = rule.note, !note.isEmpty {
                    ListRow(
                        systemImage: nil, title: String(localized: "Your note", comment: "Rules detail: the owner's own note on a rule, under its scope"),
                        description: note, accessory: .none)
                }
                ToggleRow(
                    systemImage: nil, title: String(localized: "On", comment: "Rules detail: the rule's switch"), description: nil,
                    isOn: Binding(get: { rule.enabled }, set: { on in Task { await switchRule(on) } }), footnote: nil
                )
                .disabled(busy || (rule.enabled ? reach != .lets : reach != .asks))
                .accessibilityIdentifier("rule.enabled")
            }
            GroupedSection(header: ruleAnswerWords(rule.behavior), footer: nil) {
                ListRow(systemImage: nil, title: String(localized: "Action", comment: "Rules detail: the action’s tool name"), description: rule.toolGlob, accessory: .none)
                ListRow(systemImage: nil, title: String(localized: "Pattern", comment: "Rules detail: the pattern an action must match"), description: rule.matchRegex.isEmpty
                        ? String(localized: "None: it fits every time.", comment: "Rules detail: there is no pattern to match") : rule.matchRegex, accessory: .none)
            }
            if rule.enabled {
                GroupedSection(header: String(localized: "Used lately", comment: "Rules detail: recent use of the rule"), footer: nil) {
                    LoadedPage(state: activity, retry: { Task { await load() } }) { usage in
                        if let problem = usage.problem {
                            FailureBanner(failure: .other(problem), retry: nil)
                        } else if let entry = usage.rules.first(where: { $0.ruleId == rule.id }) {
                            ListRow(systemImage: nil, title: String(localized: "Steps decided", comment: "Rules detail: count of steps the rule decided"),
                                    description: usage.partial ? String(localized: "Only the newest steps were checked.", comment: "Rules: the estimate covers only part of the requested time") : nil,
                                    accessory: .detail(entry.decides.formatted()))
                        }
                    }
                }
            }
            if reach == .lets {
                GroupedSection(header: nil, footer: nil) {
                    SectionActionRow(title: String(localized: "Delete", comment: "Browser: delete the profile"), systemImage: "trash", destructive: true) { confirmingDelete = true }
                        .disabled(busy)
                        .accessibilityIdentifier("rule.delete")
                        .confirmationDialog(String(localized: "Delete this rule?", comment: "Rules detail: confirm deleting a rule"), isPresented: $confirmingDelete, titleVisibility: .visible) {
                            Button(String(localized: "Delete", comment: "Browser: delete the profile"), role: .destructive) { Task { await delete() } }
                        }
                }
            }
        }
        .task { if rule.enabled { await load() } }
    }

    private func switchRule(_ on: Bool) async {
        busy = true
        defer { busy = false }
        let id: String = rule.id
        switch await model.write({ api throws(DaemonRequestError) in try await api.setRule(id, enabled: on) }) {
        case .success(let saved):
            problem = nil
            rule = saved
            if saved.enabled { await load() }
        case .failure(let box): problem = box.failure
        }
        await changed()
    }

    /// Deletes the rule. One that is gone already, deleted on the Mac or by another phone, is what was asked for.
    private func delete() async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        let id: String = rule.id
        let deleted = await model.write { api throws(DaemonRequestError) in
            do throws(DaemonRequestError) {
                _ = try await api.deleteRule(id)
            } catch {
                guard case .status(_, 404, _) = error, error.detail != "Not Found" else { throw error }
            }
        }
        switch deleted {
        case .success:
            dismiss()
            await changed()
        case .failure(let box): problem = box.failure
        }
    }

    private func load() async {
        guard let fresh: Loadable<RuleActivity> = await $reads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.ruleActivity(days: ruleHistoryDays) }
        }) else { return }
        activity = fresh
    }
}

private struct ReviewedRule {
    let draft: DraftRule
    let preview: RuleTryout
}

private struct AddRuleSheet: View {
    let added: () async -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var words: String = ""
    @FocusState private var editingWords: Bool
    @State private var answer: PhoneRuleAnswer = .ask
    @State private var reviewed: ReviewedRule?
    @State private var problem: SettingsFailure?
    @State private var busy: Bool = false

    var body: some View {
        NavigationStack {
            SettingsScroll(title: String(localized: "Add rule", comment: "Rules: add a rule from the owner’s words")) {
                if let problem { FailureBanner(failure: problem, retry: nil) }
                if let reviewed {
                    reviewSection(reviewed)
                } else {
                    GroupedSection(header: String(localized: "When Dot wants to", comment: "Rules: introduces the action that triggers the rule"), footer: nil) {
                        TextField(String(localized: "Describe what Dot wants to do", comment: "Rules: placeholder for the action that triggers the rule"), text: $words, axis: .vertical)
                            .lineLimit(2...6).padding(Space.groupedGutter)
                            .focused($editingWords).accessibilityIdentifier("rule.words")
                        ForEach(PhoneRuleAnswer.allCases, id: \.self) { choice in
                            RadioRow(title: ruleAnswerWords(choice.answer), description: nil, isSelected: answer == choice) {
                                answer = choice
                            }
                        }
                    }
                    Button(String(localized: "Add rule", comment: "Rules: add a rule from the owner’s words")) { Task { await prepare() } }
                        .buttonStyle(PrimaryButtonStyle())
                        .accessibilityIdentifier("rule.add")
                        .disabled(words.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || words.unicodeScalars.count > 400 || busy)
                }
                if busy { ProgressView() }
            }
            .disabled(busy)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(String(localized: "Cancel", comment: "Edit sheet toolbar: discards the edits")) { dismiss() }.disabled(busy)
                }
            }
        }
        .interactiveDismissDisabled(busy)
    }

    private func reviewSection(_ reviewed: ReviewedRule) -> some View {
        GroupedSection(header: ruleAnswerWords(answer.answer), footer: nil) {
            ListRow(
                systemImage: "shield",
                title: ruleScopeWords(tool: reviewed.draft.toolGlob, pattern: reviewed.draft.matchRegex, reads: reviewed.draft.reads)
                    ?? reviewed.draft.description,
                description: nil, accessory: .none)
            DisclosureGroup(String(localized: "Details", comment: "Waiting line: opens the run inspector")) {
                ListRow(systemImage: nil, title: String(localized: "Action", comment: "Rules detail: the action’s tool name"), description: reviewed.draft.toolGlob, accessory: .none)
                ListRow(systemImage: nil, title: String(localized: "Pattern", comment: "Rules detail: the pattern an action must match"), description: reviewed.draft.matchRegex.isEmpty
                        ? String(localized: "None: it fits every time.", comment: "Rules detail: there is no pattern to match") : reviewed.draft.matchRegex, accessory: .none)
            }
            .padding(Space.groupedGutter)
            ListRow(systemImage: nil, title: String(localized: "Would have matched \(reviewed.preview.fits) of \(reviewed.preview.scanned) steps.", comment: "Rules preview: number of matching steps and total steps checked"),
                    description: String(localized: "It would decide \(reviewed.preview.wouldDecide) of them.", comment: "Rules preview: how many steps the draft would decide"), accessory: .none)
            if reviewed.preview.partial {
                ListRow(systemImage: nil, title: String(localized: "Only the newest steps were checked.", comment: "Rules: the estimate covers only part of the requested time"), description: nil, accessory: .none)
            }
            if let problem = reviewed.preview.problem {
                FailureBanner(failure: .other(problem), retry: nil)
            }
            Button(String(localized: "Add it", comment: "Rules: confirm adding the previewed draft")) { Task { await save(reviewed.draft) } }
                .buttonStyle(PrimaryButtonStyle()).disabled(reviewed.preview.problem != nil)
            Button(String(localized: "Change the words", comment: "Rules: return to editing a draft")) {
                self.reviewed = nil
                problem = nil
            }
            .buttonStyle(SecondaryButtonStyle())
        }
    }

    private func prepare() async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        problem = nil
        editingWords = false
        let action: String = words.trimmingCharacters(in: .whitespacesAndNewlines)
        let sentence: String = switch answer {
        case .ask: String(localized: "When Dot wants to \(action), it should ask me first.", comment: "Rule sent to the drafter: the argument is the action the owner describes")
        case .handoff: String(localized: "When Dot wants to \(action), it should stop and let me do it.", comment: "Rule sent to the drafter: the argument is the action the owner wants Dot to hand back")
        }
        let draft: DraftRule
        switch await model.write({ api throws(DaemonRequestError) in try await api.draftRule(sentence) }) {
        case .success(let value): draft = value
        case .failure(let box): problem = box.failure; return
        }
        guard draft.behavior == answer.answer else {
            problem = .other(String(localized: "Dot read your words differently from your choice.", comment: "Rules: the draft proposed a different answer from the one selected"))
            return
        }
        let chosen = answer
        switch await model.write({ api throws(DaemonRequestError) in try await api.previewRule(draft, answer: chosen, days: ruleHistoryDays) }) {
        case .success(let preview): reviewed = ReviewedRule(draft: draft, preview: preview)
        case .failure(let box): problem = box.failure
        }
    }

    private func save(_ draft: DraftRule) async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        let chosen = answer
        switch await model.write({ api throws(DaemonRequestError) in try await api.addRule(draft, answer: chosen) }) {
        case .success:
            await added()
            dismiss()
        case .failure(let box): problem = box.failure
        }
    }
}
