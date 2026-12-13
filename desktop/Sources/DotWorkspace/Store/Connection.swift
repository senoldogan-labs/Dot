import DotEngine
import Foundation

/// Only the shell chooses the address. It has already checked the local service, and
/// DotEngine independently checks the proof before its own requests.
struct Connection: Sendable, Equatable {
    let host: DaemonHost
    let home: URL

    enum Issue: LocalizedError {
        case invalidOrigin
        case emptyKey

        var errorDescription: String? {
            switch self {
            case .invalidOrigin: "Dot needs a local service address. Check the server section in config.toml."
            case .emptyKey: "Dot's local key file is empty. Restart the Dot service."
            }
        }
    }

    init(origin: String, home: URL) throws {
        guard let parts = URLComponents(string: origin), parts.scheme == "http",
              let name = parts.host, ["127.0.0.1", "localhost", "::1", "[::1]"].contains(name),
              let port = parts.port, (1...65535).contains(port),
              parts.user == nil, parts.password == nil, parts.path.isEmpty, parts.query == nil,
              parts.fragment == nil, let url = parts.url
        else { throw Issue.invalidOrigin }
        self.host = DaemonHost(name: "\(name):\(port)", origin: url)
        self.home = home
    }

    @concurrent func engine() async throws -> Engine {
        let key = try String(contentsOf: home.appending(path: "api-token"), encoding: .utf8)
            .trimmingCharacters(in: .whitespacesAndNewlines)
        guard !key.isEmpty else { throw Issue.emptyKey }
        let api = DaemonAPI(host: host, key: key, session: DaemonAPI.makeSession(), streamSession: DaemonAPI.makeStreamSession())
        // Loopback stays reachable even when the Mac has no network interface up.
        let local = LinkWatcher(initial: LinkState(online: true, interface: "loopback"))
        let folder = home.appending(path: "mac-workspace", directoryHint: .isDirectory)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true,
                                                attributes: [.posixPermissions: 0o700])
        return Engine(api: api, folder: folder, link: local, clock: SystemClock(), jitter: { .random(in: 0...1) })
    }
}
