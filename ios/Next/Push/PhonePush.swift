// ActivityKit handles are used on the main actor. Its SDK has no Sendable annotations for the handles.
@preconcurrency import ActivityKit
import DotEngine
import UIKit
import UserNotifications
import os

@MainActor
final class PhonePushDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    /// When iOS called the app (item 4482): read before anything of the app is made.
    private let called: Double = ProcessInfo.processInfo.systemUptime
    let push: PhonePush = PhonePush()
    let model: AppModel = AppModel()

    func application(_ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        PhonePush.registerApprovalCategory()
        model.perf.called(at: called)
        NotificationCenter.default.addObserver(self, selector: #selector(sceneConnects), name: UIScene.willConnectNotification, object: nil)
        // ActivityKit can launch the app in the background to deliver an update token without drawing a window.
        if !LaunchOptions.read(UserDefaults.standard).drawsFixture {
            model.bind(push: push)
            if application.applicationState == .background { model.scene(.background) }
            model.load()
        }
        return true
    }

    /// What brings the app to the screen is known before its first picture (item 4483): a tap on a notification or a link opens
    /// what it names, and the chat last open is not drawn before it.
    func application(
        _ application: UIApplication, configurationForConnecting session: UISceneSession, options: UIScene.ConnectionOptions
    ) -> UISceneConfiguration {
        if options.notificationResponse != nil || !options.urlContexts.isEmpty { model.tapComes() }
        return UISceneConfiguration(name: nil, sessionRole: session.role)
    }

    @objc private func sceneConnects() { model.screenConnects() }

    /// The phone was unlocked: a key the Keychain would not give before it is read again (item 3658).
    func applicationProtectedDataDidBecomeAvailable(_ application: UIApplication) {
        model.readAgain()
    }

    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken token: Data) {
        push.receivedDeviceToken(token)
    }

    /// A background push of the daemon (item 2335): it woke the app to answer Dot's asks while it is not on the screen.
    nonisolated func application(
        _ application: UIApplication, didReceiveRemoteNotification info: [AnyHashable: Any],
        fetchCompletionHandler completion: @escaping @Sendable (UIBackgroundFetchResult) -> Void
    ) {
        let asks: Bool = (info["dot"] as? String) == "asks" && PhonePush.isOurs(info["phone"], key: PhonePush.pairedKey)
        Task { @MainActor in
            guard asks else { return completion(.noData) }
            let answered: Int = await model.answerWokenAsks()
            PhonePush.log.info("woken for asks answered=\(answered, privacy: .public)")
            completion(answered > 0 ? .newData : .noData)
        }
    }

    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: any Error) {
        PhonePush.log.error("APNs registration failed error=\(error.localizedDescription, privacy: .public)")
    }

    // Use UIKit's completion handlers on the main actor. The async delegate form crashed the older app on a tap.
    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
        withCompletionHandler completion: @escaping @Sendable () -> Void
    ) {
        let content: UNNotificationContent = response.notification.request.content
        let route: String? = content.userInfo["route"] as? String
        let action: String = response.actionIdentifier
        let ours: Bool = PhonePush.isOurs(content.userInfo["phone"], key: PhonePush.pairedKey)
        let reply: PhonePush.ApprovalReply =
            ours
            ? PhonePush.approvalReply(action, on: content, enrollment: PreviewKeyStore.read)
            : .anotherMac(notice: response.notification.request.identifier)
        Task { @MainActor in
            defer { model.tapIsTold() }
            if PhonePush.approvalAction(action) != nil {
                // An answer from the notification itself (item 3603): the chat does not open, and the completion
                // handler waits for the decision and its outcome notice, so iOS keeps the app alive for both.
                // A fixture scene draws without a Mac and answers nothing.
                if !LaunchOptions.read(UserDefaults.standard).drawsFixture { await push.answer(reply, route: route) }
            } else if action != UNNotificationDismissActionIdentifier {
                // The delegate already owns the same model the URL handler uses, even before bind or pairing completes.
                if ours { model.openNotification(route: route) } else { model.openAnotherMacsNotification() }
            }
            completion()
        }
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, willPresent notification: UNNotification,
        withCompletionHandler completion: @escaping @Sendable (UNNotificationPresentationOptions) -> Void
    ) {
        let info: [AnyHashable: Any] = notification.request.content.userInfo
        guard PhonePush.isOurs(info["phone"], key: PhonePush.pairedKey) else { return completion([]) }
        let route: String? = info["route"] as? String
        let run: String? = route.flatMap(PhoneRunLink.run(inRoute:))
        Task { @MainActor in
            completion(PhonePush.presentation(shown: run.map(push.shouldPresent(run:)) ?? false, counted: model.iconCount != nil))
        }
    }
}

