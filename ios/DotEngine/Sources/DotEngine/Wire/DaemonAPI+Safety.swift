import Foundation

// The safety switches (item 2205) and Dot.app's own settings (item 2207), as the web's `rules.js`, `keys.js` and
// `system.js` call them (`routes_system.py`, `routes_desktop_app.py`).

private struct SandboxBody: Encodable { let sandbox: Bool }

private struct JudgeBody: Encodable { let provider: String }

private struct StartAtLoginBody: Encodable {
    let startAtLogin: Bool

    enum CodingKeys: String, CodingKey { case startAtLogin = "start_at_login" }
}

private struct LanguageBody: Encodable { let language: String }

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

    public func desktopApp() async throws(DaemonRequestError) -> DesktopAppView { try await get("/api/desktop-app", query: []) }

    /// `PUT /api/desktop-app`: whether Dot.app opens at login; the shell writes or removes its login item within a second.
    public func setDesktopAppStartAtLogin(_ start: Bool) async throws(DaemonRequestError) -> DesktopAppView {
        try await send("PUT", "/api/desktop-app", body: Self.json(StartAtLoginBody(startAtLogin: start)))
    }

    /// `PUT /api/desktop-app`: the language of Dot.app's own words (`en` or `tr`).
    public func setDesktopAppLanguage(_ language: String) async throws(DaemonRequestError) -> DesktopAppView {
        try await send("PUT", "/api/desktop-app", body: Self.json(LanguageBody(language: language)))
    }
}
