import SwiftUI
import UIKit
import XCTest

@testable import DotNext

/// Item 3506: Dot's answer bubble hugs a short reply as a pill, grows to its share of the row for a long answer as a
/// rounded rectangle, and keeps a line-shaped decision at every text size. The pure geometry is checked with TextKit;
/// the hosted view check below locks `AnswerWords` hugging the bubble and filling the column when it is not in one.
@MainActor
final class AnswerBubbleTests: XCTestCase {
    private let rowWidth: CGFloat = 360

    func testAShortAnswerHugsItsWordsAsAPill() {
        for size in [DynamicTypeSize.large, .accessibility5] {
            let font: UIFont = ProseColumn.bodyFont(size)
            let lineHeight: CGFloat = TypeRole.body.scaled(at: size).lineHeight
            let natural: CGFloat = naturalWidth("Done.", font: font)
            let bubble: CGFloat = AnswerBubbleGeometry.width(contentWidth: natural, rowWidth: rowWidth)
            let cap: CGFloat = rowWidth * Metric.answerBubbleFraction
            XCTAssertEqual(
                bubble, natural + 2 * AnswerBubbleGeometry.horizontalPadding, accuracy: 0.5, "\(size): hugs its words")
            XCTAssertLessThan(bubble, cap - 100, "\(size): far inside the bubble's share of the row")
            XCTAssertEqual(
                AnswerBubbleGeometry.form(height: font.lineHeight + 2 * AnswerBubbleGeometry.verticalPadding, lineHeight: lineHeight),
                .pill, "\(size): one line is a pill")
        }
    }

    func testALongAnswerGrowsToTheCapAsARoundedRectangle() {
        let text: String = String(
            repeating: "Dot read the three files, ran the tests twice and found the failing case in the parser. ", count: 8)
        for size in [DynamicTypeSize.large, .accessibility5] {
            let font: UIFont = ProseColumn.bodyFont(size)
            let lineHeight: CGFloat = TypeRole.body.scaled(at: size).lineHeight
            let cap: CGFloat = rowWidth * Metric.answerBubbleFraction
            let inner: CGFloat = cap - 2 * AnswerBubbleGeometry.horizontalPadding
            let natural: CGFloat = naturalWidth(text, font: font)
            XCTAssertGreaterThan(natural, inner, "\(size): the answer is longer than the cap")
            let bubble: CGFloat = AnswerBubbleGeometry.width(contentWidth: natural, rowWidth: rowWidth)
            XCTAssertEqual(bubble, cap, accuracy: 0.01, "\(size): grows to the bubble's share of the row")
            let lines: Int = lineCount(text, font: font, width: inner)
            XCTAssertGreaterThan(lines, 1, "\(size): wraps past one line")
            let height: CGFloat = CGFloat(lines) * font.lineHeight + 2 * AnswerBubbleGeometry.verticalPadding
            XCTAssertGreaterThan(height, AnswerBubbleGeometry.pillLimit(lineHeight: lineHeight), "\(size): taller than a pill")
            XCTAssertEqual(
                AnswerBubbleGeometry.form(height: height, lineHeight: lineHeight), .roundedRectangle,
                "\(size): more than one line is a rounded rectangle")
        }
    }

    func testAnswerWordsHugInTheBubbleAndFillTheColumnOutsideIt() {
        let model: AppModel = AppModel()
        let font: UIFont = ProseColumn.bodyFont(.large)
        let cap: CGFloat = rowWidth * Metric.answerBubbleFraction
        let inner: CGFloat = cap - 2 * AnswerBubbleGeometry.horizontalPadding
        let shortText: String = "Done."
        let longText: String = String(
            repeating: "Dot read the three files, ran the tests twice and found the failing case in the parser. ", count: 8)
        let huggingShort: CGSize = measured(
            AnswerWords(text: AttributedString(shortText))
                .environment(\.answerHugsWords, true)
                .environment(model),
            width: inner)
        XCTAssertLessThan(huggingShort.width, 100, "a short answer stays its words' width inside the bubble")
        XCTAssertLessThan(huggingShort.width, inner / 2, "the bubble hugs far inside its cap")
        XCTAssertEqual(
            AnswerBubbleGeometry.width(contentWidth: huggingShort.width, rowWidth: rowWidth),
            huggingShort.width + 2 * AnswerBubbleGeometry.horizontalPadding, accuracy: 0.5,
            "the bubble's width rule matches the words SwiftUI measured")
        let huggingLong: CGSize = measured(
            AnswerWords(text: AttributedString(longText))
                .environment(\.answerHugsWords, true)
                .environment(model),
            width: inner)
        XCTAssertLessThanOrEqual(huggingLong.width, inner + 1, "a long answer wraps at the bubble's inner width")
        XCTAssertGreaterThan(huggingLong.width, inner * 0.85, "a long answer fills the bubble's share of the row")
        XCTAssertGreaterThan(huggingLong.height, font.lineHeight * 2, "a long answer grows taller in the bubble")
        let plainShort: CGSize = measured(
            AnswerWords(text: AttributedString(shortText))
                .environment(\.answerHugsWords, false)
                .environment(model),
            width: inner)
        XCTAssertEqual(plainShort.width, inner, accuracy: 1, "outside a bubble the words fill the column")
    }

    private func measured<V: View>(_ view: V, width: CGFloat) -> CGSize {
        let host: UIHostingController<AnyView> = UIHostingController(rootView: AnyView(view.dynamicTypeSize(.large)))
        return host.sizeThatFits(in: CGSize(width: width, height: CGFloat.greatestFiniteMagnitude))
    }

    private func naturalWidth(_ text: String, font: UIFont) -> CGFloat {
        (text as NSString).size(withAttributes: [.font: font]).width
    }

    private func lineCount(_ text: String, font: UIFont, width: CGFloat) -> Int {
        let storage: NSTextStorage = NSTextStorage(string: text, attributes: [.font: font])
        let layout: NSLayoutManager = NSLayoutManager()
        let container: NSTextContainer = NSTextContainer(size: CGSize(width: width, height: .greatestFiniteMagnitude))
        container.lineFragmentPadding = 0
        layout.addTextContainer(container)
        storage.addLayoutManager(layout)
        var lines: Int = 0
        var index: Int = 0
        let glyphs: Int = layout.numberOfGlyphs
        while index < glyphs {
            var range: NSRange = NSRange()
            layout.lineFragmentRect(forGlyphAt: index, effectiveRange: &range)
            index = NSMaxRange(range)
            lines += 1
        }
        return lines
    }
}
