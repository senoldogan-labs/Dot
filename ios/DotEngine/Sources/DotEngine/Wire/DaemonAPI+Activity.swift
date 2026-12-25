import Foundation

// The routes the Activity tab reads and writes (item 1826). Each call is made once; the screen that made it shows the
// failure and its Retry (a write is the owner's own tap, said again by tapping again).

private struct AwayMarkBody: Encodable { let until: Double }
private struct EnabledBody: Encodable { let enabled: Bool }
private struct WatcherEditBody: Encodable {
    let revision: String
    let choices: WatcherRequest
}
private struct TodoBody: Encodable {
    let title: String
    let why: String
}

extension DaemonAPI {
    public func activity() async throws(DaemonRequestError) -> ActivityView { try await get("/api/activity", query: []) }

    /// What Dot did on its own since `since` (the daemon keeps it within the last week).
    public func away(since: Double) async throws(DaemonRequestError) -> AwayView {
        try await get("/api/away", query: [URLQueryItem(name: "since", value: String(since))])
    }

    public func awayRead() async throws(DaemonRequestError) -> AwayRead { try await get("/api/away/read", query: []) }

    /// Marks "while you were away" read up to `until`, for every device (never back, never past now).
    public func markAwayRead(until: Double) async throws(DaemonRequestError) -> AwayRead {
        try await send("POST", "/api/away/read", body: Self.json(AwayMarkBody(until: until)))
    }

    public func brief() async throws(DaemonRequestError) -> BriefView { try await get("/api/brief", query: []) }

    public func changeBrief(_ change: BriefChange) async throws(DaemonRequestError) -> BriefView {
        try await send("PUT", "/api/brief", body: Self.json(change))
    }

    /// Switches the brief and nothing else of it: its time, days and lines as this phone last read them would put back
    /// what was changed elsewhere since (item 3662). A brief that has no schedule yet is made from what is shown.
    public func switchBrief(_ brief: BriefView, on: Bool) async throws(DaemonRequestError) -> BriefView {
        guard let schedule = brief.scheduleId else {
            return try await changeBrief(BriefChange(enabled: on, time: brief.time, days: brief.days, lines: brief.lines))
        }
        _ = try await setSchedule(schedule, enabled: on)
        return try await self.brief()
    }

    /// Sets when the brief is written and the owner's lines, and leaves it on or off as the Mac has it now, not as this
    /// phone last read it (item 3857).
    public func retimeBrief(time: String, days: String, lines: [String]) async throws(DaemonRequestError) -> BriefView {
        let now: BriefView = try await brief()
        return try await changeBrief(BriefChange(enabled: now.enabled, time: time, days: days, lines: lines))
    }

    public func checkin() async throws(DaemonRequestError) -> CheckinView { try await get("/api/checkin", query: []) }

    public func changeCheckin(_ change: CheckinChange) async throws(DaemonRequestError) -> CheckinView {
        try await send("PUT", "/api/checkin", body: Self.json(change))
    }

    /// Switches the check-in and nothing else of it, as `switchBrief` does.
    public func switchCheckin(_ checkin: CheckinView, on: Bool) async throws(DaemonRequestError) -> CheckinView {
        guard let schedule = checkin.scheduleId else {
            return try await changeCheckin(CheckinChange(enabled: on, time: checkin.time, days: checkin.days))
        }
        _ = try await setSchedule(schedule, enabled: on)
        return try await self.checkin()
    }

    /// Sets when the check-in is written, as `retimeBrief` does.
    public func retimeCheckin(time: String, days: String) async throws(DaemonRequestError) -> CheckinView {
        let now: CheckinView = try await checkin()
        return try await changeCheckin(CheckinChange(enabled: now.enabled, time: time, days: days))
    }

