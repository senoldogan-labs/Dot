import Foundation

/// What `GET /api/phone` says about Tailscale (the daemon's `TailnetState`).
public struct TailnetFacts: Decodable, Equatable, Sendable {
    public let installed: Bool
    public let running: Bool
    public let name: String?
    public let served: Bool
    public let reached: Bool
    public let written: Bool

    public init(installed: Bool, running: Bool, name: String?, served: Bool, reached: Bool, written: Bool) {
        self.installed = installed
        self.running = running
        self.name = name
        self.served = served
        self.reached = reached
        self.written = written
    }
}

/// `GET /api/phone`: the addresses the running daemon answers a phone at, and its Tailscale state.
public struct PhoneFacts: Decodable, Equatable, Sendable {
    public let addresses: [String]
    public let tailnet: TailnetFacts

    public init(addresses: [String], tailnet: TailnetFacts) {
        self.addresses = addresses
        self.tailnet = tailnet
    }
}

/// What `GET /api/health` told about the engine.
public enum EngineState: Equatable, Sendable {
    /// Not asked yet.
    case unknown
    /// It answered as Dot.
    case up
    /// Nothing listens on its port: the engine is not running.
    case notRunning
    /// Something answered badly, or too slowly, or the token could not be read: what went wrong.
    case failing(String)
}

/// The engine's state from one health call (pure): a refused connection is an engine that does not run; only a 200 that
/// says it is Dot is up; anything else (a timeout, a status, a body that is not Dot's) is a failing engine, which may be
/// busy and must never be taken for a stopped one.
public func engineState(connectionRefused: Bool, status: Int?, saysDot: Bool, detail: String) -> EngineState {
    if connectionRefused { return .notRunning }
    if status == 200, saysDot { return .up }
    return .failing(detail)
}

/// How far the Mac is from showing a code a phone can pair with, and the one step that moves it on.
public enum Reach: Equatable, Sendable {
    /// Dot's engine does not run on this Mac.
    case engineDown
    /// Dot's engine runs but answers badly or too slowly.
    case engineFailing
    /// The engine answers; its phone facts are not read yet.
    case checking
    /// Tailscale is not on this Mac: install it.
    case installTailscale
    /// Tailscale is on this Mac but not running signed in: open it and sign in.
    case signInTailscale
    /// Tailscale runs, but it does not serve Dot yet, or the config does not name the Mac: set it up.
    case setUpTailscale
    /// The config names the Mac, but the running engine took it up at no start yet: restart the engine.
    case restartEngine
    /// A phone reaches the engine at `host` (`https://<mac>.<tailnet>.ts.net`).
    case ready(host: String)
}

/// The step the Mac is at, from whether the engine answers and what it says about the phone's way in (pure).
public func reach(engine: EngineState, phone: PhoneFacts?) -> Reach {
    switch engine {
    case .unknown: return .checking
    case .notRunning: return .engineDown
    case .failing: return .engineFailing
    case .up: break
    }
    guard let phone: PhoneFacts = phone else { return .checking }
    let tailnet: TailnetFacts = phone.tailnet
    if !tailnet.installed { return .installTailscale }
    if !tailnet.running || tailnet.name == nil { return .signInTailscale }
    if !tailnet.served || !tailnet.written { return .setUpTailscale }
    guard let first: String = phone.addresses.first else { return .restartEngine }
    return .ready(host: hostOf(address: first))
}

/// `https://<name>/` as the pairing link names it: without the trailing slash.
public func hostOf(address: String) -> String {
    var host: String = address
    while host.hasSuffix("/") { host.removeLast() }
    return host
}
