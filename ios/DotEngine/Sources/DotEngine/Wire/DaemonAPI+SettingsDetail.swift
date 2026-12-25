import Foundation

// The routes of the Settings pages made native in items 1771-1774, the same the web's tabs call, within what a phone
// is for (PLAN §26). A phone's key is refused only where the daemon says so (`PhoneRefused`, 403): the page says it
// with the Mac's place.

/// The body of `POST /api/memories/{id}/vouch` (item 2297).
private struct VouchBody: Encodable {
    let updatedAt: Double

    enum CodingKeys: String, CodingKey { case updatedAt = "updated_at" }
}

/// What a schedule's History shows: the schedule and its last runs, newest first.
public struct ScheduleHistory: Sendable, Hashable {
    public let schedule: ScheduleView
    public let firings: [ScheduleFiring]
}

extension DaemonAPI {
    // MARK: Scheduled tasks (item 1771)

    /// `DELETE /api/schedules/{id}`: the schedule as it was.
    public func deleteSchedule(_ id: String) async throws(DaemonRequestError) -> ScheduleView {
        try await send("DELETE", "/api/schedules/\(id)", body: nil)
    }

    /// `POST /api/schedules/{id}/run`: a run of it now, besides its rhythm.
    public func runSchedule(_ id: String) async throws(DaemonRequestError) -> RunRecord {
        try await send("POST", "/api/schedules/\(id)/run", body: nil)
    }

    /// `POST /api/schedules`: a new schedule, switched on.
    public func createSchedule(_ schedule: ScheduleCreate) async throws(DaemonRequestError) -> ScheduleView {
        try await send("POST", "/api/schedules", body: Self.json(schedule))
    }

    /// `GET /api/schedules/{id}/firings`: its last runs, newest first (the daemon keeps at most 50 in a page).
    public func scheduleFirings(_ id: String, limit: Int) async throws(DaemonRequestError) -> [ScheduleFiring] {
        try await get("/api/schedules/\(id)/firings", query: [URLQueryItem(name: "limit", value: String(limit))])
    }

    /// A schedule's History (item 4202): the schedule as the Mac holds it now, whose last status and notes the page says,
    /// with its last runs. Read together, so a pull after a failed or skipped time does not leave the old words standing.
    public func scheduleHistory(_ id: String, limit: Int) async throws(DaemonRequestError) -> ScheduleHistory {
        let schedule: ScheduleView = try await get("/api/schedules/\(id)", query: [])
        return ScheduleHistory(schedule: schedule, firings: try await scheduleFirings(id, limit: limit))
    }

    // MARK: Rules (item 1772)

    public func freeMode() async throws(DaemonRequestError) -> FreeModeView { try await get("/api/policy/free", query: []) }

    /// `PUT /api/policy/free` off: one request, with no confirmation (it narrows).
    public func switchFreeModeOff() async throws(DaemonRequestError) -> FreeModeView {
        try await send("PUT", "/api/policy/free", body: Self.json(FreeModeSwitch(free: false, confirmed: false)))
    }

    /// `PUT /api/policy/free` on, after the owner confirmed it on this phone with Face ID or the passcode (item 2125); the
    /// Mac shows a notification first.
    public func switchFreeModeOnConfirmed() async throws(DaemonRequestError) -> FreeModeView {
        try await send("PUT", "/api/policy/free", body: Self.json(FreeModeSwitch(free: true, confirmed: true)))
    }

    /// `GET /api/recon/runs-add-scopes` (item 2219).
    public func runsAddScopes() async throws(DaemonRequestError) -> RunsAddScopesView { try await get("/api/recon/runs-add-scopes", query: []) }

    /// `PUT /api/recon/runs-add-scopes` (item 2219): the owner's own switch, which a phone switches both ways.
    public func switchRunsAddScopes(_ on: Bool) async throws(DaemonRequestError) -> RunsAddScopesView {
        try await send("PUT", "/api/recon/runs-add-scopes", body: Self.json(RunsAddScopesView(on: on)))
    }

    /// `POST /api/recon/scopes/remove-hosts` (item 2215): takes the hosts a run added back out of the program's scope.
    public func removeScopeHosts(program: String, hosts: [String]) async throws(DaemonRequestError) -> ScopeHostsRemoved {
        try await send("POST", "/api/recon/scopes/remove-hosts", body: Self.json(ScopeHostsRemoval(program: program, hosts: hosts)))
    }

