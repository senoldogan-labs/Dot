import SwiftUI

/// The primary action: an ink capsule with the ground's colour as its label (D5: no accent hue), 44 pt tall.
struct PrimaryButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled: Bool

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .textRole(.body).fontWeight(.medium)
            // Off, it keeps a trace of the accent: grey made it one of the secondary buttons under it (item 3967).
            .foregroundStyle(isEnabled ? Tone.onAction : Tone.action.opacity(0.6))
            .padding(.horizontal, Space.xl)
            .frame(minHeight: Metric.hit)
            .background(isEnabled ? Tone.action : Tone.action.opacity(0.14), in: Capsule())
            .opacity(configuration.isPressed ? 0.7 : 1)
            .contentShape(Capsule())
    }
}

/// The label of a button that waits for the Mac: its title, or a spinner and `working` while it works (item 3695).
struct WorkingLabel: View {
    let title: String
    let working: String?

    var body: some View {
        HStack(spacing: Space.s) {
            if working != nil { ProgressView().controlSize(.small).tint(Tone.secondary) }
            Text(working ?? title)
        }
    }
}

/// A secondary action: the nested fill with the ink as its label.
struct SecondaryButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled: Bool

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .textRole(.body).fontWeight(.medium)
            .foregroundStyle(isEnabled ? Tone.text : Tone.tertiary)
            .padding(.horizontal, Space.xl)
            .frame(minHeight: Metric.hit)
            .background(Tone.nested, in: Capsule())
            .opacity(configuration.isPressed ? 0.7 : 1)
            .contentShape(Capsule())
    }
}

/// A destructive action: red words on a neutral fill, never a red fill (review S3: the words and the confirmation
/// carry the danger).
struct DestructiveButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled: Bool

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .textRole(.body).fontWeight(.medium)
            .foregroundStyle(isEnabled ? Tone.failure : Tone.tertiary)
            .padding(.horizontal, Space.xl)
            .frame(minHeight: Metric.hit)
            .background(Tone.nested, in: Capsule())
            .opacity(configuration.isPressed ? 0.7 : 1)
            .contentShape(Capsule())
    }
}

/// A quiet action of a card (item 3967): a short word on a small capsule, drawn 34 pt tall on a 44 pt
/// target. Several stand side by side in a `WrappingRow`.
struct ChipButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled: Bool

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .textRole(.footnote).fontWeight(.medium)
            .foregroundStyle(isEnabled ? Tone.text : Tone.tertiary)
            .padding(.horizontal, Space.m)
            .frame(minHeight: 34)
            .background(Tone.nested, in: Capsule())
            .opacity(configuration.isPressed ? 0.7 : 1)
            .frame(minHeight: Metric.hit)
            .contentShape(Rectangle())
    }
}

/// What scrolls under a bar that floats at a page's foot fades into the page before it gets there, so no words show
/// through the glass or between the bar and the edge (item 3967). The fade is as high as `rise` alone and the ground is
/// whole from there on: drawn over its whole height it reached the keyboard, and rows showed through the bar (item 4013).
struct FootFade: View {
    /// How far above the bar the fade begins; a caller draws it that much above the bar's top.
    static let rise: CGFloat = Space.xl
    let ground: Color

    var body: some View {
        VStack(spacing: 0) {
            LinearGradient(
                stops: [.init(color: ground.opacity(0), location: 0), .init(color: ground.opacity(0.8), location: 0.6), .init(color: ground, location: 1)],
                startPoint: .top, endPoint: .bottom
            )
            .frame(height: Self.rise)
            ground
        }
        .ignoresSafeArea(edges: .bottom)
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

/// The ground of a search bar that floats over a list's foot (`FootFade`).
struct FloatingFootGround: ViewModifier {
    let ground: Color

    func body(content: Content) -> some View {
        content.padding(.top, FootFade.rise).background { FootFade(ground: ground) }
    }
}

/// Its views side by side at their own widths, going on in a next line where one no longer fits (item 3967).
struct WrappingRow: Layout {
    let spacing: CGFloat

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let placed: [CGRect] = frames(subviews, width: proposal.width ?? .infinity)
        return CGSize(width: placed.map(\.maxX).max() ?? 0, height: placed.map(\.maxY).max() ?? 0)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        for (subview, frame) in zip(subviews, frames(subviews, width: bounds.width)) {
            subview.place(at: CGPoint(x: bounds.minX + frame.minX, y: bounds.minY + frame.minY), proposal: ProposedViewSize(frame.size))
        }
    }

    private func frames(_ subviews: Subviews, width: CGFloat) -> [CGRect] {
        var placed: [CGRect] = []
        var x: CGFloat = 0
        var y: CGFloat = 0
        var line: CGFloat = 0
        for subview in subviews {
            let size: CGSize = subview.sizeThatFits(ProposedViewSize(width: width, height: nil))
            if x > 0, x + size.width > width {
                x = 0
                y += line
                line = 0
            }
            placed.append(CGRect(origin: CGPoint(x: x, y: y), size: size))
            x += size.width + spacing
            line = max(line, size.height)
        }
        return placed
    }
}

/// What a small control answers to, and what VoiceOver outlines: its bounds grown evenly to 44 by 44 pt (item 3895).
/// Given to `contentShape`, it moves nothing that is drawn.
struct HitArea: Shape {
    func path(in rect: CGRect) -> Path {
        Path(rect.insetBy(dx: min(0, (rect.width - Metric.hit) / 2), dy: min(0, (rect.height - Metric.hit) / 2)))
    }
}

/// A word that acts, under a message: `control` is the button, made with the label it is handed. It takes only the
/// words' own room in the layout and answers 44 by 44 pt around them (item 3895). A bare `Text` button ignores
/// `contentShape`, so the label is grown and laid over the room of the words.
struct WordTarget<Control: View>: View {
    let title: String
    @ViewBuilder let control: (WordTargetLabel) -> Control

