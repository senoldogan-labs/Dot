import DotEngine
import XCTest

@testable import DotNext

/// Item 3725: Private task previews fail closed. A post the Mac did not answer is made again, the page does not say the
/// Mac has the choice before it answered, and the Live Activity is generic from the moment the switch is on.
@MainActor
final class DeviceRegistrationTests: XCTestCase {
    @MainActor
    private final class FakeMac {
        var reachable: Bool = false
        var claim: PreviewClaim = .key(Data(count: 32))
        var tries: Int = 0
        /// What each answered post carried as its key.
        var taken: [Data?] = []
        /// The place each try carried.
        var orders: [Int] = []
        /// The place the Mac keeps: it refuses a post that carries no higher one.
        var kept: Int = 0
        var duringTry: (() -> Void)?

        var link: DeviceRegistration.Link {
            DeviceRegistration.Link(
                claim: { self.claim },
                send: { _, key, order async throws(DaemonRequestError) in
                    self.tries += 1
                    self.orders.append(order)
                    let during: (() -> Void)? = self.duringTry
                    self.duringTry = nil
                    during?()
                    guard self.reachable else {
                        throw .transport(path: "/api/phone/apns", underlying: URLError(.cannotConnectToHost))
                    }
                    guard order > self.kept else {
                        throw .status(
                            path: "/api/phone/apns", code: 409,
                            body: #"{"message":"kept","context":{"order":\#(order),"kept":\#(self.kept)}}"#)
                    }
                    self.kept = order
                    self.taken.append(key)
                })
        }
    }

    private let key: Data = Data(count: 32)
    private var suite: String = ""
    private var defaults: UserDefaults = .standard

    override func setUp() async throws {
        suite = "device-registration-" + UUID().uuidString
        defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
    }

    override func tearDown() async throws {
        defaults.removePersistentDomain(forName: suite)
    }

    /// The switch on, a token from APNs, and a Mac whose waits pass at once.
    private func switchedOn(_ mac: FakeMac) throws -> DeviceRegistration {
        defaults.set(true, forKey: PreviewKeyStore.setting)
        let registration = DeviceRegistration(defaults: defaults, pause: { _ in await Task.yield() })
        registration.connect(mac.link)
        registration.received(try XCTUnwrap(PhonePushToken(Data(repeating: 1, count: 32))))
        registration.choiceChanged()
        return registration
    }

    private func wait(until done: () -> Bool) async {
        for _ in 0..<10_000 where !done() { await Task.yield() }
        XCTAssertTrue(done())
    }

    private var stillSending: Bool {
        PreviewKeyStore.stillSending(
            on: defaults.bool(forKey: PreviewKeyStore.setting), revocationPending: false,
            keyFailed: defaults.bool(forKey: PreviewKeyStore.keyFailed), confirmed: defaults.bool(forKey: PreviewKeyStore.confirmed))
    }

    func testAMacThatComesBackAfterSeveralTriesTakesThePost() async throws {
        let mac = FakeMac()
        let registration = try switchedOn(mac)
        await wait { mac.tries >= 6 }
        XCTAssertFalse(defaults.bool(forKey: PreviewKeyStore.confirmed))
        XCTAssertTrue(stillSending, "the page must not read as in force on the Mac")
        mac.reachable = true
        await registration.work?.value
        XCTAssertEqual(mac.taken, [key])
        XCTAssertFalse(stillSending)
        XCTAssertEqual(mac.orders, Array(Set(mac.orders)).sorted(), "each try has a higher place than the one before")
    }

    func testAPlaceIsHigherThanTheLastEvenWithTheClockSetBack() async throws {
        let mac = FakeMac()
        mac.reachable = true
        let ahead: Int = Int(Date().timeIntervalSince1970 * 1_000) + 86_400_000
        defaults.set(ahead, forKey: DeviceRegistration.lastOrder)
        let registration = try switchedOn(mac)
        await registration.work?.value
        XCTAssertEqual(mac.orders.first, ahead + 1)
    }

    func testAPhoneThatLostItsPlaceGoesPastTheOneTheMacKeeps() async throws {
        let mac = FakeMac()
        mac.reachable = true
        mac.kept = Int(Date().timeIntervalSince1970 * 1_000) + 86_400_000
        let kept: Int = mac.kept
        let registration = try switchedOn(mac)
        await registration.work?.value
        XCTAssertEqual(mac.orders.last, kept + 1)
        XCTAssertEqual(mac.taken, [key])
        XCTAssertFalse(stillSending)
    }

    func testOnThenOffWhileTheMacIsAwayEndsWithTheLastChoice() async throws {
        let mac = FakeMac()
        let registration = try switchedOn(mac)
        await wait { mac.tries >= 2 }
        mac.claim = .off
        defaults.set(false, forKey: PreviewKeyStore.setting)
        registration.choiceChanged()
        mac.reachable = true
        await registration.work?.value
        XCTAssertEqual(mac.taken, [nil])
        XCTAssertFalse(defaults.bool(forKey: PreviewKeyStore.confirmed))
    }

