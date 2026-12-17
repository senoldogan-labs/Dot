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

    private func token() throws -> String {
        let url: URL = home.appendingPathComponent("api-token")
        do {
            return try String(contentsOf: url, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines)
        } catch {
            throw EngineError(path: url.path, status: nil, body: "the token could not be read: \(error)")
        }
    }

    private func call(_ method: String, _ path: String, json: Data?) async throws -> Data {
        var request: URLRequest = URLRequest(url: base.appendingPathComponent(path))
        request.httpMethod = method
        request.timeoutInterval = 8
        request.setValue("Bearer \(try token())", forHTTPHeaderField: "Authorization")
        if let json: Data = json {
            request.httpBody = json
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let (data, response): (Data, URLResponse)
        do {
            (data, response) = try await session.data(for: request)
        } catch {
            throw EngineError(path: path, status: nil, body: String(describing: error))
        }
        let status: Int = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(status) else {
            throw EngineError(path: path, status: status, body: String(decoding: data, as: UTF8.self))
        }
        return data
    }

    private func decode<T: Decodable>(_ type: T.Type, _ data: Data, _ path: String) throws -> T {
        do {
            return try JSONDecoder().decode(type, from: data)
        } catch {
            throw EngineError(path: path, status: 200, body: "unexpected answer: \(error)")
        }
    }

    /// Whether the engine answers `GET /api/health` as Dot.
    func isUp() async -> Bool {
        struct Health: Decodable { let ok: Bool }
        guard let data: Data = try? await call("GET", "api/health", json: nil),
            let health: Health = try? JSONDecoder().decode(Health.self, from: data)
        else { return false }
        return health.ok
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

    func grants() async throws -> GrantFacts {
        try decode(GrantFacts.self, try await call("GET", "api/desktop/permissions", json: nil), "api/desktop/permissions")
    }

    /// Makes macOS ask for what is missing in the engine's name, then shows the pane that grants `pane`.
    func askGrant(pane: String) async throws {
        _ = try await call("POST", "api/desktop/permissions", json: nil)
        let body: Data = try JSONEncoder().encode(["pane": pane])
        _ = try await call("POST", "api/desktop/permissions/open", json: body)
    }

    func setUpTailscale() async throws {
        _ = try await call("POST", "api/phone/tailnet", json: nil)
    }

    func openTailscale() async throws {
        _ = try await call("POST", "api/phone/tailscale", json: nil)
    }

    func restart() async throws {
        _ = try await call("POST", "api/system/restart", json: nil)
    }
}

/// Starts the engine's launchd job (`dotx service install` made it), or restarts it when it hangs.
func kickstartEngine() throws {
    let process: Process = Process()
    process.executableURL = URL(fileURLWithPath: "/bin/launchctl")
    process.arguments = ["kickstart", "-k", "gui/\(getuid())/dev.dotagent.dot"]
    let errors: Pipe = Pipe()
    process.standardError = errors
    try process.run()
    process.waitUntilExit()
    guard process.terminationStatus == 0 else {
        let said: String = String(decoding: errors.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        throw EngineError(path: "launchctl kickstart", status: Int(process.terminationStatus), body: said)
    }
}
