import DotEngine
import SwiftUI

// How a message of the chat is dressed (item 3801, the owner's ask of 2026-12-21 for a messenger's chat): its time and
// ticks inside the bubble, a tail on the last bubble of one side's run, and the bubbles of that run close together.

/// What stands at a bubble's bottom corner: when the message was written, and how far the owner's own has come.
struct MessageStamp: Equatable {
    /// Epoch seconds; `nil` when no time is known.
    let time: Double?
    /// `nil` on what Dot says, and on a message that was not sent, whose own line says why.
    let ticks: MessageTicks?

    var clock: String? { time.map { revealClock($0, timeZone: .current) } }

    /// The ticks and the time in words, for VoiceOver.
    var words: String {
        [ticks.map(ticksWords), clock].compactMap { $0 }.joined(separator: ", ")
    }
}

/// The ticks in the words the lines under a message used before the ticks.
func ticksWords(_ ticks: MessageTicks) -> String {
    switch ticks {
    case .waiting: deliveryWords(.sending)
    case .taken: deliveryWords(.delivered)
    case .handed: deliveryWords(.sentToRun)
    case .seen: deliveryWords(.seen)
    }
}

/// Where a bubble stands among its neighbours of the same side.
struct BubblePlace: Equatable {
    /// The one right before it is of the same side: it stands close under it.
    let joined: Bool
    /// The one right after it is not: this one ends the run and wears the tail.
    let tail: Bool

    static let alone: BubblePlace = BubblePlace(joined: false, tail: true)
}

/// Who says a block of the transcript in a bubble; `nil` for a step, a card, a note or words not come yet.
private enum BubbleSide: Equatable {
    case owner
    case dot
}

private func bubbleSide(_ block: TranscriptBlock) -> BubbleSide? {
    guard case .item(let item) = block else { return nil }
    switch item {
    case .owner: return .owner
    case .answer(_, let text, _, _), .firstWords(_, let text):
        return text.allSatisfy(\.isWhitespace) ? nil : .dot
    default: return nil
    }
}

/// The place of each block that is a bubble, by the block's id. Pure.
func bubblePlaces(_ blocks: [TranscriptBlock]) -> [String: BubblePlace] {
    let sides: [BubbleSide?] = blocks.map(bubbleSide)
    var places: [String: BubblePlace] = [:]
    for (index, side) in sides.enumerated() {
        guard let side else { continue }
        places[blocks[index].id] = BubblePlace(
            joined: index > 0 && sides[index - 1] == side, tail: index + 1 == sides.count || sides[index + 1] != side)
    }
    return places
}

extension EnvironmentValues {
    /// The stamp of the message this view draws; `nil` draws none.
    @Entry var messageStamp: MessageStamp?
    /// Whether this view's bubble wears the tail.
    @Entry var bubbleTail: Bool = true
}

/// A message's bubble: a rounded rectangle, with a small tail at the bottom corner of its side when it ends that side's
/// run. The tail reaches `reach` past the rectangle, into the page's margin, so a bubble with one and a bubble without
/// stand on the same edge.
struct BubbleShape: Shape {
    let edge: HorizontalEdge
    let tail: Bool

    static let reach: CGFloat = 5.5

    func path(in rect: CGRect) -> Path {
        let radius: CGFloat = min(Radius.message, rect.height / 2)
        var path: Path = rounded(radius).path(in: rect)
        guard tail else { return path }
        // Drawn at the bottom right, and mirrored for the left.
        var corner: Path = Path()
        corner.move(to: CGPoint(x: rect.maxX, y: rect.maxY - radius))
        corner.addCurve(
            to: CGPoint(x: rect.maxX + Self.reach, y: rect.maxY),
            control1: CGPoint(x: rect.maxX, y: rect.maxY - radius * 0.4),
            control2: CGPoint(x: rect.maxX + Self.reach * 0.35, y: rect.maxY - radius * 0.1))
        corner.addLine(to: CGPoint(x: rect.maxX - radius, y: rect.maxY))
        corner.addLine(to: CGPoint(x: rect.maxX - radius, y: rect.maxY - radius))
        corner.closeSubpath()
        path = path.union(corner)
        guard edge == .leading else { return path }
        return path.applying(CGAffineTransform(translationX: rect.minX + rect.maxX, y: 0).scaledBy(x: -1, y: 1))
    }
}

/// One tick, or two, drawn in a 15 × 9 box: the last tick stands at the right in both.
struct TicksShape: Shape {
    let double: Bool

