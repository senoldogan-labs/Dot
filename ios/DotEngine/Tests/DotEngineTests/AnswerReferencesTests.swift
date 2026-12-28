import XCTest

@testable import DotEngine

/// The files an answer names (backlog LF1): their kinds, and what the Mac's file preview reads as.
final class AnswerReferencesTests: XCTestCase {
    /// Item 4372: an id the words say is drawn as its chat's name; one inside a path, a link or a longer word is not.
    func testATasksRunIsFoundByItsIdWhereItStandsAlone() {
        let words: String = "Aşırı: run_my5fef92_9884b8 12,6 milyon, run_my6gdsxj_b36208'in işi (run_a1_b2)."
        XCTAssertEqual(runIdRanges(words).map { String(words[$0]) }, ["run_my5fef92_9884b8", "run_my6gdsxj_b36208", "run_a1_b2"])
        for other in ["run_my5fef92", "rerun_a1_b2", "run_a1_b2_c3", "run_a1_b2ç", "run_a1_b2.log", "logs/run_a1_b2", "#/runs/run_a1_b2",
            "#run_a1_b2", "run_a1_b2/out", "run_" + String(repeating: "a", count: 60) + "_b2"]
        {
            XCTAssertEqual(runIdRanges(other).count, 0, other)
        }
    }

    func testAKindIsReadFromTheSuffix() {
        XCTAssertEqual(answerFileKind("Shot.PNG"), .image)
        XCTAssertEqual(answerFileKind("r.pdf"), .pdf)
        XCTAssertEqual(answerFileKind("x.swift"), .code)
        XCTAssertEqual(answerFileKind("plan.md"), .text)
        XCTAssertEqual(answerFileKind("s.xlsx"), .table)
        XCTAssertEqual(answerFileKind("archive.zip"), .other)
        XCTAssertEqual(answerFileKind("content_team_intro_HD.mp4"), .video)
        XCTAssertEqual(answerFileKind("memo.M4A"), .audio)
    }

    func testTheMacsPreviewIsReadByItsKind() throws {
        let json: String = """
            [{"path":"/w/r.pdf","name":"r.pdf","size":2048,"modified":1.5,"opens":true,
              "preview":{"kind":"pdf","pages":[{"width":612,"height":792}],"widths":[600,900,1200,1800],"text":"","cut":false}},
             {"path":"/w/a.md","name":"a.md","size":5,"modified":1,"opens":true,"preview":{"kind":"text","text":"hello","cut":true}},
             {"path":"/w/s.csv","name":"s.csv","size":5,"modified":1,"opens":true,"preview":{"kind":"table","sheet":{"title":"s.csv","state":"visible","cells":[{"row":1,"column":1,"value":"Note","formula":null},{"row":1,"column":2,"value":"Size","formula":null},{"row":2,"column":1,"value":"N1","formula":null},{"row":4,"column":2,"value":"521","formula":null}],"cut_at_row":null},"max_cells":20000}},
             {"path":"/w/b.docx","name":"b.docx","size":5,"modified":1,"opens":true,"preview":{"kind":"document","blocks":[]}},
             {"path":"/w/x.bin","name":"x.bin","size":5,"modified":1,"opens":false,"preview":{"kind":"unshown","reason":"no preview"}},
             {"path":"/w/v.mp4","name":"v.mp4","size":5,"modified":1,"opens":true,"preview":{"kind":"video"}},
             {"path":"/w/s.m4a","name":"s.m4a","size":5,"modified":1,"opens":true,"preview":{"kind":"audio"}},
             {"path":"/w/o.bin","name":"o.bin","size":5,"modified":1,"opens":false,"preview":{"kind":"other"}}]
            """
        let files: [ShownFile] = try JSONDecoder().decode([ShownFile].self, from: Data(json.utf8))
        XCTAssertEqual(files.map(\.preview), [
            .pdf(pages: [FilePageSize(width: 612, height: 792)], widths: [600, 900, 1200, 1800]), .text("hello", cut: true),
            .table(FileTable(rows: [["Note", "Size"], ["N1", ""], ["", "521"]], cutAtRow: nil)), .drawn(kind: "document"), .unshown(reason: "no preview"),
            .video, .audio, .other,
        ])
        XCTAssertEqual(phonePageWidth([600, 900, 1200, 1800]), 1200)
        XCTAssertEqual(phonePageWidth([1800]), 1800)
    }

