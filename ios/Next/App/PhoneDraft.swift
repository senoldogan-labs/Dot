import DotEngine
import Foundation
import os

/// A draft manifest, never file contents or source URLs.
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

    private let writeManifest: (Data, URL) throws -> Void

    init(defaults: UserDefaults, folder: URL) {
        self.init(defaults: defaults, folder: folder, writeManifest: { data, url in
            try data.write(to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        })
    }

    /// The tests make the disk refuse the manifest after all files have staged.
    init(defaults: UserDefaults, folder: URL, writeManifest: @escaping (Data, URL) throws -> Void) {
        self.defaults = defaults
        self.folder = folder
        self.writeManifest = writeManifest
    }

    /// Drafts that have received a refused send need a throwable disk receipt before its outbox copy can go.
    /// They stay in this atomic manifest afterwards, including empty records so stale preferences cannot revive them.
    /// All other drafts keep their existing preference storage.
    private var recoveredManifest: URL { folder.appending(path: "recovered-drafts.plist") }

    private func recoveredDrafts() throws -> [String: PhoneDraft] {
        do {
            return try PropertyListDecoder().decode([String: PhoneDraft].self, from: Data(contentsOf: recoveredManifest))
        } catch let error as CocoaError where error.code == .fileReadNoSuchFile {
            return [:]
        }
    }

    private func persistRecoveredDrafts(_ drafts: [String: PhoneDraft]) throws {
        try fs.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        try writeManifest(PropertyListEncoder().encode(drafts), recoveredManifest)
    }

    private func legacy(_ thread: String) throws -> PhoneDraft {
        try PhoneDraft.decode(defaults.object(forKey: "draft." + thread))
    }

    func read(_ thread: String) -> PhoneDraft {
        do {
            if let recovered = try recoveredDrafts()[thread] { return recovered }
            return try legacy(thread)
        } catch {
            log.error("Unreadable composer draft")
            return PhoneDraft()
        }
    }

    /// The records used by the draft marks, reset recovery and orphan sweep. A bad manifest prevents a sweep.
    func drafts() -> [String: PhoneDraft]? {
        do {
            var gathered: [String: PhoneDraft] = [:]
            for (key, stored) in defaults.dictionaryRepresentation() where key.hasPrefix("draft.") {
                gathered[String(key.dropFirst("draft.".count))] = try PhoneDraft.decode(stored)
            }
            return try gathered.merging(recoveredDrafts()) { _, recovered in recovered }
        } catch {
            log.error("Cannot read the composer draft manifests")
            return nil
        }
    }

    @discardableResult
    func write(_ value: PhoneDraft, to thread: String) -> Bool {
        do {
            var recovered = try recoveredDrafts()
            let previous = try recovered[thread] ?? legacy(thread)
            guard previous != value else { return true }
            if recovered[thread] != nil {
                recovered[thread] = value
                try persistRecoveredDrafts(recovered)
                defaults.removeObject(forKey: "draft." + thread)
            } else {
                let key = "draft." + thread
                if let data = try value.encoded() { defaults.set(data, forKey: key) } else { defaults.removeObject(forKey: key) }
            }
            removeFiles(previous, except: value)
            return true
        } catch {
            log.error("Cannot save the composer draft")
            return false
        }
    }

    private func removeFiles(_ previous: PhoneDraft, except value: PhoneDraft) {
        let keep = Set(value.files.map(\.id))
        for file in previous.files where !keep.contains(file.id) { remove(url(file.id)) }
    }

    /// Keep a refused send and the existing draft in one atomic, protected file manifest. The successful write,
    /// not a preference readback, is the handoff receipt. On failure only newly staged files are discarded.
    func keepTakenBack(words: String, quote: String?, files: [ComposerAttachment], to thread: String) -> Bool {
        guard files.count <= OutgoingAttachment.maximumCount else { return false }
        let alreadyHere = Set(files.map(\.id).filter { fs.fileExists(atPath: url($0).path) })
        let staged = stage(files)
        var kept = false
        defer { if !kept { for file in staged where !alreadyHere.contains(file.id) { remove(url(file.id)) } } }
        guard staged.count == files.lazy.compactMap(\.outgoing).count else { return false }
        do {
            var recovered = try recoveredDrafts()
            let previous = try recovered[thread] ?? legacy(thread)
            var saved = previous
            saved.words = words
            saved.quote = quote
            saved.files = staged
            recovered[thread] = saved
            try persistRecoveredDrafts(recovered)
            kept = true
            defaults.removeObject(forKey: "draft." + thread)
            removeFiles(previous, except: saved)
            return true
        } catch {
            log.error("Cannot keep the restored message's draft")
            return false
        }
    }

    func move(_ old: String, to new: String) {
        guard old != new else { return }
        do {
            var recovered = try recoveredDrafts()
            if recovered[old] != nil || recovered[new] != nil {
                let destination = try recovered[new] ?? legacy(new)
                let source = try recovered[old] ?? legacy(old)
                guard destination == PhoneDraft(), source != PhoneDraft() else { return }
                recovered[new] = source
                recovered[old] = PhoneDraft()
                try persistRecoveredDrafts(recovered)
                defaults.removeObject(forKey: "draft." + old)
                defaults.removeObject(forKey: "draft." + new)
            } else if defaults.object(forKey: "draft." + new) == nil,
                      let record = defaults.object(forKey: "draft." + old) {
                defaults.set(record, forKey: "draft." + new)
                defaults.removeObject(forKey: "draft." + old)
            }
        } catch {
            log.error("Cannot move the composer draft")
        }
    }

    /// If a reset gathers a recovered draft, move its words to the new chat in the same disk write that
    /// clears the old records. A successful preference write alone must not replace a recovered draft on disk.
    func rescueWords(_ words: [String], into target: String, from old: [String: PhoneDraft]) -> Bool {
        do {
            var recovered = try recoveredDrafts()
            var next = try recovered[target] ?? legacy(target)
            next.words = DaemonRules.draft(keeping: next.words, adding: words + old.keys.sorted().compactMap { old[$0]?.words })
            if recovered[target] != nil || old.keys.contains(where: { recovered[$0] != nil }) {
                recovered[target] = next
                for key in old.keys { recovered[key] = PhoneDraft() }
                try persistRecoveredDrafts(recovered)
                defaults.removeObject(forKey: "draft." + target)
                for (key, previous) in old {
                    defaults.removeObject(forKey: "draft." + key)
                    removeFiles(previous, except: PhoneDraft())
                }
            } else {
                guard write(next, to: target) else { return false }
                for key in old.keys { guard write(PhoneDraft(), to: key) else { return false } }
            }
            return true
        } catch {
            log.error("Cannot move the recovered drafts after a reset")
            return false
        }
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
        guard let drafts = drafts() else { return }
        let keep = Set(drafts.values.flatMap { $0.files.map(\.id) })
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
