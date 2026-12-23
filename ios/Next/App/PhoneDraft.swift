import DotEngine
import Foundation
import os

/// Only this manifest, never file contents or source URLs, belongs in preferences.
struct PhoneDraft: Codable, Equatable {
    struct File: Codable, Equatable {
        let id: UUID
        let name: String
        let type: String
        let count: Int
        let streamed: Bool

        var valid: Bool {
            !name.isEmpty && !name.contains("\\") && name == (name as NSString).lastPathComponent
                && count > 0 && count <= (streamed ? OutgoingAttachment.maximumMediaBytes : OutgoingAttachment.maximumBytes)
        }
    }

    var words = ""
    var quote: String?
    var files: [File] = []
    /// A new chat's own choices, kept with its draft per bot or team (item 3582): its mode and model (`nil` for Auto
    /// and the daemon's), a choice for one message and plan first. Put away with the draft once a message goes, as
    /// the web puts its new chat's choices away; the standing choices are `StandingChoices`. Optional, so a draft
    /// kept before they existed still decodes.
    var mode: String?
    var model: String?
    var once: String?
    var planFirst: Bool?

    static func decode(_ stored: Any?) throws -> PhoneDraft {
        if let data = stored as? Data { return try PropertyListDecoder().decode(Self.self, from: data) }
        return Self(words: stored as? String ?? "")
    }

    func encoded() throws -> Data? {
        self == Self() ? nil : try PropertyListEncoder().encode(self)
    }

    /// The send can finish after the owner has returned and started another draft. A new chat's own choices go with
    /// the message that was sent: the next new chat starts fresh over the standing choices.
    func afterSending(words sent: String, quote sentQuote: String?, files ids: Set<UUID>) -> PhoneDraft {
        return Self(words: words == sent ? "" : words, quote: quote == sentQuote ? nil : quote,
                    files: files.filter { !ids.contains($0.id) })
    }

    func keepingAvailable(_ available: (File) -> Bool) -> PhoneDraft {
        var ids = Set<UUID>()
        return Self(words: words, quote: quote, files: files.prefix(OutgoingAttachment.maximumCount).filter { $0.valid && ids.insert($0.id).inserted && available($0) },
                    mode: mode, model: model, once: once, planFirst: planFirst)
    }
}

@MainActor
struct PhoneDraftShelf {
    let defaults: UserDefaults
    /// The files of the drafts. Not in Caches: the system empties that when the phone is short of space (item 3740).
    let folder: URL
    private var fs: FileManager { .default }
    private var log: Logger { Logger(subsystem: "dev.dotagent.phone.next", category: "draft") }
    private func url(_ id: UUID) -> URL { folder.appending(path: id.uuidString) }

    func read(_ thread: String) -> PhoneDraft {
        do { return try PhoneDraft.decode(defaults.object(forKey: "draft." + thread)) }
        catch { log.error("Unreadable composer draft"); return PhoneDraft() }
    }

    func write(_ value: PhoneDraft, to thread: String) {
        let previous = read(thread)
        guard previous != value else { return }
        do {
            let key = "draft." + thread
            if let data = try value.encoded() { defaults.set(data, forKey: key) } else { defaults.removeObject(forKey: key) }
            let keep = Set(value.files.map(\.id))
            for file in previous.files where !keep.contains(file.id) { remove(url(file.id)) }
        } catch { log.error("Cannot save the composer draft") }
    }

    func move(_ old: String, to new: String) {
        guard old != new, defaults.object(forKey: "draft." + new) == nil,
              let record = defaults.object(forKey: "draft." + old) else { return }
        defaults.set(record, forKey: "draft." + new)
        defaults.removeObject(forKey: "draft." + old)
    }

    /// Takes over the files an earlier version kept in `old`, unless this one has kept some already, and says where the
    /// drafts' files stand then: a move that failed leaves them in `old`, to be used there until a later start moves them.
    func adopt(_ old: URL) -> URL {
        guard fs.fileExists(atPath: old.path), !fs.fileExists(atPath: folder.path) else { return folder }
        do {
            try fs.createDirectory(at: folder.deletingLastPathComponent(), withIntermediateDirectories: true)
            try fs.moveItem(at: old, to: folder)
            return folder
        } catch {
            log.error("Cannot move the composer draft files error=\(String(describing: error), privacy: .public)")
            return old
        }
    }

