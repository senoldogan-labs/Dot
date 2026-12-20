import Foundation

public struct InstalledPlugins: Decodable, Sendable {
    public let plugins: [GalleryPlugin]
    public let others: [OtherPlugin]
}

public struct GalleryPlugin: Decodable, Identifiable, Sendable {
    public let id: String
    public let name: String
    public let does: String
    /// The fields below arrived with the gallery's wider read (item 3614). An older daemon leaves them out, so each
    /// is optional and its reader falls back to the gallery without it.
    public let publisher: String?
    public let official: Bool?
    public let category: String?
    public let skills: [String]?
    public let licence: String?
    public let featured: Bool?
    public let stars: Int?
    public let added: String?
    public let logo: String?
    public let homepage: String?
    public let installedCommit: String?
    public let scouted: Bool?
    public let repository: String?
    public let commit: String?
    public let state: State
    public let revertible: Bool

    enum CodingKeys: String, CodingKey {
        case id, name, does, publisher, official, category, skills, licence, featured, stars, added, logo
        case homepage, repository, commit, state, revertible, scouted
        case installedCommit = "installed_commit"
    }

    public enum State: String, Decodable, Sendable {
        case available, installed, outdated, updated, taken
    }

    /// The full pin an install would fetch, the repository and its whole commit: what a confirmation is checked
    /// against. A legacy row still reads, but cannot invite an install without identifying the pinned source.
    public var pinnedSource: String? {
        guard state == .available, let repository, !repository.isEmpty, let commit, !commit.isEmpty else { return nil }
        return "\(repository) @ \(commit)"
    }

    /// The pin as the owner reads it: the commit short, as git shows it. Display only; compare `pinnedSource`.
    public var installSource: String? {
        guard pinnedSource != nil, let repository, let commit else { return nil }
        return "\(repository) @ \(commit.prefix(7))"
    }

    public var installed: Bool {
        switch state {
        case .installed, .outdated, .updated: true
        case .available, .taken: false
        }
    }
}

public struct OtherPlugin: Decodable, Identifiable, Sendable {
    public let name: String
    public let description: String?
    public let servers: Int
    public let own: Bool

    public var id: String { name }
}

extension DaemonAPI {
    public func installedPlugins() async throws(DaemonRequestError) -> InstalledPlugins {
        try await get("/api/plugin-gallery", query: [])
    }

    public func installGalleryPlugin(_ id: String) async throws(DaemonRequestError) -> InstalledPlugins {
        try await send("POST", "/api/plugin-gallery/\(id)", body: nil)
    }

    public func revertInstalledPlugin(_ id: String) async throws(DaemonRequestError) -> InstalledPlugins {
        try await send("POST", "/api/plugin-gallery/\(id)/revert", body: nil)
    }

    public func removeInstalledPlugin(_ id: String) async throws(DaemonRequestError) {
        try await sendVoid("DELETE", "/api/installed-plugins/\(id)", body: nil)
    }
}