    /// A file's place in the chat's folder is read when the Mac sends it, and is none from a Mac before item 4056 and for
    /// a file elsewhere.
    func testAFilesPlaceInTheChatsFolderIsReadWhenThereIsOne() throws {
        let json: String = """
            [{"path":"/w/chat/out/v.mp4","relative":"out/v.mp4","name":"v.mp4","size":5,"modified":1,"opens":true,"preview":{"kind":"video"}},
             {"path":"/Users/o/v.mp4","relative":null,"name":"v.mp4","size":5,"modified":1,"opens":true,"preview":{"kind":"video"}},
             {"path":"/w/v.mp4","name":"v.mp4","size":5,"modified":1,"opens":true,"preview":{"kind":"video"}}]
            """
        let files: [ShownFile] = try JSONDecoder().decode([ShownFile].self, from: Data(json.utf8))
        XCTAssertEqual(files.map(\.relative), ["out/v.mp4", nil, nil])
    }

    /// A table's columns are measured from its first rows alone, each between the narrowest and the widest it may be.
    func testATablesColumnsAreMeasuredFromItsFirstRows() {
        let rows: [[String]] = [["id", "a long description of the row"], ["1", "x"], ["22", String(repeating: "y", count: 90)]]
        XCTAssertEqual(fileTableColumnCharacters(rows, sample: 2, minimum: 3, maximum: 40), [3, 29])
        XCTAssertEqual(fileTableColumnCharacters(rows, sample: 10, minimum: 3, maximum: 40), [3, 40])
        XCTAssertEqual(fileTableColumnCharacters([], sample: 10, minimum: 3, maximum: 40), [])
    }

    func testANumberCellIsTold() {
        XCTAssertTrue(fileTableCellIsNumber("1,234.50"))
        XCTAssertTrue(fileTableCellIsNumber("-12%"))
        XCTAssertFalse(fileTableCellIsNumber("N12"))
        XCTAssertFalse(fileTableCellIsNumber(""))
        XCTAssertTrue(fileTableCellIsNumber("+1 000"))
        XCTAssertTrue(fileTableCellIsNumber("12'345"))
        XCTAssertTrue(fileTableCellIsNumber("١٢٣"))
        XCTAssertTrue(fileTableCellIsNumber("½"))
        XCTAssertFalse(fileTableCellIsNumber("%"))
        XCTAssertFalse(fileTableCellIsNumber("-"))
        XCTAssertFalse(fileTableCellIsNumber("1."))
        XCTAssertFalse(fileTableCellIsNumber("1%%"))
        XCTAssertFalse(fileTableCellIsNumber("--1"))
        XCTAssertFalse(fileTableCellIsNumber("2026-11-01"))
    }
}

/// How a link and a file show inline in an answer's words (the owner's look of 2026-11-26: `#1012` with the GitHub mark).
final class InlineReferenceTests: XCTestCase {
    func testAGitHubPullRequestIsItsNumberAndOtherSitesTheirBareDomain() throws {
        let label = { (address: String) in inlineLinkLabel(URL(string: address)!) }
        XCTAssertEqual(label("https://github.com/senoldogann/Dot/pull/1012"), InlineLinkLabel(text: "#1012", mark: .github))
        XCTAssertEqual(label("https://github.com/senoldogann/Dot/issues/7#c"), InlineLinkLabel(text: "#7", mark: .github))
        XCTAssertEqual(label("https://github.com/senoldogann/Dot"), InlineLinkLabel(text: "senoldogann/Dot", mark: .github))
        XCTAssertEqual(label("https://www.senoldogan.com/blog"), InlineLinkLabel(text: "senoldogan.com", mark: .site("senoldogan.com")))
    }

    func testFilesAndAddressesAreFoundInTheWords() {
        XCTAssertTrue(codeNamesFile("~/Desktop/report.pdf"))
        XCTAssertTrue(codeNamesFile("notes/plan.md"))
        XCTAssertFalse(codeNamesFile("os.path"))
        XCTAssertTrue(codeNamesFile("clips/content_team_intro_HD.mp4"))
        let words: String = "The summary is in summary.docx, see https://example.com/a."
        XCTAssertEqual(fileWordRanges(words).map { String(words[$0]) }, ["summary.docx"])
        XCTAssertEqual(webAddressRanges(words).map { String(words[$0]) }, ["https://example.com/a"])
    }
}

