import Foundation
import XCTest

@testable import DotEngine

/// A run that ended not verified (item 2096): the chat's row carries the reason, and only a failed run with it reads so.
final class UnverifiedEndTests: XCTestCase {
    private let row: String = #"""
        {"id":"t1","title":"Report","source":"ui","created_at":1,"updated_at":2,"pinned_at":null,"run_count":1,
         "latest_run_id":"r1","latest_status":"failed","latest_created_at":1,"unread":true,"actor_id":null,
         "last_message":"Wrote report.md","last_role":"assistant","latest_end_reason":"unverified"}
        """#

    func testTheRowCarriesTheReasonAndAnOlderDaemonsRowHasNone() throws {
        let summary: ThreadSummary = try JSONDecoder().decode(ThreadSummary.self, from: Data(row.utf8))
        XCTAssertEqual(summary.latestEndReason, "unverified")
        XCTAssertTrue(endedUnverified(status: summary.latestStatus, endReason: summary.latestEndReason))
        let older: String = row.replacingOccurrences(of: #","latest_end_reason":"unverified""#, with: "")
        let old: ThreadSummary = try JSONDecoder().decode(ThreadSummary.self, from: Data(older.utf8))
        XCTAssertNil(old.latestEndReason)
        XCTAssertFalse(endedUnverified(status: old.latestStatus, endReason: old.latestEndReason))
    }

    func testOnlyAFailedRunWithTheReasonEndedNotVerified() {
        XCTAssertFalse(endedUnverified(status: "done", endReason: "unverified"))
        // An end the goal check did not accept is not verified too (item 2249), not "The run failed".
        XCTAssertTrue(endedUnverified(status: "failed", endReason: "goal_check_refused"))
        XCTAssertTrue(endedUnverified(status: "failed", endReason: "unmet_evidence"))
        // The check's own trouble is no end the owner reads (item 2981).
        for reason in ["goal_check_unavailable", "provider_refusal", "malformed_verdict", "unavailable"] {
            XCTAssertFalse(endedUnverified(status: "failed", endReason: reason), reason)
        }
        XCTAssertFalse(endedUnverified(status: "failed", endReason: nil))
    }

    /// A run that ended partly done (item 2581) is neither failed nor not verified, and its chip says no failure.
    func testAFailedRunWithTheReasonPartialEndedPartlyDone() throws {
        XCTAssertTrue(endedPartial(status: "failed", endReason: "partial"))
        XCTAssertFalse(endedPartial(status: "done", endReason: "partial"))
        XCTAssertFalse(endedPartial(status: "failed", endReason: nil))
        XCTAssertFalse(endedUnverified(status: "failed", endReason: "partial"))
        XCTAssertEqual(endCause(status: "failed", ending: "partial", error: "", result: "1. Pack.\n2. Move."), "")
    }

    /// The goal check's own trouble is a plain finished answer, as the web shows it (item 2981, `runoutcome.js`).
    func testTheGoalChecksOwnTroubleShowsAsDone() throws {
        for reason in ["unavailable", "goal_check_unavailable", "provider_refusal", "malformed_verdict"] {
            XCTAssertTrue(endedCheckTrouble(status: "failed", endReason: reason), reason)
            XCTAssertEqual(shownStatus("failed", endReason: reason), "done", reason)
        }
        // Only the store's failed end carries it, and a real outcome is never hidden.
        XCTAssertFalse(endedCheckTrouble(status: "done", endReason: "malformed_verdict"))
        for reason in ["unmet_evidence", "goal_check_refused", "unverified", "stalled", "limit", nil] {
            XCTAssertFalse(endedCheckTrouble(status: "failed", endReason: reason), reason ?? "nil")
            XCTAssertEqual(shownStatus("failed", endReason: reason), "failed", reason ?? "nil")
        }
        XCTAssertEqual(shownStatus("cancelled", endReason: nil), "cancelled")
    }
}
