import Foundation

public struct InstalledPlugins: Decodable, Sendable {
    public let plugins: [GalleryPlugin]
    public let others: [OtherPlugin]
}

public struct GalleryPlugin: Decodable, Identifiable, Sendable {
    public let id: String
    public let name: String
    public let does: String
    private let repository: String?
    private let commit: String?
    public let state: State
    public let revertible: Bool

    public enum State: String, Decodable, Sendable {
        case available, installed, outdated, updated, taken
    }

    /// A legacy row still reads, but cannot invite an install without identifying the pinned source.
    public var installSource: String? {
        guard state == .available, let repository, !repository.isEmpty, let commit, !commit.isEmpty else { return nil }
        // The short commit, as git shows it: the full pin is the Mac's, and the owner reads the repository and a revision.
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
