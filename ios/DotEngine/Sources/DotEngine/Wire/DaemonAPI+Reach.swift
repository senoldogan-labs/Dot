import Foundation

// Settings › Channels (item 2208), keeping the Mac awake (item 2209) and Settings › Web search (item 2210), as the
// web's pages call them. A search key goes one way, as the AI services' keys do: the phone sends it and reads back its
// last characters only.

private struct OnBody: Encodable { let on: Bool }

private struct OrderBody: Encodable { let order: [String] }

private struct ValueBody: Encodable { let value: String }

extension DaemonAPI {
    public func channels() async throws(DaemonRequestError) -> ChannelsView { try await get("/api/channels", query: []) }

    /// `POST /api/channels/progress`: whether a run started from a channel tells what it does while it works.
    public func setChannelProgress(_ on: Bool) async throws(DaemonRequestError) -> ChannelsView {
        try await send("POST", "/api/channels/progress", body: Self.json(OnBody(on: on)))
    }

    /// `POST /api/channels/imessage/poll`: Check now, a look at Messages' database as the channel's loop makes one.
    public func checkImessage() async throws(DaemonRequestError) -> ChannelsView {
        try await send("POST", "/api/channels/imessage/poll", body: nil)
    }

    /// `POST /api/phone/awake`: whether the daemon keeps the Mac awake while it charges.
    public func setKeepAwake(_ on: Bool) async throws(DaemonRequestError) -> PhoneSetupView {
        try await send("POST", "/api/phone/awake", body: Self.json(OnBody(on: on)))
    }

    public func webSearch() async throws(DaemonRequestError) -> WebSearchView { try await get("/api/web/search", query: []) }

    /// `PUT /api/web/search/order`: the engines web_search asks, in turn; an empty order is refused.
    public func setSearchOrder(_ order: [String]) async throws(DaemonRequestError) -> WebSearchView {
        try await send("PUT", "/api/web/search/order", body: Self.json(OrderBody(order: order)))
    }

    /// `PUT /api/web/search/exa-free`: ask Exa without a key, or stop (item 4349).
    public func setExaFree(_ on: Bool) async throws(DaemonRequestError) -> WebSearchView {
        try await send("PUT", "/api/web/search/exa-free", body: Self.json(OnBody(on: on)))
    }

    /// `POST /api/web/search/keys/{engine}`: the key of a search API, saved in Dot's file on the Mac.
    public func saveSearchKey(_ engine: String, value: String) async throws(DaemonRequestError) -> WebSearchView {
        try await send("POST", "/api/web/search/keys/\(engine)", body: Self.json(ValueBody(value: value)))
    }

    /// `DELETE /api/web/search/keys/{engine}`: removes the key Dot's file holds (404 for one from the environment).
    public func removeSearchKey(_ engine: String) async throws(DaemonRequestError) -> WebSearchView {
        try await send("DELETE", "/api/web/search/keys/\(engine)", body: nil)
    }

    /// `POST /api/web/search/try/{engine}`: one search, and what came back (refused for the browser rung).
    public func tryEngine(_ engine: String) async throws(DaemonRequestError) -> SearchTryView {
        try await send("POST", "/api/web/search/try/\(engine)", body: nil)
    }
}