    var body: some View {
        Text(title).textRole(.label).hidden()
            .overlay { control(WordTargetLabel(title: title)) }
    }
}

/// The label `WordTarget` hands to its button: the words inside their 44 pt target.
struct WordTargetLabel: View {
    let title: String

    var body: some View {
        Text(title).textRole(.label).frame(minWidth: Metric.hit, minHeight: Metric.hit).contentShape(Rectangle())
    }
}

/// A chip (a filter, a model): a capsule at least 28 pt tall drawn inside a 44 pt target; chosen = ink fill. A
/// count, when there is one, stands inside the capsule after the title (item 3616).
struct Chip: View {
    let title: String
    let systemImage: String?
    let isSelected: Bool
    var count: Int? = nil
    var ground: ChipGround = .quiet
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: Space.xxs + 1) {
                if let systemImage { Symbol(name: systemImage, context: .tool) }
                Text(title).textRole(.footnote).fontWeight(.medium).lineLimit(1)
                if let count, count > 0 {
                    Text(verbatim: "\(count)").textRole(.footnote).fontWeight(.medium).tabularNumbers().opacity(0.65)
                }
            }
            .foregroundStyle(isSelected ? Tone.onAction : ground == .glass ? Tone.text : Tone.secondary)
            .padding(.horizontal, Space.s)
            .padding(.vertical, Space.xxs + 1.75)
            .frame(minHeight: 28)
            .modifier(ChipFill(isSelected: isSelected, ground: ground))
            .frame(minHeight: Metric.hit)
            .contentShape(HitArea())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(isSelected ? [.isSelected] : [])
    }
}

/// What an unchosen chip is filled with: the quiet fill of a sheet or a card, or glass over the chat list (item 4065),
/// on which the words take the text ink to stay readable in light and dark.
enum ChipGround { case quiet, glass }

private struct ChipFill: ViewModifier {
    let isSelected: Bool
    let ground: ChipGround

    func body(content: Content) -> some View {
        if isSelected {
            content.background(Tone.action, in: Capsule())
        } else if ground == .glass {
            content.interactiveGlass(in: Capsule())
        } else {
            content.background(Tone.nested, in: Capsule())
        }
    }
}

/// The state of a chat as one word (plan §2): the order is the priority when several hold at once.
enum ChatStatus: Int, CaseIterable, Comparable, Sendable {
    case waitingOnYou = 0
    case question = 1
    case working = 2
    case starting = 3
    case failed = 4
    /// The run ended with its answer, and an outcome the owner asked for (a plan's page) was not delivered (item 2581).
    case partlyDone = 5
    /// The run ended without the record showing that an act of it held (item 2096): not done, not a failure.
    case notVerified = 6
    case done = 7

    static func < (lhs: ChatStatus, rhs: ChatStatus) -> Bool { lhs.rawValue < rhs.rawValue }

    /// The one word a row shows when several states hold: the first by priority, or none.
    static func shown(of states: Set<ChatStatus>) -> ChatStatus? { states.min() }

    var word: String {
        switch self {
        case .waitingOnYou: String(localized: "Waiting on you", comment: "Status word: a chat waits for the owner's approval or answer")
        case .question: String(localized: "Question", comment: "Status word: Dot asked the owner a question")
        case .working: String(localized: "Working", comment: "Status word: a run is at work")
        case .starting: String(localized: "Starting", comment: "Status word: a run is starting")
        case .failed: String(localized: "Failed", comment: "Status word: the run failed")
        case .partlyDone: String(localized: "Partly done", comment: "Status word: the run ended with its answer, and part of what the owner asked for was not delivered")
        case .notVerified: String(localized: "Not verified", comment: "Status word: the run ended, but Dot never checked part of what it did")
        case .done: String(localized: "Done", comment: "Status word: the run finished")
        }
    }

    /// Amber for what waits on the owner's look, red only for a failure, neutral otherwise.
    var tone: StatusTone {
        switch self {
        case .waitingOnYou, .question, .partlyDone, .notVerified: .warn
        case .failed: .failure
        case .working, .starting: .neutral
        case .done: .quiet
        }
    }
}

enum StatusTone: Sendable {
    case warn
    case failure
    case neutral
    case quiet

    var color: Color {
        switch self {
        case .warn: Tone.warn
        case .failure: Tone.failure
        case .neutral: Tone.secondary
        case .quiet: Tone.tertiary
        }
    }
}

/// A status word: a small mark and the word, no capsule. Working shows the system's small spinner (still under Reduce
/// Motion, as the system draws it).
struct StatusWord: View {
    let status: ChatStatus
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize

    var body: some View {
        HStack(spacing: Space.xxs + 1) {
            switch status {
            case .working, .starting:
                ProgressView().controlSize(.mini).tint(Tone.secondary)
            case .waitingOnYou, .question:
                Symbol(name: "circle.fill", context: .status).imageScale(.small)
            case .failed:
                Symbol(name: "xmark.circle.fill", context: .status)
            case .partlyDone:
                Symbol(name: "circle.lefthalf.filled", context: .status)
            case .notVerified:
                Symbol(name: "questionmark.circle.fill", context: .status)
            case .done:
                Symbol(name: "checkmark.circle.fill", context: .status)
            }
            // One line that never shrinks, except where the text is as large as the screen is wide (item 3675): it wraps.
            let wraps: Bool = dynamicTypeSize.isAccessibilitySize
            Text(status.word).textRole(.label).fontWeight(.medium).lineLimit(wraps ? nil : 1).fixedSize(horizontal: !wraps, vertical: wraps)
        }
        .foregroundStyle(status.tone.color)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(status.word)
    }
}
