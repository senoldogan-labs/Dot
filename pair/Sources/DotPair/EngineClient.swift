import Foundation
import PairCore

/// A call to the engine that did not answer as it should: what was asked, the HTTP status and the body it sent.
struct EngineError: Error, CustomStringConvertible {
    let path: String
    let status: Int?
    let body: String

    var description: String {
        "\(path) answered \(status.map(String.init) ?? "nothing"): \(body.prefix(200))"
    }
}

/// The folder Dot keeps its config and token in: `DOT_HOME`, else `~/Library/Application Support/Dot`, as the
/// engine's `dot_home()` reads it.
func dotHome() -> URL {
    if let override: String = ProcessInfo.processInfo.environment["DOT_HOME"], !override.isEmpty {
        return URL(fileURLWithPath: (override as NSString).expandingTildeInPath)
    }
    return FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/Dot", isDirectory: true)
}

/// Talks to Dot's engine on this Mac, with the installation's token (`api-token`), which only this user can read.
/// The token is read for every call, so a new one is taken up, and it is never logged or shown.
struct EngineClient: Sendable {
    let home: URL
    let session: URLSession

    private var base: URL {
        let config: String = (try? String(contentsOf: home.appendingPathComponent("config.toml"), encoding: .utf8)) ?? ""
        return URL(string: "http://127.0.0.1:\(enginePort(configText: config))")!
    }

    /// The engine's address on this Mac: where a sign-in started here comes back to.
    var origin: String { base.absoluteString }

    private func token() throws -> String {
        let url: URL = home.appendingPathComponent("api-token")
        do {
            return try String(contentsOf: url, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines)
        } catch {
            throw EngineError(path: url.path, status: nil, body: "the token could not be read: \(error)")
        }
    }

    private func call(_ method: String, _ path: String, json: Data?) async throws -> Data {
        try await send(method, path, json: json, wait: 8)
    }

