import AppKit
import Foundation
import Observation
import PairCore

/// The last local stop request, not the current state of a stop someone could release elsewhere.
enum LocalStopStatus: Equatable {
    case idle, confirming, sending, confirmed
    case failed(String)
}

/// What the window shows, kept current by polling the engine every few seconds while the app runs.
@MainActor
@Observable
final class PairModel {
    private let client: EngineClient
    let words: Words
    /// "Set up on this Mac" (item 3859), which opens a sign-in's page in the owner's browser.
    let setup: SetupModel

    private(set) var engine: EngineState = .unknown
    private(set) var phone: PhoneFacts?
    private(set) var code: PairingCode?
    private(set) var phones: [PairedPhone] = []
    private(set) var grants: GrantFacts?
    private(set) var justPaired: PairedPhone?
    private(set) var problem: String?
    private(set) var busy: Bool = false
    private(set) var now: Date = Date()
    private(set) var stop: LocalStopStatus = .idle

    private var polling: Task<Void, Never>?
    private var refreshing: Bool = false
    private var pairedShownUntil: Date?

    init(client: EngineClient, words: Words) {
        self.client = client
        self.words = words
        setup = SetupModel(client: client, words: words, open: { NSWorkspace.shared.open($0) })
    }

    var step: Reach { reach(engine: engine, phone: phone) }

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
                if tick % 3 == 0 { await self.refresh() }
                await self.keepCodeFresh()
                tick += 1
                try? await Task.sleep(for: .seconds(1))
            }
        }
    }

    /// Reads everything the window shows, one read at a time; a failed read keeps the last answer and says what failed.
    func refresh() async {
        guard !refreshing else { return }
        refreshing = true
        defer { refreshing = false }
        // The phones before any wait: a phone that pairs meanwhile must show up as new.
        let before: [PairedPhone] = phones
        engine = await client.health()
        if case .failing(let detail) = engine {
            problem = detail
        }
        guard engine == .up else {
            code = nil
            return
        }
        do {
            phone = try await client.phone()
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
            grants = try await client.grants()
            problem = nil
        } catch {
            problem = "\(words.failed): \(error)"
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
            stop = try await client.stopAll() ? .confirmed : .failed(words.stopUnconfirmed)
        } catch {
            stop = .failed("\(words.stopUnconfirmed): \(error)")
        }
    }

    /// Runs one of the window's steps, then reads everything again.
    func act(_ work: @escaping @Sendable (EngineClient) async throws -> Void) {
        guard !busy else { return }
        busy = true
        let client: EngineClient = client
        Task {
            do {
                try await work(client)
                problem = nil
            } catch {
                problem = "\(words.failed): \(error)"
            }
            await refresh()
            busy = false
        }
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
        Task {
            do {
                try await Task.detached { try work() }.value
                problem = nil
            } catch {
                problem = "\(words.failed): \(error)"
            }
            try? await Task.sleep(for: .seconds(3))
            await refresh()
            busy = false
        }
    }
}
