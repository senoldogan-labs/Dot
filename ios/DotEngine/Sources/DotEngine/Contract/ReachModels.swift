import Foundation

// Settings › Channels and Settings › Web search on the phone (items 2208 and 2210), as the web's `channels.js` and
// `websearch.js` read them (`routes_channels.py`, `routes_websearch.py`). The iMessage channel's switch and its numbers
// are a way into Dot, which the daemon answers to the Mac's own token alone (item 670): the phone shows them.

/// `GET /api/channels`: the iMessage channel and whether a run started from a channel tells its progress.
public struct ChannelsView: Codable, Sendable, Hashable {
    public let imessage: ImessageSummary
    public let progress: Bool

    public init(imessage: ImessageSummary, progress: Bool) {
        self.imessage = imessage
        self.progress = progress
    }
}

/// What the phone shows of the iMessage channel: whether it is on, the numbers and addresses paired, what keeps it
/// from working now (the daemon's words) and the newest run of its chat.
public struct ImessageSummary: Codable, Sendable, Hashable {
    public let on: Bool
    public let handles: [String]
    public let problem: String?
    public let chatRunId: String?

    enum CodingKeys: String, CodingKey {
        case on, handles, problem
        case chatRunId = "chat_run_id"
    }

    public init(on: Bool, handles: [String], problem: String?, chatRunId: String?) {
        self.on = on
        self.handles = handles
        self.problem = problem
        self.chatRunId = chatRunId
    }
}

/// `GET /api/web/search`: the engines web_search asks, in their order (`on`), then the ones that are off; `saved` says
/// the order is the owner's rather than Dot's automatic one.
public struct WebSearchView: Codable, Sendable, Hashable {
    public let saved: Bool
    public let engines: [SearchEngineView]
    /// Whether Exa is asked without a key (item 4349); `nil` from a Mac older than that.
    public let exaFree: Bool?

    public init(saved: Bool, engines: [SearchEngineView], exaFree: Bool?) {
        self.saved = saved
        self.engines = engines
        self.exaFree = exaFree
    }

    enum CodingKeys: String, CodingKey {
        case saved, engines
        case exaFree = "exa_free"
    }
}

/// One engine: `ready` whether it can answer now and, when not, what it `needs` (the daemon's words); a search API's
/// key by its variable's name (`nil`: it takes none), where the key comes from (`keySource`, `nil`: none), whether
/// Dot's own file holds it (`keySaved`, which only Remove takes away) and its last characters.
public struct SearchEngineView: Codable, Sendable, Hashable, Identifiable {
    public let engine: String
    public let label: String
    public let about: String
    public let on: Bool
    public let ready: Bool
    public let needs: String?
    public let keyName: String?
    public let keySource: String?
    public let keySaved: Bool
    public let keyTail: String

    public var id: String { engine }

    enum CodingKeys: String, CodingKey {
        case engine, label, about, on, ready, needs
        case keyName = "key_name"
        case keySource = "key_source"
        case keySaved = "key_saved"
        case keyTail = "key_tail"
    }

    public init(
        engine: String, label: String, about: String, on: Bool, ready: Bool, needs: String?, keyName: String?, keySource: String?, keySaved: Bool,
        keyTail: String
    ) {
        self.engine = engine
        self.label = label
        self.about = about
        self.on = on
        self.ready = ready
        self.needs = needs
        self.keyName = keyName
        self.keySource = keySource
        self.keySaved = keySaved
        self.keyTail = keyTail
    }
}

/// `POST /api/web/search/try/{engine}`: one search as web_search would make it, and what came back.
public struct SearchTryView: Codable, Sendable, Hashable {
    public let engine: String
    public let ok: Bool
    public let seconds: Double
    public let titles: [String]
    public let error: String?

    public init(engine: String, ok: Bool, seconds: Double, titles: [String], error: String?) {
        self.engine = engine
        self.ok = ok
        self.seconds = seconds
        self.titles = titles
        self.error = error
    }
}

/// The order of the engines that are on after `engine` moves by `offset` places (−1 up, +1 down), within the list.
public func movedOrder(_ order: [String], engine: String, offset: Int) -> [String] {
    guard let index = order.firstIndex(of: engine) else { return order }
    let target: Int = min(max(index + offset, 0), order.count - 1)
    var moved: [String] = order
    moved.remove(at: index)
    moved.insert(engine, at: target)
    return moved
}
