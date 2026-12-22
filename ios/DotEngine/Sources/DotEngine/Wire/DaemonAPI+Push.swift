import Foundation

/// The APNs environment follows the signed build's entitlement, regardless of its Debug or Release configuration.
public enum PhonePushEnvironment: String, Encodable, Sendable {
    case sandbox
    case production

    public init?(entitlement: String) {
        switch entitlement {
        case "development": self = .sandbox
        case "production": self = .production
        default: return nil
        }
    }
}

public struct PhonePushToken: Equatable, Sendable {
    fileprivate let hex: String

    public init?(_ bytes: Data) {
        guard (32...256).contains(bytes.count) else { return nil }
        hex = bytes.map { String(format: "%02x", $0) }.joined()
    }
}

extension DaemonAPI {
    public func registerDevicePush(
        _ token: PhonePushToken, environment: PhonePushEnvironment, previewKey: Data?, order: Int
    ) async throws(DaemonRequestError) {
        let body = DevicePushBody(deviceToken: token.hex, environment: environment)
        let path = "/api/phone/apns"
        var built = request(method: "POST", path: path, query: [], body: Self.json(body))
        built.setValue(String(order), forHTTPHeaderField: "X-Dot-Post-Order")
        guard let previewKey, host.origin.scheme == "https" else {
            _ = try await data(built, path: path)
            return
        }
        built.setValue(previewKey.base64EncodedString(), forHTTPHeaderField: "X-Dot-Preview-V1")
        _ = try await data(built, path: path, delegate: PreviewNoRedirect())
    }

    /// The phone lets go of this Mac (item 3657): it forgets the device, its start token and its cards' tokens. `order` is
    /// the place among the device posts, so that one still on its way does not bring the device back.
    public func forgetDevicePush(order: Int) async throws(DaemonRequestError) {
        let path = "/api/phone/apns"
        var built = request(method: "DELETE", path: path, query: [], body: nil)
        built.setValue(String(order), forHTTPHeaderField: "X-Dot-Post-Order")
        _ = try await data(built, path: path)
    }

    public func registerLiveStart(_ token: PhonePushToken) async throws(DaemonRequestError) {
        try await sendVoid("POST", "/api/phone/live-start-token", body: Self.json(StartPushBody(token: token.hex)))
    }

    public func forgetLiveStart() async throws(DaemonRequestError) {
        try await sendVoid("DELETE", "/api/phone/live-start-token", body: nil)
    }

    public func registerFleetPush(_ token: PhonePushToken) async throws(DaemonRequestError) {
        try await sendVoid("POST", "/api/phone/apns/activity", body: Self.json(FleetPushBody(token: token.hex)))
    }

    public func forgetFleetPush(_ token: PhonePushToken) async throws(DaemonRequestError) {
        try await sendVoid("DELETE", "/api/phone/apns/activity", query: [URLQueryItem(name: "token", value: token.hex)])
    }

    private func sendVoid(_ method: String, _ path: String, query: [URLQueryItem]) async throws(DaemonRequestError) {
        _ = try await data(request(method: method, path: path, query: query, body: nil), path: path)
    }
}

/// Do not forward the opted-in preview key even if an address redirects the registration.
private final class PreviewNoRedirect: NSObject, URLSessionTaskDelegate {
    func urlSession(
        _ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
        newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void
    ) {
        completionHandler(nil)
    }
}

private struct DevicePushBody: Encodable, Sendable {
    let deviceToken: String
    let environment: PhonePushEnvironment

    enum CodingKeys: String, CodingKey {
        case deviceToken = "device_token"
        case startToken = "start_token"
        case environment
    }

    func encode(to encoder: any Encoder) throws {
        var body: KeyedEncodingContainer<CodingKeys> = encoder.container(keyedBy: CodingKeys.self)
        try body.encode(deviceToken, forKey: .deviceToken)
        try body.encodeNil(forKey: .startToken)
        try body.encode(environment, forKey: .environment)
    }
}

private struct StartPushBody: Encodable, Sendable {
    let token: String
}

private struct FleetPushBody: Encodable, Sendable {
    let run_id: String = "fleet"
    let token: String
}

/// Notification and lock-screen links point at a daemon run, which the phone resolves to its chat.
public enum PhoneRunLink {
    public static func run(inRoute route: String) -> String? {
        let prefix: String = "#/runs/"
        guard route.hasPrefix(prefix) else { return nil }
        return validated(String(route.dropFirst(prefix.count)))
    }

    public static func run(inURL url: URL) -> String? {
        guard url.scheme == "dotnext", url.host() == "run",
            url.query() == nil, url.fragment() == nil, url.user() == nil, url.password() == nil, url.port == nil,
            url.path().hasPrefix("/")
        else { return nil }
        return validated(String(url.path().dropFirst()))
    }

    public static func url(forRun run: String) -> URL? {
        guard validated(run) != nil else { return nil }
        return URL(string: "dotnext://run/\(run)")
    }

    /// The link a chat's menu copies (item 3450): the web's own, `origin + pathname + #/runs/<latest run id>`
    /// (`sidebar.js` `copyLink`), so it opens the same run in a browser signed in to this Mac and on this phone.
    /// `nil` for a run id no link may carry.
    public static func webLink(origin: URL, run: String) -> String? {
        guard validated(run) != nil else { return nil }
        let base: String = origin.absoluteString
        return (base.hasSuffix("/") ? base : base + "/") + "#/runs/" + run
    }

    /// Where a link the phone was given leads (item 3450, pure): this app's own run link and the web's chat link
    /// (`https://<Mac>/#/runs/<id>`, a query after the id kept from older links) open the run on the paired Mac;
    /// the web's link for another Mac is `anotherMac`, so the phone says so on Home instead of asking its own Mac
    /// for a run that is not there. Anything else is not a chat link.
    public static func route(url: URL, pairedHost: String?) -> ChatLinkRoute {
        if let run: String = run(inURL: url) { return .open(run: run) }
        guard url.scheme == "https", let host: String = url.host(), url.port == nil,
            url.user() == nil, url.password() == nil, url.query() == nil,
            url.path().isEmpty || url.path() == "/",
            let fragment: String = url.fragment()
        else { return .notALink }
        let route: String = String(fragment.split(separator: "?", maxSplits: 1).first ?? "")
        guard route.hasPrefix("/runs/"), let run: String = validated(String(route.dropFirst("/runs/".count)))
        else { return .notALink }
        return host.lowercased() == pairedHost?.lowercased() ? .open(run: run) : .anotherMac
    }

    private static func validated(_ run: String) -> String? {
        guard run.hasPrefix("run_"), run.count > 4, run.count <= 64,
            run.utf8.allSatisfy({ (48...57).contains($0) || (65...90).contains($0) || (97...122).contains($0) || $0 == 95 || $0 == 45 })
        else { return nil }
        return run
    }
}

/// Where a chat link leads on this phone (`PhoneRunLink.route`, item 3450).
public enum ChatLinkRoute: Equatable, Sendable {
    /// Open this run's chat on the paired Mac.
    case open(run: String)
    /// A chat link, but for a Mac this phone is not paired with.
    case anotherMac
    /// Not a chat link at all.
    case notALink
}
