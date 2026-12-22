import DotEngine
import SwiftUI

// A quoted message as a messenger draws it (item 3863, the owner's ask of 2026-12-22): a bar in the sender's colour, the
// sender's name in that colour and the words under it. While the answer is written it is a card of its own over the
// writing row, so the box keeps its size; in the sent message it stands inside the bubble, over the words.

/// Whose words a quote holds.
enum QuoteSide: Equatable {
    case owner
    case dot
}

/// Who a quote names, and the colour it wears.
struct QuoteAuthor: Equatable {
    let name: String
    /// `nil` for the owner, who has no body colour.
    let colour: BotColour?
}

/// The words of an owner's message that a quote of it holds, before they are cut: those of the message alone, not of the
/// quote it began with. An answer is quoted as it is: a "> " at its start is a draft or a line Dot cites (pure).
func ownWords(_ text: String) -> String {
    text.hasPrefix(">") ? splitQuote(text).rest : text
}

private func said(_ item: TranscriptItem) -> (side: QuoteSide, words: String)? {
    switch item {
    case .owner(_, let text, _, _): (.owner, ownWords(text))
    case .answer(_, let text, _, _): (.dot, text)
    default: nil
    }
}

/// Who said `quote`: the side of the last message among `items` that it was taken from. A sent quote names no one, since
/// its words are all the model and the web read; `nil` when the message is not among them, as when it is older than what
/// the phone holds (pure).
func quoteSide(of quote: String, in items: ArraySlice<TranscriptItem>) -> QuoteSide? {
    var opening: Substring = quote.prefix { $0 != "\n" }
    if opening.last == "…" { opening = opening.dropLast() }
    for item in items.reversed() {
        guard let (side, words) = said(item), words.drop(while: \.isWhitespace).hasPrefix(opening) else { continue }
        if quoteOf(words) == quote { return side }
    }
    return nil
}

/// The side of each sent quote of a chat, by its message's id (pure).
func quoteSides(_ items: [TranscriptItem]) -> [String: QuoteSide] {
    var sides: [String: QuoteSide] = [:]
    for (index, item) in items.enumerated() {
        guard case .owner(let id, let text, _, _) = item, text.hasPrefix(">"), let quote = splitQuote(text).quote else { continue }
        sides[id] = quoteSide(of: quote, in: items[..<index])
    }
    return sides
}

extension EnvironmentValues {
    /// Who the quote of the message this view draws names; `nil` names no one.
    @Entry var quoteAuthor: QuoteAuthor?
}

/// `hue` moved towards `ink` only as far as words over `surface` need to be read, 4.5:1 (pure).
func readableHue(_ hue: RGB, over surface: RGB, towards ink: RGB) -> RGB {
    (0...10).lazy.map { hue.mixed(with: ink, share: Double($0) / 10) }.first { Contrast.ratio($0, surface) >= 4.5 } ?? ink
}

/// How much of the bubble's ink a quote's panel in it wears.
private let quoteWash: Double = 0.08

/// The corner of a quote: tight enough that the bar at its left edge stays a bar.
private let quoteCorner: CGFloat = 10

/// What a quote is drawn on: the card over the writing row, or the owner's bubble.
enum QuoteGround {
    case card
    case bubble

    var words: Color {
        switch self {
        case .card: Tone.secondary
        case .bubble: Color(uiColor: .dynamicChat(look: \.ownerStamp, other: \.secondary))
        }
    }

    /// The bar and the name: the bot's own body colour, the app's blue for the owner. A body of ink, cream or grey is no
    /// colour that tells two speakers apart: it wears green.
    func hue(_ author: QuoteAuthor) -> Color {
        let ground: QuoteGround = self
        let body: BotColour? = author.colour.map { [.ink, .cream, .grey].contains($0) ? .green : $0 }
        return Color(uiColor: UIColor { traits in
            let palette: Palette = Palette.of(traits.appTheme, PaletteVariant.of(traits))
            let hue: RGB = body.map { RGB(UIColor($0.color).resolvedColor(with: traits)) } ?? palette.live
            let (surface, ink): (RGB, RGB) = ground.colours(palette, chatLook: traits.appTheme.hasChatLook)
            return UIColor(rgb: readableHue(hue, over: surface, towards: ink))
        })
    }

    /// What the name stands on, and the ink of the words beside it (pure).
    func colours(_ palette: Palette, chatLook: Bool) -> (surface: RGB, ink: RGB) {
        switch self {
        case .card: return (palette.glassFallback, palette.text)
        case .bubble:
            let ink: RGB = chatLook ? palette.onOwnerBubble : palette.text
            return ((chatLook ? palette.ownerBubble : palette.nested).mixed(with: ink, share: quoteWash), ink)
        }
    }
}

