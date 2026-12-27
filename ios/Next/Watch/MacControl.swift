import CryptoKit
import DotEngine
import Foundation
import LocalAuthentication
import Observation
import UIKit
import os

// The Mac's mouse and keyboard from this phone (item 4028): Face ID takes them, a socket says what the fingers do, and
// the Mac answers each message. Whatever goes wrong lets go: the Mac itself releases a pressed button when the phone is
// silent, and takes itself back a minute after the phone was last heard.

/// One Face ID for the two signatures that take the Mac. Made for one take and let go after it.
struct MacFace: @unchecked Sendable {
    // `LAContext` is not marked `Sendable`; Apple lets it be used from any thread, and one take uses it, a call at a time.
    private let context: LAContext

    static func asked(reason: String) async throws(PaymentFaceError) -> MacFace {
        #if DEBUG && targetEnvironment(simulator)
            if TrialFace.key != nil { return MacFace(context: LAContext()) }
        #endif
        _ = try PaymentFace.key()
        let access: SecAccessControl = try PaymentFace.access()
        let context: LAContext = LAContext()
        context.localizedFallbackTitle = ""
        do {
            guard try await context.evaluateAccessControl(access, operation: .useKeySign, localizedReason: reason) else {
                throw PaymentFaceError.notConfirmed("Face ID said no")
            }
        } catch {
            throw .notConfirmed(String(describing: error))
        }
        return MacFace(context: context)
    }

    func sign(_ message: Data) async throws(PaymentFaceError) -> String {
        #if DEBUG && targetEnvironment(simulator)
            if let key = TrialFace.key { return try TrialFace.sign(message, key: key) }
        #endif
        let signed: Result<String, PaymentFaceError> = await Task.detached { [self] in
            do throws(PaymentFaceError) { return .success(try PaymentFace.sign(message, in: context)) } catch { return .failure(error) }
        }.value
        return try signed.get()
    }

    func end() { context.invalidate() }
}

#if DEBUG && targetEnvironment(simulator)
    /// The simulator has no Secure Enclave: a trial against a throwaway daemon hands over the key that daemon knows
    /// (`-DotNextTrialFaceKey`, base64 of the raw P-256 key). In no build a phone runs.
    enum TrialFace {
        static var key: Data? { UserDefaults.standard.string(forKey: "DotNextTrialFaceKey").flatMap { Data(base64Encoded: $0) } }

        static func sign(_ message: Data, key: Data) throws(PaymentFaceError) -> String {
            do {
                return try P256.Signing.PrivateKey(rawRepresentation: key).signature(for: message).derRepresentation.base64EncodedString()
            } catch {
                throw .unavailable(String(describing: error))
            }
        }
    }
#endif

@MainActor
@Observable
final class MacControl: HandControl {
    enum Phase: Equatable {
        case off
        /// Face ID is asked.
        case asking
        case taking
        /// The Mac is this phone's as soon as Dot's own work on the screen has come to its end.
        case finishing
        case on
        /// The link broke, or the app was away: the Mac waits a minute for this phone.
        case reconnecting
    }

    private struct Held {
        let api: DaemonAPI
        let id: String
    }

    private(set) var phase: Phase = .off {
        didSet {
            guard phase != oldValue else { return }
            UIApplication.shared.isIdleTimerDisabled = phase == .on
            // On either side of a lost link: what was typed while it was away never left the phone.
            keys?.forget()
            canvas?.sayHint()
        }
    }
    /// Why the take failed, why it is over, or why the last touch did nothing.
    private(set) var notice: String?
    private(set) var latches: KeyLatches = KeyLatches()
    /// **Finish** was tapped and what was done before it still waits for the Mac's answer: nothing new is taken.
    private(set) var givingBack: Bool = false
    /// Bumped at what the owner should feel: the Mac taken or given back, and a finger that is ready to drag.
    private(set) var feel: Int = 0
    private(set) var armed: Int = 0
    /// Whether the picture is one to act on: a touch on a frozen or a black one would hit what nobody sees.
    @ObservationIgnored var pictureIsLive: Bool = false {
        // A button this phone holds down is let go with the picture: the Mac hears the phone and would keep it down.
        // The keyboard's field is emptied on both sides of it: what it was given meanwhile was not sent.
        didSet {
            guard oldValue != pictureIsLive else { return }
            if !pictureIsLive { letGo() }
            keys?.forget()
            canvas?.sayHint()
        }
    }
    @ObservationIgnored weak var keys: KeyCatcherView?

