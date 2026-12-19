import Foundation

public enum BrowserChoice: String, Codable, CaseIterable, Sendable {
    case own, attach
}

public enum BrowserAppearance: String, Codable, CaseIterable, Sendable {
    case system, light, dark
}

public struct BrowserPageLook: Codable, Equatable, Sendable {
    public let fitWindow: Bool
    public let viewportWidth: Int
    public let viewportHeight: Int
    public let appearance: BrowserAppearance
    public let zoom: Int

    public init(fitWindow: Bool, viewportWidth: Int, viewportHeight: Int, appearance: BrowserAppearance, zoom: Int) {
        self.fitWindow = fitWindow
        self.viewportWidth = viewportWidth
        self.viewportHeight = viewportHeight
        self.appearance = appearance
        self.zoom = zoom
    }

    private enum CodingKeys: String, CodingKey {
        case appearance, zoom
        case fitWindow = "fit_window"
        case viewportWidth = "viewport_width"
        case viewportHeight = "viewport_height"
    }
}

public struct BrowserSettingsView: Decodable, Sendable {
    public let mode: BrowserChoice
    public let enabled: Bool
    public let connected: Bool
    public let signingIn: Bool
    /// The open sign-in window's id, for its cast, input and Done; `nil` while none is open (item 3478).
    public let signInSessionId: String?
    public let raiseWindow: Bool
    public let remoteInput: Bool
    public let debugPort: Int
    public let profile: String
    public let profiles: [BrowserProfile]
    public let look: BrowserPageLook

    private enum CodingKeys: String, CodingKey {
        case mode, enabled, connected, profile, profiles, look
        case signingIn = "signing_in"
        case signInSessionId = "sign_in_session_id"
        case raiseWindow = "raise_window"
        case remoteInput = "remote_input"
        case debugPort = "debug_port"
    }
}

public struct BrowserProfile: Decodable, Identifiable, Sendable {
    public let name: String
    public let kind: Kind

    public enum Kind: String, Decodable, Sendable {
        case `default`, incognito, added
    }

    public var id: String { name }
}

public struct BrowserProfileCheck: Decodable, Sendable {
    public let readable: Int
}

private struct BrowserModeBody: Encodable { let mode: BrowserChoice }
private struct BrowserEnabledBody: Encodable { let enabled: Bool }
private struct BrowserRaiseBody: Encodable { let raise_window: Bool }
private struct BrowserInputBody: Encodable { let remote_input: Bool }
private struct BrowserPortBody: Encodable { let debug_port: Int }
private struct BrowserProfileBody: Encodable { let name: String }

/// One picture of the sign-in window as Chrome paints it (`GET /api/browser/sign-in/screencast`, event `frame`):
/// the host it is on, never the whole address.
public struct SignInFrame: Sendable, Equatable {
    public let host: String
    public let jpeg: Data

    public init(host: String, jpeg: Data) {
        self.host = host
        self.jpeg = jpeg
    }
}

private struct SignInFrameWire: Decodable {
    let host: String
    let jpeg: String

    enum CodingKeys: String, CodingKey {
        case host
        case jpeg = "jpeg_b64"
    }
}

/// The frame a message of the sign-in cast carries; `nil` for a keep-alive or a message that is not a frame.
public func signInFrame(of message: SSEMessage) -> SignInFrame? {
    guard message.event == "frame", let wire: SignInFrameWire = try? JSONDecoder().decode(SignInFrameWire.self, from: Data(message.data.utf8)),
        let jpeg: Data = Data(base64Encoded: wire.jpeg)
    else { return nil }
    return SignInFrame(host: wire.host, jpeg: jpeg)
}

/// A move of the sign-in window instead of input events: back, reload, or an address the owner typed.
public enum SignInMove: Sendable, Equatable {
    case back, reload, address(String)
}

/// What the sign-in page took: how many events (a move counts one), the host, and its size in CSS pixels.
public struct SignInResult: Decodable, Sendable, Equatable {
    public let accepted: Int
    public let host: String
    public let width: Int
    public let height: Int
}

private struct SignInInputBody: Encodable {
    let session_id: String
    let events: [RemoteInputEvent]
    let go: String?
    let url: String?
}

private struct SignInDoneBody: Encodable { let session_id: String }

extension DaemonAPI {
    public func browserSettings() async throws(DaemonRequestError) -> BrowserSettingsView {
        try await get("/api/browser", query: [])
    }

