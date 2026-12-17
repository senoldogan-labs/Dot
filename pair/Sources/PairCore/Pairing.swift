import Foundation

/// `POST /api/phone/pairing`: the code as Settings shows it (`7KQ2-M9XD`) and when it stops being good.
public struct PairingCode: Decodable, Equatable, Sendable {
    public let code: String
    public let expiresAt: Double

    enum CodingKeys: String, CodingKey {
        case code
        case expiresAt = "expires_at"
    }

    public init(code: String, expiresAt: Double) {
        self.code = code
        self.expiresAt = expiresAt
    }
}

/// One phone of `GET /api/phone/phones`, never its key.
public struct PairedPhone: Decodable, Equatable, Sendable, Identifiable {
    public let id: String
    public let name: String
    public let pairedAt: Double
    public let lastUsedAt: Double?

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case pairedAt = "paired_at"
        case lastUsedAt = "last_used_at"
    }

    public init(id: String, name: String, pairedAt: Double, lastUsedAt: Double?) {
        self.id = id
        self.name = name
        self.pairedAt = pairedAt
        self.lastUsedAt = lastUsedAt
    }
}

/// `GET /api/phone/phones`.
public struct PairedPhones: Decodable, Equatable, Sendable {
    public let phones: [PairedPhone]
    public let limit: Int

    public init(phones: [PairedPhone], limit: Int) {
        self.phones = phones
        self.limit = limit
    }
}

/// The characters a phone sends for a shown code: the dash between its halves left out.
public func rawCode(shown: String) -> String {
    shown.filter { $0 != "-" && !$0.isWhitespace }
}

/// The characters a query value keeps as they are; the rest are percent-encoded, as Python's `urlencode` does.
private let unreserved: CharacterSet = CharacterSet(
    charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
)

/// `dotnext://pair?host=<host>&code=<code>`, the link the iPhone camera opens in Dot Next with both filled: the same text
/// the engine's `GET /api/phone/pair-qr` draws.
public func pairLink(host: String, code: String) -> String {
    let encodedHost: String = host.addingPercentEncoding(withAllowedCharacters: unreserved) ?? host
    let encodedCode: String = code.addingPercentEncoding(withAllowedCharacters: unreserved) ?? code
    return "dotnext://pair?host=\(encodedHost)&code=\(encodedCode)"
}

/// Whole seconds a code is still good at `now`; never below zero.
public func secondsLeft(expiresAt: Double, now: Double) -> Int {
    max(0, Int((expiresAt - now).rounded(.down)))
}

/// `9:05` for 545 seconds.
public func clockText(seconds: Int) -> String {
    let minutes: Int = seconds / 60
    let rest: Int = seconds % 60
    return rest < 10 ? "\(minutes):0\(rest)" : "\(minutes):\(rest)"
}

/// The phone that `after` holds and `before` did not: the one a shown code just paired. `nil` when none is new.
public func newlyPaired(before: [PairedPhone], after: [PairedPhone]) -> PairedPhone? {
    let known: Set<String> = Set(before.map(\.id))
    return after.last { !known.contains($0.id) }
}

/// The engine's port from the text of its `config.toml`: `[server] port`, else 8765, the default.
public func enginePort(configText: String) -> Int {
    var inServer: Bool = false
    for rawLine: Substring in configText.split(separator: "\n", omittingEmptySubsequences: false) {
        let line: String = rawLine.split(separator: "#", maxSplits: 1, omittingEmptySubsequences: false).first
            .map { $0.trimmingCharacters(in: .whitespaces) } ?? ""
        if line.hasPrefix("[") {
            inServer = line == "[server]"
            continue
        }
        guard inServer, line.hasPrefix("port") else { continue }
        let parts: [String] = line.split(separator: "=", maxSplits: 1).map { $0.trimmingCharacters(in: .whitespaces) }
        if parts.count == 2, parts[0] == "port", let port: Int = Int(parts[1]), (1...65_535).contains(port) {
            return port
        }
    }
    return 8765
}
