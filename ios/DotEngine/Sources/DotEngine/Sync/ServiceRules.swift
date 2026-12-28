import Foundation

// The services Dot knows by their address (the owner's look of 2026-11-28): a step
// on one of their pages is asked as "Allow Dot to post on X?" under the service's mark, and a link an agent wrote to an
// account's page shows inline as the service's mark and the account's handle. Only the services whose logo the app
// carries (PluginLogos) are known; a service is read from the address alone, never guessed from words.

/// A service Dot knows by its address.
public enum KnownService: String, Sendable, Equatable, Hashable, CaseIterable {
    case x
    case github
    case linkedin
    case instagram

    /// The service's own name, the same in every language.
    public var name: String {
        switch self {
        case .x: "X"
        case .github: "GitHub"
        case .linkedin: "LinkedIn"
        case .instagram: "Instagram"
        }
    }

    /// The logo's image in the app's catalog (`plugin-` and the web's file name, `sync_plugin_logos.py`).
    public var logoAsset: String {
        switch self {
        case .x: "plugin-x"
        case .github: "plugin-github-icon"
        case .linkedin: "plugin-linkedin-icon"
        case .instagram: "plugin-instagram-icon"
        }
    }

    var domains: [String] {
        switch self {
        case .x: ["x.com", "twitter.com"]
        case .github: ["github.com"]
        case .linkedin: ["linkedin.com"]
        case .instagram: ["instagram.com"]
        }
    }

    /// Whether `handle` is one the service allows.
    func allows(_ handle: String) -> Bool {
        let pattern: String =
            switch self {
            case .x: "^[A-Za-z0-9_]{1,15}$"
            case .github: "^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$"
            case .linkedin: "^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$"
            case .instagram: "^[A-Za-z0-9._]{1,30}$"
            }
        return handle.range(of: pattern, options: .regularExpression) != nil
    }

    /// The first parts of a path that are the service's own pages, not an account.
    var reserved: Set<String> {
        switch self {
        case .x:
            ["home", "explore", "search", "i", "settings", "messages", "notifications", "compose", "intent", "share", "hashtag", "login", "logout", "signup", "tos", "privacy", "jobs", "lists"]
        case .github:
            [
                "about", "apps", "codespaces", "collections", "customer-stories", "enterprise", "explore", "features", "issues", "login", "logout", "marketplace", "new",
                "notifications", "orgs", "organizations", "pricing", "pulls", "search", "security", "settings", "signup", "site", "sponsors", "team", "topics", "trending",
            ]
        case .linkedin: []
        case .instagram: ["about", "accounts", "developer", "direct", "explore", "legal", "p", "reel", "reels", "stories", "tv"]
        }
    }
}

/// An account's page on a known service.
public struct ServiceProfile: Sendable, Equatable {
    public let service: KnownService
    public let handle: String
}

/// What a step on a service does, by the policy's flags of it.
public enum ServiceAction: Sendable, Equatable {
    case post
    case message
    case act
}

/// The service whose site `host` is (a known domain or a part of one), or nil (pure).
public func knownService(host: String) -> KnownService? {
    var bare: String = host.lowercased()
    if bare.hasSuffix(".") { bare.removeLast() }
    return KnownService.allCases.first { service in service.domains.contains { bare == $0 || bare.hasSuffix("." + $0) } }
}

/// The web address `text` is, nil for anything but an `http(s)` address with a host (pure).
private func webAddress(_ text: String) -> URL? {
    let trimmed: String = text.trimmingCharacters(in: .whitespacesAndNewlines)
    guard let url: URL = URL(string: trimmed), let scheme: String = url.scheme?.lowercased(), scheme == "http" || scheme == "https",
        let host: String = url.host(percentEncoded: false), !host.isEmpty
    else { return nil }
    return url
}

/// What a site is called where the owner gives or takes back Dot's free hand on it (item 4371): a known service's name for
/// its own address, and the address itself for any other, a part of a service's site among them, which is another site (pure).
public func siteName(_ site: String) -> String {
    KnownService.allCases.first { $0.domains.contains(site) }?.name ?? site
}

/// The service of the page `address` is on, or nil when it is no web address or no known service's (pure).
public func knownService(address: String) -> KnownService? {
    guard let url: URL = webAddress(address), let host: String = url.host(percentEncoded: false) else { return nil }
    return knownService(host: host)
}

/// The account `url` is the page of: `x.com/<handle>`, `github.com/<user>`, `linkedin.com/in/<name>` or
/// `/company/<name>`, `instagram.com/<user>`, a slash at its end allowed; nil for any other page (pure).
public func serviceProfile(_ url: URL) -> ServiceProfile? {
    guard let checked: URL = webAddress(url.absoluteString), let host: String = checked.host(percentEncoded: false),
        let service: KnownService = knownService(host: host)
    else { return nil }
    let parts: [String] = checked.pathComponents.filter { $0 != "/" }
    let handle: String?
    switch service {
    case .linkedin: handle = parts.count == 2 && (parts[0] == "in" || parts[0] == "company") ? parts[1] : nil
    default: handle = parts.count == 1 ? parts[0] : nil
    }
    guard let handle, service.allows(handle), !service.reserved.contains(handle.lowercased()) else { return nil }
    return ServiceProfile(service: service, handle: handle)
}

/// What a step on a service does, by the policy's `flags` (pure).
public func serviceAction(_ flags: [String]) -> ServiceAction {
    if flags.contains("public_post") { return .post }
    if flags.contains("message_send") || flags.contains("external_send") { return .message }
    return .act
}

/// The asks "Allow all" answers with the one shown (`shown`): the answerable approvals of its run among `entries`, in
/// their order, each one the owner could also allow always in the chat (`rememberable`: never money, a credential, a
/// password manager's fill, Dot's own files, a step of Dot's own initiative or a kept one). Empty when fewer than two,
/// or when the one shown is not one of them: each of those is answered alone (pure, the web's `allowAllGroup`).
public func allowAllGroup(shown: DockEntry, entries: [DockEntry]) -> [Ask] {
    let eligible: (DockEntry) -> Bool = { $0.phase.answerable && $0.ask.kind == .approval && $0.ask.rememberable }
    guard eligible(shown) else { return [] }
    let group: [Ask] = entries.filter { eligible($0) && $0.ask.runId == shown.ask.runId }.map(\.ask)
    return group.count >= 2 && group.contains(where: { $0.id == shown.id }) ? group : []
}
