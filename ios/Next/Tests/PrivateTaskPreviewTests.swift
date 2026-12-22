import Foundation
import UserNotifications
import XCTest
@testable import DotNext

final class PrivateTaskPreviewTests: XCTestCase {
    let enrollment = PreviewEnrollment(phone: "000000000001", key: Data(0..<32))
    let route = "#/runs/run_demo"
    let sent = 1_700_000_000
    /// The daemon's vector for an approval's step (tests/unit/test_private_task_preview.py).
    let approval = "apr_mbx3k2q1_a1b2c3"
    let stepBox = "AAECAwQFBgcICQoLdaRQp7aP0eT83GwNtndWLEALUu0gaoojaIcecuH6fWKK7ZXwWFf5dsq+vswM/iiripj+8WXmlwEUrgPAW0hKWS09nHSk"
        + "WMaxydmvPuCeNQs/pxJieYgmJPHl8jVjdRjtu4fopjHkHpYlchOztcGpieLNIas6MVtYjhjDDmsrzLQ="

    /// An approval's alert as it arrives: the category the Mac sends, and its sealed preview.
    private func alert(approval: String, category: String) -> UNMutableNotificationContent {
        let content = UNMutableNotificationContent()
        content.categoryIdentifier = category
        content.userInfo = ["route": route, "approval_id": approval, "preview": ["v": 1, "at": sent, "box": stepBox]]
        return content
    }

    private func opened() throws -> PrivateTaskPreview {
        let envelope = PrivatePreviewEnvelope(version: 1, issued: sent, box: stepBox)
        return try XCTUnwrap(envelope.opened(enrollment: enrollment, route: route, now: sent + 1))
    }

    /// Item 3726: the action that allows comes only with the step on the notification.
    func testAnOpenedStepIsShownAndOnlyThenDoesTheAlertAllow() throws {
        let content = alert(approval: approval, category: ApprovalNotice.refuseCategory)
        try opened().write(into: content)
        XCTAssertEqual(content.title, "Vesper")
        XCTAssertEqual(content.body, "Run: date +%%Y > stamp", "iOS shows %% as %")
        XCTAssertEqual(content.categoryIdentifier, ApprovalNotice.shownCategory)
    }

