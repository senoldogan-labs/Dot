import Foundation

// The safety switches of the Mac's Settings › Rules and Settings › AI services on the phone (item 2205): the macOS
// sandbox of Dot's commands (`[shell] sandbox`, item 262) and the extra checker (`[judge] provider`, item 255). A phone's
// key may switch either on; switching the sandbox off is refused to it (403 with `context.phone`, item 678), so the app
// offers that off on the Mac only, while the extra checker goes off from the phone too (the owner's decision, item 3191).

/// `GET/PUT /api/shell/sandbox`: whether the processes of a run outside yolo start in the macOS sandbox.
public struct SandboxView: Codable, Sendable, Hashable {
    public let sandbox: Bool

    public init(sandbox: Bool) { self.sandbox = sandbox }
}

/// `GET/PUT /api/judge`: whether the extra checker answers through Gemini (`gemini`) or answers nothing (`none`),
/// and whether its service's key (`keyName`) is set; switching it on without the key is refused.
public struct JudgeView: Codable, Sendable, Hashable {
    public let provider: String
    public let keyName: String
    public let keySet: Bool

    public var on: Bool { provider != "none" }

    enum CodingKeys: String, CodingKey {
        case provider
        case keyName = "key_name"
        case keySet = "key_set"
    }

    public init(provider: String, keyName: String, keySet: Bool) {
        self.provider = provider
        self.keyName = keyName
        self.keySet = keySet
    }
}

/// `GET/PUT /api/desktop-app` (item 2207): whether Dot.app opens when the owner logs in to the Mac, and the language of
/// its own words (`en` or `tr`).
public struct DesktopAppView: Codable, Sendable, Hashable {
    public let startAtLogin: Bool
    public let language: String

    enum CodingKeys: String, CodingKey {
        case startAtLogin = "start_at_login"
        case language
    }

    public init(startAtLogin: Bool, language: String) {
        self.startAtLogin = startAtLogin
        self.language = language
    }
}
