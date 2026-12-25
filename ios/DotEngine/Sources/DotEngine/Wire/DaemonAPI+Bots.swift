import Foundation

// The agent routes the phone's bots use (PLAN §27, `routes_agents.py`). Each is the owner's own tap, made once; the
// screen that made it shows the failure.

private struct WelcomeBody: Encodable { let language: String }

extension DaemonAPI {
    /// A new bot's instructions written by the daemon's instructions writer (`POST /api/agents/instructions`, item 2150);
    /// nothing is saved.
    public func writeInstructions(_ request: InstructionsDraftRequest) async throws(DaemonRequestError) -> WrittenInstructions {
        // A draft is one model call of up to two rounds, which takes tens of seconds on a slow model.
        try await slowSend("POST", "/api/agents/instructions", body: Self.json(request), wait: 180)
    }

    /// The names of the actions an agent may be given (`GET /api/tools`, item 3628), in the daemon's order.
    public func tools() async throws(DaemonRequestError) -> [String] {
        try await get("/api/tools", query: [])
    }

    /// Makes an agent (`POST /api/agents`).
    public func createAgent(_ request: AgentRequest) async throws(DaemonRequestError) -> AgentRecord {
        try await send("POST", "/api/agents", body: Self.json(request))
    }

    /// Changes an agent (`PUT /api/agents/{id}`); Dot is refused by the daemon.
    public func updateAgent(_ id: String, _ request: AgentRequest) async throws(DaemonRequestError) -> AgentRecord {
        try await send("PUT", "/api/agents/\(id)", body: Self.json(request))
    }

    /// Starts an agent's first meeting with the owner (item 993): it greets in its role, in `language` (named in English,
    /// "Turkish"), and asks one question; the run of that chat. 409 once it has a chat.
    public func welcome(agent: String, language: String) async throws(DaemonRequestError) -> RunRecord {
        try await send("POST", "/api/agents/\(agent)/welcome", body: Self.json(WelcomeBody(language: language)))
    }

    /// An agent as a file to share (item 315, `GET /api/agents/{id}/export`): the JSON as the daemon wrote it.
    public func exportAgent(_ id: String) async throws(DaemonRequestError) -> Data {
        let path: String = "/api/agents/\(id)/export"
        return try await data(request(method: "GET", path: path, query: [], body: nil), path: path)
    }

    public func agentDeletionReview(_ id: String) async throws(DaemonRequestError) -> BotDeletionReview {
        try await get("/api/agents/\(id)/deletion", query: [])
    }

    /// The reviewed route does not exist on an older Mac: never fall back to its unconditional delete.
    public func deleteAgent(_ id: String, revision: String) async throws(DaemonRequestError) {
        try await sendVoid("POST", "/api/agents/\(id)/deletion", body: Self.json(["revision": revision]))
    }

    /// What the chats say that holds the words of `query` (`GET /api/threads/search`), best first.
    public func searchChats(_ query: String, limit: Int) async throws(DaemonRequestError) -> [ChatHit] {
        try await get("/api/threads/search", query: [URLQueryItem(name: "q", value: query), URLQueryItem(name: "limit", value: String(limit))])
    }

    /// The files of the chats whose name holds the words of `query` (`GET /api/threads/search/files`), newest first:
    /// what the owner attached and what the runs wrote.
    public func searchFiles(_ query: String, limit: Int) async throws(DaemonRequestError) -> [FileHit] {
        try await get("/api/threads/search/files", query: [URLQueryItem(name: "q", value: query), URLQueryItem(name: "limit", value: String(limit))])
    }
}