    @ObservationIgnored private var held: Held?
    /// The Mac that was asked for and is not taken yet.
    @ObservationIgnored private var asked: DaemonAPI?
    /// Takes back an ask the owner left; the next one waits for it.
    @ObservationIgnored private var withdrawal: Task<Void, Never>?
    /// Keeps the app awake a moment after it leaves the screen, so that it hears that the phone is locked.
    @ObservationIgnored private var away: UIBackgroundTaskIdentifier = .invalid
    /// Counts the takes, connections and ends: what an older one still does is dropped.
    @ObservationIgnored private var go: Int = 0
    @ObservationIgnored private var socket: URLSessionWebSocketTask?
    @ObservationIgnored private(set) var queue: MacControlQueue = MacControlQueue()
    @ObservationIgnored private var sendTask: Task<Void, Never>?
    @ObservationIgnored private var noticeTask: Task<Void, Never>?
    @ObservationIgnored private var sentAt: Int = 0
    /// Since when a message waits for its answer.
    @ObservationIgnored private var unansweredSince: Int?
    @ObservationIgnored private var heardAt: Int = 0
    @ObservationIgnored private var display: CGSize = CGSize(width: 1710, height: 1112)
    /// Whether this Mac takes a correction as a whole, and types it only where its words went (item 4175).
    @ObservationIgnored private var macCorrects: Bool = false
    @ObservationIgnored private var pointer: PictureFraction = PictureFraction(x: 0.5, y: 0.5)
    @ObservationIgnored private weak var canvas: LiveCanvas?
    @ObservationIgnored private var tapPlace: PictureFraction?
    @ObservationIgnored private var scrollPlace: PictureFraction?
    @ObservationIgnored private var pressPlace: PictureFraction?
    /// The press this phone holds down now, with the modifiers it began with.
    @ObservationIgnored private var dragging: [MacModifier]?
    @ObservationIgnored private let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "mac-control")

    private static let frameMs: Int = 16
    private static let pulseMs: Int = 1000
    private static let waitsMs: Int = 58_000
    /// iOS says that the phone is locked about ten seconds after it was.
    private static let awaySeconds: Double = 20
    /// How far a held finger goes before it drags.
    private static let dragTravel: CGFloat = 6

    /// Whether the Mac is this phone's, though the link may be down for a moment.
    var holding: Bool { phase == .on || phase == .reconnecting }
    var busy: Bool { phase == .asking || phase == .taking || phase == .finishing }

    // MARK: Taking and giving back

    func take(api: DaemonAPI) {
        guard phase == .off else { return }
        go += 1
        let mine: Int = go
        clearNotice()
        phase = .asking
        asked = api
        let before: Task<Void, Never>? = withdrawal
        Task { [weak self] in
            await before?.value
            await self?.taken(api: api, mine: mine)
        }
    }

    private func taken(api: DaemonAPI, mine: Int) async {
        do {
            let hold: String = try await signedHold(api: api, mine: mine)
            guard go == mine else {
                await Self.drop(Held(api: api, id: hold), logger: logger)
                return
            }
            held = Held(api: api, id: hold)
            asked = nil
            queue = MacControlQueue()
            heardAt = Self.nowMs()
            await stayConnected(mine: mine)
        } catch {
            guard go == mine else { return }
            phase = .off
            withdraw()
            logger.warning("the Mac was not taken error=\(String(describing: error), privacy: .public)")
            if let words: String = Self.words(notTaken: error) { say(words, stays: true) }
        }
    }

    private func signedHold(api: DaemonAPI, mine: Int) async throws -> String {
        guard let phone: String = phoneId(ofKey: api.key) else { throw PaymentFaceError.unavailable("no key of a paired phone") }
        let first: MacEnableChallenge = try await api.askForTheMac()
        // The owner may have left while the ask was on its way: no Face ID for a screen that is gone.
        try stillWanted(mine)
        let face: MacFace = try await MacFace.asked(
            reason: String(localized: "Use your Mac from this phone.", comment: "Face ID prompt: why the phone asks before it takes the Mac's mouse and keyboard"))
        defer { face.end() }
        if go == mine { phase = .taking }
        try stillWanted(mine)
        let enabled: String = try await face.sign(macEnableMessage(phone: phone, nonce: first.nonce, expiresAt: first.expiresAt))
        let second: MacHoldChallenge = try await api.enableMacControl(first, signature: enabled)
        let signature: String = try await face.sign(
            macHoldMessage(phone: phone, hold: second.holdId, nonce: second.nonce, expiresAt: second.expiresAt, scopeHash: second.scopeHash))
        let since: Int = Self.nowMs()
        while true {
            try stillWanted(mine)
            do {
                try await api.takeTheMac(hold: second.holdId, signature: signature)
                return second.holdId
            } catch {
                let waited: Int = Self.nowMs() - since
                guard error.macIsFinishing, go == mine, waited < 30_000 else { throw error }
                phase = .finishing
                try await Task.sleep(for: .milliseconds(500))
            }
        }
    }

    /// Throws once the owner left, so that nothing more is asked in their name.
    private func stillWanted(_ mine: Int) throws(CancellationError) {
        guard go == mine else { throw CancellationError() }
    }

    /// Takes back an ask that is not wanted any more: the Mac holds Dot's own work back while it stands.
    private func withdraw() {
        guard let api: DaemonAPI = asked else { return }
        asked = nil
        let background: UIBackgroundTaskIdentifier = UIApplication.shared.beginBackgroundTask(withName: "stop asking for the Mac")
        withdrawal = Task { [logger] in
            do throws(DaemonRequestError) {
                try await api.stopAskingForTheMac()
            } catch {
                // The ask lapses on the Mac by itself.
                logger.warning("the ask was not taken back error=\(String(describing: error), privacy: .public)")
            }
            UIApplication.shared.endBackgroundTask(background)
        }
    }

    /// **Finish**: what still waits in the keyboard's field and in the queue is sent and answered first, as the Mac types
    /// nothing more once it has itself back (item 4330). A message it refuses leaves it with this phone, with why; once
    /// the link breaks, or the Mac stops answering (`keepAlive`), it is given back without them (`linkBroke`).
    func giveBack() {
        guard phase == .on else {
            release()
            return
        }
        keys?.sendAndForget()
        letGo()
        givingBack = true
        releaseOnceAnswered()
    }

    private func releaseOnceAnswered() {
        if givingBack && queue.waiting.isEmpty && queue.unanswered == 0 { release() }
    }

    /// Gives the Mac back at once.
    func release() {
        let old: Held? = held
        guard old != nil || phase != .off else { return }
        finish(saying: nil)
        guard let old else { return }
        // The screen may be going away, or the phone being locked: the request gets the seconds iOS gives.
        let background: UIBackgroundTaskIdentifier = UIApplication.shared.beginBackgroundTask(withName: "give the Mac back")
        Task { [logger] in
            await Self.drop(old, logger: logger)
            UIApplication.shared.endBackgroundTask(background)
        }
    }

    private static func drop(_ held: Held, logger: Logger) async {
        do throws(DaemonRequestError) {
            try await held.api.dropTheMac(hold: held.id)
        } catch {
            // Over already is what was asked for; otherwise the Mac takes itself back within the minute.
            if error.statusCode != 404 { logger.warning("the hold was not dropped error=\(String(describing: error), privacy: .public)") }
        }
    }

    /// The app is away for a moment: what is pressed is let go, and the Mac waits a minute.
    func pause() {
        // Finish was tapped: a phone that goes away waits for no answer.
        if givingBack {
            release()
            return
        }
        guard held != nil else {
            // Not taken yet, and nobody is there to use it.
            if phase == .taking || phase == .finishing { finish(saying: nil) }
            return
        }
        go += 1
        closeSocket()
        phase = .reconnecting
        stayAwake()
    }

    private func stayAwake() {
        guard away == .invalid else { return }
        away = UIApplication.shared.beginBackgroundTask(withName: "hear that the phone is locked") { [weak self] in
            MainActor.assumeIsolated { self?.sleepAgain() }
        }
        let mine: UIBackgroundTaskIdentifier = away
        Task { [weak self] in
            try? await Task.sleep(for: .seconds(Self.awaySeconds))
            if let self, self.away == mine { self.sleepAgain() }
        }
    }

    private func sleepAgain() {
        guard away != .invalid else { return }
        UIApplication.shared.endBackgroundTask(away)
        away = .invalid
    }

    func resume() {
        sleepAgain()
        guard held != nil, phase == .reconnecting, socket == nil else { return }
        go += 1
        let mine: Int = go
        Task { [weak self] in await self?.stayConnected(mine: mine) }
    }

    private func finish(saying words: String?) {
        go += 1
        let had: Bool = held != nil
        held = nil
        closeSocket()
        latches = KeyLatches()
        phase = .off
        withdraw()
        sleepAgain()
        canvas?.show(pointer: nil)
        if had { feel += 1 }
        if let words { say(words, stays: true) }
    }

    private func closeSocket() {
        socket?.cancel(with: .normalClosure, reason: nil)
        socket = nil
        sendTask?.cancel()
        sendTask = nil
        unansweredSince = nil
        givingBack = false
        (dragging, pressPlace, scrollPlace, tapPlace) = (nil, nil, nil, nil)
    }

    // MARK: The connection

    private func stayConnected(mine: Int) async {
        var failures: Int = 0
        while go == mine, let held {
            do {
                let opened: URLSessionWebSocketTask = try await open(held, mine: mine)
                failures = 0
                try await listen(opened, mine: mine)
            } catch {
                guard go == mine else { return }
                logger.info("control link broke error=\(String(describing: Swift.type(of: error)), privacy: .public)")
            }
            guard go == mine, linkBroke() else { return }
            failures += 1
            try? await Task.sleep(for: .milliseconds(min(2000, 150 << min(failures, 4))))
        }
    }

    /// The link broke: whether to connect again. Not once **Finish** was tapped, whose Mac is given back without the
    /// answers then, nor after the time the Mac waits.
    func linkBroke() -> Bool {
        if givingBack {
            release()
            return false
        }
        closeSocket()
        phase = .reconnecting
        guard Self.nowMs() - heardAt > Self.waitsMs else { return true }
        finish(saying: Self.words(.expiry))
        return false
    }

    private func open(_ held: Held, mine: Int) async throws -> URLSessionWebSocketTask {
        guard let socket: URLSessionWebSocketTask = try await held.api.macControlSocket() else { throw URLError(.badURL) }
        guard go == mine else {
            socket.cancel()
            throw CancellationError()
        }
        self.socket = socket
        socket.resume()
        // A handshake that hangs is no link: the next try may be over another network.
        let late: Task<Void, Never> = Task {
            do { try await Task.sleep(for: .seconds(8)) } catch { return }
            socket.cancel()
        }
        defer { late.cancel() }
        try await socket.send(.string(DaemonAPI.macControlHello(hold: held.id)))
        guard let first: MacControlTold = try await heard(socket), go == mine else { throw URLError(.cannotParseResponse) }
        switch first {
        case .ready(let width, let height, let applied, let corrects):
            display = CGSize(width: width, height: height)
            macCorrects = corrects
            queue = queue.reconnected(appliedSeq: applied)
            heardAt = Self.nowMs()
            if phase != .reconnecting { feel += 1 }
            phase = .on
            canvas?.show(pointer: pointer)
        case .notReady(let reason):
            logger.warning("the Mac's hand is not ready reason=\(reason, privacy: .public)")
            if reason.contains("no such hold") { finish(saying: Self.words(.expiry)) } else {
                let old: Held = held
                finish(saying: String(
                    localized: "Dot could not use the Mac's mouse and keyboard. On the Mac, allow Dot in System Settings › Privacy & Security › Accessibility.",
                    comment: "Using the Mac from the phone failed: the Mac's permission is missing"))
                await Self.drop(old, logger: logger)
            }
        default:
            throw URLError(.cannotParseResponse)
        }
        return socket
    }

    private func heard(_ socket: URLSessionWebSocketTask) async throws -> MacControlTold? {
        guard case .string(let message) = try await socket.receive() else { return nil }
        return macControlTold(message)
    }

    private func listen(_ socket: URLSessionWebSocketTask, mine: Int) async throws {
        let pulse: Task<Void, Never> = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(250))
                guard let self, self.go == mine, !Task.isCancelled else { return }
                self.keepAlive(socket)
            }
        }
        defer { pulse.cancel() }
        while go == mine {
            guard let told: MacControlTold = try await heard(socket) else { continue }
            guard go == mine else { return }
            heardAt = Self.nowMs()
            switch told {
            case .done(let seq):
                queue = queue.hearing(done: seq)
                unansweredSince = queue.unanswered > 0 ? heardAt : nil
                flush()
                releaseOnceAnswered()
            case .refused(let why):
                givingBack = false
                queue = queue.hearing(refusal: why)
                // What the Mac did not take is not at its caret, so no later correction may erase it there.
                keys?.forget()
                if let words: String = Self.words(why) { say(words, stays: false) }
            case .ended(let why):
                finish(saying: Self.words(why))
                return
            case .ready, .notReady:
                break
            }
        }
    }

    /// Says each second that the phone is there, and gives up a link that no longer answers.
    private func keepAlive(_ socket: URLSessionWebSocketTask) {
        let now: Int = Self.nowMs()
        if let unansweredSince, now - unansweredSince > queue.patienceMs {
            logger.info("the Mac does not answer; connecting again")
            socket.cancel()
        } else if !givingBack, now - sentAt >= Self.pulseMs, queue.unanswered < MacControlQueue.window {
            // No pulse while **Finish** waits: on a slow link one would always be unanswered.
            let next = queue.pulse(atMs: now)
            queue = next.queue
            post(next.batch, at: now)
        }
    }

    // MARK: Sending

    /// The phone's clock for the Mac's judgment of what comes late: it goes on while the phone sleeps.
    private static func nowMs() -> Int { Int(clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / 1_000_000) }

    private func send(_ events: [MacControlEvent]) {
        guard pictureIsLive, !givingBack else { return }
        sendUnseen(events)
    }

    /// Sends what is right whatever the picture shows: the release of a button.
    private func sendUnseen(_ events: [MacControlEvent]) {
        guard phase == .on else { return }
        if queue.typingBlocked && events.contains(where: \.isKeyboard) {
            keys?.forget()
            if let words = Self.words(.wordsElsewhere) { say(words, stays: false) }
        }
        queue = queue.adding(events)
        flush()
    }

    /// Sends what waits: at once after a quiet moment, else with the next frame, so that moves go one a frame.
    private func flush() {
        guard sendTask == nil, !queue.waiting.isEmpty else { return }
        let wait: Int = sentAt + Self.frameMs - Self.nowMs()
        guard wait > 0 else {
            sendNow()
            return
        }
        sendTask = Task { [weak self] in
            do { try await Task.sleep(for: .milliseconds(wait)) } catch { return }
            self?.sendTask = nil
            self?.sendNow()
        }
    }

    private func sendNow() {
        let now: Int = Self.nowMs()
        while let next = queue.next(atMs: now) {
            queue = next.queue
            post(next.batch, at: now)
        }
    }

    private func post(_ batch: MacControlBatch, at now: Int) {
        guard let socket else { return }
        sentAt = now
        if unansweredSince == nil { unansweredSince = now }
        // The completion form keeps the messages in their order; a failure also ends `receive`, which connects again.
        socket.send(.string(DaemonAPI.macControlMessage(batch))) { _ in }
    }

    // MARK: Modifiers and keys

    private var down: [MacModifier] { latches.down }

    func latch(_ modifier: MacModifier) {
        keys?.sendAndForget()
        latches = latches.tapped(modifier, atMs: Self.nowMs())
    }

    /// The modifiers of one key or click, which lets go of those tapped once.
    private func using() -> [MacModifier] {
        let now: [MacModifier] = down
        latches = latches.used
        return now
    }

    func press(_ key: RowKey) {
        keys?.sendAndForget()
        press(key: key.rawValue)
    }

    func press(key: String) { send([.key(macChord(key, modifiers: using()))]) }

    func press(chord: String) {
        keys?.sendAndForget()
        send([.key(chord)])
    }

    func type(_ key: String) {
        let typing: (parts: [TypedPart], after: KeyLatches) = latches.typing(key)
        latches = typing.after
        for part in typing.parts {
            switch part {
            case .text(let words):
                send(macTextEvents(words))
            case .chord(let character, let modifiers):
                // A shortcut writes nothing: the keyboard's field no longer says what stands at the Mac's caret.
                keys?.forget()
                guard let key: String = macChordKey(of: character) else {
                    say(Self.words(.noSuchKey) ?? "", stays: false)
                    continue
                }
                send([.key(macChord(key, modifiers: modifiers))])
            }
        }
    }

    func write(_ change: FieldChange) {
        latches = latches.used
        send(macCorrects ? macCorrectionEvents(change) : macChangeEvents(change))
    }

    func enter() { press(key: "return") }

    func backspace() {
        // With ⌘, ⌥ or ⌃ down, Delete erases more than the one character the keyboard's field lost.
        if latches.down.contains(where: { $0 != .shift }) { keys?.forget() }
        press(key: "delete")
    }

    // MARK: Fingers on the picture

    var pressSeconds: TimeInterval { TrackpadTouch.holdSeconds }
    var spokenHint: String {
        // A touch is sent only over a live picture and a link that is up (`send`): no click is promised otherwise.
        pictureIsLive && phase == .on
            ? String(localized: "You are using the Mac. Tap to click, hold to drag.", comment: "VoiceOver hint: the phone holds the Mac and touches on the picture go to it")
            : String(localized: "You are using the Mac. Touches do nothing until the picture is live again.", comment: "VoiceOver hint: the phone holds the Mac, but the picture stands still, is black or the link is down")
    }

    func attached(to canvas: LiveCanvas) {
        self.canvas = canvas
        canvas.show(pointer: holding ? pointer : nil)
    }

    private func point(_ place: PictureFraction, pulse: Bool) {
        pointer = place
        canvas?.show(pointer: place)
        if pulse { canvas?.pulsePointer() }
    }

    private func click(at place: PictureFraction, button: RemoteButton, clicks: Int) {
        keys?.sendAndForget()
        point(place, pulse: true)
        send(macClick(at: place, button: button, clicks: clicks, modifiers: using()))
    }

    func tap(at place: PictureFraction, clicks: Int) {
        // The second tap of a double click lands a little beside the first: the Mac wants both at one place.
        let at: PictureFraction = clicks > 1 ? tapPlace ?? place : place
        tapPlace = at
        click(at: at, button: .left, clicks: clicks)
    }

    func secondTap(at place: PictureFraction) { click(at: place, button: .right, clicks: 1) }

    func scroll(by points: CGVector, at place: PictureFraction, drawnWidth: CGFloat) {
        keys?.sendAndForget()
        // The window under the finger's first place scrolls on, wherever the finger goes.
        let at: PictureFraction = scrollPlace ?? place
        if scrollPlace == nil { point(at, pulse: false) }
        scrollPlace = at
        send([macWheel(at: at, dx: points.dx, dy: points.dy, scale: scale(drawnWidth), modifiers: down)])
    }

    func scrollEnded(velocity: CGVector, at place: PictureFraction, drawnWidth: CGFloat) {
        let at: PictureFraction = scrollPlace ?? place
        scrollPlace = nil
        if let fling = macFling(at: at, vx: velocity.dx, vy: velocity.dy, scale: scale(drawnWidth), modifiers: down) { send([fling]) }
        _ = using()
    }

    private func scale(_ drawnWidth: CGFloat) -> Double { display.width / max(drawnWidth, 1) }

    func press(_ state: UIGestureRecognizer.State, at place: PictureFraction, travel: CGFloat) {
        switch state {
        case .began:
            pressPlace = place
            armed += 1
            point(place, pulse: false)
        case .changed:
            if dragging == nil, let from = pressPlace, travel > Self.dragTravel { beginDrag(at: from) }
            if dragging != nil {
                point(place, pulse: false)
                send([.move(place)])
            }
        case .ended:
            if dragging != nil {
                endDrag(at: place)
            } else if let from = pressPlace {
                click(at: from, button: .right, clicks: 1)
            }
            pressPlace = nil
        case .cancelled, .failed:
            letGo()
        default:
            break
        }
    }

    private func beginDrag(at place: PictureFraction) {
        keys?.sendAndForget()
        let modifiers: [MacModifier] = using()
        dragging = modifiers
        point(place, pulse: true)
        send([.down(place, button: .left, clicks: 1, modifiers: modifiers)])
    }

    private func letGo() {
        endDrag(at: pointer)
        pressPlace = nil
    }

    private func endDrag(at place: PictureFraction) {
        guard let modifiers = dragging else { return }
        dragging = nil
        point(place, pulse: false)
        sendUnseen([.up(place, button: .left, clicks: 1, modifiers: modifiers)])
    }

    // MARK: Fingers on the trackpad

    func pad(_ actions: [PadAction]) {
        for action in actions {
            switch action {
            case .move(let dx, let dy, let seconds):
                point(macPointer(pointer, dx: dx, dy: dy, seconds: seconds, width: display.width, height: display.height), pulse: false)
                canvas?.reveal(pointer)
                send([.move(pointer)])
            case .click(let count): click(at: pointer, button: .left, clicks: count)
            case .rightClick: click(at: pointer, button: .right, clicks: 1)
            case .armed: armed += 1
            case .dragBegan: beginDrag(at: pointer)
            case .dragEnded: endDrag(at: pointer)
            case .scroll(let dx, let dy):
                keys?.sendAndForget()
                send([macWheel(at: pointer, dx: dx, dy: dy, scale: macPadScrollGain, modifiers: down)])
            case .scrollEnded(let vx, let vy):
                if let fling = macFling(at: pointer, vx: vx, vy: vy, scale: macPadScrollGain, modifiers: down) { send([fling]) }
                _ = using()
            }
        }
    }

    // MARK: Words

    func clearNotice() {
        noticeTask?.cancel()
        notice = nil
    }

    private func say(_ words: String, stays: Bool) {
        noticeTask?.cancel()
        notice = words
        guard !stays else { return }
        noticeTask = Task { [weak self] in
            do { try await Task.sleep(for: .seconds(4)) } catch { return }
            self?.notice = nil
        }
    }

    /// Why a touch did nothing; `nil` where there is nothing the owner could do about it.
    static func words(_ refusal: MacRefusal) -> String? {
        switch refusal {
        case .late: String(localized: "The link was slow, so that touch was left out.", comment: "Using the Mac: a tap that came too late did nothing")
        case .systemPrompt: String(localized: "macOS is asking something there. Look at it, then tap its answer.", comment: "Using the Mac: macOS's own question came up under the finger, or a key was pressed before a tap on it")
        case .passwordManager: String(localized: "A password manager can only be used on the Mac itself.", comment: "Using the Mac: a tap on a password manager did nothing")
        case .dotWindow: String(localized: "That is Dot's own window. Use this app instead.", comment: "Using the Mac: a tap on Dot's own window did nothing")
        case .passwordPrompt: String(localized: "macOS is asking for a password. Tap its window first.", comment: "Using the Mac: no key is typed at macOS's password window before a tap on it")
        case .noKeyboard: String(localized: "Click where the text should go first.", comment: "Using the Mac: no app has the keyboard")
        case .keyboardMoved: String(localized: "Another window took the keyboard. Click where the text should go.", comment: "Using the Mac: the keyboard focus moved while text was typed")
        case .noSuchKey: String(localized: "That key does not work with ⌘, ⌥ or ⌃.", comment: "Using the Mac: a letter such as ç typed with a modifier held")
        case .wordsElsewhere: String(localized: "The keyboard is somewhere else now. Click where the text should go.", comment: "Using the Mac or a page: a dictated correction was left out because another window or field has the keyboard")
        case .unread, .outOfScope, .other: String(localized: "The Mac did not take that. Try again.", comment: "Using the Mac: a touch was refused for a passing reason")
        }
    }

    static func words(_ end: MacControlEnd) -> String? {
        switch end {
        case .drop: nil
        case .physical: String(localized: "Someone used the Mac's own mouse or keyboard, so it has control again.", comment: "Using the Mac ended: the Mac's own input was used")
        case .idle: String(localized: "Nothing was touched for five minutes, so the Mac took control back.", comment: "Using the Mac ended: idle")
        case .expiry: String(localized: "The Mac took control back. Take it again to go on.", comment: "Using the Mac ended: the phone was away too long, or the hour is over")
        case .locked: String(localized: "The Mac was locked, so control ended.", comment: "Using the Mac ended: the screen locked")
        case .displayChanged: String(localized: "The Mac's display changed, so control ended.", comment: "Using the Mac ended: another main display")
        case .revoke: String(localized: "Stop was pressed on the Mac, so control ended.", comment: "Using the Mac ended: the emergency stop")
        case .replaced: String(localized: "The Mac is being used from another screen of this app.", comment: "Using the Mac ended: a later connection took over")
        case .settingOff, .unpair, .unwatched, .other: String(localized: "Control of the Mac ended.", comment: "Using the Mac ended for another reason")
        }
    }

    /// Why the Mac was not taken; `nil` when the owner themself said no at Face ID.
    static func words(notTaken error: any Error) -> String? {
        if let face = error as? PaymentFaceError {
            guard case .unavailable = face else { return nil }
            return String(localized: "Face ID is not set up on this phone, and the Mac is only given to a face it knows.", comment: "Using the Mac failed: no Face ID on this phone")
        }
        guard let refused = error as? DaemonRequestError else { return error.localizedDescription }
        if refused.faceIdNotTrusted { return faceNotTrustedWords() }
        let detail: String = refused.detail
        if refused.statusCode == 409 {
            if refused.macIsFinishing {
                return String(localized: "Dot is still busy on the Mac's screen. Try again in a moment.", comment: "Using the Mac failed: Dot's own step did not end in time")
            }
            if detail.contains("the screen is") || detail.contains("login window") {
                return String(localized: "The Mac is locked. Unlock it on the Mac first.", comment: "Using the Mac failed: the screen is locked")
            }
            if detail.contains("failsafe") {
                return String(localized: "Stop is on, so nothing moves the Mac. Turn it off first.", comment: "Using the Mac failed: the emergency stop is on")
            }
            if detail.contains("already") {
                return String(localized: "Another phone is using the Mac.", comment: "Using the Mac failed: another phone holds it")
            }
        }
        if refused.statusCode == 404 {
            return String(localized: "Dot on your Mac is too old for this. Update it first.", comment: "Using the Mac failed: the Mac's Dot has no such route")
        }
        return feedReason(refused)
    }

    #if DEBUG
        /// Held with no Mac behind it, for the screenshot harness.
        func holdSample() {
            phase = .on
            canvas?.show(pointer: pointer)
        }
    #endif
}
