import CryptoKit
import Foundation

/// Evidence on disk, not a change to the list of items: an empty queue can still have a recovery notice.
public struct OutboxReadNotice: Equatable, Sendable {
    private let incidents: Set<String>
    private static let archive = "outbox.unreadable"
    private static let seen = "outbox-recovery-seen.json"

    struct Blocked: Error, CustomStringConvertible {
        let incident: String
        let description: String

        init(_ data: Data, _ reason: String) {
            incident = "blocked:" + Data(SHA256.hash(data: data)).base64EncodedString()
            description = reason
        }
    }

    /// The original filename is kept for the first archive. A move never replaces another file, even if another
    /// reader won the name after our check; a failed move leaves the queue fenced for another attempt.
    static func archive(_ file: URL, bytes: Data) throws {
        let fs = FileManager.default
        let directory = file.deletingLastPathComponent()
        var name = archive + ".json"
        do {
            while true {
                do { try fs.moveItem(at: file, to: directory.appending(path: name)); return }
                catch let error as CocoaError where error.code == .fileWriteFileExists {
                    name = archive + "." + UUID().uuidString + ".json"
                }
            }
        } catch {
            throw Blocked(bytes, "Could not keep the unreadable outbox: " + error.localizedDescription)
        }
    }

    /// Removes the files kept aside and the record of the notices seen (item 3739): their words are of a Dot that is gone.
    static func erase(in directory: URL) {
        let names: [String] = (try? FileManager.default.contentsOfDirectory(atPath: directory.path)) ?? []
        for name in names where name == seen || (name.hasPrefix(archive + ".") && name.hasSuffix(".json")) {
            try? FileManager.default.removeItem(at: directory.appending(path: name))
        }
    }

    private static func acknowledged(in directory: URL) throws -> Set<String> {
        do { return try JSONDecoder().decode(Set<String>.self, from: Data(contentsOf: directory.appending(path: seen))) }
        catch let error as CocoaError where error.code == .fileReadNoSuchFile { return [] }
    }

    static func pending(in directory: URL, blocked: Error?) -> Self? {
        let names = (try? FileManager.default.contentsOfDirectory(atPath: directory.path)) ?? []
        var evidence = Set(names.filter { $0.hasPrefix(archive + ".") && $0.hasSuffix(".json") })
        if let blocked = blocked as? Blocked { evidence.insert(blocked.incident) }
        if !evidence.isEmpty { evidence.subtract((try? acknowledged(in: directory)) ?? []) }
        return evidence.isEmpty ? nil : Self(incidents: evidence)
    }

    func acknowledge(in directory: URL) throws {
        let all = try Self.acknowledged(in: directory).union(incidents)
        try JSONEncoder().encode(all.sorted()).write(to: directory.appending(path: Self.seen), options: .atomic)
    }
}
