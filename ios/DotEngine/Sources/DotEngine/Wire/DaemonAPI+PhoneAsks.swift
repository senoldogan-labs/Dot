import Foundation
import os

// Dot's asks to this phone (item 2051): its calendars, location and contacts, done on the phone and answered.

extension DaemonAPI {
    /// The longest the daemon holds `GET /api/phone/asks/next` open with no ask (`POLL_S`, 20 s), with room for the link.
    static let askWait: Double = 35

    /// The next ask for this phone, or `nil` when the daemon had none in its wait (204). Only a phone's key may.
    public func nextAsk(waiting: Bool = true) async throws(DaemonRequestError) -> PhoneAsk? {
        try await proveDaemon()
        let path: String = "/api/phone/asks/next"
        let query: [URLQueryItem] = waiting ? [] : [URLQueryItem(name: "now", value: "1")]
        var built: URLRequest = request(method: "GET", path: path, query: query, body: nil)
        if waiting { built.timeoutInterval = Self.askWait }
        let data: Data
        let response: URLResponse
        Traffic.shared.requested(sending: 0)
        do {
            // The stream session: the request session gives up after 10 s of silence, and this one waits 20.
            (data, response) = try await streamSession.data(for: built)
        } catch let error as URLError {
            throw await lost(error, path: path)
        } catch {
            throw await lost(URLError(.unknown), path: path)
        }
        guard let http: HTTPURLResponse = response as? HTTPURLResponse else {
            throw .transport(path: path, underlying: URLError(.badServerResponse))
        }
        Traffic.shared.received(data.count)
        if http.statusCode == 204 { return nil }
        guard (200..<300).contains(http.statusCode) else {
            throw .status(path: path, code: http.statusCode, body: String(decoding: data, as: UTF8.self))
        }
        return try decode(data, path: path)
    }

    /// The answer to the ask `id`; 404 when the run that asked gave up waiting.
    public func answerAsk(_ id: String, answer: PhoneAnswer) async throws(DaemonRequestError) {
        try await sendVoid("POST", "/api/phone/asks/\(id)", body: Self.json(PhoneAnswerBody(answer: answer)))
    }
}

/// What does an ask on the phone: the app's EventKit and Core Location, a stand-in in the tests. It never throws: what
/// it cannot do is a `.refused` answer, which the run reads.
public protocol PhoneAskHandler: Sendable {
    func answer(_ ask: PhoneAsk) async -> PhoneAnswer
}

/// Fetches asks when the list stream opens or reports new work. Only a daemon that did not opt in to notices still
/// needs the old foreground long poll. Each ask gets its own task, so a permission question never blocks others.
public actor PhoneAskLoop {
    private let api: DaemonAPI
    private let handler: any PhoneAskHandler
    private let clock: any EngineClock
    private enum Mode: Equatable {
        case legacy
        case stream(connection: Int, quiet: Bool)

        var quiet: Bool {
            if case .stream(_, true) = self { return true }
            return false
        }
    }

    private var mode: Mode?
    private var generation: Int = 0
    private var noticed: Bool = false
    private var loop: Task<Void, Never>?
    private var answering: [String: Task<Void, Never>] = [:]
    private let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "asks")

    public init(api: DaemonAPI, handler: any PhoneAskHandler, clock: any EngineClock) {
        self.api = api
        self.handler = handler
        self.clock = clock
    }

    public var running: Bool { mode != nil }

    /// Whether a request for an ask is under way; on a quiet stream it ends once nothing waits.
    var fetching: Bool { loop != nil }

    public func start() { activate(.legacy) }

    func streamOpened(_ connection: Int, quiet: Bool) { activate(.stream(connection: connection, quiet: quiet)) }

    func streamClosed(_ connection: Int) {
        if let mode, case .stream(let active, _) = mode, active == connection { stop() }
    }

    private func activate(_ next: Mode) {
        guard mode != next else { return }
        stop()
        mode = next
        read(quiet: next.quiet)
    }

    /// Ends the waiting request; an ask already being done is finished and answered while iOS lets it.
    public func stop() {
        generation += 1
        mode = nil
        loop?.cancel()
        loop = nil
        noticed = false
    }

    func notice() {
        guard mode?.quiet == true else { return }
        noticed = true
        if loop == nil { read(quiet: true) }
    }

    private func read(quiet: Bool) {
        let token = generation
        loop = Task { [weak self] in await self?.poll(token, quiet: quiet) }
    }

    private func poll(_ token: Int, quiet: Bool) async {
        defer {
            if token == generation {
                loop = nil
                if !quiet { mode = nil }
            }
        }
        var attempt: Int = 0
        while !Task.isCancelled {
            noticed = false
            do {
                let ask: PhoneAsk? = try await api.nextAsk(waiting: !quiet)
                // The daemon hands an ask out once: one that arrived as a stop came is answered, not dropped (item 3978).
                if let ask { take(ask) }
                guard !Task.isCancelled, token == generation else { return }
                if ask == nil, quiet, !noticed { return }
                attempt = 0
            } catch {
                if Task.isCancelled || token != generation { return }
                if case .daemonTooOld = error {
                    logger.warning("asks stopped: the Mac's Dot has no /api/proof")
                    return
                }
                if let code: Int = error.statusCode, [401, 403, 404].contains(code) {
                    logger.warning("asks stopped path=/api/phone/asks/next status=\(code, privacy: .public)")
                    return
                }
                attempt += 1
                logger.warning("asks request failed attempt=\(attempt, privacy: .public) error=\(error.description, privacy: .public)")
                // A notice can be followed by a briefly broken request. Try within the daemon's take window;
                // there is no periodic poll once the notice is handled.
                if quiet, attempt >= 3 { return }
                do {
                    try await clock.sleep(seconds: reconnectWait(attempt: attempt, jitter: 0.5))
                } catch {
                    return
                }
            }
        }
    }

    private func take(_ ask: PhoneAsk) {
        let id: String = ask.id
        answering[id] = Task { [api, handler, logger, weak self] in
            let answer: PhoneAnswer = await handler.answer(ask)
            do {
                try await api.answerAsk(id, answer: answer)
            } catch {
                logger.warning("an answer was not taken ask=\(id, privacy: .public) error=\(String(describing: error), privacy: .public)")
            }
            await self?.answered(id)
        }
    }

    private func answered(_ id: String) { answering[id] = nil }

    /// Item 2335: the app was woken in the background by the daemon's push, which it sends when no request of this
    /// phone waits for an ask. Takes the asks that wait and answers each, one after another, until the daemon has none
    /// (its long poll answers 204) or `seconds` are spent; iOS gives a woken app about 30. Returns how many were
    /// answered. A failure is logged and ends the round: the run that asked is told by the daemon when no answer comes.
    public func answerWaiting(within seconds: Double) async -> Int {
        guard mode == nil else { return 0 }
        let began: Double = clock.now()
        var answered: Int = 0
        while clock.now() - began < seconds {
            let ask: PhoneAsk?
            do {
                ask = try await api.nextAsk()
            } catch {
                logger.warning("a woken ask request failed error=\(error.description, privacy: .public)")
                break
            }
            guard let ask else { break }
            let answer: PhoneAnswer = await handler.answer(ask)
            do {
                try await api.answerAsk(ask.id, answer: answer)
                answered += 1
            } catch {
                logger.warning("a woken answer was not taken ask=\(ask.id, privacy: .public) error=\(String(describing: error), privacy: .public)")
                break
            }
        }
        return answered
    }

    /// The asks taken and not answered yet (tests).
    public var unanswered: Int { answering.count }
}