    /// One proved, authorized exchange that may take `wait` seconds: a step that asks the owner waits for their answer.
    func send(_ method: String, _ path: String, json: Data?, wait: TimeInterval) async throws -> Data {
        let endpoint = base
        let secret = try token()
        try await prove(endpoint: endpoint, token: secret)
        try Task.checkCancellation()
        var request = URLRequest(url: endpoint.appendingPathComponent(path))
        request.httpMethod = method
        request.timeoutInterval = wait
        request.httpShouldHandleCookies = false
        request.setValue("Bearer \(secret)", forHTTPHeaderField: "Authorization")
        if let json: Data = json {
            request.httpBody = json
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let (data, response): (Data, URLResponse)
        do {
            (data, response) = try await session.data(for: request, delegate: PairNoRedirect())
        } catch {
            throw EngineError(path: path, status: nil, body: String(describing: error))
        }
        let status: Int = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(status) else {
            throw EngineError(path: path, status: status, body: String(decoding: data, as: UTF8.self))
        }
        return data
    }

    func decode<T: Decodable>(_ type: T.Type, _ data: Data, _ path: String) throws -> T {
        do {
            return try JSONDecoder().decode(type, from: data)
        } catch {
            throw EngineError(path: path, status: 200, body: "unexpected answer: \(error)")
        }
    }

    /// What `GET /api/health` says: up, not running (nothing listens on the port), or failing with the reason.
    func health() async -> EngineState {
        struct Health: Decodable { let ok: Bool }
        let endpoint = base
        var request = URLRequest(url: endpoint.appendingPathComponent("api/health"))
        request.timeoutInterval = 8
        do {
            let (data, response): (Data, URLResponse) = try await session.data(for: request, delegate: PairNoRedirect())
            let status: Int? = (response as? HTTPURLResponse)?.statusCode
            let saysDot: Bool = (try? JSONDecoder().decode(Health.self, from: data))?.ok == true
            if status == 200, saysDot {
                do {
                    try await prove(endpoint: endpoint, token: token())
                } catch {
                    return .failing("The local engine did not pass its identity check: \(error)")
                }
            }
            let detail: String = "api/health answered \(status.map(String.init) ?? "nothing"): "
                + String(decoding: data.prefix(200), as: UTF8.self)
            return engineState(connectionRefused: false, status: status, saysDot: saysDot, detail: detail)
        } catch let error as URLError {
            let refused: Bool = error.code == .cannotConnectToHost
            return engineState(connectionRefused: refused, status: nil, saysDot: false, detail: "api/health: \(error)")
        } catch {
            return engineState(connectionRefused: false, status: nil, saysDot: false, detail: "api/health: \(error)")
        }
    }

    /// Whether the code the window shows is still the one the engine holds: `GET /api/phone/pair-qr` draws only that
    /// code and answers 422 when there is none (used, out of tries, or out of date).
    func codeIsHeld() async throws -> Bool {
        do {
            _ = try await call("GET", "api/phone/pair-qr", json: nil)
            return true
        } catch let error as EngineError where error.status == 422 {
            return false
        }
    }

    func phone() async throws -> PhoneFacts {
        try decode(PhoneFacts.self, try await call("GET", "api/phone", json: nil), "api/phone")
    }

    func newCode() async throws -> PairingCode {
        try decode(PairingCode.self, try await call("POST", "api/phone/pairing", json: nil), "api/phone/pairing")
    }

    func phones() async throws -> PairedPhones {
        try decode(PairedPhones.self, try await call("GET", "api/phone/phones", json: nil), "api/phone/phones")
    }

    func removePhone(id: String) async throws {
        _ = try await call("DELETE", "api/phone/phones/\(id)", json: nil)
    }

    /// A successful HTTP exchange alone is not confirmation: the engine must say it engaged its stop.
    func stopAll() async throws -> Bool {
        struct Receipt: Decodable { let engaged: Bool }
        let path = "api/failsafe"
        let data = try await call("POST", path, json: nil)
        return try decode(Receipt.self, data, path).engaged
    }

    func grants() async throws -> GrantFacts {
        try decode(GrantFacts.self, try await call("GET", "api/desktop/permissions", json: nil), "api/desktop/permissions")
    }

    /// Makes macOS ask for what is missing in the engine's name, then shows the pane that grants `pane`.
    func askGrant(pane: String) async throws {
        _ = try await call("POST", "api/desktop/permissions", json: nil)
        let body: Data = try JSONEncoder().encode(["pane": pane])
        _ = try await call("POST", "api/desktop/permissions/open", json: body)
    }

    /// The engine gives Tailscale 30 seconds to start, after asking for its state, and only then names the page to open.
    func setUpTailscale() async throws {
        _ = try await send("POST", "api/phone/tailnet", json: nil, wait: 90)
    }

    func openTailscale() async throws {
        _ = try await call("POST", "api/phone/tailscale", json: nil)
    }

    func restart() async throws {
        _ = try await call("POST", "api/system/restart", json: nil)
    }
}

/// Starts the engine's launchd job (`dotx service install` made it) when it does not run; a running engine is left as
/// it is.
func startEngine() throws {
    try launchctl(["kickstart", "gui/\(getuid())/dev.dotagent.dot"])
}

/// Stops the engine and starts it again: only on the owner's Restart, as it ends what the engine is doing.
func restartEngine() throws {
    try launchctl(["kickstart", "-k", "gui/\(getuid())/dev.dotagent.dot"])
}

private func launchctl(_ arguments: [String]) throws {
    let process: Process = Process()
    process.executableURL = URL(fileURLWithPath: "/bin/launchctl")
    process.arguments = arguments
    let errors: Pipe = Pipe()
    process.standardError = errors
    try process.run()
    process.waitUntilExit()
    guard process.terminationStatus == 0 else {
        let said: String = String(decoding: errors.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        throw EngineError(
            path: "launchctl \(arguments.joined(separator: " "))", status: Int(process.terminationStatus), body: said
        )
    }
}