extension RGB {
    init(_ color: UIColor) {
        var (red, green, blue): (CGFloat, CGFloat, CGFloat) = (0, 0, 0)
        color.getRed(&red, green: &green, blue: &blue, alpha: nil)
        self.init(red: Double(red), green: Double(green), blue: Double(blue))
    }
}

/// The sender's name and the quoted words, with the bar at their left edge.
private struct QuoteLines: View {
    let quote: String
    let author: QuoteAuthor?
    let ground: QuoteGround
    let lines: Int

    private static let bar: CGFloat = 4

    var body: some View {
        let hue: Color = author.map(ground.hue) ?? ground.words
        VStack(alignment: .leading, spacing: 2) {
            if let author {
                Text(author.name).textRole(.footnote).fontWeight(.semibold).foregroundStyle(hue).lineLimit(1)
            }
            Text(plainWords(quote)).textRole(.footnote).foregroundStyle(ground.words).lineLimit(lines)
        }
        .padding(.vertical, Space.xs)
        .padding(.leading, Self.bar + Space.s)
        .padding(.trailing, Space.s)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(alignment: .leading) { Rectangle().fill(hue).frame(width: Self.bar) }
    }
}

/// The message being answered, over the writing row, with a round cross that lets it go.
struct QuoteCard: View {
    let quote: String
    let author: QuoteAuthor?
    let remove: () -> Void
    @ScaledMetric(relativeTo: .footnote) private var scaled: CGFloat = 24

    var body: some View {
        let cross: CGFloat = min(max(scaled, 24), 34)
        QuoteLines(quote: quote, author: author, ground: .card, lines: 2)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("composer.quote")
            .padding(.trailing, Metric.hit - Space.s)
            .frame(minHeight: Metric.hit)
            .overlay(alignment: .topTrailing) {
                Button(action: remove) {
                    Image(systemName: "xmark")
                        .font(.system(size: cross * 0.46, weight: .bold)).foregroundStyle(Tone.text)
                        .frame(width: cross, height: cross)
                        .background(Tone.text.opacity(0.12), in: Circle())
                        .padding([.top, .trailing], Space.xs)
                        .frame(width: Metric.hit, height: Metric.hit, alignment: .topTrailing)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(String(localized: "Remove the quote", comment: "VoiceOver: the cross on the composer's quote chip"))
                .accessibilityIdentifier("composer.quote.remove")
            }
            .clipShape(rounded(quoteCorner))
            .composerGlass(in: rounded(quoteCorner))
            .accessibilityElement(children: .contain)
    }
}

/// The message that was answered, inside the bubble of the answer.
struct QuotePanel: View {
    let quote: String
    let author: QuoteAuthor?

    var body: some View {
        QuoteLines(quote: quote, author: author, ground: .bubble, lines: 3)
            .background(Tone.onOwnerBubble.opacity(quoteWash))
            .clipShape(rounded(quoteCorner))
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(String(localized: "Quote: \(quote)", comment: "VoiceOver: a quoted message above a message; the argument is the quote"))
            .accessibilityValue(author?.name ?? "")
            .accessibilityIdentifier("message.quote")
    }
}

/// A quote's panel over the words of its bubble, `inset` from the bubble's edges. The bubble is as wide as the wider of the
/// two, and both fill it.
struct QuotedLayout: Layout {
    let inset: CGFloat

    private func width(_ proposal: ProposedViewSize, _ subviews: Subviews) -> CGFloat {
        let quote: CGFloat = subviews[0].sizeThatFits(.unspecified).width + 2 * inset
        return min(proposal.width ?? .infinity, max(quote, subviews[1].sizeThatFits(.unspecified).width))
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        guard subviews.count == 2 else { return .zero }
        let width: CGFloat = width(proposal, subviews)
        let quote: CGFloat = subviews[0].sizeThatFits(ProposedViewSize(width: width - 2 * inset, height: nil)).height
        let words: CGFloat = subviews[1].sizeThatFits(ProposedViewSize(width: width, height: nil)).height
        return CGSize(width: width, height: inset + quote + words)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        guard subviews.count == 2 else { return }
        let panel: ProposedViewSize = ProposedViewSize(width: bounds.width - 2 * inset, height: nil)
        let quote: CGFloat = subviews[0].sizeThatFits(panel).height
        subviews[0].place(
            at: CGPoint(x: bounds.minX + inset, y: bounds.minY + inset), anchor: .topLeading,
            proposal: ProposedViewSize(width: panel.width, height: quote))
        subviews[1].place(
            at: CGPoint(x: bounds.minX, y: bounds.minY + inset + quote), anchor: .topLeading,
            proposal: ProposedViewSize(width: bounds.width, height: bounds.height - inset - quote))
    }
}
