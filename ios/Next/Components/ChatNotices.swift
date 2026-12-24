import DotEngine
import SwiftUI

// What the chat says about itself, between the messages (item 3806, the owner's shake report). Two shapes and no more:
// a notice, which the owner should read and may act on, and an event, which only happened. Both stand centred in the
// chat's own quiet inks, behind the messages (item 3854): no icon, no fill, no warning colour.

/// One line under a notice's title, with the identifier the tests and VoiceOver's order know it by.
struct NoticeLine: Equatable {
    let text: String
    let identifier: String?
}

/// A notice of the chat (items 3783 and 3806): its title, the lines that say why or what to do, and its actions as small
/// text buttons under them. A wait on the owner, a refusal and every end of a run that is not done stand so, but a result
/// nothing verified, which `RunEndCard` draws as one quiet line (item 4040).
struct ChatNotice<Actions: View>: View {
    /// `nil` where the row above says it already.
    let title: String?
    let lines: [NoticeLine]
    let titleIdentifier: String?
    let titleTraits: AccessibilityTraits
    @ViewBuilder let actions: () -> Actions

    var body: some View {
        VStack(alignment: .center, spacing: Space.xxs) {
            if let title {
                text(NoticeLine(text: title, identifier: titleIdentifier))
                    .fontWeight(.medium).foregroundStyle(Tone.secondary)
                    .accessibilityAddTraits(titleTraits)
            }
            ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
                text(line).foregroundStyle(Tone.tertiary).textSelection(.enabled)
            }
            actions()
        }
        .padding(.horizontal, Space.m)
        .padding(.vertical, Space.xxs)
        .frame(maxWidth: .infinity, alignment: .center)
        .accessibilityElement(children: .contain)
    }

    /// The whole text, wrapped, never cut: a reason cut at four lines hid what the check refused (owner, 2026-11-30).
    @ViewBuilder private func text(_ line: NoticeLine) -> some View {
        let words = Text(verbatim: line.text).textRole(.footnote).multilineTextAlignment(.center).fixedSize(horizontal: false, vertical: true)
        if let identifier = line.identifier { words.accessibilityIdentifier(identifier) } else { words }
    }
}

/// An event of the chat (item 3806): one centred line in the quiet ink. The model was changed, a bot was stopped, a
/// routine's steps were replayed, a permission was given.
struct ChatEvent: View {
    let text: String

    var body: some View {
        Text(verbatim: text).textRole(.footnote).foregroundStyle(Tone.secondary).textSelection(.enabled)
            .multilineTextAlignment(.center)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, Space.m)
            .padding(.vertical, Space.xxs)
            .frame(maxWidth: .infinity, alignment: .center)
    }
}

/// A notice's action (items 3806 and 3854): the words alone in the quiet ink, a 44 pt target around them.
struct NoticeButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var enabled: Bool

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .textRole(.footnote).fontWeight(.medium).foregroundStyle(enabled ? Tone.secondary : Tone.tertiary)
            .opacity(configuration.isPressed ? 0.5 : 1)
            .frame(minWidth: Metric.hit, minHeight: Metric.hit)
            .contentShape(Rectangle())
    }
}

/// For the row that holds a notice's actions: takes back from the layout the air their 44 pt targets leave around the
/// small words, so the notice stands short and the targets stay whole. Large text fills a target and leaves none.
private struct NoticeActionsRow: ViewModifier {
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize

    func body(content: Content) -> some View {
        content.padding(.vertical, dynamicTypeSize.isAccessibilitySize ? 0 : -Space.xs)
    }
}

extension View {
    func noticeActions() -> some View { modifier(NoticeActionsRow()) }
}

/// Whether an ask anchor stands as a notice: a secret or an approval was refused (item 3783). A skipped question or
/// hand-off, and every other anchor (allowed, answered, still waiting in the dock), is an event.
func anchorStandsAsNotice(status: String, severity: String) -> Bool {
    status == "denied" && !["question", "handoff", humanCheckSeverity].contains(severity)
}
