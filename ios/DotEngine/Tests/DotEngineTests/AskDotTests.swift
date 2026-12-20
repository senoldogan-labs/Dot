import XCTest

@testable import DotEngine

/// Item 3607: Ask Dot's pure rule — what the intent sends, where it lands, and what it says, with every input named.
final class AskDotTests: XCTestCase {
    func testEmptyWordsAreAskedForAgainAndNeverKept() {
        for words in ["", " ", "\n\t"] {
            XCTAssertEqual(askDot(words: words, pairing: .paired, delivery: .notTried), .askAgain)
            XCTAssertEqual(askDot(words: words, pairing: .notPaired, delivery: .notTried), .askAgain)
        }
    }

    func testAnUnpairedPhoneKeepsNothing() {
        for pairing in [AskDotPairing.notPaired, .keyUnreadable, .noStorage] {
            XCTAssertEqual(askDot(words: "Plan my day", pairing: pairing, delivery: .notTried), .fail(pairing))
        }
    }

    func testPairedWordsAreTrimmedAndKeptForANewChat() {
        XCTAssertEqual(askDot(words: "  Plan my day\n", pairing: .paired, delivery: .notTried), .keepAndSend(text: "Plan my day"))
    }

    func testEachDeliverySaysWhereTheWordsLanded() {
        XCTAssertEqual(askDot(words: "Plan my day", pairing: .paired, delivery: .sent), .sayAsked)
        XCTAssertEqual(askDot(words: "Plan my day", pairing: .paired, delivery: .keptForTheApp), .sayKept)
        XCTAssertEqual(askDot(words: "Plan my day", pairing: .paired, delivery: .refusedKept), .sayRefusedKept)
    }
}
