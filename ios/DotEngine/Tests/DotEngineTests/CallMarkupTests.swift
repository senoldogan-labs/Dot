import XCTest

@testable import DotEngine

/// An answer stored with the markup of a tool call is drawn without it, and words that only talk about the markup stay
/// (item 4042). The same cases as the Mac's `tests/unit/test_call_markup.py`.
final class CallMarkupTests: XCTestCase {
    private let bar: String = "\u{FF5C}DSML\u{FF5C}"

    private func tail(_ bar: String) -> String {
        "</\(bar)parameter>\n<\(bar)parameter name=\"success\" string=\"false\">true</\(bar)parameter>\n</\(bar)invoke>\n</\(bar)calls>"
    }

    private func call(_ wrapper: String) -> String {
        "<\(bar)\(wrapper)>\n<\(bar)invoke name=\"finish\">\n<\(bar)parameter name=\"answer\" string=\"true\">Hi</\(bar)parameter>\n</\(bar)invoke>\n</\(bar)\(wrapper)>"
    }

    func testTheMarkupOfACallIsCut() {
        let written: [String] = [
            "Answer." + tail(bar),
            "Answer. " + tail("\u{FF5C}\u{FF5C}DSML\u{FF5C}\u{FF5C} "),
            "Answer." + tail("\u{FF5C} DSML DSML \u{FF5C}"),
            "Answer.\n</\(bar)tool_calls>",
            "Answer.\n\n" + call("tool_calls"),
            "Answer.\n<\(bar)calls>\n<\(bar)invoke name=\"write_file\">\n<\(bar)parameter name=\"content\">cut off",
        ]
        for text: String in written {
            XCTAssertEqual(withoutCallMarkup(text), "Answer.", text)
            XCTAssertEqual(answerWords(text), "Answer.", text)
        }
        XCTAssertEqual(withoutCallMarkup("Before.\n" + call("function_calls") + "\nAfter."), "Before.\n\nAfter.")
    }

    func testWordsThatTalkAboutTheMarkupStay() {
        let written: [String] = [
            "The tag </\(bar)invoke> closes a call.",
            "A call is closed by </\(bar)invoke>",
            "DeepSeek opens with <\(bar)tool_calls> and names the tool in <\(bar)invoke name=\"x\">.",
            "Close it with `</\(bar)parameter></\(bar)invoke>`",
            "Example:\n```\n" + call("tool_calls") + "\n```",
            "Cut off:\n```\n</\(bar)parameter>\n</\(bar)invoke>",
            "A full-width bar \u{FF5C} on its own.",
        ]
        for text: String in written {
            XCTAssertEqual(withoutCallMarkup(text), text)
        }
    }
}