    func erase() {
        for key in defaults.dictionaryRepresentation().keys where key.hasPrefix("draft.") { defaults.removeObject(forKey: key) }
        remove(folder)
    }

    /// A process may have closed between staging a file and recording it, or between clearing the record and unlinking.
    func removeOrphans() {
        guard let paths = try? fs.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil) else { return }
        var keep = Set<UUID>()
        for (key, stored) in defaults.dictionaryRepresentation() where key.hasPrefix("draft.") {
            guard let manifest = try? PhoneDraft.decode(stored) else { return }
            keep.formUnion(manifest.files.map(\.id))
        }
        for path in paths {
            if let id = UUID(uuidString: path.lastPathComponent), !keep.contains(id) { remove(path) }
        }
    }

    private func remove(_ path: URL) {
        guard fs.fileExists(atPath: path.path) else { return }
        do { try fs.removeItem(at: path) } catch { log.error("Cannot remove a local composer draft file") }
    }

    private func available(_ file: PhoneDraft.File) -> Bool {
        guard file.valid, let attrs = try? fs.attributesOfItem(atPath: url(file.id).path) else { return false }
        return attrs[.type] as? FileAttributeType == .typeRegular && (attrs[.size] as? NSNumber)?.intValue == file.count
    }

    /// A ready pick already owns its contents: only the bounded upload form is kept, not its original.
    func stage(_ chips: [ComposerAttachment]) -> [PhoneDraft.File] {
        chips.prefix(OutgoingAttachment.maximumCount).compactMap { chip in
            guard let outgoing = chip.outgoing else { return nil } // An export is not a ready file.
            let streamed: Bool
            switch outgoing.content { case .bytes: streamed = false; case .file: streamed = true; case .kept: return nil }
            let file = PhoneDraft.File(id: chip.id, name: outgoing.name, type: outgoing.mediaType, count: outgoing.byteCount, streamed: streamed)
            guard file.valid else { return nil }
            if available(file) { return file }
            let dest = url(file.id)
            do {
                try fs.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
                switch outgoing.content {
                case .bytes(let data):
                    guard data.count == file.count else { return nil }
                    try data.write(to: dest, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
                case .file(let source):
                    guard chip.holds?.url == source, source.deletingLastPathComponent().standardizedFileURL == fs.temporaryDirectory.standardizedFileURL,
                          let attrs = try? fs.attributesOfItem(atPath: source.path), attrs[.type] as? FileAttributeType == .typeRegular,
                          (attrs[.size] as? NSNumber)?.intValue == file.count else { return nil }
                    try fs.linkItem(at: source, to: dest)
                case .kept: return nil
                }
                return file
            } catch { log.error("Cannot keep a ready composer file"); return nil }
        }
    }

    func recover(_ thread: String) -> (PhoneDraft, [ComposerAttachment]) {
        let stored = read(thread)
        var chips: [ComposerAttachment] = []
        let recovered = stored.keepingAvailable { ref in
            guard available(ref) else { return false }
            if ref.streamed {
                let file = OutgoingAttachment(name: ref.name, mediaType: ref.type, file: url(ref.id), byteCount: ref.count)
                chips.append(ComposerAttachment(id: ref.id, content: .ready(file), preview: nil, duration: nil, icon: ref.type.hasPrefix("video/") ? "film" : "waveform"))
            } else {
                guard let data = try? Data(contentsOf: url(ref.id), options: .mappedIfSafe), data.count == ref.count,
                      let chip = ComposerAttachment.restored(OutgoingAttachment(name: ref.name, mediaType: ref.type, data: data)) else { return false }
                chips.append(ComposerAttachment(id: ref.id, content: chip.content, preview: chip.preview, duration: nil, icon: chip.icon))
            }
            return true
        }
        write(recovered, to: thread)
        return (recovered, chips)
    }
}
