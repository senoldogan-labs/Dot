import Foundation

// The safety switches (item 2205), as the web's `rules.js` and `keys.js` call them (`routes_system.py`).

private struct SandboxBody: Encodable { let sandbox: Bool }

private struct JudgeBody: Encodable { let provider: String }

extension DaemonAPI {
    public func sandbox() async throws(DaemonRequestError) -> SandboxView { try await get("/api/shell/sandbox", query: []) }

    /// `PUT /api/shell/sandbox` on, from the next process on; off is refused to a phone's key (403, `context.phone`).
    public func switchSandboxOn() async throws(DaemonRequestError) -> SandboxView {
        try await send("PUT", "/api/shell/sandbox", body: Self.json(SandboxBody(sandbox: true)))
    }

    public func judge() async throws(DaemonRequestError) -> JudgeView { try await get("/api/judge", query: []) }

    /// `PUT /api/judge` on (Gemini), from the next judgment on; refused while its key is not set.
    public func switchJudgeOn() async throws(DaemonRequestError) -> JudgeView {
        try await send("PUT", "/api/judge", body: Self.json(JudgeBody(provider: "gemini")))
    }

    /// `PUT /api/judge` off (`none`), from the next judgment on: the owner's decision (item 3191) lets a phone's key
    /// switch the extra checker off as well as on; the sandbox's off stays refused.
    public func switchJudgeOff() async throws(DaemonRequestError) -> JudgeView {
        try await send("PUT", "/api/judge", body: Self.json(JudgeBody(provider: "none")))
    }
}