    func testAnAnswerToAnOlderChoiceConfirmsNothing() async throws {
        let mac = FakeMac()
        mac.reachable = true
        mac.claim = .off
        var confirmedBetween: [Bool] = []
        let registration = try switchedOn(mac)
        mac.duringTry = {
            mac.claim = .key(self.key)
            registration.choiceChanged()
            mac.duringTry = { confirmedBetween.append(self.defaults.bool(forKey: PreviewKeyStore.confirmed)) }
        }
        await registration.work?.value
        XCTAssertEqual(mac.taken, [nil, key])
        XCTAssertEqual(confirmedBetween, [false])
        XCTAssertFalse(stillSending)
    }

    func testNothingIsSentWhileTheKeyCannotBeHad() async throws {
        let mac = FakeMac()
        mac.reachable = true
        mac.claim = .notYet
        let registration = try switchedOn(mac)
        for _ in 0..<50 { await Task.yield() }
        XCTAssertEqual(mac.tries, 0)
        mac.claim = .key(key)
        await registration.work?.value
        XCTAssertEqual(mac.taken, [key])
    }

    func testAPhoneThatCannotMakeItsKeySaysSoAndSendsNothing() async throws {
        let mac = FakeMac()
        mac.reachable = true
        mac.claim = .noKey
        let registration = try switchedOn(mac)
        await wait { self.defaults.bool(forKey: PreviewKeyStore.keyFailed) }
        XCTAssertEqual(mac.tries, 0)
        XCTAssertFalse(stillSending, "the page says the key failed, not that the choice is on its way")
        mac.claim = .key(key)
        await registration.work?.value
        XCTAssertEqual(mac.taken, [key])
        XCTAssertFalse(defaults.bool(forKey: PreviewKeyStore.keyFailed))
    }

    func testForgettingTheMacKeepsTheChoice() {
        PreviewKeyStore.changePreference(true, defaults: defaults)
        PreviewKeyStore.forgetMac(defaults: defaults, revoke: { true })
        XCTAssertTrue(PreviewKeyStore.readsOn(defaults))
        // A switch turned off whose key could not be removed is off once the key goes.
        PreviewKeyStore.changePreference(false, defaults: defaults, revoke: { false })
        PreviewKeyStore.forgetMac(defaults: defaults, revoke: { true })
        XCTAssertFalse(PreviewKeyStore.readsOn(defaults))
    }

    func testAForgottenMacsKeyThatStayedIsTriedAgainAndTheChoiceStays() {
        PreviewKeyStore.changePreference(true, defaults: defaults)
        PreviewKeyStore.forgetMac(defaults: defaults, revoke: { false })
        PreviewKeyStore.removeOwedKey(defaults: defaults, revoke: { false })
        XCTAssertTrue(defaults.bool(forKey: PreviewKeyStore.leftKey))
        PreviewKeyStore.removeOwedKey(defaults: defaults, revoke: { true })
        XCTAssertFalse(defaults.bool(forKey: PreviewKeyStore.leftKey))
        XCTAssertTrue(PreviewKeyStore.readsOn(defaults))
        // Nothing is left: a key made since is not touched.
        PreviewKeyStore.removeOwedKey(defaults: defaults, revoke: { XCTFail("no key is left to remove"); return true })
    }

    func testAPhonePairedWithNoMacStillRemovesTheKeyItOwes() {
        let standard: UserDefaults = .standard
        let names: [String] = [PreviewKeyStore.setting, PreviewKeyStore.leftKey, PreviewKeyStore.revocationPending]
        let before: [Bool] = names.map(standard.bool(forKey:))
        defer { for (name, value) in zip(names, before) { standard.set(value, forKey: name) } }
        PreviewKeyStore.changePreference(true, defaults: standard)
        PreviewKeyStore.forgetMac(defaults: standard, revoke: { false })
        let model = AppModel() // No engine: no Mac is paired.
        model.revokePreviewKey = { true }
        model.scene(.active)
        XCTAssertFalse(standard.bool(forKey: PreviewKeyStore.leftKey))
        XCTAssertTrue(PreviewKeyStore.readsOn(standard))
        // The same for a switch turned off whose key stayed: it is off once the key is gone.
        PreviewKeyStore.changePreference(false, defaults: standard, revoke: { false })
        model.scene(.active)
        XCTAssertFalse(PreviewKeyStore.readsOn(standard))
    }

