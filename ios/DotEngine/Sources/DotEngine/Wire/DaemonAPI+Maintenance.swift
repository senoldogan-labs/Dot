import Foundation

// The routes of Settings › System › Maintenance (item 1790).

private struct ResumeBody: Encodable { let resume: String }

extension DaemonAPI {
    /// The provider programs on the Mac and their versions; a daemon from before item 1790 answers 404.
    public func programs() async throws(DaemonRequestError) -> ProgramsView { try await get("/api/diagnostics/programs", query: []) }

    /// Where each program Dot updates and each package it pins stands at the last check (item 3406); a daemon from
    /// before it answers 404. The one update-freshness read (item 3495).
    public func updates() async throws(DaemonRequestError) -> UpdatesView { try await get("/api/updates", query: []) }

    /// Whether the daemon's next start resumes on its own the runs it cut off (`safe`) or leaves them to the owner
    /// (`off`): `[agent] resume`.
    public func setResume(_ resume: String) async throws(DaemonRequestError) -> ResumeConfig {
        try await send("PUT", "/api/agent/resume", body: Self.json(ResumeBody(resume: resume)))
    }
}