    func testAPreviewWithNoStepLeavesTheAlertRefusingOnly() throws {
        let plain = try JSONDecoder().decode(PrivateTaskPreview.self, from: Data(#"{"bot":"Vesper","outcome":"waiting"}"#.utf8))
        let content = alert(approval: approval, category: ApprovalNotice.refuseCategory)
        plain.write(into: content)
        XCTAssertEqual(content.body, PrivateTaskOutcome.waiting.words)
        XCTAssertEqual(content.categoryIdentifier, ApprovalNotice.refuseCategory)
    }

    func testAStepGoesOnlyOnItsOwnApprovalsAlert() throws {
        let other = alert(approval: "apr_mbx3k2q1_ffffff", category: ApprovalNotice.refuseCategory)
        try opened().write(into: other)
        XCTAssertEqual(other.categoryIdentifier, ApprovalNotice.refuseCategory)
        // A step of high risk or a payment arrives with no category, and takes none.
        let unanswerable = alert(approval: approval, category: "")
        try opened().write(into: unanswerable)
        XCTAssertEqual(unanswerable.categoryIdentifier, "")
        XCTAssertEqual(unanswerable.body, PrivateTaskOutcome.waiting.words)
    }

    func testAnAllowIsSentOnlyFromANotificationThatShowsTheStep() throws {
        let shown = alert(approval: approval, category: ApprovalNotice.refuseCategory)
        try opened().write(into: shown)
        XCTAssertEqual(reply(PhonePush.approveAction, shown, enrollment), .send(approval: approval, approve: true))

        let arrived = alert(approval: approval, category: ApprovalNotice.refuseCategory)
        XCTAssertEqual(reply(PhonePush.approveAction, arrived, enrollment), .unseen(approval: approval))
        let claimed = alert(approval: approval, category: ApprovalNotice.shownCategory)
        XCTAssertEqual(reply(PhonePush.approveAction, claimed, enrollment), .unseen(approval: approval), "no words shown")
        claimed.body = "Run: something harmless"
        XCTAssertEqual(reply(PhonePush.approveAction, claimed, enrollment), .unseen(approval: approval), "other words")
        XCTAssertEqual(reply(PhonePush.approveAction, shown, nil), .unseen(approval: approval), "previews were switched off")
        XCTAssertEqual(reply(PhonePush.denyAction, arrived, nil), .send(approval: approval, approve: false))
        XCTAssertEqual(reply(UNNotificationDefaultActionIdentifier, shown, enrollment), .nothing)
    }

    private func reply(_ action: String, _ content: UNNotificationContent, _ key: PreviewEnrollment?) -> PhonePush.ApprovalReply {
        PhonePush.approvalReply(action, on: content, enrollment: { key })
    }

    func testTheCategoryTheMacSendsCannotAllow() {
        let actions: [String: [String]] = Dictionary(
            uniqueKeysWithValues: PhonePush.approvalCategories().map { ($0.identifier, $0.actions.map(\.identifier)) })
        XCTAssertEqual(actions, [
            "DOT_APPROVAL_REFUSE": [PhonePush.denyAction],
            ApprovalNotice.shownCategory: [PhonePush.approveAction, PhonePush.denyAction],
        ])
    }

    func testDaemonVectorsRenderTheImageFailedAndWaitingAlerts() throws {
        let cases: [(PrivateTaskOutcome, String)] = [
            (.image, "AAECAwQFBgcICQoLdaRQp7aP0eT83GwNtndWLEALUu0gaoojaIcebO3ybm7G91D8wrfEzqtEsc3yaaW5qag="),
            (.failed, "AAECAwQFBgcICQoLdaRQp7aP0eT83GwNtndWLEALUu0gaoojaIceY+H6ZW6AqMpTvsZRWKpAYClKsDPZwiYd"),
            (.waiting, "AAECAwQFBgcICQoLdaRQp7aP0eT83GwNtndWLEALUu0gaoojaIcecuH6fWKK7ZWhghgi94j4ts77/K/BIODZtw=="),
        ]
        for (outcome, box) in cases {
            let envelope = PrivatePreviewEnvelope(version: 1, issued: sent, box: box)
            let preview = try XCTUnwrap(envelope.opened(enrollment: enrollment, route: route, now: sent + 1))
            XCTAssertEqual(preview.bot, "Vesper")
            XCTAssertEqual(preview.outcome, outcome)
            XCTAssertFalse(preview.outcome.words.isEmpty)
        }
    }

    func testFailedKeyRemovalCannotClaimPrivatePreviewsAreOff() throws {
        let suite = "preview-opt-out-" + UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        PreviewKeyStore.changePreference(true, defaults: defaults)
        PreviewKeyStore.changePreference(false, defaults: defaults, revoke: { false })
        XCTAssertTrue(defaults.bool(forKey: PreviewKeyStore.setting))
        XCTAssertTrue(defaults.bool(forKey: PreviewKeyStore.revocationPending))
        PreviewKeyStore.changePreference(false, defaults: defaults, revoke: { true })
        XCTAssertFalse(defaults.bool(forKey: PreviewKeyStore.setting))
        XCTAssertFalse(defaults.bool(forKey: PreviewKeyStore.revocationPending))
    }

    func testWrongPhoneRouteTimeVersionAndCiphertextCannotReplaceTheGenericAlert() {
        let box = "AAECAwQFBgcICQoLdaRQp7aP0eT83GwNtndWLEALUu0gaoojaIcebO3ybm7G91D8wrfEzqtEsc3yaaW5qag="
        let envelope = PrivatePreviewEnvelope(version: 1, issued: sent, box: box)
        XCTAssertNil(envelope.opened(enrollment: enrollment, route: "#/runs/run_other", now: sent))
        XCTAssertNil(envelope.opened(enrollment: enrollment, route: route, now: sent + 300))
        let other = PreviewEnrollment(phone: "000000000002", key: enrollment.key)
        XCTAssertNil(envelope.opened(enrollment: other, route: route, now: sent))
        let newer = PrivatePreviewEnvelope(version: 2, issued: sent, box: box)
        XCTAssertNil(newer.opened(enrollment: enrollment, route: route, now: sent))
        let tampered = PrivatePreviewEnvelope(version: 1, issued: sent, box: "B" + String(box.dropFirst()))
        XCTAssertNil(tampered.opened(enrollment: enrollment, route: route, now: sent))
    }
}
