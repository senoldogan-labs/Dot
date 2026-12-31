import AppKit
import Foundation
import Observation
import PairCore

/// The last local stop request, not the current state of a stop someone could release elsewhere. A
/// confirmation carries when Dot confirmed (item 3996), so the receipt that stays on screen reads as
/// history, not as a claim that the stop still stands.
enum LocalStopStatus: Equatable {
    case idle, confirming, sending
    case confirmed(Date)
    case failed(String)
}

/// What a pressed step could not do, at which step, and the page that turns on what it lacks.
struct StepFailure: Equatable {
    let step: Reach
    let message: String
    let page: URL?
}

/// What the window shows, kept current by polling the engine every few seconds while the app runs.
@MainActor
@Observable
final class PairModel {
    private let client: EngineClient
    let words: Words
    /// "Set up on this Mac" (item 3859), which opens a sign-in's page in the owner's browser.
    let setup: SetupModel
    /// Import and read saved passwords (item 3881).
    let passwords: PasswordsModel
    /// A phone's Face ID that waits for the owner (item 3947).
    let faceKeys: FaceKeyModel

    private(set) var engine: EngineState = .unknown
    private(set) var phone: PhoneFacts?
    private(set) var code: PairingCode?
    private(set) var phones: [PairedPhone] = []
    private(set) var grants: GrantFacts?
    private(set) var justPaired: PairedPhone?
    private(set) var problem: String?
    private(set) var failure: StepFailure?
    private(set) var busy: Bool = false
    private(set) var now: Date = Date()
    private(set) var stop: LocalStopStatus = .idle

    private var polling: Task<Void, Never>?
    private var refreshing: Bool = false
    /// Whether the next look reads everything: the last could not, or one that should came while another was under way.
    private var owesAll: Bool = false
    private var pairedShownUntil: Date?

    init(client: EngineClient, words: Words) {
        self.client = client
        self.words = words
        setup = SetupModel(client: client, words: words, open: { NSWorkspace.shared.open($0) })
        passwords = PasswordsModel(
            client: client, words: words, gate: .mac,
            pasteboard: SecretPasteboard(board: .general, keptFor: .seconds(60)), shownFor: .seconds(30)
        )
        faceKeys = FaceKeyModel(file: PaymentKeysFile(home: client.home), words: words, gate: .mac)
    }

    var step: Reach { reach(engine: engine, phone: phone) }

    /// Whether a phone reaches this Mac, by the last answer.
    private var reached: Bool {
        if case .ready = step { true } else { false }
    }

    var secondsLeft: Int {
        code.map { PairCore.secondsLeft(expiresAt: $0.expiresAt, now: now.timeIntervalSince1970) } ?? 0
    }

    var link: String? {
        guard case .ready(let host) = step, let code: PairingCode = code else { return nil }
        return pairLink(host: host, code: rawCode(shown: code.code))
    }

    func start() {
        guard polling == nil else { return }
        polling = Task { [weak self] in
            var tick: Int = 0
            while !Task.isCancelled {
                guard let self else { return }
                self.now = Date()
                if tick % 3 == 0 { await self.refresh(all: tick % 30 == 0) }
                await self.keepCodeFresh()
                tick += 1
                try? await Task.sleep(for: .seconds(1))
            }
        }
    }

    /// Reads everything the window shows, one read at a time; a failed read keeps the last answer and says what failed.
    /// `all` false leaves out what stands and seldom changes, the phone's way to this Mac and macOS's grants: the
    /// engine starts three programs for the two (item 4449).
    func refresh(all: Bool = true) async {
        guard !refreshing else {
            owesAll = owesAll || all
            return
        }
        refreshing = true
        defer { refreshing = false }
        let all: Bool = all || owesAll
        owesAll = false
        // The phones before any wait: a phone that pairs meanwhile must show up as new.
        let before: [PairedPhone] = phones
        engine = await client.health()
        if failure?.step != step { failure = nil }
        if case .failing(let detail) = engine {
            problem = detail
        }
        guard engine == .up else {
            code = nil
            owesAll = true
            return
        }
        do {
            if all || !reached { phone = try await client.phone() }
            if failure?.step != step { failure = nil }
            let listed: PairedPhones = try await client.phones()
            if code != nil, let new: PairedPhone = newlyPaired(before: before, after: listed.phones) {
                justPaired = new
                code = nil
                pairedShownUntil = Date().addingTimeInterval(4)
            } else if code != nil, case .ready = step, !(try await client.codeIsHeld()) {
                // Used by a wrong try too many, or replaced: the QR on screen would pair nothing.
                code = nil
            }
            phones = listed.phones
            faceKeys.read(phones: phones, now: Date())
            if all || grants?.missingCount != 0 { grants = try await client.grants() }
            problem = nil
        } catch {
            problem = "\(words.failed): \(error)"
            owesAll = true
        }
    }

    /// Shows a code while the phone can reach the Mac: a new one when none is shown or the last ran out, and none for
    /// a few seconds after a phone paired, so the owner sees it worked.
    private func keepCodeFresh() async {
        if let until: Date = pairedShownUntil {
            guard Date() >= until else { return }
            pairedShownUntil = nil
            justPaired = nil
        }
        guard case .ready = step, code == nil || secondsLeft == 0 else { return }
        await issueCode()
    }

    func issueCode() async {
        do {
            code = try await client.newCode()
            problem = nil
        } catch {
            code = nil
            problem = "\(words.failed): \(error)"
        }
    }

    func requestStop() {
        guard stop != .sending else { return }
        stop = .confirming
    }

    func cancelStop() {
        guard stop == .confirming else { return }
        stop = .idle
    }

    func confirmStop() async {
        guard stop == .confirming else { return }
        stop = .sending
        do {
            stop = try await client.stopAll() ? .confirmed(Date()) : .failed(words.stopUnconfirmed)
        } catch {
            stop = .failed("\(words.stopUnconfirmed): \(error)")
        }
    }

    /// Runs one of the window's steps, then reads everything again. What it could not do stays until the next press or
    /// until the window is at another step: the reads every few seconds say nothing about it.
    @discardableResult
    func act(_ work: @escaping @Sendable (EngineClient) async throws -> Void) -> Task<Void, Never>? {
        guard !busy else { return nil }
        busy = true
        failure = nil
        let client: EngineClient = client
        return Task {
            do {
                try await work(client)
            } catch {
                failure = stepFailure(error)
            }
            await refresh()
            busy = false
        }
    }

    private func stepFailure(_ error: any Error) -> StepFailure {
        guard let refusal: EngineError = error as? EngineError, let status: Int = refusal.status else {
            return StepFailure(step: step, message: "\(words.failed): \(error)", page: nil)
        }
        if let page: URL = tailscalePage(body: refusal.body) {
            return StepFailure(step: step, message: words.allowTailscaleWhy, page: page)
        }
        let said: String = engineMessage(body: refusal.body) ?? "\(refusal.path) answered \(status)"
        return StepFailure(step: step, message: said, page: nil)
    }

    /// Starts an engine that does not run.
    func startEngine() {
        launch { try DotPair.startEngine() }
    }

    /// Stops a failing engine and starts it again, on the owner's word.
    func restartEngine() {
        launch { try DotPair.restartEngine() }
    }

    private func launch(_ work: @escaping @Sendable () throws -> Void) {
        guard !busy else { return }
        busy = true
        failure = nil
        Task {
            do {
                try await Task.detached { try work() }.value
                problem = nil
            } catch {
                failure = stepFailure(error)
            }
            try? await Task.sleep(for: .seconds(3))
            await refresh()
            busy = false
        }
    }
}