/// Every file a chat names opens (item 2781): names with spaces, sounds and videos and pictures in the words, a `#` tag,
/// a link whose address is a file, and the files a step wrote or says it made.
final class FileNamingTests: XCTestCase {
    func testNamesWithSpacesAndMoreKindsAreFiles() {
        XCTAssertTrue(codeNamesFile("notes/Q3 report.pdf"))
        XCTAssertTrue(codeNamesFile("Q3 report.pdf"))
        XCTAssertTrue(codeNamesFile("~/Desktop/My Notes/voice memo.m4a"))
        XCTAssertFalse(codeNamesFile("python main.py"), "a command is no file")
        XCTAssertTrue(codeNamesFile("Özet raporu.docx"), "a Turkish capital begins a name as any capital does")
        XCTAssertTrue(codeNamesFile("İstanbul raporu.docx"))
        XCTAssertFalse(codeNamesFile("the report is ready.docx"), "a sentence in a code span stays text")
        let words: String = "Listen to memo.m4a, watch demo.webm or open shot.png."
        XCTAssertEqual(fileWordRanges(words).map { String(words[$0]) }, ["memo.m4a", "demo.webm", "shot.png"])
    }

    func testATaggedFileOpensWhateverItsSuffix() {
        let words: String = "See #notes/plan.kt and #README.md, not #v1.2 or #1912."
        XCTAssertEqual(taggedFileRanges(words).map { String(words[$0]) }, ["notes/plan.kt", "README.md"])
        XCTAssertEqual(fileMentionRanges(words).map { String(words[$0]) }, ["notes/plan.kt", "README.md"], "a word the tag holds is one file")
        XCTAssertTrue(namesFileReference("notes/plan.kt"))
        XCTAssertFalse(namesFileReference("/etc/passwd"))
    }

    func testALinksAddressNamesAFileUnlessItIsOnTheWeb() {
        XCTAssertEqual(fileLinkTarget("~/Desktop/Q3%20report.pdf"), "~/Desktop/Q3 report.pdf")
        XCTAssertEqual(fileLinkTarget("<notes/My notes.md>"), "notes/My notes.md")
        XCTAssertEqual(fileLinkTarget("file:///Users/me/a.md"), "/Users/me/a.md")
        XCTAssertNil(fileLinkTarget("https://example.com/a.pdf"))
        XCTAssertNil(fileLinkTarget("mailto:a@b.com"))
    }

    func testALinkToAFileWithSpacesIsOneFileByItsLabel() {
        let words: String = "Open [the plan](~/My Notes/plan.md) and [Q3](<notes/Q3 report.pdf>) now."
        let mentions: [FileMention] = fileMentions(words)
        XCTAssertEqual(mentions.map(\.path), ["~/My Notes/plan.md", "notes/Q3 report.pdf"])
        XCTAssertEqual(mentions.map(\.label), ["the plan", "Q3"])
        XCTAssertEqual(mentions.map { String(words[$0.range]) }, ["[the plan](~/My Notes/plan.md)", "[Q3](<notes/Q3 report.pdf>)"])
        XCTAssertEqual(fileMentions("See [the plan](https://example.com/plan.md).").map(\.path), [], "a web address is no file")
    }

    func testAFolderTagOfAnySuffixIsAFileInAnyWords() {
        XCTAssertEqual(fileMentions("See #notes/plan.kt and #docs/design.sketch, not #v1.2.").map(\.path), ["notes/plan.kt", "docs/design.sketch"])
    }

