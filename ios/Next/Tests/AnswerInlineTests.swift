import DotEngine
import XCTest

@testable import DotNext

/// An answer's references in its words (item 1961): a bare address is shortened, a written link keeps its words, a
/// file is its name linking to its sheet, and each reference's mark is drawn once however many runs its words are.
final class AnswerInlineTests: XCTestCase {
    func testABareAddressIsShortenedAndAWrittenLinkKeepsItsWords() throws {
        let text: AttributedString = try answerInline(markdown: "https://github.com/o/r/pull/1012 merged, see [the notes](https://nodejs.org/en/blog).")
        XCTAssertEqual(String(text.characters), "#1012 merged, see the notes.")
        XCTAssertEqual(markStarts(text).compactMap { $0 }, [.github, .site(URL(string: "https://nodejs.org/en/blog")!)])
    }

    func testAFileIsItsNameLinkingToItsSheet() throws {
        let text: AttributedString = try answerInline(markdown: "The notes are in `~/Desktop/ci-notes.md` and summary.docx.")
        XCTAssertEqual(String(text.characters), "The notes are in ci-notes.md and summary.docx.")
        let paths: [String] = text.runs.compactMap { $0.link.flatMap(fileReferencePath) }
        XCTAssertEqual(paths, ["~/Desktop/ci-notes.md", "summary.docx"])
        XCTAssertNil(fileReferencePath(URL(string: "dotfile://open?path=/etc/passwd")!), "a path the file rules do not take opens nothing")
    }

    func testALinkToAFileKeepsItsWordsAndOpensTheSheet() throws {
        let text: AttributedString = try answerInline(markdown: "Read [the report](~/Desktop/report.pdf) and [the plan](notes/plan.md).")
        XCTAssertEqual(String(text.characters), "Read the report and the plan.")
        XCTAssertEqual(text.runs.compactMap { $0.link.flatMap(fileReferencePath) }, ["~/Desktop/report.pdf", "notes/plan.md"])
    }

    func testTheOwnersWordsLinkTheFilesTheyName() {
        let words: AttributedString = ownerWords("Look at #notes/plan.kt and call.m4a, thanks")
        XCTAssertEqual(String(words.characters), "Look at #notes/plan.kt and call.m4a, thanks")
        XCTAssertEqual(words.runs.compactMap { $0.link.flatMap(fileReferencePath) }, ["notes/plan.kt", "call.m4a"])
        XCTAssertTrue(ownerWords("no file here").runs.allSatisfy { $0.link == nil })
    }

    func testALinkToAFileWithSpacesKeepsItsWordsAndOpensTheSheet() throws {
        // The markdown parser leaves a link whose address has spaces as words; the web's rules read it as the link it is.
        let text: AttributedString = try answerInline(markdown: "Read [the plan](~/My Notes/plan.md), then #notes/plan.kt.")
        XCTAssertEqual(String(text.characters), "Read the plan, then #plan.kt.")
        XCTAssertEqual(text.runs.compactMap { $0.link.flatMap(fileReferencePath) }, ["~/My Notes/plan.md", "notes/plan.kt"])
    }

    func testTheOwnersWordsShowALinkToAFileByItsLabel() {
        let words: AttributedString = ownerWords("Open [the plan](~/My Notes/plan.md) and #docs/design.sketch.")
        XCTAssertEqual(String(words.characters), "Open the plan and #docs/design.sketch.")
        XCTAssertEqual(words.runs.compactMap { $0.link.flatMap(fileReferencePath) }, ["~/My Notes/plan.md", "docs/design.sketch"])
    }

    func testANameTheMacCannotShowStandsAsItWasWritten() throws {
        let words: String = "See `~/Desktop/later.md`, [the plan](notes/plan.md) and made.md."
        let text: AttributedString = try answerInline(markdown: words, files: .only(["made.md"]))
        XCTAssertEqual(String(text.characters), "See ~/Desktop/later.md, the plan and made.md.")
        XCTAssertEqual(text.runs.compactMap { $0.link.flatMap(fileReferencePath) }, ["made.md"])
        XCTAssertEqual(markStarts(text).compactMap { $0 }.count, 1)
        XCTAssertEqual(namedFiles(drawnBlocks(words)), ["~/Desktop/later.md", "notes/plan.md", "made.md"])
    }

    func testAReferenceOfSeveralRunsDrawsItsMarkOnce() throws {
        let whole: AttributedString = try answerInline(markdown: "Read [the release notes of Node](https://nodejs.org/en/blog)")
        XCTAssertEqual(markStarts(whole).compactMap { $0 }.count, 1)
        // The colour steps of words fading in split the link's words into several runs.
        let fading: AttributedString = fadedTail(whole, characters: 24)
        XCTAssertGreaterThan(fading.runs.count, whole.runs.count, "the fade splits the runs")
        XCTAssertEqual(markStarts(fading).compactMap { $0 }.count, 1)
    }

    func testAMarksGapNeverBreaksTheLine() {
        // Item 4013: the gap is a narrow no-break space, so a service's mark and its linked name stay together.
        XCTAssertEqual(Array(referenceMarkGap.unicodeScalars), ["\u{202F}"])
    }

    func testLiteralTableCellsNeedNoMarkupOrReferenceParsing() throws {
        for words in ["Part", "part 140", "127 ms", "0", "Mac", "A mixed Case 42"] {
            XCTAssertTrue(isLiteralTableCell(words), words)
            XCTAssertEqual(tableCellWords(words), try answerInline(markdown: words), words)
        }
    }

    func testOtherTableCellsKeepTheParsersAttributesLinksAndWhitespace() {
        let cases = [
            "", " a", "a ", "a  b", "a\tb", "a\nb", "a\\*b", "**bold**", "`~/a.txt`",
            "<em>word</em>", "a&amp;b", "https://example.com", "[note](~/note.pdf)",
            "#notes/a.txt", "notes.docx", "sää", "çay", "42\u{00a0}ms", "עברית",
        ]
        for words in cases {
            XCTAssertFalse(isLiteralTableCell(words), words)
            let original = (try? answerInline(markdown: words)) ?? AttributedString(words)
            XCTAssertEqual(tableCellWords(words), original, words)
        }
    }

    func testTableSizesAreNotSharedAcrossTextFaces() {
        let system = TableMeasureKey(cells: "same", type: .large, face: .system, bold: false, siteIcons: 0)
        let mono = TableMeasureKey(cells: "same", type: .large, face: .mono, bold: false, siteIcons: 0)
        XCTAssertNotEqual(system, mono, "each face measures its own column widths and row heights")
    }
}
