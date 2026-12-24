import Foundation

// Taking the Mac's mouse and keyboard from this phone (`dotagent/server/routes_desktop_hold.py`): the phone may ask once
// its Face ID signed that it may, takes a hold with a second signature, and says what the fingers do over a socket.

/// What the hold covers: the main display, the pointer and the keyboard, an hour at most.
struct MacHoldScope: Encodable, Sendable {
    let display: String = "main"
    let inputClasses: [String] = ["pointer", "keyboard"]
    let maxDurationS: Int = 3600

    private enum CodingKeys: String, CodingKey {
        case display
        case inputClasses = "input_classes"
        case maxDurationS = "max_duration_s"
    }
}

private struct MacRemoteInputBody: Encodable, Sendable {
    let enabled: Bool
    let nonce: String
    let expiresAt: Int
    let signature: String

    enum CodingKeys: String, CodingKey {
        case enabled, nonce, signature
        case expiresAt = "expires_at"
    }
}

private struct MacHoldBody: Encodable, Sendable {
    let scope: MacHoldScope
    let holdId: String
    let signature: String

    private enum CodingKeys: String, CodingKey {
        case signature
        case holdId = "hold_id"
    }

    func encode(to encoder: any Encoder) throws {
        try scope.encode(to: encoder)
        var out: KeyedEncodingContainer<CodingKeys> = encoder.container(keyedBy: CodingKeys.self)
        try out.encode(holdId, forKey: .holdId)
        try out.encode(signature, forKey: .signature)
    }
}

/// What this phone's Face ID is to sign, once each.
public struct MacEnableChallenge: Decodable, Sendable, Equatable {
    public let nonce: String
    public let expiresAt: Int

    enum CodingKeys: String, CodingKey {
        case nonce
        case expiresAt = "expires_at"
    }
}

public struct MacHoldChallenge: Decodable, Sendable, Equatable {
    public let holdId: String
    public let nonce: String
    public let expiresAt: Int
    public let scopeHash: String

    enum CodingKeys: String, CodingKey {
        case nonce
        case holdId = "hold_id"
        case expiresAt = "expires_at"
        case scopeHash = "scope_hash"
    }
}

private struct MacHoldAnswer: Decodable, Sendable {
    let enabled: Bool?
}

private struct MacControlHello: Encodable, Sendable {
    let holdId: String

    enum CodingKeys: String, CodingKey {
        case holdId = "hold_id"
    }
}

public func macControlSocketURL(origin: URL) -> URL? {
    guard var components: URLComponents = URLComponents(url: origin, resolvingAgainstBaseURL: false) else { return nil }
    components.scheme = components.scheme == "http" ? "ws" : "wss"
    components.path = "/api/desktop/control"
    return components.url
}

extension DaemonAPI {
    /// The first challenge. Whatever hold of this phone is left, of an app that was closed, ends first: it would stand in
    /// the way of the new one for up to a minute.
    public func askForTheMac() async throws(DaemonRequestError) -> MacEnableChallenge {
        try await stopAskingForTheMac()
        return try await send(
            "POST", "/api/desktop/remote-input", body: Self.json(MacRemoteInputBody(enabled: true, nonce: "", expiresAt: 0, signature: "")))
    }

    /// Takes back what was asked for: the Mac no longer holds Dot's own work back for this phone.
    public func stopAskingForTheMac() async throws(DaemonRequestError) {
        let _: MacHoldAnswer = try await send(
            "POST", "/api/desktop/remote-input", body: Self.json(MacRemoteInputBody(enabled: false, nonce: "", expiresAt: 0, signature: "")))
    }

    /// The signed answer to it, for which the Mac says what the hold's own signature is over.
    public func enableMacControl(_ challenge: MacEnableChallenge, signature: String) async throws(DaemonRequestError) -> MacHoldChallenge {
        let _: MacHoldAnswer = try await send(
            "POST", "/api/desktop/remote-input",
            body: Self.json(MacRemoteInputBody(enabled: true, nonce: challenge.nonce, expiresAt: challenge.expiresAt, signature: signature)))
        return try await send("POST", "/api/desktop/hold/challenge", body: Self.json(MacHoldScope()))
    }

    /// Takes the Mac. 409 while Dot's own work on the screen comes to its end: the same call is made again.
    public func takeTheMac(hold: String, signature: String) async throws(DaemonRequestError) {
        let _: MacHoldAnswer = try await send(
            "POST", "/api/desktop/hold", body: Self.json(MacHoldBody(scope: MacHoldScope(), holdId: hold, signature: signature)))
    }

    public func dropTheMac(hold: String) async throws(DaemonRequestError) {
        try await sendVoid("DELETE", "/api/desktop/hold/\(hold)", body: nil)
    }

    /// The socket of the hold, not resumed yet, with the phone's key on it.
    public func macControlSocket() async throws(DaemonRequestError) -> URLSessionWebSocketTask? {
        try await proveDaemon()
        guard let url: URL = macControlSocketURL(origin: host.origin) else { return nil }
        var request: URLRequest = URLRequest(url: url)
        request.setValue("Bearer \(key)", forHTTPHeaderField: "Authorization")
        request.timeoutInterval = 10
        return streamSession.webSocketTask(with: request)
    }

    public static func macControlHello(hold: String) -> String { text(MacControlHello(holdId: hold)) }
    public static func macControlMessage(_ batch: MacControlBatch) -> String { text(batch) }

    private static func text(_ value: some Encodable) -> String { String(decoding: json(value), as: UTF8.self) }
}

extension DaemonRequestError {
    /// The take waits for Dot's own work on the screen to end; the same signed request is sent again.
    public var macIsFinishing: Bool { statusCode == 409 && detail.contains("finishing") }
}
