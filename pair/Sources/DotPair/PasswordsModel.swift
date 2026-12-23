import Foundation
import Observation
import PairCore

/// The one password on the screen.
struct ShownPassword: Equatable {
    let id: String
    let value: String
}

/// A file that was imported, and whether it went to the Trash since.
struct ImportedFile: Equatable {
    let file: URL
    let report: ImportReport
    var trashed: Bool
}

/// What "Saved passwords" shows and does (item 3881). A password is held only while it is on the screen.
@MainActor
@Observable
final class PasswordsModel {
    private let client: EngineClient
    let words: Words
    private let gate: OwnerGate
    private let pasteboard: SecretPasteboard
    private let shownFor: Duration

    private(set) var records: [VaultRecord]?
    var search: String = ""
    private(set) var shown: ShownPassword?
    private(set) var copied: Bool = false
    private(set) var imported: ImportedFile?
    private(set) var problem: String?
    private(set) var busy: Bool = false
    private(set) var importing: Bool = false
    /// Counts leaving the view and the window: a password asked for before is not shown after.
    private var turn: Int = 0
    /// Counts leaving the view alone: what went wrong with a Show is not said on the next visit.
    private var visit: Int = 0
    /// macOS's own question takes the focus; that is not the owner leaving.
    private var unlocking: Bool = false
    private var hiding: Task<Void, Never>?

    init(client: EngineClient, words: Words, gate: OwnerGate, pasteboard: SecretPasteboard, shownFor: Duration) {
        self.client = client
        self.words = words
        self.gate = gate
        self.pasteboard = pasteboard
        self.shownFor = shownFor
    }

    func read() async {
        let visited: Int = visit
        do {
            records = try await client.savedRecords()
        } catch {
            // Said on the visit that asked: the next one reads for itself.
            if visited == visit { problem = reason(error, words: words) }
        }
    }

    /// What an import did or why it failed is said on the next visit too: the file still lies where it was.
    func importFile(_ file: URL) async {
        guard !busy else { return }
        busy = true
        importing = true
        defer {
            busy = false
            importing = false
        }
        problem = nil
        imported = nil
        let text: String
        do {
            text = try String(contentsOf: file, encoding: .utf8)
        } catch {
            problem = "\(words.passwords.notRead): \(error.localizedDescription)"
            return
        }
        do {
            let report: ImportReport = try await client.importPasswords(csv: text)
            imported = ImportedFile(file: file, report: report, trashed: false)
            records = try await client.savedRecords()
        } catch {
            problem = reason(error, words: words)
        }
    }

    func moveToTrash() {
        guard let done: ImportedFile = imported, !done.trashed else { return }
        do {
            try FileManager.default.trashItem(at: done.file, resultingItemURL: nil)
            imported?.trashed = true
            problem = nil
        } catch {
            problem = error.localizedDescription
        }
    }

    /// Asks the owner, then shows `record`'s password for `shownFor`.
    func show(_ record: VaultRecord) async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        hide()
        problem = nil
        let (began, visited): (Int, Int) = (turn, visit)
        do {
            unlocking = true
            defer { unlocking = false }
            guard try await gate.unlock(words.passwords.unlockReason) else { return }
            guard await gate.frontmost() else {
                if visited == visit { problem = words.passwords.notInFront }
                return
            }
        } catch {
            if visited == visit { problem = error.localizedDescription }
            return
        }
        do {
            let value: String = try await client.password(of: record.id)
            guard began == turn else { return }
            shown = ShownPassword(id: record.id, value: value)
            hideLater()
        } catch {
            if visited == visit { problem = reason(error, words: words) }
        }
    }

    /// Tells the engine again and again that the password is on the screen, so that what it covers lasts well past the
    /// time shown here. A password the engine cannot be told about is hidden.
    private func hideLater() {
        let end: ContinuousClock.Instant = .now + shownFor
        hiding = Task {
            do {
                while .now < end {
                    try await client.noteShown()
                    try await Task.sleep(until: min(end, .now + shownFor / 3), clock: .continuous)
                }
            } catch {
                guard !Task.isCancelled else { return }
                problem = reason(error, words: words)
            }
            hide()
        }
    }

    func copy() {
        guard let shown else { return }
        pasteboard.put(shown.value)
        copied = true
    }

    func hide() {
        hiding?.cancel()
        hiding = nil
        shown = nil
        copied = false
    }

    func focusLost() {
        guard !unlocking else { return }
        turn += 1
        hide()
    }

    /// The view is gone.
    func leave() {
        turn += 1
        visit += 1
        hide()
        imported = nil
        problem = nil
        search = ""
    }
}
