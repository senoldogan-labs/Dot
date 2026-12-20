import DotEngine
import Foundation
import os

/// A rewind this phone asked for whose words are not in a composer for good yet (item 3531, the web's note of item
/// 3073): kept before the ask, so an edit or retry cut off between sending and the reply is settled by the daemon's
/// receipt when the chat next opens, never by asking again. The whole answer is kept once it is known, files and all,
/// so a later recovery gives back exactly what the daemon answered.
struct RewindNote: Codable, Equatable {
    let runId: String
    let threadId: String
    var askedAt: Double
    var cut: RewindView?
}

/// The notes, in preferences beside the composer drafts. A note is let go only when its words are in a draft or sent
/// (`end`), or when the daemon's receipt proves the rewind was never made (`drop` from recovery). Notes older than the
/// web's seven days are pruned on every read, so a chat never reopened cannot surface stale words.
@MainActor
struct RewindNoteShelf {
    let defaults: UserDefaults
    private var log: Logger { Logger(subsystem: "dev.dotagent.phone.next", category: "rewind") }
    private static let key = "rewindNotes"
    private static let keepFor: Double = 7 * 24 * 60 * 60

    func notes(now: Double = Date().timeIntervalSince1970) -> [RewindNote] {
        guard let data = defaults.data(forKey: Self.key) else { return [] }
        do {
            let held = try PropertyListDecoder().decode([RewindNote].self, from: data)
            return held.filter { now - $0.askedAt <= Self.keepFor }
        } catch {
            log.error("Unreadable rewind notes")
            return []
        }
    }

    func notes(for thread: String, now: Double = Date().timeIntervalSince1970) -> [RewindNote] {
        notes(now: now).filter { $0.threadId == thread }
    }

    private func keep(_ notes: [RewindNote]) {
        do {
            if notes.isEmpty {
                defaults.removeObject(forKey: Self.key)
            } else {
                defaults.set(try PropertyListEncoder().encode(notes), forKey: Self.key)
            }
        } catch { log.error("Cannot save the rewind notes") }
    }

    /// Note a rewind about to be asked for. Returns whether a note for the run was already held: its answer, if it has
    /// one, is kept, and only an unanswered note's ask time moves.
    @discardableResult
    func begin(run: String, thread: String, now: Double = Date().timeIntervalSince1970) -> Bool {
        var held = notes(now: now)
        if let at = held.firstIndex(where: { $0.runId == run }) {
            if held[at].cut == nil { held[at].askedAt = now }
            keep(held)
            return true
        }
        held.append(RewindNote(runId: run, threadId: thread, askedAt: now, cut: nil))
        keep(held)
        return false
    }

    /// The daemon's answer is known; the note stays until the words are in a box for good.
    func answered(run: String, cut: RewindView) {
        var held = notes()
        guard let at = held.firstIndex(where: { $0.runId == run }) else { return }
        held[at].cut = cut
        keep(held)
    }

    /// Let go of the note: its words are in a draft, or sent and taken.
    func end(run: String) { keep(notes().filter { $0.runId != run }) }

    /// Let go of a note the daemon refused or never made, only when it holds no answer: an answered note is the only
    /// copy of the words and is never dropped here.
    func dropUnanswered(run: String) { keep(notes().filter { $0.runId != run || $0.cut != nil }) }

    func erase() { defaults.removeObject(forKey: Self.key) }
}