    func testTheRulesGiveWhatTheFixtureSays() throws {
        let file: URL = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appending(path: "tests/fixtures/file_recognition.json")
        let root: [String: Any] = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: file)) as? [String: Any])
        let cases: [[String: Any]] = try XCTUnwrap(root["cases"] as? [[String: Any]])
        XCTAssertGreaterThan(cases.count, 10)
        for fixture in cases {
            let name: String = try XCTUnwrap(fixture["name"] as? String)
            let text: String = try XCTUnwrap(fixture["text"] as? String)
            let expected: [FilePart] = try XCTUnwrap(fixture["parts"] as? [Any]).map { part in
                if let words: String = part as? String { return .text(words) }
                let file: [String: Any] = try XCTUnwrap(part as? [String: Any])
                return .file(path: try XCTUnwrap(file["path"] as? String), label: try XCTUnwrap(file["label"] as? String), written: file["written"] as? String)
            }
            XCTAssertEqual(fileParts(text), expected, name)
        }
    }

    func testALongListingIsReadInOnePass() {
        let line: String = "| ~/Docs/a.md | notes/b.png | #src/c.kt | [d](~/My Notes/d.md) |\n"
        let listing: String = String(repeating: line, count: 4000) + String(repeating: "[a ", count: 4000)
        let start: ContinuousClock.Instant = ContinuousClock.now
        XCTAssertEqual(fileMentions(listing).count, 4 * 4000)
        XCTAssertLessThan(start.duration(to: .now), .seconds(10), "a rescan of the growing list for every path took minutes")
    }

    func testAStepNamesWhatItWroteAndWhatItSaysItMade() {
        XCTAssertEqual(stepFilePaths(given: "notes/plan.md", result: "", most: 4), ["notes/plan.md"])
        let result: String = "Reading config.json\nSaved recording to ~/Desktop/call.m4a\nexported report.pdf"
        XCTAssertEqual(stepFilePaths(given: nil, result: result, most: 4), ["~/Desktop/call.m4a", "report.pdf"], "a line of a listing names no made file")
        XCTAssertEqual(stepFilePaths(given: nil, result: result, most: 1), ["~/Desktop/call.m4a"])
        let long: String = "/Users/owner/Documents/" + String(repeating: "folder/", count: 12) + "plan.md"
        let wrote: ToolEntry = ToolEntry(
            id: "t:1", tool: "write_file", kind: .edit, target: middleCut(long, 80), args: "content: x\npath: \(long)", output: "Wrote 1 byte to \(long)", state: .done,
            images: [], startedAt: 0, endedAt: 1, waitsAwayUpTo: nil)
        XCTAssertEqual(stepFiles(wrote), [long], "the whole path, not the row's cut one")
        let failed: ToolEntry = ToolEntry(
            id: "t:2", tool: "write_file", kind: .edit, target: "a.md", args: "path: a.md", output: "", state: .failed, images: [], startedAt: 0, endedAt: 1, waitsAwayUpTo: nil)
        XCTAssertEqual(stepFiles(failed), [], "a call that failed made no file")
    }
}

/// An answer's table: its columns fit the reading width where they can, the long ones wrapping.
final class TableColumnTests: XCTestCase {
    func testATableThatFitsKeepsItsIdealWidths() {
        XCTAssertEqual(tableColumnWidths(ideal: [80, 120], fit: 343, minimum: 96), [80, 120])
    }

    func testTheWidestColumnsWrapSoTheTableFits() {
        let widths: [Double] = tableColumnWidths(ideal: [130, 600], fit: 343, minimum: 96)
        XCTAssertEqual(widths, [130, 213])
        XCTAssertEqual(widths.reduce(0, +), 343, accuracy: 0.001)
        let three: [Double] = tableColumnWidths(ideal: [60, 400, 500], fit: 360, minimum: 96)
        XCTAssertEqual(three, [60, 150, 150])
    }

    func testATableTooWideForItsMinimumsScrolls() {
        let widths: [Double] = tableColumnWidths(ideal: [300, 300, 300, 300, 300], fit: 343, minimum: 96)
        XCTAssertEqual(widths, [96, 96, 96, 96, 96], "wider than the column: it scrolls sideways")
    }
}

/// How a text file reads in the file preview (the owner's shot of 2026-11-28: a Markdown report showed as raw text).
final class FileTextFormatTests: XCTestCase {
    func testATextFileIsReadByItsName() {
        XCTAssertEqual(fileTextFormat(name: "C8.out.md"), .markdown)
        XCTAssertEqual(fileTextFormat(name: "data.json"), .json)
        XCTAssertEqual(fileTextFormat(name: "tool.py"), .code(.python))
        XCTAssertEqual(fileTextFormat(name: "page.html"), .code(.html))
        XCTAssertEqual(fileTextFormat(name: "run.log"), .plain)
        XCTAssertEqual(fileTextFormat(name: "notes.txt"), .plain)
        XCTAssertEqual(fileTextFormat(name: "README"), .plain)
    }

    func testALongTextIsCutIntoPiecesOfLines() {
        XCTAssertEqual(textPieces("a\nb\nc\nd\ne", lines: 2), ["a\nb", "c\nd", "e"])
        XCTAssertEqual(textPieces("", lines: 2), [""])
        let long: String = (1...1000).map(String.init).joined(separator: "\n")
        let pieces: [String] = textPieces(long, lines: 60)
        XCTAssertEqual(pieces.count, 17)
        XCTAssertEqual(pieces.joined(separator: "\n"), long)
    }
}