/// Owns ActivityKit and UIKit callbacks for the current paired link. Token bytes stay in memory.
@MainActor
final class PhonePush {
    nonisolated static let log: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "push")
    private static let isSimulator: Bool = {
        #if targetEnvironment(simulator)
            true
        #else
            false
        #endif
    }()

    private var api: DaemonAPI?
    /// Whether this Mac's link has had the work of an app in front (``foreground()``) since it was made.
    private(set) var broughtForward: Bool = false
    private let registration: DeviceRegistration = DeviceRegistration(
        defaults: .standard, pause: { try await Task.sleep(for: $0) })
    private var linkWatch: Task<Void, Never>?
    private var unlockWatch: Task<Void, Never>?
    private enum StartChoice: Equatable, Sendable {
        case register(PhonePushToken)
        case forget
    }

    private var startRegistration: LiveRegistration<StartChoice>?
    private var cardRegistration: LiveRegistration<PhonePushToken>?
    private var retireCard: (@MainActor () -> Task<Void, Never>)?
    private var startWork: Task<Void, Never>?
    private var activityWork: Task<Void, Never>?
    private var activityStateWatch: Task<Void, Never>?
    private var activityWatch: Task<Void, Never>?
    private var activityID: String?
    private var offeredRuns: Set<String> = []
    /// The cards a newer one took the place of: iOS may name one again before it is gone.
    private var replacedCards: Set<String> = []
    private var leftOverCheck: Task<Void, Never>?
    private var leftOverAsked: Date = .distantPast
    private weak var model: AppModel?

    func bind(to model: AppModel) {
        self.model = model
    }

    func shouldPresent(run: String) -> Bool {
        let visibleRuns: Set<String> = model.flatMap { model in model.visiblePushThread.map(model.runs(of:)) } ?? []
        return Self.shouldPresent(
            run: run, visibleRuns: visibleRuns,
            tellEvenInOpenChat: UserDefaults.standard.bool(forKey: PrefKey.tellEvenInOpenChat))
    }

    /// Whether the alert for `run` shows: always, unless it is one of the chat on screen (`visibleRuns`) and
    /// this phone has not switched Tell me even in the open chat on (item 3540).
    nonisolated static func shouldPresent(run: String, visibleRuns: Set<String>, tellEvenInOpenChat: Bool) -> Bool {
        tellEvenInOpenChat || !visibleRuns.contains(run)
    }

    /// What an alert that comes while the app is open does. The number on the icon is the app's own while it has the
    /// Mac's list (`counted`, item 3933): the alert's counts every question, the app's the chats that wait.
    nonisolated static func presentation(shown: Bool, counted: Bool) -> UNNotificationPresentationOptions {
        var options: UNNotificationPresentationOptions = shown ? [.banner, .list, .sound] : []
        if !counted { options.insert(.badge) }
        return options
    }

    // MARK: Which Mac a push is from (item 3657)

    /// Whether a push, or a card, that names the pairing `phone` is of the Mac this phone is paired with now. A Mac the
    /// phone left while it was off may still push. One that names none (an older Mac's) counts as this Mac's, and so does
    /// any while the key cannot be read: an answer to an approval then reads the key again and is sent to no other Mac,
    /// and a tap or a wake only asks the Mac this phone is paired with.
    nonisolated static func isOurs(_ phone: Any?, key: () throws(KeychainError) -> String?) -> Bool {
        guard let phone = phone as? String else { return true }
        do throws(KeychainError) {
            guard let key: String = try key() else { return false }
            return phoneId(ofKey: key) == phone
        } catch {
            log.warning("a push's pairing was not checked: the phone key could not be read")
            return true
        }
    }

    /// What this phone's own notice carries: its route, and the pairing it is of, as it may still stand on the lock screen
    /// once the phone is paired with another Mac.
    nonisolated static func noticeInfo(route: String, key: () throws(KeychainError) -> String?) -> [String: String] {
        var info: [String: String] = ["route": route]
        do throws(KeychainError) {
            if let phone: String = try key().flatMap(phoneId) { info["phone"] = phone }
        } catch {
            log.warning("a notice does not name its pairing: the phone key could not be read")
        }
        return info
    }

    nonisolated static func pairedKey() throws(KeychainError) -> String? { try PhoneKeyStore().read() }

    // MARK: Answering an approval from its notification (items 3603 and 3726)

    nonisolated static let approveAction: String = "DOT_APPROVE"
    nonisolated static let denyAction: String = "DOT_DENY"

    /// How answering from the notification ended, for the notice the owner is told with. `unseen`: an allow from a
    /// notification that does not show the step, which is not sent. `anotherMac`: a step of a Mac this phone left.
    enum ApprovalOutcome: Equatable {
        case approved, refused, stale, failed, unconfirmed, unseen, anotherMac
    }

    /// What a notification's action does about its approval.
    enum ApprovalReply: Equatable {
        case send(approval: String, approve: Bool)
        case unseen(approval: String)
        /// A step of a Mac this phone left (item 3657): its id means nothing to the paired one, so nothing is sent.
        case anotherMac(notice: String)
        /// No approval's action (a tap, a dismissal), or an id that is not the daemon's.
        case nothing
    }

    /// An allow is sent only from a notification that shows the step it allows (item 3726), checked against the
    /// preview sealed for this phone; a refusal needs no such thing. `enrollment` is read for an allow alone.
    nonisolated static func approvalReply(
        _ action: String, on content: UNNotificationContent, enrollment: () -> PreviewEnrollment?
    ) -> ApprovalReply {
        guard let approve: Bool = approvalAction(action), let approval = content.userInfo["approval_id"] as? String,
            isApprovalId(approval)
        else { return .nothing }
        guard !approve || PrivateTaskPreview.shows(approval: approval, on: content, enrollment: enrollment()) else {
            return .unseen(approval: approval)
        }
        return .send(approval: approval, approve: approve)
    }

    func answer(_ reply: ApprovalReply, route: String?) async {
        switch reply {
        case .send(let approval, let approve): await answerApproval(approval, approve: approve, route: route)
        case .unseen(let approval): await tell(.unseen, approval: approval, route: route)
        case .anotherMac(let notice): await tell(.anotherMac, approval: notice, route: nil)
        case .nothing: return
        }
    }

    /// The categories of an approval's notification. The one the Mac sends refuses alone; the one the notification
    /// service extension sets, once the step's summary is on the notification, also allows. Both actions need the
    /// device unlocked, so a locked phone in another hand can neither allow nor refuse the owner's step; Deny is also
    /// destructive. Neither brings the app to the front.
    nonisolated static func approvalCategories() -> Set<UNNotificationCategory> {
        let approve: UNNotificationAction = UNNotificationAction(
            identifier: approveAction,
            title: String(localized: "Allow once", comment: "Approval notification: allows this step once"),
            options: [.authenticationRequired])
        let deny: UNNotificationAction = UNNotificationAction(
            identifier: denyAction,
            title: String(localized: "Refuse this step", comment: "Approval notification: refuses this step"),
            options: [.authenticationRequired, .destructive])
        return [
            UNNotificationCategory(
                identifier: ApprovalNotice.refuseCategory, actions: [deny], intentIdentifiers: [], options: []),
            UNNotificationCategory(
                identifier: ApprovalNotice.shownCategory, actions: [approve, deny], intentIdentifiers: [], options: []),
        ]
    }

    /// Registers the categories once at launch, before any pairing or fixture guard: a push that wakes the app for an
    /// action needs the actions already known to iOS.
    static func registerApprovalCategory() {
        UNUserNotificationCenter.current().setNotificationCategories(approvalCategories())
    }

    /// Whether a push's approval id has the daemon's shape (`apr_<base36>_<hex>`, `core/ids.py`): anything else is
    /// never put into a request path.
    nonisolated static func isApprovalId(_ id: String) -> Bool {
        id.wholeMatch(of: /apr_[0-9a-z]+_[0-9a-f]+/) != nil
    }

    /// How long an answer from the notification may take in all, retries included: iOS gives an action's handler
    /// about 30 s in the background, and the outcome notice must still be posted inside it.
    nonisolated static let answerBudget: Duration = .seconds(20)

    /// Whether a notification action allows (`true`), refuses (`false`), or is neither (a tap, a dismissal).
    nonisolated static func approvalAction(_ identifier: String) -> Bool? {
        switch identifier {
        case approveAction: true
        case denyAction: false
        default: nil
        }
    }

    /// The outcome of an answer the daemon took, by the approval's stored status: a status other than the one
    /// asked for means the step was no longer waiting as asked (answered elsewhere, expired, or kept).
    nonisolated static func outcome(approve: Bool, status: String) -> ApprovalOutcome {
        if status == (approve ? "approved" : "denied") { return approve ? .approved : .refused }
        return .stale
    }

    /// The outcome of an answer the daemon did not take: 409 and 404 say the approval is no longer waiting
    /// (answered already, or gone); anything else is a failure the owner must see and answer in the app.
    nonisolated static func outcome(error: DaemonRequestError) -> ApprovalOutcome {
        error.statusCode == 409 || error.statusCode == 404 ? .stale : .failed
    }

    /// Whether a refused answer is read back before it is told (item 3608): a 409 on a retry may be this phone's
    /// own earlier attempt, which reached the daemon before its reply was lost, so only the stored record says
    /// whether the answer counted. A first attempt's 409, and any 404, is no longer waiting as it stands.
    nonisolated static func readsStored(error: DaemonRequestError, retried: Bool) -> Bool {
        retried && error.statusCode == 409
    }

    /// The outcome of that read, by the same rule as an answer the daemon took: a matching stored decision says
    /// allowed or refused, and any other decision, or none yet, says no longer waiting. A read that failed
    /// (`nil`) confirms neither, so the owner is told that instead of a guess.
    nonisolated static func outcome(approve: Bool, storedStatus: String?) -> ApprovalOutcome {
        guard let storedStatus else { return .unconfirmed }
        return outcome(approve: approve, status: storedStatus)
    }

    /// How long to wait before trying an answer again, or `nil` to stop: 1, 2 and 4 seconds, and only while the
    /// error is one a retry can change. A stale or refused answer is never sent again.
    nonisolated static func retryDelay(attempt: Int, error: DaemonRequestError) -> Int? {
        let delays: [Int] = [1, 2, 4]
        guard error.isRetryable, attempt < delays.count else { return nil }
        return delays[attempt]
    }

    /// Answers one approval through the daemon's existing decision route and tells the owner how it ended with a
    /// local notification, never silently. The paired API is read from its stores, as an App Intent reads it, so
    /// this works while the app was in the background or not running and before the model has loaded.
    func answerApproval(_ approval: String, approve: Bool, route: String?) async {
        let outcome: ApprovalOutcome = await withTaskGroup(of: ApprovalOutcome.self) { group in
            group.addTask { await self.sendDecision(approval, approve: approve) }
            group.addTask {
                // Past the budget the answer counts as not sent, and the owner is told so while iOS still runs us.
                try? await Task.sleep(for: Self.answerBudget)
                return .failed
            }
            let first: ApprovalOutcome = await group.next() ?? .failed
            group.cancelAll()
            return first
        }
        await tell(outcome, approval: approval, route: route)
    }

    private func sendDecision(_ approval: String, approve: Bool) async -> ApprovalOutcome {
        let api: DaemonAPI?
        do {
            api = try AppModel.pairedAPI()
        } catch {
            Self.log.error("approval answer: the phone key could not be read")
            return .failed
        }
        guard let api else {
            Self.log.error("approval answer: this phone is not paired")
            return .failed
        }
        var attempt: Int = 0
        while true {
            do throws(DaemonRequestError) {
                let record: ApprovalRecord = try await api.decide(
                    approval: approval, approve: approve, note: "", remember: false, attachments: [])
                return Self.outcome(approve: approve, status: record.status)
            } catch {
                guard let delay: Int = Self.retryDelay(attempt: attempt, error: error) else {
                    Self.log.warning(
                        "approval answer not taken status=\(error.statusCode ?? 0, privacy: .public) attempts=\(attempt + 1, privacy: .public)")
                    // One read of the stored record, still inside `answerApproval`'s budget (item 3608).
                    guard Self.readsStored(error: error, retried: attempt > 0) else { return Self.outcome(error: error) }
                    let stored: String?
                    do throws(DaemonRequestError) {
                        stored = try await api.approval(approval).status
                    } catch {
                        Self.log.warning(
                            "approval answer read back failed status=\(error.statusCode ?? 0, privacy: .public)")
                        stored = nil
                    }
                    return Self.outcome(approve: approve, storedStatus: stored)
                }
                attempt += 1
                do { try await Task.sleep(for: .seconds(delay)) } catch { return .failed }
            }
        }
    }

    /// The outcome as a local notification: no category (its actions must not be offered again), the original
    /// route so a tap opens the chat and the banner shows in the open app, and no badge (the daemon counts it).
    private func tell(_ outcome: ApprovalOutcome, approval: String, route: String?) async {
        let content: UNMutableNotificationContent = UNMutableNotificationContent()
        content.title =
            switch outcome {
            case .approved: String(localized: "You allowed that step.", comment: "Approval notification: the step was allowed")
            case .refused: String(localized: "You refused that step.", comment: "Approval notification: the step was refused")
            case .stale:
                String(
                    localized: "That step is no longer waiting.",
                    comment: "Approval notification: the approval was already answered or expired")
            case .failed:
                String(localized: "Your answer could not be sent.", comment: "Approval notification: the answer failed")
            case .unconfirmed:
                String(
                    localized: "Your answer could not be confirmed.",
                    comment: "Approval notification: whether the answer counted could not be read back")
            case .unseen:
                String(
                    localized: "That step was not allowed.",
                    comment: "Approval notification: Allow once was not sent, as the notification did not show the step")
            case .anotherMac:
                String(
                    localized: "That step is on another Mac.",
                    comment: "Approval notification: the answer was not sent, as this phone is no longer paired with the Mac that asked")
            }
        content.body =
            outcome == .anotherMac
            ? String(localized: "Pair with that Mac to answer it.", comment: "Approval notification: the step is of a Mac this phone left")
            : String(localized: "Open Dot to see it.", comment: "Approval notification: opens the chat")
        content.sound = .default
        if let route { content.userInfo = Self.noticeInfo(route: route, key: Self.pairedKey) }
        let request: UNNotificationRequest = UNNotificationRequest(
            identifier: "approval-\(approval)-\(outcome)", content: await NoticeFace.dressed(content), trigger: nil)
        do {
            try await UNUserNotificationCenter.current().add(request)
        } catch {
            Self.log.error("approval outcome notice failed error=\(error.localizedDescription, privacy: .public)")
        }
    }

    #if DEBUG
        /// Tests only: holds `work` as the Live Activity watch, as a real phone's `activityWatch` (which ignores
        /// cancellation) is held, so a test can prove `disconnect()` does not wait on it.
        func holdActivityWatch(_ work: Task<Void, Never>) { activityWatch = work }
    #endif

    func connect(to api: DaemonAPI) {
        self.api = api
        applyCardPrivacy()
        guard !Self.isSimulator else { return }
        register(with: api)
        refreshStartToken()
        refreshActivities()
        // Needs no permission, and a launch in the background may be the only one for long (item 3725).
        UIApplication.shared.registerForRemoteNotifications()
        if UIApplication.shared.applicationState == .active { foreground() }
    }

    /// What a return to the app does, for a start that found the app not yet active: `connect(to:)` leaves it to the first
    /// time the app is, which is no return and so did nothing before (the permission was never asked for).
    func foregroundIfOwed() {
        if !broughtForward { foreground() }
    }

    func foreground() {
        broughtForward = true
        guard !Self.isSimulator else { return }
        // Only while paired: after forgetting the Mac the widget keeps drawing generic (`disconnect`).
        guard let api else { return }
        applyCardPrivacy()
        Task { await DeliveredNotices.removeSettled(api: api) }
        Task {
            do {
                _ = try await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge])
            } catch {
                Self.log.error("Notification permission request failed error=\(error.localizedDescription, privacy: .public)")
            }
            if self.api != nil { UIApplication.shared.registerForRemoteNotifications() }
        }
        registration.postAgain()
        retryLiveTokens()
        refreshStartToken()
        refreshActivities()
    }

    /// Lets go of the paired link at once: its work is cancelled, not waited on, and the cards and the Mac's copies of the
    /// tokens are ended in a task of their own. Nothing here may hold up forgetting the key (item 2187): ActivityKit's
    /// update sequences (`activityUpdates`, `activityStateUpdates`, `pushTokenUpdates`) do not end when their task is
    /// cancelled, so waiting on `activityWatch` kept Pair again from ever reaching the pairing screen on a real phone.
    /// Each cancelled task checks `Task.isCancelled` after its next wake and writes nothing more here; a request already
    /// on its way when it was cancelled may still reach the Mac, with the old key.
    func disconnect() {
        PreviewKeyStore.forgetMac(defaults: .standard, revoke: PreviewKeyStore.revoke)
        DeliveredNotices.forgetMac()
        let paired: DaemonAPI? = api
        api = nil
        broughtForward = false
        offeredRuns = []
        leftOverCheck?.cancel()
        leftOverCheck = nil
        leftOverAsked = .distantPast
        registration.disconnect()
        startRegistration?.stop()
        startRegistration = nil
        cardRegistration?.stop()
        cardRegistration = nil
        retireCard = nil
        // A Mac that never heard of the switch may still push the chat's words: the widget keeps them off from here.
        UserDefaults(suiteName: nextAppGroup)?.set(false, forKey: DotFleetAttributes.detailAllowed)
        [linkWatch, unlockWatch, startWork, activityWatch, activityWork, activityStateWatch].forEach { $0?.cancel() }
        linkWatch = nil
        unlockWatch = nil
        startWork = nil
        activityWatch = nil
        activityWork = nil
        activityStateWatch = nil
        activityID = nil
        let activities: [Activity<DotFleetAttributes>] = Activity<DotFleetAttributes>.activities
        let order: Int = registration.nextOrder()
        // The cleanup captures the old paired API. Removing the local key can finish even if the Mac is offline.
        Task {
            for activity in activities { await activity.end(nil, dismissalPolicy: .immediate) }
            guard let paired else { return }
            _ = await Self.post("forget device") { () async throws(DaemonRequestError) in try await paired.forgetDevicePush(order: order) }
        }
    }

    func receivedDeviceToken(_ token: Data) {
        guard let token = PhonePushToken(token) else {
            Self.log.error("APNs returned a device token of unexpected length")
            return
        }
        registration.received(token)
    }

    func previewSettingChanged() {
        applyCardPrivacy()
        registration.choiceChanged()
    }

    /// Tells the widget whether it may draw what a card carries, and with the switch on makes the cards the phone holds
    /// generic at once, whatever the Mac knows (item 3725).
    private func applyCardPrivacy() {
        let hidden: Bool = PreviewKeyStore.readsOn(.standard)
        UserDefaults(suiteName: nextAppGroup)?.set(!hidden, forKey: DotFleetAttributes.detailAllowed)
        guard hidden else { return }
        let cards: [Activity<DotFleetAttributes>] = Activity<DotFleetAttributes>.activities
        guard !cards.isEmpty else { return }
        // The owner may lock the phone right after the switch: iOS is asked for the time the cards take.
        let hold: BackgroundHold = BackgroundHold(name: "generic cards", short: {})
        Task {
            for card in cards { await Self.hideWords(of: card) }
            hold.end()
        }
    }

    /// Makes a card generic. One that ended is drawn no more by an update, so it is taken off the lock screen.
    private static func hideWords(of card: Activity<DotFleetAttributes>) async {
        switch card.activityState {
        case .ended: await card.end(nil, dismissalPolicy: .immediate)
        case .dismissed: break
        default:
            await card.update(
                ActivityContent(state: card.content.state.generic, staleDate: card.content.staleDate))
        }
    }

    /// The card the phone starts itself: generic while the switch is on.
    nonisolated static func ownCard(
        _ state: DotFleetAttributes.ContentState, defaults: UserDefaults
    ) -> DotFleetAttributes.ContentState {
        PreviewKeyStore.readsOn(defaults) ? state.generic : state
    }

    private func register(with api: DaemonAPI) {
        guard let entitlement = Bundle.main.object(forInfoDictionaryKey: "DotApsEnvironment") as? String,
            let environment = PhonePushEnvironment(entitlement: entitlement)
        else {
            Self.log.error("The build has no recognized APNs environment")
            return
        }
        registration.connect(
            DeviceRegistration.Link(
                claim: {
                    PreviewClaim.of(
                        shownOn: PreviewKeyStore.readsOn(.standard), enrolls: PreviewKeyStore.wantsEnrollment,
                        https: api.host.origin.scheme == "https",
                        readable: UIApplication.shared.isProtectedDataAvailable,
                        key: { phoneId(ofKey: api.key).flatMap { PreviewKeyStore.enroll($0)?.key } })
                },
                send: { token, key, order async throws(DaemonRequestError) in
                    try await api.registerDevicePush(token, environment: environment, previewKey: key, order: order)
                }))
        let network: LinkWatcher = LinkWatcher.system()
        linkWatch?.cancel()
        linkWatch = Task { [weak self] in
            for await link in network.updates() where link.online {
                guard !Task.isCancelled else { return }
                self?.registration.retry()
                self?.retryLiveTokens()
            }
        }
        // The preview key can be read once the phone is unlocked, also with the app not in front.
        unlockWatch?.cancel()
        unlockWatch = Task { [weak self] in
            for await _ in NotificationCenter.default.notifications(
                named: UIApplication.protectedDataDidBecomeAvailableNotification
            ).map({ _ in true }) { self?.registration.retry() }
        }
    }

    private func retryLiveTokens() {
        startRegistration?.retry()
        cardRegistration?.retry()
    }

    private func refreshStartToken() {
        guard let api, startWork == nil else { return }
        let registration = LiveRegistration<StartChoice>(pause: LiveRegistration<StartChoice>.sleep(for:)) { choice in
            await Self.livePost("start token") { () async throws(DaemonRequestError) in
                switch choice {
                case .register(let token): try await api.registerLiveStart(token)
                case .forget: try await api.forgetLiveStart()
                }
            }
        }
        startRegistration = registration
        startWork = Task {
            // A change of permission and a rotation are observed together. Each pass reads the current value so
            // a token emitted before Live Activities were switched off cannot register it again after deletion.
            let changes: AsyncStream<Bool> = AsyncStream(bufferingPolicy: .bufferingNewest(1)) { continuation in
                let tokens: Task<Void, Never> = Task {
                    for await _ in Activity<DotFleetAttributes>.pushToStartTokenUpdates { continuation.yield(true) }
                }
                let permission: Task<Void, Never> = Task {
                    for await enabled in ActivityAuthorizationInfo().activityEnablementUpdates { continuation.yield(enabled) }
                }
                continuation.onTermination = { _ in tokens.cancel(); permission.cancel() }
                continuation.yield(ActivityAuthorizationInfo().areActivitiesEnabled)
            }
            for await _ in changes {
                if Task.isCancelled { return }
                if ActivityAuthorizationInfo().areActivitiesEnabled {
                    let token = Activity<DotFleetAttributes>.pushToStartToken.flatMap(PhonePushToken.init)
                    registration.set(token.map(StartChoice.register))
                } else {
                    registration.set(.forget)
                }
            }
        }
    }

    private func refreshActivities() {
        guard api != nil, activityWatch == nil else { return }
        activityWatch = Task { [weak self] in
            for activity in Activity<DotFleetAttributes>.activities { self?.observe(activity) }
            for await activity in Activity<DotFleetAttributes>.activityUpdates {
                if Task.isCancelled { return }
                self?.observe(activity)
            }
        }
    }

    private func observe(_ activity: Activity<DotFleetAttributes>) {
        guard let api, activityID != activity.id, !replacedCards.contains(activity.id),
            activity.activityState == .active || activity.activityState == .stale
        else { return }
        // A Mac this phone left can still start a card on it (item 3657).
        guard Self.isOurs(activity.attributes.phone, key: { () throws(KeychainError) in api.key }) else {
            Task { await activity.end(nil, dismissalPolicy: .immediate) }
            return
        }
        // One card stands, the newest (item 3745): the Mac starts one when it knows of none it can update.
        for older in Activity<DotFleetAttributes>.activities where older.id != activity.id && older.id == activityID {
            replacedCards.insert(older.id)
            Task { await older.end(nil, dismissalPolicy: .immediate) }
        }
        let previous = retireCard?()
        activityStateWatch?.cancel()
        activityID = activity.id
        let history = CardTokenHistory()
        let registration = LiveRegistration<PhonePushToken>(pause: LiveRegistration<PhonePushToken>.sleep(for:)) { token in
            await history.post(token) {
                await Self.livePost("activity token") { () async throws(DaemonRequestError) in
                    try await api.registerFleetPush(token)
                }
            }
        }
        cardRegistration = registration
        let tokens: Task<Void, Never> = Task { @MainActor in
            await previous?.value
            guard !Task.isCancelled else { return }
            registration.set(activity.pushToken.flatMap(PhonePushToken.init))
            for await bytes in activity.pushTokenUpdates {
                guard !Task.isCancelled else { return }
                if let token = PhonePushToken(bytes) { registration.set(token) }
            }
        }
        activityWork = tokens
        let retire: @MainActor () -> Task<Void, Never> = {
            tokens.cancel()
            let current = activity.pushToken.flatMap(PhonePushToken.init)
            return history.end(previous: previous, post: registration.finish(), current: current) { token in
                _ = await Self.post("forget activity token") { () async throws(DaemonRequestError) in
                    try await api.forgetFleetPush(token)
                }
            }
        }
        retireCard = retire
        activityStateWatch = Task { @MainActor in
            var last: ActivityState = activity.activityState
            if last == .active || last == .stale {
                for await state in activity.activityStateUpdates where state == .ended || state == .dismissed {
                    last = state
                    break
                }
            }
            guard !Task.isCancelled else { return }
            // iOS ends a card after eight hours, and its runs may still be at work: they are offered one again. The Mac
            // ends one whose runs are over, and a card the owner swiped away does not come back.
            if last == .ended, !activity.content.state.workingRuns.isEmpty { self.offeredRuns = [] }
            _ = retire()
        }
    }

    private static func livePost(
        _ operation: String, _ send: @Sendable () async throws(DaemonRequestError) -> Void
    ) async -> LivePostReply {
        guard !Task.isCancelled else { return .refused }
        do {
            try await send()
            return .accepted
        } catch {
            log.warning("Push registration failed operation=\(operation, privacy: .public) status=\(error.statusCode ?? 0) retry=\(error.isRetryable)")
            return error.isRetryable ? .retry : .refused
        }
    }

    /// Sources excluded from the daemon's fleet in notify/apns_watch.py.
    private static let unwatchedSources: Set<String> = ["schedule", "watcher", "initiative", "reply", "eval", "review"]

    /// Starts one fleet card from a fresh connected list. The daemon owns its live updates and ending; the app ends only a
    /// card left over once nothing is at work (item 3246).
    func show(_ list: ListProjection) {
        guard !Self.isSimulator else { return }
        guard api != nil, list.freshness == .live else { return }
        let running: [ThreadRow] = list.ordered.filter {
            let summary: ThreadSummary = $0.summary
            return !Self.unwatchedSources.contains(summary.source) && (summary.latestStatus == "running" || summary.latestStatus == "blocked")
        }
        let ids: Set<String> = Set(running.map(\.summary.latestRunId))
        endLeftOverCards(running: ids)
        offeredRuns.formIntersection(ids)
        guard UIApplication.shared.applicationState == .active, !ids.subtracting(offeredRuns).isEmpty,
            ActivityAuthorizationInfo().areActivitiesEnabled
        else { return }
        guard !Activity<DotFleetAttributes>.activities.contains(where: { $0.activityState == .active || $0.activityState == .stale }) else {
            offeredRuns.formUnion(ids)
            return
        }
        do {
            let rows: [DotFleetAttributes.Row] = running.prefix(4).map { row in
                let summary: ThreadSummary = row.summary
                let waiting: Bool = summary.latestStatus == "blocked"
                return DotFleetAttributes.Row(
                    runId: summary.latestRunId, title: summary.title, agent: "", status: waiting ? "waiting" : "working",
                    kind: waiting ? "waiting" : "working", line: waiting ? "Waiting for you" : "Working", startedAt: summary.latestCreatedAt)
            }
            // The lock screen shows this card. A phone that turned Private task previews on keeps the chat's title off it.
            let state: DotFleetAttributes.ContentState = Self.ownCard(
                DotFleetAttributes.ContentState(active: running.count, rows: rows), defaults: .standard)
            let activity: Activity<DotFleetAttributes> = try Activity.request(
                attributes: DotFleetAttributes(fleetId: fleetActivityId),
                content: ActivityContent(state: state, staleDate: Date(timeIntervalSinceNow: DotFleetAttributes.ContentState.staleSeconds)),
                pushType: .token)
            // Only a card that stands counts: one iOS refused is asked for again at the list's next change.
            offeredRuns.formUnion(ids)
            observe(activity)
        } catch {
            Self.log.error("Live Activity request failed error=\(error.localizedDescription, privacy: .public)")
        }
    }

    /// Ends the cards of runs that are over (items 3246 and 3745), once the Mac has said of each run that it is, at most
    /// once a minute. Each end is seen by `observe`, which tells the Mac to forget the card's token.
    private func endLeftOverCards(running: Set<String>) {
        let now: Date = Date()
        guard let api, leftOverCheck == nil, now.timeIntervalSince(leftOverAsked) >= 60 else { return }
        let cards: [Activity<DotFleetAttributes>] = Activity<DotFleetAttributes>.activities.filter {
            ($0.activityState == .active || $0.activityState == .stale)
                && $0.content.state.mayBeLeftOver(running: running, at: now.timeIntervalSince1970)
        }
        guard !cards.isEmpty else { return }
        leftOverAsked = now
        leftOverCheck = Task { [weak self] in
            for card in cards where await !Self.anyWorks(card.content.state.workingRuns, api: api) {
                guard !Task.isCancelled else { return }
                await card.end(nil, dismissalPolicy: .immediate)
            }
            guard !Task.isCancelled else { return }
            self?.leftOverCheck = nil
        }
    }

    /// Whether the Mac says one of `runs` is at work; a run it cannot be asked about may be.
    private static func anyWorks(_ runs: [String], api: DaemonAPI) async -> Bool {
        for run in runs {
            do throws(DaemonRequestError) {
                if try await api.runHead(run).run.isActive { return true }
            } catch {
                if error.statusCode != 404 { return true }
            }
        }
        return false
    }

    /// The API makes one request per attempt. APNs tokens and daemon response bodies stay out of push logs.
    @discardableResult
    private static nonisolated func post(_ operation: String, _ send: @Sendable () async throws(DaemonRequestError) -> Void) async -> Bool {
        for backoff: Int in [1, 2, 4, 0] {
            if Task.isCancelled { return false }
            do {
                try await send()
                return true
            } catch {
                if Task.isCancelled { return false }
                log.warning("Push registration failed operation=\(operation, privacy: .public) status=\(error.statusCode ?? 0) retry=\(error.isRetryable && backoff > 0)")
                guard error.isRetryable, backoff > 0 else { return false }
                do { try await Task.sleep(for: .seconds(backoff)) } catch is CancellationError { return false } catch {
                    preconditionFailure("Task.sleep throws only CancellationError: \(error)")
                }
            }
        }
        return false
    }
}

/// Time asked of iOS to finish something as the app leaves the front; given back at `end`. When iOS wants it back
/// sooner, `short` is told, so that it can close what is open, and the time is given back a second later at the latest.
@MainActor
final class BackgroundHold {
    /// iOS gives about 30 seconds: what is left after these is for closing the streams and the notice.
    static let secondsForSending: Double = 22

    private var id: UIBackgroundTaskIdentifier = .invalid

    init(name: String, short: @escaping @MainActor () -> Void) {
        id = UIApplication.shared.beginBackgroundTask(withName: name) { [weak self] in
            MainActor.assumeIsolated {
                short()
                Task {
                    try? await Task.sleep(for: .seconds(1))
                    self?.end()
                }
            }
        }
    }

    func end() {
        guard id != .invalid else { return }
        UIApplication.shared.endBackgroundTask(id)
        id = .invalid
    }
}