    public func setBrowserChoice(_ mode: BrowserChoice) async throws(DaemonRequestError) -> BrowserSettingsView {
        try await send("POST", "/api/browser/mode", body: Self.json(BrowserModeBody(mode: mode)))
    }

    public func setBrowserEnabled(_ enabled: Bool) async throws(DaemonRequestError) -> BrowserSettingsView {
        try await send("POST", "/api/browser/enabled", body: Self.json(BrowserEnabledBody(enabled: enabled)))
    }

    public func setBrowserRaise(_ raised: Bool) async throws(DaemonRequestError) -> BrowserSettingsView {
        try await send("POST", "/api/browser/raise", body: Self.json(BrowserRaiseBody(raise_window: raised)))
    }

    public func setBrowserRemoteInput(_ enabled: Bool) async throws(DaemonRequestError) -> BrowserSettingsView {
        try await send("POST", "/api/browser/remote-input", body: Self.json(BrowserInputBody(remote_input: enabled)))
    }

    public func setBrowserDebugPort(_ port: Int) async throws(DaemonRequestError) -> BrowserSettingsView {
        try await send("POST", "/api/browser/debug-port", body: Self.json(BrowserPortBody(debug_port: port)))
    }

    public func setBrowserPageLook(_ look: BrowserPageLook) async throws(DaemonRequestError) -> BrowserSettingsView {
        try await send("POST", "/api/browser/look", body: Self.json(look))
    }

    public func addBrowserProfile(_ name: String) async throws(DaemonRequestError) -> BrowserSettingsView {
        try await send("POST", "/api/browser/profiles", body: Self.json(BrowserProfileBody(name: name)))
    }

    public func useBrowserProfile(_ name: String) async throws(DaemonRequestError) -> BrowserSettingsView {
        try await send("POST", "/api/browser/profile", body: Self.json(BrowserProfileBody(name: name)))
    }

    public func openBrowserProfileForSignIn() async throws(DaemonRequestError) -> BrowserSettingsView {
        try await send("POST", "/api/browser/sign-in", body: nil)
    }

    /// The sign-in window as Chrome paints it, in chunks of its event stream; read them with `SSEParser` and
    /// `signInFrame(of:)`. A stale session id is refused 409.
    public func signInScreencast(session: String) -> AsyncThrowingStream<Data, any Error> {
        chunks(path: "/api/browser/sign-in/screencast", query: [URLQueryItem(name: "session_id", value: session)], accept: "text/event-stream")
    }

    /// The owner's taps, scrolls and keys on the sign-in page, in order (at most `remoteBatchLimit` events).
    /// What is typed is kept nowhere on the Mac.
    public func sendSignInInput(session: String, events: [RemoteInputEvent]) async throws(DaemonRequestError) -> SignInResult {
        try await send("POST", "/api/browser/sign-in/input", body: Self.json(SignInInputBody(session_id: session, events: events, go: nil, url: nil)))
    }

    /// One move of the sign-in window: back, reload, or the address the owner typed.
    public func moveSignIn(session: String, _ move: SignInMove) async throws(DaemonRequestError) -> SignInResult {
        let body: SignInInputBody = switch move {
        case .back: SignInInputBody(session_id: session, events: [], go: "back", url: nil)
        case .reload: SignInInputBody(session_id: session, events: [], go: "reload", url: nil)
        case .address(let address): SignInInputBody(session_id: session, events: [], go: nil, url: address)
        }
        return try await send("POST", "/api/browser/sign-in/input", body: Self.json(body))
    }

    /// The owner is done: the sign-in window closes gracefully, writing its cookies.
    public func finishSignIn(session: String) async throws(DaemonRequestError) -> BrowserSettingsView {
        try await send("POST", "/api/browser/sign-in/done", body: Self.json(SignInDoneBody(session_id: session)))
    }

    public func clearBrowserProfile(_ name: String) async throws(DaemonRequestError) -> BrowserSettingsView {
        try await send("POST", "/api/browser/profiles/\(name)/clear", body: nil)
    }

    public func checkBrowserProfile(_ name: String) async throws(DaemonRequestError) -> BrowserProfileCheck {
        try await send("POST", "/api/browser/profiles/\(name)/check", body: nil)
    }

    public func deleteBrowserProfile(_ name: String) async throws(DaemonRequestError) -> BrowserSettingsView {
        try await send("DELETE", "/api/browser/profiles/\(name)", body: nil)
    }
}
