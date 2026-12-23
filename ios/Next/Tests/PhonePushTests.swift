@testable import DotEngine
import UserNotifications
import XCTest

@testable import DotNext

/// Item 3540: Tell me even in the open chat. The alert for the run of the chat on screen shows only its badge
/// while the switch is off (the default); with it on, the alert shows like any other run's.
final class PhonePushTests: XCTestCase {
    func testTheOpenChatsRunIsHiddenWhileTheSwitchIsOff() {
        XCTAssertFalse(PhonePush.shouldPresent(run: "run-1", visibleRuns: ["run-1"], tellEvenInOpenChat: false))
    }

    func testTheOpenChatsRunShowsWhileTheSwitchIsOn() {
        XCTAssertTrue(PhonePush.shouldPresent(run: "run-1", visibleRuns: ["run-1"], tellEvenInOpenChat: true))
    }

    func testAnotherRunsAlertShowsEitherWay() {
        XCTAssertTrue(PhonePush.shouldPresent(run: "run-2", visibleRuns: ["run-1"], tellEvenInOpenChat: false))
        XCTAssertTrue(PhonePush.shouldPresent(run: "run-2", visibleRuns: ["run-1"], tellEvenInOpenChat: true))
        XCTAssertTrue(PhonePush.shouldPresent(run: "run-1", visibleRuns: [], tellEvenInOpenChat: false))
    }

    /// Item 3933: the Mac's number for the icon counts more than the chats that wait, which the open app writes itself.
    func testAnAlertLeavesTheIconsNumberToTheAppWhileItHasTheList() {
        XCTAssertEqual(PhonePush.presentation(shown: true, counted: true), [.banner, .list, .sound])
        XCTAssertEqual(PhonePush.presentation(shown: true, counted: false), [.banner, .list, .sound, .badge])
        XCTAssertEqual(PhonePush.presentation(shown: false, counted: true), [])
        XCTAssertEqual(PhonePush.presentation(shown: false, counted: false), .badge)
    }

    /// Item 3744: an earlier run of the open chat that ends is on screen as the newest one is.
    func testAnEarlierRunOfTheOpenChatIsHiddenToo() {
        XCTAssertFalse(PhonePush.shouldPresent(run: "run-1", visibleRuns: ["run-1", "run-2"], tellEvenInOpenChat: false))
    }

    /// Item 3744: what iOS's own settings keep from the owner is said, the gravest first.
    func testThePageSaysWhatIosKeepsFromTheOwner() {
        XCTAssertEqual(noticeFlaw(permission: .denied, banners: .disabled, previews: .never, privatePreviews: true), .off)
        XCTAssertEqual(noticeFlaw(permission: .authorized, banners: .disabled, previews: .never, privatePreviews: true), .noBanners)
        XCTAssertEqual(noticeFlaw(permission: .authorized, banners: .enabled, previews: .never, privatePreviews: true), .noPreviews)
        XCTAssertNil(noticeFlaw(permission: .authorized, banners: .enabled, previews: .never, privatePreviews: false))
        XCTAssertNil(noticeFlaw(permission: .notDetermined, banners: .disabled, previews: .never, privatePreviews: true))
    }

    /// Item 3744: a notice goes with its chat, and with its step wherever that was answered.
    func testANoticeGoesOnceItsChatIsReadOrItsStepAnswered() async {
        let notices: [DeliveredNotices.Notice] = [
            .init(id: "done", run: "run-1", approval: nil),
            .init(id: "asks", run: "run-2", approval: "apr_1_a"),
            .init(id: "waits", run: "run-3", approval: "apr_2_b"),
            .init(id: "own", run: nil, approval: nil),
        ]
        XCTAssertEqual(DeliveredNotices.read(notices, runs: ["run-1", "run-9"]), ["done"])
        let settled: [String] = await DeliveredNotices.settled(notices) { $0 == "apr_2_b" }
        XCTAssertEqual(settled, ["asks"])
    }

    /// Item 3603: only the category's two actions answer; a tap or a dismissal is neither.
    func testOnlyTheApprovalActionsAnswer() {
        XCTAssertEqual(PhonePush.approvalAction(PhonePush.approveAction), true)
        XCTAssertEqual(PhonePush.approvalAction(PhonePush.denyAction), false)
        XCTAssertNil(PhonePush.approvalAction(UNNotificationDefaultActionIdentifier))
        XCTAssertNil(PhonePush.approvalAction(UNNotificationDismissActionIdentifier))
    }

    func testAnAnswerTheDaemonTookReadsItsStoredStatus() {
        XCTAssertEqual(PhonePush.outcome(approve: true, status: "approved"), .approved)
        XCTAssertEqual(PhonePush.outcome(approve: false, status: "denied"), .refused)
        XCTAssertEqual(PhonePush.outcome(approve: true, status: "denied"), .stale)
        XCTAssertEqual(PhonePush.outcome(approve: false, status: "expired"), .stale)
    }

    func testAStaleAnswerIsNotAFailureAndIsNeverRetried() {
        for code in [409, 404] {
            let error: DaemonRequestError = .status(path: "/api/approvals/apr_1/decision", code: code, body: "")
            XCTAssertEqual(PhonePush.outcome(error: error), .stale)
            XCTAssertNil(PhonePush.retryDelay(attempt: 0, error: error))
        }
    }

