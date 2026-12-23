import Foundation

// The routes of items 2211-2214 (`routes_data.py`, `routes_system.py`, `routes_about.py`).

private struct OwnerLinesBody: Encodable { let lines: [String] }

extension DaemonAPI {
    public func ownerSection() async throws(DaemonRequestError) -> OwnerSection { try await get("/api/memories/owner", query: []) }

    /// `PUT /api/memories/owner`: the owner's own lines, all of them; Dot's lines stay as they are.
    public func setOwnerLines(_ lines: [String]) async throws(DaemonRequestError) -> OwnerSection {
        try await send("PUT", "/api/memories/owner", body: Self.json(OwnerLinesBody(lines: lines)))
    }

    public func skillsElsewhere() async throws(DaemonRequestError) -> FoundElsewhere { try await get("/api/skills/elsewhere", query: []) }

    /// `PUT /api/skills/elsewhere` for a skill: copied into Dot's skills folder, or taken back.
    public func setSkillElsewhere(agent: String, name: String, added: Bool) async throws(DaemonRequestError) -> FoundElsewhere {
        try await send("PUT", "/api/skills/elsewhere", body: Self.json(ElsewhereChange(kind: "skill", agent: agent, name: name, added: added)))
    }

    /// `PUT /api/skills/elsewhere` taking back a server the owner added on the Mac (adding one is refused to a phone).
    public func removeServerElsewhere(agent: String, name: String) async throws(DaemonRequestError) -> FoundElsewhere {
        try await send("PUT", "/api/skills/elsewhere", body: Self.json(ElsewhereChange(kind: "server", agent: agent, name: name, added: false)))
    }

    /// The skills Dot and its bots learned from their own work (item 3858). Each write answers the list after it.
    public func learnedSkills() async throws(DaemonRequestError) -> LearnedSkills { try await get("/api/skills/learned", query: []) }

    /// Offers a bot's learned skill to every bot, or to its own alone again.
    public func shareLearnedSkill(_ name: String, shared: Bool) async throws(DaemonRequestError) -> LearnedSkills {
        try await send("PUT", "/api/skills/learned/\(name)", body: Self.json(LearnedSkillShare(shared: shared)))
    }

    public func wakeLearnedSkill(_ name: String) async throws(DaemonRequestError) -> LearnedSkills {
        try await send("POST", "/api/skills/learned/\(name)/wake", body: nil)
    }

    public func deleteLearnedSkill(_ name: String) async throws(DaemonRequestError) -> LearnedSkills {
        try await send("DELETE", "/api/skills/learned/\(name)", body: nil)
    }

    /// Deletes a skill out of use; one in use under the same name stays (item 3929).
    public func deleteRetiredSkill(_ name: String) async throws(DaemonRequestError) -> LearnedSkills {
        try await send("DELETE", "/api/skills/learned/\(name)/retired", body: nil)
    }

    /// `GET /api/diagnostics/speed`: `window` is `24h` or `7d`.
    public func speed(window: String) async throws(DaemonRequestError) -> SpeedTable {
        try await get("/api/diagnostics/speed", query: [URLQueryItem(name: "window", value: window)])
    }

    /// `GET /api/diagnostics/daily` (item 2305): the daily numbers of the last `days` days, today's read now.
    public func daily(days: Int) async throws(DaemonRequestError) -> DailyView {
        try await get("/api/diagnostics/daily", query: [URLQueryItem(name: "days", value: String(days))])
    }

    public func licences() async throws(DaemonRequestError) -> LicencesView { try await get("/api/licences", query: []) }
}