    func testAPhonePairedAgainWithoutLeavingTheAppRemovesTheKeyItOwes() async throws {
        let standard: UserDefaults = .standard
        let names: [String] = [PreviewKeyStore.setting, PreviewKeyStore.leftKey, PreviewKeyStore.revocationPending]
        let before: [Bool] = names.map(standard.bool(forKey:))
        defer { for (name, value) in zip(names, before) { standard.set(value, forKey: name) } }
        PreviewKeyStore.changePreference(true, defaults: standard)
        PreviewKeyStore.changePreference(false, defaults: standard, revoke: { false })
        XCTAssertTrue(PreviewKeyStore.readsOn(standard))
        let folder: URL = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: folder) }
        // Nothing listens there: only what comes before the Mac is asked is looked at.
        let host: DaemonHost = try XCTUnwrap(parseLoopbackDaemonHost("http://127.0.0.1:9"))
        let api: DaemonAPI = DaemonAPI(host: host, key: "none", session: DaemonAPI.makeSession(), streamSession: DaemonAPI.makeStreamSession())
        let asks: PhoneAskLoop = PhoneAskLoop(api: api, handler: PhoneAsks(isOnScreen: PhoneAsks.appIsOnScreen), clock: SystemClock())
        let engine: Engine = Engine(
            api: api, folder: folder, link: LinkWatcher(initial: .down), clock: SystemClock(), jitter: { 0 }, phoneAsks: asks)
        let model = AppModel()
        model.revokePreviewKey = { true }
        await model.load(read: { .ready(host, engine, asks) })?.value
        XCTAssertFalse(standard.bool(forKey: PreviewKeyStore.revocationPending))
        XCTAssertFalse(PreviewKeyStore.readsOn(standard))
        await engine.supervisor.stop()
    }

    func testTheSwitchOnNeverClaimsPreviewsAreOff() {
        func claim(shownOn: Bool, enrolls: Bool, https: Bool, readable: Bool, key: Data?) -> PreviewClaim {
            PreviewClaim.of(shownOn: shownOn, enrolls: enrolls, https: https, readable: readable, key: { key })
        }
        XCTAssertEqual(claim(shownOn: true, enrolls: true, https: true, readable: true, key: key), .key(key))
        XCTAssertEqual(claim(shownOn: true, enrolls: true, https: true, readable: false, key: key), .notYet)
        XCTAssertEqual(claim(shownOn: true, enrolls: true, https: false, readable: true, key: key), .notYet)
        XCTAssertEqual(claim(shownOn: true, enrolls: true, https: true, readable: true, key: nil), .noKey)
        // Turned off, but the key could not be removed: the switch still shows on.
        XCTAssertEqual(claim(shownOn: true, enrolls: false, https: true, readable: true, key: key), .notYet)
        XCTAssertEqual(claim(shownOn: false, enrolls: false, https: true, readable: true, key: key), .off)
    }

    func testTheWaitsDoubleUpToAMinute() {
        XCTAssertEqual(
            (0..<8).map { DeviceRegistration.retryDelay(failures: $0) },
            [1, 2, 4, 8, 16, 32, 60, 60].map { Duration.seconds($0) })
    }

    private let detailed = DotFleetAttributes.ContentState(
        active: 1,
        rows: [
            DotFleetAttributes.Row(
                runId: "run_1", title: "Divorce papers", agent: "Vesper", status: "waiting", kind: "command",
                line: "Run: open the file", startedAt: 5)
        ])

    private var generic: DotFleetAttributes.ContentState {
        DotFleetAttributes.ContentState(
            active: 1,
            rows: [
                DotFleetAttributes.Row(
                    runId: "run_1", title: "Dot", agent: "", status: "waiting", kind: "waiting", line: "Waiting for you",
                    startedAt: 5)
            ])
    }

    func testThePhonesOwnCardIsGenericFromTheMomentTheSwitchIsOn() {
        XCTAssertEqual(PhonePush.ownCard(detailed, defaults: defaults), detailed)
        PreviewKeyStore.changePreference(true, defaults: defaults)
        XCTAssertEqual(PhonePush.ownCard(detailed, defaults: defaults), generic, "nothing is confirmed yet")
        // A key removal that failed leaves the switch showing on.
        PreviewKeyStore.changePreference(false, defaults: defaults, revoke: { false })
        XCTAssertEqual(PhonePush.ownCard(detailed, defaults: defaults), generic)
    }

    func testTheWidgetDrawsDetailOnlyWhereTheAppSaidItMay() {
        XCTAssertEqual(detailed.drawn(nil), generic)
        XCTAssertEqual(detailed.drawn(defaults), generic, "nothing said yet")
        defaults.set(false, forKey: DotFleetAttributes.detailAllowed)
        XCTAssertEqual(detailed.drawn(defaults), generic)
        defaults.set(true, forKey: DotFleetAttributes.detailAllowed)
        XCTAssertEqual(detailed.drawn(defaults), detailed)
    }
}