    /// Starts a run of a schedule now, by hand (`POST /api/schedules/{id}/run`; 409 while one of its runs works, while
    /// the emergency stop holds, or in a daemon without a scheduler).
    public func runScheduleNow(_ id: String) async throws(DaemonRequestError) -> RunRecord {
        try await send("POST", "/api/schedules/\(id)/run", body: nil)
    }

    public func initiative() async throws(DaemonRequestError) -> InitiativeView { try await get("/api/initiative", query: []) }

    public func setInitiative(enabled: Bool) async throws(DaemonRequestError) -> InitiativeView {
        try await send("PUT", "/api/initiative", body: Self.json(EnabledBody(enabled: enabled)))
    }

    /// Puts a thing of the owner's on Dot's list (422 when it is on it, or was done or let go in the last 30 days).
    public func addTodo(title: String) async throws(DaemonRequestError) -> InitiativeView {
        try await send("POST", "/api/initiative/todos", body: Self.json(TodoBody(title: title, why: "")))
    }

    public func dropTodo(_ id: String) async throws(DaemonRequestError) -> InitiativeView {
        try await send("POST", "/api/initiative/todos/\(id)/drop", body: nil)
    }

    public func todoAgain(_ id: String) async throws(DaemonRequestError) -> InitiativeView {
        try await send("POST", "/api/initiative/todos/\(id)/again", body: nil)
    }

    public func watchers() async throws(DaemonRequestError) -> [WatcherView] { try await get("/api/watchers", query: []) }

    /// What the form of a watcher offers: the accounts signed in, the minutes each kind starts with and the limits.
    public func watcherOptions() async throws(DaemonRequestError) -> WatcherOptions { try await get("/api/watchers/options", query: []) }

    /// Makes a watcher from the whole of its choices (422 for what its kind lacks, and past 20 watchers).
    public func createWatcher(_ request: WatcherRequest) async throws(DaemonRequestError) -> WatcherView {
        try await send("POST", "/api/watchers", body: Self.json(request))
    }

    /// Only the switch, independent of the row's possibly stale choices.
    public func setWatcherEnabled(_ id: String, enabled: Bool) async throws(DaemonRequestError) -> WatcherView {
        try await send("PATCH", "/api/watchers/\(id)", body: Self.json(EnabledBody(enabled: enabled)))
    }

    /// The Mac compares the opened form's choices before replacing any of them.
    public func changeWatcher(_ id: String, revision: String, choices: WatcherRequest) async throws(DaemonRequestError) -> WatcherView {
        try await send("PATCH", "/api/watchers/\(id)", body: Self.json(WatcherEditBody(revision: revision, choices: choices)))
    }

    /// Deletes a watcher; answers what was deleted. The chats of the runs it started stay.
    public func deleteWatcher(_ id: String) async throws(DaemonRequestError) -> WatcherView {
        try await send("DELETE", "/api/watchers/\(id)", body: nil)
    }

    /// The drafts that wait for the owner, newest first (item 1825).
    public func waitingDrafts(limit: Int) async throws(DaemonRequestError) -> [DraftView] {
        try await get("/api/drafts", query: [URLQueryItem(name: "limit", value: String(limit))])
    }

    public func draft(_ id: String) async throws(DaemonRequestError) -> DraftView { try await get("/api/drafts/\(id)", query: []) }

    /// Hands the draft to Mail or Messages with `words`: `sent`, or `failed` with what the application said (409 when it
    /// no longer waits, 422 when the words cannot go out).
    public func sendDraft(_ id: String, words: DraftWords) async throws(DaemonRequestError) -> DraftView {
        try await send("POST", "/api/drafts/\(id)/send", body: Self.json(words))
    }

    public func discardDraft(_ id: String) async throws(DaemonRequestError) -> DraftView {
        try await send("POST", "/api/drafts/\(id)/discard", body: nil)
    }

    /// The run of `id`, for the chat it is in.
    public func runHead(_ id: String) async throws(DaemonRequestError) -> RunHead { try await get("/api/runs/\(id)", query: []) }
}