    static let size: CGSize = CGSize(width: 15, height: 9)

    func path(in rect: CGRect) -> Path {
        let unit: CGFloat = rect.width / Self.size.width
        func point(_ x: CGFloat, _ y: CGFloat) -> CGPoint { CGPoint(x: rect.minX + x * unit, y: rect.minY + y * unit) }
        var path: Path = Path()
        if double {
            path.move(to: point(0.8, 5.2))
            path.addLine(to: point(3.6, 8.2))
            path.addLine(to: point(9.6, 0.9))
            path.move(to: point(7.4, 6.8))
        } else {
            path.move(to: point(5.4, 5.2))
        }
        path.addLine(to: point(8.2, 8.2))
        path.addLine(to: point(14.2, 0.9))
        return path
    }
}

/// The time and the ticks, in the smallest role. `quiet` is their ink on the surface under them, `seen` the ticks' once
/// the message was read.
struct BubbleStamp: View {
    let stamp: MessageStamp
    let quiet: Color
    let seen: Color
    /// The ticks grow with the smallest role's text style.
    @ScaledMetric(relativeTo: .caption2) private var scale: CGFloat = 1
    @Environment(\.textFace) private var face: TextFace

    /// The micro role is 11 pt at Large, the system's caption2 size. Keep the area's face and let the style scale.
    static func clockFont(face: TextFace) -> Font {
        .system(.caption2, design: typeRoleDesign(.micro, face: face))
    }

    var body: some View {
        HStack(spacing: Space.xxs) {
            if let clock = stamp.clock {
                Text(verbatim: clock).font(Self.clockFont(face: face)).tabularNumbers()
            }
            if let ticks = stamp.ticks {
                mark(ticks)
                    .frame(width: TicksShape.size.width * scale, height: TicksShape.size.height * scale, alignment: .trailing)
            }
        }
        .foregroundStyle(quiet)
        .lineLimit(1)
        .fixedSize()
    }

    @ViewBuilder private func mark(_ ticks: MessageTicks) -> some View {
        switch ticks {
        case .waiting:
            Image(systemName: "clock").resizable().scaledToFit()
        case .taken, .handed, .seen:
            TicksShape(double: ticks != .taken)
                .stroke(style: StrokeStyle(lineWidth: 1.4 * scale, lineCap: .round, lineJoin: .round))
                .foregroundStyle(ticks == .seen ? seen : quiet)
        }
    }

    /// Clear characters as wide as the stamp, for the end of the owner's words: the last line keeps room for the stamp, or
    /// a line of its own when it has none, as a messenger's bubble does. A break may come before them, never inside.
    static func room(for stamp: MessageStamp, font: Font) -> AttributedString {
        let ticks: String = stamp.ticks == nil ? "" : "\u{00A0}000"
        var room: AttributedString = AttributedString("\u{200B}\u{00A0}\u{00A0}" + (stamp.clock ?? "") + ticks)
        room.font = font.monospacedDigit()
        room.foregroundColor = .clear
        return room
    }
}

/// Dot's words with their stamp: beside a single line when both fit, else under the last one, at the right.
struct StampedLayout: Layout {
    /// The body role's line height: words no taller than a line and a half are one line.
    let lineHeight: CGFloat
    let gap: CGFloat

    private var oneLine: CGFloat { lineHeight * 1.5 }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        guard subviews.count == 2 else { return .zero }
        let words: CGSize = subviews[0].sizeThatFits(ProposedViewSize(width: proposal.width, height: nil))
        let stamp: CGSize = subviews[1].sizeThatFits(.unspecified)
        let beside: CGFloat = words.width + gap + stamp.width
        if words.height <= oneLine, beside <= (proposal.width ?? .infinity) + 0.5 {
            return CGSize(width: beside, height: max(words.height, stamp.height))
        }
        // Always taller than one line, which is how the placing tells the two apart.
        return CGSize(width: max(words.width, stamp.width), height: max(words.height + stamp.height, oneLine + 1))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        guard subviews.count == 2 else { return }
        let stamp: CGSize = subviews[1].sizeThatFits(.unspecified)
        let beside: Bool = bounds.height <= oneLine
        subviews[0].place(
            at: bounds.origin, anchor: .topLeading,
            proposal: ProposedViewSize(width: beside ? bounds.width - gap - stamp.width : bounds.width, height: nil))
        subviews[1].place(at: CGPoint(x: bounds.maxX, y: bounds.maxY), anchor: .bottomTrailing, proposal: .unspecified)
    }
}
