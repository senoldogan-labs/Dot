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
        XCTAssertEqual(made?.plain, failureReasonWords(plain))
        XCTAssertNil(made?.advice)
        XCTAssertEqual(made?.record, raw)
    }

    func testAFailedRunWithoutTheDaemonsLineStillFoldsItsRecord() {
        let made: FailedEndWords? = words(detail: "  \(raw)\n")
        XCTAssertNil(made?.plain)
        XCTAssertEqual(made?.record, raw)
    }

    func testAResultNothingVerifiedSaysSoAndAsksForACheckBeforeTryingAgain() {
        let expectedTitle = String(localized: "Not verified: Dot could not confirm all of it", comment: "Notice at the end of a run whose acts the record never showed to hold, or whose end Dot's check did not accept (items 2096 and 2249)")
        let expectedAdvice = String(localized: "Check what already exists before you try again.", comment: "End of a run nothing verified: what to do before trying again (item 3594)")
        let made: FailedEndWords? = words(endReason: "unverified", failureReason: "Not verified: Dot could not confirm all of it.", detail: raw)
        XCTAssertEqual(made?.title, expectedTitle)
        XCTAssertNil(made?.plain)
        XCTAssertEqual(made?.advice, expectedAdvice)
        XCTAssertEqual(made?.record, raw)
        XCTAssertNotEqual(made?.title, String(localized: "Done", comment: "Status word: the run finished"))
    }

    func testAnUnmetEvidenceResultUsesItsOwnTitleAndNeverASuccessMark() {
        let expectedTitle = String(localized: "Not verified: the evidence is not enough", comment: "Notice at the end of a run whose goal check did not see the goal reached (item 2502)")
        let made: FailedEndWords? = words(endReason: unmetEvidence, detail: "the evidence is not sufficient")
        XCTAssertEqual(made?.title, expectedTitle)
        XCTAssertNil(made?.plain)
    }

    /// Item 4040: the reason may be in any language; the Mac's English openings are not part of it.
    func testTheRecordOfACheckIsItsReasonWithoutTheMacsEnglishOpenings() {
        let reason: String = "Randevu sayfası giriş istiyor."
        let openings: [String] = [
            "the goal cannot be reached from here. ",
            "the goal is still not reached after 3 rounds of further work. ",
            "the goal is not reached, and the run's limit is reached. ",
        ]
        for opening: String in openings {
            let made: FailedEndWords? = words(endReason: unmetEvidence, detail: "the evidence is not sufficient. \(opening)\(reason)")
            XCTAssertEqual(made?.record, reason, opening)
        }
        XCTAssertNil(words(endReason: unmetEvidence, detail: "the evidence is not sufficient")?.record, "nothing but the opening")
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

    /// Item 3806: a failed scheduled command says its exit in words, with what it printed behind Details.
    func testAFailedCommandSaysItsExitInWordsAndFoldsItsOutput() {
        let failed: FailedEndWords = commandEndWords(CommandEnding(way: .exited(code: 7), output: "no route to host"))
        XCTAssertEqual(failed.title, String(localized: "The task failed", comment: "Notice at the end of a failed run"))
        XCTAssertEqual(failed.plain?.contains("7"), true)
        XCTAssertEqual(failed.plain?.contains("["), false, "never the raw line of the exit code")
        XCTAssertEqual(failed.record, "no route to host")
        XCTAssertNil(commandEndWords(CommandEnding(way: .killed(afterSeconds: 900), output: "")).record, "nothing printed, nothing to open")
        XCTAssertEqual(commandEndWords(CommandEnding(way: .stopping(afterSeconds: 900), output: "")).plain?.contains("900"), true)
    }

    func testALineTheMacWroteForOneRunStaysAsItIs() {
        XCTAssertEqual(failureReasonWords("Internal error: KeyError: 'x'"), "Internal error: KeyError: 'x'")
    }

    func testATaskSaysWhenItGoesOnByItselfWithTheDayWhenThatIsNotToday() {
        let now: Date = Calendar.current.startOfDay(for: Date(timeIntervalSince1970: 1_800_000_000)).addingTimeInterval(3_600)
        let english: Locale = Locale(identifier: "en_US")
        let said: (TimeInterval) -> String = { goesOnWords(at: now.addingTimeInterval($0), now: now, format: .twentyFour, locale: english) }
        XCTAssertEqual(said(5_400), String(localized: "Dot goes on by itself at \("02:30").", comment: "Usage limit card: when the task goes on by itself; the argument is the clock time"))
        let day: String = now.addingTimeInterval(86_400).formatted(Date.FormatStyle(locale: english).weekday(.wide))
        XCTAssertTrue(said(86_400).contains(day) && said(86_400).contains("01:00"), said(86_400))
    }

    func testOtherEndsKeepTheirOwnDrawing() {
        XCTAssertNil(words(failureReason: plain, detail: raw, cutOff: true))
        XCTAssertNil(words(endReason: "partial", failureReason: plain, detail: raw))
        XCTAssertNil(words(status: "cancelled", detail: raw))
        XCTAssertNil(words(status: "done", detail: raw))
        XCTAssertNil(words(status: waitingEnd, detail: raw))
    }
}
