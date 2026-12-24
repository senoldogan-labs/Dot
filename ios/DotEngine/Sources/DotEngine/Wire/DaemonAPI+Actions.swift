import Foundation

// The routes of a chat's message actions and of the run inspector's depth (package W4), each the one the web app calls
// for the same thing (`views/run.js`, `drafts.js`, `recap.js`, `cost.js`, `runchanges.js`,
// `background.js`). A call is made once; the screen that made it says the failure and offers the tap again.

private struct RewindBody: Encodable { let files: RewindFiles }
/// The model the owner picked for a run that ended: `restart` and `resume(run:on:)` send it.
private struct PickedModelBody: Encodable { let model: String }
private struct RecapBody: Encodable { let force: Bool }
private struct UndoBody: Encodable { let path: String }
private struct BranchBody: Encodable {
    let runId: String
    let key: String

    enum CodingKeys: String, CodingKey {
        case key
        case runId = "run_id"
    }
}

extension DaemonAPI {
    /// Edit from here (item 282): the chat goes back to before the run's message; `revert` takes back the files the
    /// runs taken out changed. The message's words and files come back for the composer.
    public func rewind(run: String, files: RewindFiles) async throws(DaemonRequestError) -> RewindView {
        try await send("POST", "/api/runs/\(run)/rewind", body: Self.json(RewindBody(files: files)))
    }

    /// What the rewind to before `run`'s message answered (item 3073, the web's receipt read): for an edit or retry
    /// whose answer never arrived, which cannot ask again (the chat was rewound already) and must still give the
    /// owner the message back. `nil` only when the daemon says the chat was not rewound to before this message;
    /// any other 404 (no such run, a daemon from before the receipt) and every other failure throw, so that an
    /// unknown outcome is never read as one that did not land. Nothing is rewound by asking.
    public func rewindReceipt(run: String) async throws(DaemonRequestError) -> RewindView? {
        let path: String = "/api/runs/\(run)/rewind"
        do throws(DaemonRequestError) {
            let receipt: RewindView = try await get(path, query: [])
            return receipt
        } catch {
            if case .status(let route, 404, _) = error, route == path,
                error.detail == "the chat was not rewound to before this message" { return nil }
            throw error
        }
    }

    /// A new run with the given words and choices (`POST /api/runs`): Retry's message sent again after its rewind.
    public func startRun(_ run: RetryRun) async throws(DaemonRequestError) -> RunRecord {
        try await send("POST", "/api/runs", body: Self.json(run))
    }

    /// Continue a run that was cut off, blocked or failed (`POST /api/runs/{id}/resume`): a new run goes on from where
    /// it stopped. 409 when it can no longer be resumed.
    public func resume(run: String) async throws(DaemonRequestError) -> RunRecord {
        try await send("POST", "/api/runs/\(run)/resume", body: nil)
    }

    /// Keep a run that the plan's limit ended from going on by itself after the reset
    /// (`POST /api/runs/{id}/auto-resume/cancel`, item 4066): it waits for the owner.
    public func cancelAutoResume(run: String) async throws(DaemonRequestError) -> RunDetail {
        try await send("POST", "/api/runs/\(run)/auto-resume/cancel", body: nil)
    }

    /// `resume(run:)` on the `model` the owner picked (item 4048); the chat's own model stays as it is.
    public func resume(run: String, on model: String) async throws(DaemonRequestError) -> RunRecord {
        try await send("POST", "/api/runs/\(run)/resume", body: Self.json(PickedModelBody(model: model)))
    }

    /// Starts the task of a run whose model declined it again, on another `model` (`POST /api/runs/{id}/restart`), as the
    /// old run was set. 422 for a run that ended any other way, or for the model that declined it.
    public func restart(run: String, model: String) async throws(DaemonRequestError) -> RunRecord {
        try await send("POST", "/api/runs/\(run)/restart", body: Self.json(PickedModelBody(model: model)))
    }

    public func recap(run: String) async throws(DaemonRequestError) -> RecapView { try await get("/api/runs/\(run)/recap", query: []) }

    /// Writes a recap now (`force`), or when one is due; one being written is waited for.
    public func writeRecap(run: String, force: Bool) async throws(DaemonRequestError) -> RecapView {
        try await send("POST", "/api/runs/\(run)/recap", body: Self.json(RecapBody(force: force)))
    }

    public func costs(run: String) async throws(DaemonRequestError) -> RunCosts { try await get("/api/runs/\(run)/stats", query: []) }

    /// Takes back the runs' change to one file that is as they left it; the inspector's view afresh.
    public func undo(run: String, path: String) async throws(DaemonRequestError) -> RunActions {
        try await send("POST", "/api/runs/\(run)/undo", body: Self.json(UndoBody(path: path)))
    }

    /// New chat from here (item 2864): a chat of its own, with the same bot, that holds this chat up to and including the
    /// answer of `run`. `key` makes the call safe to repeat: the same key for the same answer is the one chat. 404 for no
    /// such chat or answer, 409 for an answer still being written, 422 for a task of a chat or an answer that did not finish.
    public func branch(thread: String, run: String, key: String) async throws(DaemonRequestError) -> BranchedChat {
        try await send("POST", "/api/threads/\(thread)/branch", body: Self.json(BranchBody(runId: run, key: key)))
    }

    /// The chat's terminal sessions (item 229).
    public func terminals(thread: String) async throws(DaemonRequestError) -> [TerminalView] {
        try await get("/api/threads/\(thread)/terminals", query: [])
    }

    /// Ends the program of one of the chat's terminal sessions and everything it started.
    public func closeTerminal(thread: String, session: String) async throws(DaemonRequestError) {
        try await sendVoid("DELETE", "/api/threads/\(thread)/terminals/\(session)", body: nil)
    }
}