    // MARK: Memory (item 1773)

    public func memories(limit: Int, offset: Int, order: MemoryOrder) async throws(DaemonRequestError) -> MemoryList {
        try await get(
            "/api/memories",
            query: [URLQueryItem(name: "limit", value: String(limit)), URLQueryItem(name: "offset", value: String(offset)), URLQueryItem(name: "order", value: order.rawValue)])
    }

    public func editMemory(_ id: String, note: MemoryWrite, updatedAt: Double? = nil) async throws(DaemonRequestError) -> MemoryNote {
        try await changeMemory("PATCH", id, updatedAt: updatedAt, body: Self.json(note))
    }

    /// `GET /api/memories/about-you` (item 2297): the notes about the owner and how many wait for a look.
    public func aboutYou() async throws(DaemonRequestError) -> AboutYouNotes { try await get("/api/memories/about-you", query: []) }

    /// `POST /api/memories/{id}/vouch` (item 2297): the owner says the note is right as it was shown (`updatedAt`, when
    /// it last changed then), as saving it unchanged does; a note changed since is a conflict.
    public func vouchMemory(_ id: String, updatedAt: Double) async throws(DaemonRequestError) -> MemoryNote {
        try await send("POST", "/api/memories/\(id)/vouch", body: Self.json(VouchBody(updatedAt: updatedAt)))
    }

    /// `DELETE /api/memories/{id}`: the note goes to the trash, which the Mac's Memory page empties or restores.
    public func forgetMemory(_ id: String, updatedAt: Double? = nil) async throws(DaemonRequestError) -> MemoryNote {
        try await changeMemory("DELETE", id, updatedAt: updatedAt, body: nil)
    }

    private func changeMemory(_ method: String, _ id: String, updatedAt: Double?, body: Data?) async throws(DaemonRequestError) -> MemoryNote {
        let path = "/api/memories/\(id)"
        let query = updatedAt.map { [URLQueryItem(name: "updated_at", value: String($0))] } ?? []
        return try decode(try await data(request(method: method, path: path, query: query, body: body), path: path), path: path)
    }

    /// `POST /api/memories`: a note the owner writes, whose words they vouch for.
    public func addMemory(_ note: MemoryWrite) async throws(DaemonRequestError) -> SavedNote {
        try await send("POST", "/api/memories", body: Self.json(note))
    }

    /// `PUT /api/memories/{id}/pin`: pins a note (it never rests) or takes the pin off.
    public func pinMemory(_ id: String, pinned: Bool) async throws(DaemonRequestError) -> MemoryNote {
        try await send("PUT", "/api/memories/\(id)/pin", body: Self.json(NotePinBody(pinned: pinned)))
    }

    /// `GET /api/memories/trash`: the notes the owner forgot, the newest first.
    public func memoryTrash() async throws(DaemonRequestError) -> MemoryTrash { try await get("/api/memories/trash", query: []) }

    /// `POST /api/memories/trash/{id}/restore`: brings a forgotten note back, awake.
    public func restoreMemory(_ id: String) async throws(DaemonRequestError) -> MemoryNote {
        try await send("POST", "/api/memories/trash/\(id)/restore", body: nil)
    }

    /// `GET /api/memories/embeddings` (item 3398): `[memory] embed_enabled` and whether a restart is needed.
    public func memoryEmbeddings() async throws(DaemonRequestError) -> MemoryEmbeddingsView {
        try await get("/api/memories/embeddings", query: [])
    }

    /// `PUT /api/memories/embeddings` (item 3398): switches `[memory] embed_enabled` in `config.toml`; takes effect on restart.
    public func setMemoryEmbeddings(_ on: Bool) async throws(DaemonRequestError) -> MemoryEmbeddingsView {
        try await send("PUT", "/api/memories/embeddings", body: Self.json(MemoryEmbeddingsBody(embedEnabled: on)))
    }

    // MARK: Agents (item 1774)

    public func agent(_ id: String) async throws(DaemonRequestError) -> AgentDetailView { try await get("/api/agents/\(id)", query: []) }
}

/// The body of `PUT /api/memories/{id}/pin`.
private struct NotePinBody: Encodable { let pinned: Bool }

/// The body of `PUT /api/memories/embeddings` (item 3398).
private struct MemoryEmbeddingsBody: Encodable {
    let embedEnabled: Bool

    enum CodingKeys: String, CodingKey { case embedEnabled = "embed_enabled" }
}
