import DotEngine
import XCTest

@testable import DotNext

/// What a quote does to a message's words (item 1972): the same rules as the web's `quoteInto`, so that a quote sent from
/// either shows the same in both.
final class QuoteTests: XCTestCase {
    func testAQuoteStartsTheSentWordsWithEachLineBehindAnAngleBracket() {
        XCTAssertEqual(quotedWords("and you?", quote: "One\nTwo"), "> One\n> Two\n\nand you?")
        XCTAssertEqual(quotedWords("plain", quote: nil), "plain")
    }

    func testASentMessageSplitsBackIntoItsQuoteAndItsWords() {
        let (quote, rest): (String?, String) = splitQuote("> One\n> Two\n\nand you?")
        XCTAssertEqual(quote, "One\nTwo")
        XCTAssertEqual(rest, "and you?")
        let (none, whole): (String?, String) = splitQuote("no quote > here")
        XCTAssertNil(none)
        XCTAssertEqual(whole, "no quote > here")
        let (angle, words): (String?, String) = splitQuote(">3 files please")
        XCTAssertNil(angle, "words that only start with > are words")
        XCTAssertEqual(words, ">3 files please")
    }

    func testAQuoteKeepsTheFirstWordsFoldsBlankRunsAndIsCutWithAnEllipsis() {
        XCTAssertEqual(quoteOf("a\n\n\n\nb"), "a\n\nb")
        XCTAssertNil(quoteOf("  \n "))
        let cut: String? = quoteOf(String(repeating: "x", count: 400))
        XCTAssertEqual(cut?.count, quoteLimit)
        XCTAssertEqual(cut?.last, "…")
    }

    /// Item 3863: the sent text names no one, so whose words a quote holds is read from the chat before it.
    func testAQuoteIsOfTheLastMessageBeforeItThatHoldsItsWords() {
        let long: String = String(repeating: "word ", count: 90)
        let items: [TranscriptItem] = [
            .owner(id: "u1", text: "Find a train", delivery: nil, files: []),
            .answer(id: "a1", text: "## Four\n\nThe **13:22**.\n" + long, writing: false, endedAt: nil),
            .owner(id: "u2", text: quotedWords("Book it", quote: quoteOf("## Four\n\nThe **13:22**.\n" + long)), delivery: nil, files: []),
            .owner(id: "u3", text: "> Find a train\n\nand back", delivery: nil, files: []),
            // An answer to an answer quotes its own words alone.
            .owner(id: "u4", text: "> Book it\n\nnow", delivery: nil, files: []),
            .owner(id: "u5", text: "> Something older\n\nwell?", delivery: nil, files: []),
            .answer(id: "a2", text: "Something older", writing: false, endedAt: nil),
        ]
        XCTAssertEqual(quoteSides(items), ["u2": .dot, "u3": .owner, "u4": .owner])
        XCTAssertEqual(ownWords("> Find a train\n\nand back"), "and back")
    }

    /// An answer that begins with a draft or a line Dot cites is quoted with it, and its quote names Dot.
    func testAnAnswerThatBeginsWithAQuotedLineIsQuotedWithIt() {
        for answer in ["> Hi John\n\nShall I send it?", "> Hi John\n"] {
            let quote: String? = quoteOf(answer)
            XCTAssertEqual(quote?.hasPrefix("> Hi John"), true)
            let items: [TranscriptItem] = [
                .answer(id: "a1", text: answer, writing: false, endedAt: nil),
                .owner(id: "u1", text: quotedWords("yes", quote: quote), delivery: nil, files: []),
            ]
            XCTAssertEqual(quoteSides(items), ["u1": .dot])
        }
    }

    /// The name and the bar are read on the card and in the bubble, in every theme and look.
    @MainActor
    func testAQuotesColourIsReadInEveryTheme() {
        for theme in AppTheme.allCases {
            for variant in PaletteVariant.allCases {
                let palette: Palette = Palette.of(theme, variant)
                for ground in [QuoteGround.card, .bubble] {
                    let (surface, ink): (RGB, RGB) = ground.colours(palette, chatLook: theme.hasChatLook)
                    for hue in [palette.live, RGB(hex: 0xF0B429), RGB(hex: 0x3ECF8E), RGB(hex: 0x8B5CF6)] {
                        XCTAssertGreaterThanOrEqual(
                            Contrast.ratio(readableHue(hue, over: surface, towards: ink), surface), 4.5, "\(theme) \(variant) \(ground)")
                    }
                }
            }
        }
    }

    func testASwipePullsOnlyFromAwayFromTheEdgeAndMoreAcrossThanDown() {
        XCTAssertEqual(swipePull(startX: 10, width: 160, height: 0), 0, "the screen's edge is the back gesture's")
        XCTAssertEqual(swipePull(startX: 100, width: 40, height: 60), 0, "a scroll is not a swipe")
        XCTAssertEqual(swipePull(startX: 100, width: -50, height: 0), 0, "only to the right")
        XCTAssertLessThan(swipePull(startX: 100, width: 30, height: 0), swipeThreshold)
        XCTAssertGreaterThanOrEqual(swipePull(startX: 100, width: 160, height: 10), swipeThreshold)
        XCTAssertLessThan(swipePull(startX: 100, width: 2000, height: 0), swipeLimit, "a rubber band never passes its limit")
    }
}
