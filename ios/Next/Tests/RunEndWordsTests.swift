import DotEngine
import XCTest

@testable import DotNext

/// The end card's words for a failed run (item 3594): the plain line first, the raw record behind Details, and a result
/// nothing verified says so and asks for a check before trying again, never a success mark.
final class RunEndWordsTests: XCTestCase {
    private let plain: String = "The service had a fault of its own. Send a message here in a while to go on."
    private let raw: String = "The model answered HTTP 529: overloaded. Try again in a minute."

    private func words(
        status: String = "failed", endReason: String? = nil, failureReason: String? = nil, detail: String = "", cutOff: Bool = false
    ) -> FailedEndWords? {
        failedEndWords(status: status, endReason: endReason, failureReason: failureReason, detail: detail, cutOff: cutOff)
    }

    func testAFailedRunShowsThePlainLineFirstAndTheRecordBehindDetails() {
        let made: FailedEndWords? = words(failureReason: plain, detail: raw)
        XCTAssertEqual(made?.title, String(localized: "The task failed", comment: "Notice at the end of a failed run"))
        XCTAssertEqual(made?.symbol, "exclamationmark.triangle")
        XCTAssertEqual(made?.plain, plain)
        XCTAssertNil(made?.advice)
        XCTAssertEqual(made?.record, raw)
        XCTAssertEqual(made?.verified, true)
    }

    func testAFailedRunWithoutTheDaemonsLineStillFoldsItsRecord() {
        let made: FailedEndWords? = words(detail: "  \(raw)\n")
        XCTAssertNil(made?.plain)
        XCTAssertEqual(made?.record, raw)
        XCTAssertEqual(made?.verified, true)
    }

    func testAResultNothingVerifiedSaysSoAndAsksForACheckBeforeTryingAgain() {
        let expectedTitle = String(localized: "Not verified: Dot could not confirm all of it", comment: "Notice at the end of a run whose acts the record never showed to hold, or whose end Dot's check did not accept (items 2096 and 2249)")
        let expectedAdvice = String(localized: "Check what already exists before you try again.", comment: "End of a run nothing verified: what to do before trying again (item 3594)")
        let made: FailedEndWords? = words(endReason: "unverified", failureReason: "Not verified: Dot could not confirm all of it.", detail: raw)
        XCTAssertEqual(made?.title, expectedTitle)
        XCTAssertEqual(made?.symbol, "questionmark.circle")
        XCTAssertNil(made?.plain)
        XCTAssertEqual(made?.advice, expectedAdvice)
        XCTAssertEqual(made?.record, raw)
        XCTAssertEqual(made?.verified, false)
        XCTAssertFalse(made?.symbol.contains("checkmark") ?? true)
        XCTAssertNotEqual(made?.title, String(localized: "Done", comment: "Status word: the run finished"))
    }

    func testAnUnmetEvidenceResultUsesItsOwnTitleAndNeverASuccessMark() {
        let expectedTitle = String(localized: "Not verified: the evidence is not enough", comment: "Notice at the end of a run whose goal check did not see the goal reached (item 2502)")
        let made: FailedEndWords? = words(endReason: unmetEvidence, detail: "the evidence is not sufficient")
        XCTAssertEqual(made?.title, expectedTitle)
        XCTAssertEqual(made?.symbol, "questionmark.circle")
        XCTAssertNil(made?.plain)
        XCTAssertEqual(made?.verified, false)
    }

    func testTheRecordIsLeftOutWhenItRepeatsThePlainWordsOrIsEmpty() {
        let title = String(localized: "The task failed", comment: "Notice at the end of a failed run")
        XCTAssertNil(words(failureReason: plain, detail: " \(plain) ")?.record)
        XCTAssertNil(words(detail: title)?.record)
        XCTAssertNil(words(failureReason: plain, detail: " \n ")?.record)
        let sameAsTitle: FailedEndWords? = words(failureReason: title, detail: raw)
        XCTAssertNil(sameAsTitle?.plain)
        XCTAssertEqual(sameAsTitle?.record, raw)
        let unverifiedTitle = String(localized: "Not verified: Dot could not confirm all of it", comment: "Notice at the end of a run whose acts the record never showed to hold, or whose end Dot's check did not accept (items 2096 and 2249)")
        XCTAssertNil(words(endReason: "unverified", detail: unverifiedTitle)?.record)
    }

    func testOtherEndsKeepTheirOwnDrawing() {
        XCTAssertNil(words(failureReason: plain, detail: raw, cutOff: true))
        XCTAssertNil(words(endReason: "partial", failureReason: plain, detail: raw))
        XCTAssertNil(words(status: "cancelled", detail: raw))
        XCTAssertNil(words(status: "done", detail: raw))
        XCTAssertNil(words(status: waitingEnd, detail: raw))
    }
}