    /// Item 3608: a first attempt's 409 is no longer waiting and is never read back; a 409 after a retryable
    /// attempt may be that attempt, so the stored record is read once before anything is told.
    func testAConflictIsReadBackOnlyAfterARetry() {
        let conflict: DaemonRequestError = .status(path: "/api/approvals/apr_1/decision", code: 409, body: "")
        XCTAssertFalse(PhonePush.readsStored(error: conflict, retried: false))
        XCTAssertEqual(PhonePush.outcome(error: conflict), .stale)
        XCTAssertTrue(PhonePush.readsStored(error: conflict, retried: true))
        let gone: DaemonRequestError = .status(path: "/api/approvals/apr_1/decision", code: 404, body: "")
        XCTAssertFalse(PhonePush.readsStored(error: gone, retried: true))
    }

    func testAReadBackAnswerSaysWhatWasStored() {
        XCTAssertEqual(PhonePush.outcome(approve: true, storedStatus: "approved"), .approved)
        XCTAssertEqual(PhonePush.outcome(approve: false, storedStatus: "denied"), .refused)
        XCTAssertEqual(PhonePush.outcome(approve: true, storedStatus: "denied"), .stale)
        XCTAssertEqual(PhonePush.outcome(approve: false, storedStatus: "approved"), .stale)
        XCTAssertEqual(PhonePush.outcome(approve: true, storedStatus: "pending"), .stale)
        XCTAssertEqual(PhonePush.outcome(approve: false, storedStatus: "expired"), .stale)
    }

    func testAReadBackThatFailedConfirmsNothing() {
        XCTAssertEqual(PhonePush.outcome(approve: true, storedStatus: nil), .unconfirmed)
        XCTAssertEqual(PhonePush.outcome(approve: false, storedStatus: nil), .unconfirmed)
    }

    func testRetryableErrorsWaitOneTwoFourSecondsThenFail() {
        let busy: DaemonRequestError = .status(path: "/api/approvals/apr_1/decision", code: 503, body: "")
        XCTAssertEqual(PhonePush.retryDelay(attempt: 0, error: busy), 1)
        XCTAssertEqual(PhonePush.retryDelay(attempt: 1, error: busy), 2)
        XCTAssertEqual(PhonePush.retryDelay(attempt: 2, error: busy), 4)
        XCTAssertNil(PhonePush.retryDelay(attempt: 3, error: busy))
        XCTAssertEqual(PhonePush.outcome(error: busy), .failed)
        let lost: DaemonRequestError = .transport(path: "/api/approvals/apr_1/decision", underlying: URLError(.notConnectedToInternet))
        XCTAssertEqual(PhonePush.retryDelay(attempt: 0, error: lost), 1)
    }

    func testARefusalThatWillNotChangeIsNotRetried() {
        let refused: DaemonRequestError = .status(path: "/api/approvals/apr_1/decision", code: 403, body: "")
        XCTAssertNil(PhonePush.retryDelay(attempt: 0, error: refused))
        XCTAssertEqual(PhonePush.outcome(error: refused), .failed)
    }

    /// Item 3603: only an id of the daemon's shape goes into the decision's request path.
    func testOnlyAnApprovalIdOfTheDaemonsShapeIsAnswered() {
        XCTAssertTrue(PhonePush.isApprovalId("apr_mbx3k2q1_a1b2c3"))
        XCTAssertFalse(PhonePush.isApprovalId("apr_x/../runs"), "no path in an id")
        XCTAssertFalse(PhonePush.isApprovalId("run_mbx3k2q1_a1b2c3"), "another record's id")
        XCTAssertFalse(PhonePush.isApprovalId(""))
    }

    /// Item 3657: a Mac this phone left may still push. Only a push of the pairing it holds now is its own.
    func testAPushOfAMacThisPhoneLeftIsNotItsOwn() {
        let key: String = "phone.0123456789ab.secret"
        XCTAssertTrue(PhonePush.isOurs("0123456789ab", key: { key }))
        XCTAssertFalse(PhonePush.isOurs("ba9876543210", key: { key }), "the Mac it was paired with before")
        XCTAssertFalse(PhonePush.isOurs("0123456789ab", key: { nil }), "paired with none now")
        XCTAssertTrue(PhonePush.isOurs(nil, key: { key }), "an older Mac names no pairing")
        XCTAssertTrue(PhonePush.isOurs("ba9876543210", key: { () throws(KeychainError) in throw KeychainError(operation: "read", status: errSecInteractionNotAllowed) }), "the key cannot be read")
    }

    @MainActor
    func testANotificationOfAMacThisPhoneLeftOpensNoRun() {
        let model: AppModel = AppModel()
        model.openAnotherMacsNotification()
        XCTAssertNil(model.requestedRun)
        XCTAssertNotNil(model.anotherMacLink, "Home says whose it is")
    }

    /// The daemon names the pairing among a card's attributes; its card from before, and the app's own, name none.
    func testACardSaysWhichPairingItIsFor() throws {
        let named: DotFleetAttributes = try JSONDecoder().decode(
            DotFleetAttributes.self, from: Data(#"{"fleetId":"fleet","phone":"0123456789ab"}"#.utf8))
        XCTAssertEqual(named.phone, "0123456789ab")
        let older: DotFleetAttributes = try JSONDecoder().decode(DotFleetAttributes.self, from: Data(#"{"fleetId":"fleet"}"#.utf8))
        XCTAssertNil(older.phone)
    }
}
