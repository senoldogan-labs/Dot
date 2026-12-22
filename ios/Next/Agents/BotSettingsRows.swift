import DotEngine
import SwiftUI

/// The rows an agent's profile holds below Advanced (items 3565, 3613 and 3647): its approvals and reasoning effort
/// as menus the owner picks from (the schedule approvals and the reasoning levels a bot without a model of its own is
/// offered), its actions to pick (item 3628) and its instructions, which its Edit page changes. A pick hands both
/// values to `change`, the one picked new and the other as saved; while a save is under way the menus wait. A saved
/// value outside the offered set (a level the Mac set, say) stands among the choices, so the row never reads blank;
/// picking away from it cannot pick it back.
struct BotSettingsRows: View {
    let record: AgentRecordView
    let saving: Bool
    /// The profile reads the record again after the actions page saves (item 3628).
    let saved: () -> Void
    let change: (String?, String?) -> Void

    var body: some View {
        MenuPickerRow(
            title: String(localized: "Approvals", comment: "Schedule edit: the approval mode"),
            choices: approvalChoices,
            selection: Binding(get: { record.approvals }, set: { if $0 != record.approvals { change($0, record.effort) } }))
            .disabled(saving)
            .accessibilityIdentifier("agents.approvals")
        MenuPickerRow(
            title: String(localized: "Reasoning", comment: "Chat settings row: the model's reasoning level"),
            choices: effortChoices,
            selection: Binding(get: { record.effort }, set: { if $0 != record.effort { change(record.approvals, $0) } }))
            .disabled(saving)
            .accessibilityIdentifier("agents.reasoning")
        NavigationRow(
            systemImage: nil, title: String(localized: "Actions", comment: "Agents: the tools an agent may use"), description: nil,
            detail: record.tools.isEmpty ? String(localized: "All actions", comment: "Agents: every tool") : String(localized: "\(record.tools.count) actions", comment: "Agents: a number of tools")
        ) {
            BotActionsPage(record: record, saved: saved)
        }
        .accessibilityIdentifier("agents.actions")
        if !record.instructions.isEmpty {
            ListRow(systemImage: nil, title: String(localized: "Instructions", comment: "Agents: an agent's instructions"), description: nil, accessory: .none)
            AgentInstructions(text: record.instructions)
        }
    }

    /// The approval modes a schedule is offered, with a saved mode outside them kept among the choices.
    private var approvalChoices: [MenuChoice<String?>] {
        var modes: [String?] = scheduleApprovals
        if let saved = record.approvals, !modes.contains(saved) { modes.append(saved) }
        return modes.map { MenuChoice(value: $0, title: approvalWords($0)) }
    }

    /// Default (the configured level) and the levels a bot is offered, with a saved level outside them kept.
    private var effortChoices: [MenuChoice<String?>] {
        var levels: [String?] = [nil, "low", "medium", "high", "xhigh", "max"]
        if let saved = record.effort, !levels.contains(saved) { levels.append(saved) }
        return levels.map { level in
            MenuChoice(value: level, title: level.map(effortTitle) ?? String(localized: "Default", comment: "Bot page: the configured reasoning level"))
        }
    }
}

/// An agent's instructions below Advanced (item 3565): long ones stand folded to their first four lines behind
/// **Show all**, so the page is not mostly that text; **Show less** folds them again. Whether they are long is
/// measured, not guessed: hidden copies at the same width give the folded and the whole height, and the control
/// stands only when the whole is taller, so short instructions show no control at any text size. VoiceOver reads
/// the whole text even while folded, and the control says whether it stands expanded or collapsed. Editing is the
/// profile's edit page (item 3515); this only reads.
struct AgentInstructions: View {
    let text: String
    @State private var open: Bool = false
    @State private var foldedHeight: CGFloat = 0
    @State private var wholeHeight: CGFloat = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    /// The lines shown while folded.
    static let foldedLines: Int = 4

    private var long: Bool { wholeHeight > foldedHeight + 1 }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            Text(text).textRole(.body).foregroundStyle(Tone.text).textSelection(.enabled)
                .lineLimit(open ? nil : Self.foldedLines)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background { measures }
                .accessibilityLabel(text)
            if long {
                Button(
                    open
                        ? String(localized: "Show less", comment: "Agents: folds an agent's long instructions again")
                        : String(localized: "Show all", comment: "Agents: unfolds an agent's long instructions")
                ) { open.toggle() }
                .textRole(.label).fontWeight(.medium).foregroundStyle(Tone.secondary)
                .frame(minHeight: Metric.hit)
                .accessibilityValue(
                    open
                        ? String(localized: "Expanded", comment: "VoiceOver value of an open disclosure")
                        : String(localized: "Collapsed", comment: "VoiceOver value of a closed disclosure"))
                .accessibilityIdentifier("agents.instructions.toggle")
            }
        }
        .padding(Space.groupedGutter)
        .animation(motionAnimation(.disclosure, reduceMotion: reduceMotion), value: open)
    }

    /// The folded and whole heights of the text at the width it is drawn, from hidden copies that take no room.
    private var measures: some View {
        ZStack {
            measure(lineLimit: Self.foldedLines) { foldedHeight = $0 }
            measure(lineLimit: nil) { wholeHeight = $0 }
        }
    }

    private func measure(lineLimit: Int?, height: @escaping (CGFloat) -> Void) -> some View {
        Text(text).textRole(.body).lineLimit(lineLimit)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .hidden()
            .accessibilityHidden(true)
            .onGeometryChange(for: CGFloat.self, of: { $0.size.height }, action: height)
    }
}
