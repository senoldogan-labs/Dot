import DotEngine
import Foundation

/// What Retry did: the message went again as a new run, or the rewind happened and the send failed, so its words and
/// files wait in the composer (the web's `retry`: the message is never lost between the two calls, item 3535).
enum RetryOutcome: Sendable {
    case sent(RunRecord)
    /// The rewind's run, its answer and why the send failed: the caller ends the rewind's note (item 3531) once the
    /// words and files are in the composer for good, and releases it otherwise.
    case leftInComposer(String, RewindView, SettingsFailure)
}

// The doings behind a chat's message actions and the run inspector's depth (package W4). Each is the owner's own tap,
// made once on the route the web uses; the screen says the result or the failure (`failureWords`) and offers the tap
// again. They go to the paired Mac's daemon (or a debug fixture's), as Settings' reads and writes do.
extension AppModel {
    /// Edit from here (item 282): the chat goes back to before the run's message; the words and files come back
    /// for the composer (item 3535).
    /// A note of the rewind is kept before it is asked for (item 3531), as on the web: if the answer is lost, the
    /// daemon is asked for its receipt at once, and if that cannot be read either, the note stays for the recovery
    /// when the chat next opens. The note is let go by `endRewind` only once the words and files are in a box for
    /// good, or the message is sent again.
    func editFromHere(run: RunRecord, files: RewindFiles) async -> Result<RewindView, SettingsFailureBox> {
        guard let api: DaemonAPI = settingsAPI else {
            return .failure(SettingsFailureBox(failure: .unreachable))
        }
        // A fixture's rewind keeps no note, as it keeps no draft; a paired phone's always does.
        let notes = rewindNotes
        guard !rewindsInFlight.contains(run.id) else {
            return .failure(SettingsFailureBox(failure: .other(String(localized: "This message is already being taken back.", comment: "Edit from here or Retry while the same rewind is already in flight"))))
        }
        let alreadyHeld: Bool = notes?.begin(run: run.id, thread: run.threadId) ?? false
        rewindsInFlight.insert(run.id)
        // On success the ask keeps owning the note until `endRewind` or `releaseRewind`: Retry still has to send,
        // and Edit still has to put the words and files in the composer, so recovery must not settle it meanwhile.
        do throws(DaemonRequestError) {
            let cut: RewindView = try await api.rewind(run: run.id, files: files)
            notes?.answered(run: run.id, cut: cut)
            return .success(cut)
        } catch {
            if unknownWhetherRewound(error), let cut = try? await api.rewindReceipt(run: run.id) {
                notes?.answered(run: run.id, cut: cut)
                return .success(cut)
            }
            // A known refusal made nothing now. A note this ask created is let go; one held from an earlier ask may be
            // that ask's landed rewind (the daemon refuses a second), so it stays for recovery to settle.
            if !unknownWhetherRewound(error), !alreadyHeld { notes?.dropUnanswered(run: run.id) }
            rewindsInFlight.remove(run.id)
            return .failure(SettingsFailureBox(failure: settingsFailure(error)))
        }
    }

    /// The words and files of the rewind of `run` are in a box for good, or the message was sent again: its note is
    /// let go (item 3531).
    func endRewind(run: String) {
        rewindsInFlight.remove(run)
        rewindNotes?.end(run: run)
    }

    /// The words and files could not be kept for good now (a queue edit stands in the composer's place, or the chat is
    /// deleted): the note stays for recovery, and this ask stops owning it so recovery can settle it.
    func releaseRewind(run: String) { rewindsInFlight.remove(run) }

    /// Settle this chat's held rewind notes (item 3531) when it opens: a note with the daemon's answer gives its words
    /// and files back (item 3539); a note without one is settled by the receipt — landed gives them back, never made
    /// lets the note go (the message is still in the chat), and waiting or unknown keeps it untouched. The screen
    /// puts each answer back in the composer the way a restore does (item 3535) and ends the note only once the
    /// words and files are kept for good, so this returns the run with its answer, owned by the caller until it calls
    /// ``endRewind(run:)`` or ``releaseRewind(run:)``, and ends nothing itself.
    func recoverRewinds(thread: String) async -> [(run: String, cut: RewindView)] {
        guard rewindNotes != nil, draftShelf != nil, list.deleted[thread] == nil,
              !recoveringRewinds.contains(thread) else { return [] }
        recoveringRewinds.insert(thread)
        defer { recoveringRewinds.remove(thread) }
        var givenBack: [(run: String, cut: RewindView)] = []
        for note in rewindNotes?.notes(for: thread) ?? [] where !rewindsInFlight.contains(note.runId) {
            var cut: RewindView? = note.cut
            if cut == nil {
                guard let api: DaemonAPI = settingsAPI else { continue }
                let receipt: Result<RewindView?, DaemonRequestError>
                do throws(DaemonRequestError) {
                    receipt = .success(try await api.rewindReceipt(run: note.runId))
                } catch {
                    receipt = .failure(error)
                }
                switch rewindRecovery(receipt: receipt, askedAt: note.askedAt, now: Date().timeIntervalSince1970) {
                case .landed(let answered): cut = answered
                case .notLanded: rewindNotes?.dropUnanswered(run: note.runId)
                case .waiting, .unknown: break
                }
            }
            guard let cut else { continue }
            // The receipt read took time: settle only a note still held as read, in a chat still kept, on a phone
            // still paired, and not owned by an ask that started meanwhile.
            guard let notes = rewindNotes, draftShelf != nil, list.deleted[thread] == nil,
                  !rewindsInFlight.contains(note.runId),
                  notes.notes(for: thread).contains(where: { $0.runId == note.runId && $0.askedAt == note.askedAt })
            else { continue }
            // The recovery owns the note now, as an ask does, until the screen ends or releases it: a recovery that
            // starts while this one's files are being fetched passes it over instead of fetching them again.
            rewindsInFlight.insert(note.runId)
            givenBack.append((run: note.runId, cut: cut))
        }
        return givenBack
    }

    /// Settle every held rewind note (item 3578), on launch and on return to the front, not only the open chat's:
    /// a note whose words never reached the Mac gives them back into its chat's draft, kept for when the chat
    /// opens, or a new chat's draft when the chat is gone or the rewind emptied it; nothing is sent without the
    /// owner. The open chat's note stays its screen's (``recoverRewinds(thread:)``). One pass at a time, a trigger
    /// that lands while it runs owed another; only a live list settles anything, so which chats are gone is the
    /// Mac's current word. A note still waiting for its receipt is asked again once the wait is over.
    func recoverAllRewinds() async {
        if recoveringAllRewinds { rewindRecoveryOwed = true; return }
        guard engine != nil, rewindNotes != nil, draftShelf != nil else { return }
        recoveringAllRewinds = true
        defer { recoveringAllRewinds = false }
        var leftNames: [String] = []
        var waiting: Bool = false
        var settled: Int = 0
        repeat {
            rewindRecoveryOwed = false
            guard list.freshness == .live, let notes = rewindNotes else { break }
            for note in notes.notes() where !rewindsInFlight.contains(note.runId) {
                let outcome = await recoverHeldRewind(note)
                leftNames += outcome.left
                waiting = waiting || outcome.waiting
                if outcome.settled { settled += 1 }
            }
        } while rewindRecoveryOwed
        refreshDraftWords()
        if !leftNames.isEmpty {
            var seen: Set<String> = []
            let named: [String] = leftNames.filter { seen.insert($0).inserted }
            rewindLeftNotice = leftOutWords(named).trimmingCharacters(in: .whitespaces)
        }
        if settled > 0 || !leftNames.isEmpty {
            logger.notice("held rewind notes settled=\(settled, privacy: .public) filesLeft=\(leftNames.count, privacy: .public)")
        }
        if waiting {
            Task {
                try? await Task.sleep(for: .seconds(rewindWaitForAnswer + 5))
                await recoverAllRewinds()
            }
        }
    }

    /// One held note settled into a draft (item 3578): what could not be put back, named; whether its receipt is
    /// still waited for; whether the note ended. The note ends only once the draft read back holds the words and
    /// every file; a file that cannot be fetched or kept is named and the note stays, as item 3539 holds.
    private func recoverHeldRewind(_ note: RewindNote) async -> (left: [String], waiting: Bool, settled: Bool) {
        var cut: RewindView? = note.cut
        if cut == nil {
            guard let api: DaemonAPI = settingsAPI else { return ([], false, false) }
            let receipt: Result<RewindView?, DaemonRequestError>
            do throws(DaemonRequestError) {
                receipt = .success(try await api.rewindReceipt(run: note.runId))
            } catch {
                receipt = .failure(error)
            }
            switch rewindRecovery(receipt: receipt, askedAt: note.askedAt, now: Date().timeIntervalSince1970) {
            case .landed(let answered):
                cut = answered
                // Kept before any file is fetched: the answer is the only copy of the words if the app goes meanwhile.
                rewindNotes?.answered(run: note.runId, cut: answered)
            case .notLanded:
                rewindNotes?.dropUnanswered(run: note.runId)
                return ([], false, true)
            case .waiting:
                return ([], true, false)
            case .unknown(let error):
                logger.warning("a held rewind's receipt could not be read error=\(String(describing: error), privacy: .public)")
                return ([], false, false)
            }
        }
        guard let cut, let notes = rewindNotes, let shelf = draftShelf, list.freshness == .live,
              !rewindsInFlight.contains(note.runId),
              notes.notes().contains(where: { $0.runId == note.runId && $0.askedAt == note.askedAt })
        else { return ([], false, false) }
        let gone: Bool = goneChats.contains(note.threadId)
        let candidate: String = gone || cut.backTo == nil ? Self.newChatDraft : note.threadId
        let held: PhoneDraft = shelf.read(candidate)
        let missing: [AttachedFile] = missingRewindFiles(cut, in: held)
        let delivered: Bool = missing.isEmpty && joinedRewindWords(held: held.words, cut: cut.text) == held.words
        switch rewindNotePlace(
            thread: note.threadId, openThread: visiblePushThread, chatGone: gone,
            emptied: cut.backTo == nil, alreadyDelivered: delivered)
        {
        case .alreadyDelivered:
            notes.end(run: note.runId)
            return ([], false, true)
        case .openChat:
            return ([], false, false)
        case .chatDraft, .newChatDraft:
            break
        }
        rewindsInFlight.insert(note.runId)
        defer { rewindsInFlight.remove(note.runId) }
        let room: Int = max(0, OutgoingAttachment.maximumCount - held.files.count)
        let (picks, left) = await rewoundPicks(missing, room: room)
        // The fetch took time, so the writing is one stretch with no wait in it, revalidated as the world now
        // stands: still paired, list still live, note still held. A chat deleted meanwhile sends its words to a
        // new chat's draft; a chat opened meanwhile keeps its note for its screen's loaded composer.
        guard let notes = rewindNotes, let shelf = draftShelf, list.freshness == .live,
              notes.notes().contains(where: { $0.runId == note.runId && $0.askedAt == note.askedAt })
        else { return ([], false, false) }
        var target: String = candidate
        if target == note.threadId, goneChats.contains(note.threadId) { target = Self.newChatDraft }
        if target == note.threadId, visiblePushThread == note.threadId { return ([], false, false) }
        var merged: PhoneDraft = shelf.read(target)
        let stillMissing: [AttachedFile] = missingRewindFiles(cut, in: merged)
        var wanted: [String: Int] = [:]
        for file in stillMissing { wanted[file.name, default: 0] += 1 }
        var toStage: [ComposerAttachment] = []
        for pick in picks where wanted[pick.name, default: 0] > 0 {
            wanted[pick.name, default: 0] -= 1
            toStage.append(pick)
        }
        let fits: Int = max(0, OutgoingAttachment.maximumCount - merged.files.count)
        let staged: [PhoneDraft.File] = shelf.stage(Array(toStage.prefix(fits)))
        merged.words = joinedRewindWords(held: merged.words, cut: cut.text)
        merged.files += staged.filter { file in !merged.files.contains { $0.id == file.id } }
        shelf.write(merged, to: target)
        let kept: Bool = shelf.read(target) == merged
        var leftNames: [String] = left.filter { file in stillMissing.contains { $0.id == file.id } }.map(\.name)
        leftNames += toStage.dropFirst(fits).map(\.name)
        var stagedNames: [String: Int] = [:]
        for file in staged { stagedNames[file.name, default: 0] += 1 }
        for pick in toStage.prefix(fits) {
            if stagedNames[pick.name, default: 0] > 0 { stagedNames[pick.name, default: 0] -= 1 } else { leftNames.append(pick.name) }
        }
        if kept, leftNames.isEmpty {
            notes.end(run: note.runId)
            return ([], false, true)
        }
        if !kept {
            logger.error("a recovered rewind could not be kept in its draft")
            leftNames += stillMissing.map(\.name)
        }
        return (leftNames, false, false)
    }

    /// A rewound message's files not already in a draft's manifest, by name and size, each held file standing for
    /// one of the message's (item 3578, as `rewindFilesNotInBox` counts the composer's picks).
    func missingRewindFiles(_ cut: RewindView, in held: PhoneDraft) -> [AttachedFile] {
        var counts: [String: Int] = [:]
        for file in held.files { counts["\(file.name)\u{1}\(OutgoingAttachment.sizeOnMac(mediaType: file.type, byteCount: file.count))", default: 0] += 1 }
        var missing: [AttachedFile] = []
        for file in cut.files {
            let key: String = "\(file.name)\u{1}\(file.size)"
            if counts[key, default: 0] > 0 { counts[key, default: 0] -= 1 } else { missing.append(file) }
        }
        return missing
    }

    /// A rewound message's files as composer picks (item 3535), fetched from the Mac one by one: a video or a sound
    /// streamed to a file of the phone's, any other as its bytes. What cannot come back — no room in the box, past
    /// its kind's limit, no Mac to ask, or a fetch that failed — is left out and returned, for the toast to name;
    /// a failure is logged, never silent. Returns only once every file is a pick or left out.
    func rewoundPicks(_ files: [AttachedFile], room: Int) async -> (picks: [ComposerAttachment], left: [AttachedFile]) {
        guard let api: DaemonAPI = settingsAPI else {
            if !files.isEmpty { logger.warning("rewound files left out, no Mac to fetch them from count=\(files.count, privacy: .public)") }
            return ([], files)
        }
        return await rewoundFiles(files, room: room) { file in
            // A secret goes along by its id: the Mac holds its value for a day and gives it to nobody (item 4421).
            if file.kind == "secret" { return ComposerAttachment.restored(OutgoingAttachment(secret: file.name, id: file.id)) }
            do {
                if file.kind == "video" || file.kind == "audio" {
                    let held: URL = FileManager.default.temporaryDirectory
                        .appendingPathComponent("rewound-\(UUID().uuidString)").appendingPathExtension((file.name as NSString).pathExtension)
                    try await api.saveAttachmentMedia(id: file.id, to: held, limit: OutgoingAttachment.maximumMediaBytes)
                    let count: Int = (try? FileManager.default.attributesOfItem(atPath: held.path))?[.size] as? Int ?? file.size
                    let pick: ComposerAttachment? = ComposerAttachment.rewound(file, at: held, byteCount: count)
                    try? FileManager.default.removeItem(at: held)
                    return pick
                }
                return ComposerAttachment.rewound(file, bytes: try await api.attachmentBytes(file.id))
            } catch {
                logger.warning("a rewound file could not be fetched name=\(file.name, privacy: .public) error=\(String(describing: error), privacy: .public)")
                return nil
            }
        }
    }

    /// New chat from here (item 2864): a chat of its own that holds the chat up to and including the answer of `run`; the
    /// same `key` for the same answer is the one chat, so a tap that is sent again makes no second.
    func newChatFromHere(thread: String, run: String, key: String) async -> Result<BranchedChat, SettingsFailureBox> {
        await write { api throws(DaemonRequestError) in try await api.branch(thread: thread, run: run, key: key) }
    }

    /// Retry (item 1185): the rewind, then the message again with the chat's choices, in the chat the rewind left.
    func retry(run: RunRecord, files: RewindFiles, choices: ChatChoices?) async -> Result<RetryOutcome, SettingsFailureBox> {
        switch await editFromHere(run: run, files: files) {
        case .failure(let failure):
            return .failure(failure)
        case .success(let cut):
            let ref: String = choices?.model ?? run.model
            let efforts: [String] = models.flatMap(\.models).first { $0.ref == ref }?.efforts ?? []
            let body: RetryRun = retryRun(cut: cut, choices: choices, past: run, efforts: efforts, key: UUID().uuidString)
            switch await write({ api throws(DaemonRequestError) in try await api.startRun(body) }) {
            case .success(let started):
                endRewind(run: run.id)
                return .success(.sent(started))
            case .failure(let failure):
                return .success(.leftInComposer(run.id, cut, failure.failure))
            }
        }
    }

    /// Continue a run that was cut off, blocked or failed: a new run goes on from where it stopped.
    func resume(run: String) async -> Result<RunRecord, SettingsFailureBox> {
        await write { api throws(DaemonRequestError) in try await api.resume(run: run) }
    }

    /// Keeps a run that the plan's limit ended from going on by itself after the reset (item 4066).
    func cancelAutoResume(run: String) async -> Result<RunDetail, SettingsFailureBox> {
        await write { api throws(DaemonRequestError) in try await api.cancelAutoResume(run: run) }
    }

    /// Continues a failed run on another model the owner picked (item 4048), in the same chat.
    func resume(run: String, on ref: String) async -> Result<RunRecord, SettingsFailureBox> {
        await write { api throws(DaemonRequestError) in try await api.resume(run: run, on: ref) }
    }

    /// Starts the task of a run whose model declined it again on another model, in the same chat.
    func restart(run: String, on ref: String) async -> Result<RunRecord, SettingsFailureBox> {
        await write { api throws(DaemonRequestError) in try await api.restart(run: run, model: ref) }
    }

    func recap(of run: String) async -> Loadable<RecapView> {
        await read { api throws(DaemonRequestError) in try await api.recap(run: run) }
    }

    func writeRecap(of run: String) async -> Result<RecapView, SettingsFailureBox> {
        await write { api throws(DaemonRequestError) in try await api.writeRecap(run: run, force: true) }
    }

    func costs(of run: String) async -> Loadable<RunCosts> {
        await read { api throws(DaemonRequestError) in try await api.costs(run: run) }
    }

    /// The Mac's load, memory and disk, for "Mac at a glance" at the foot of This chat (item 2834).
    func macStats() async -> Loadable<MacStats> {
        await read { api throws(DaemonRequestError) in try await api.macStats() }
    }

    func undo(run: String, path: String) async -> Result<RunActions, SettingsFailureBox> {
        await write { api throws(DaemonRequestError) in try await api.undo(run: run, path: path) }
    }

    func draft(_ id: String) async -> Loadable<DraftView> {
        await read { api throws(DaemonRequestError) in try await api.draft(id) }
    }

    func sendDraft(_ id: String, words: DraftWords) async -> Result<DraftView, SettingsFailureBox> {
        await write { api throws(DaemonRequestError) in try await api.sendDraft(id, words: words) }
    }

    func discardDraft(_ id: String) async -> Result<DraftView, SettingsFailureBox> {
        await write { api throws(DaemonRequestError) in try await api.discardDraft(id) }
    }

    func terminals(of thread: String) async -> Loadable<[TerminalView]> {
        await read { api throws(DaemonRequestError) in try await api.terminals(thread: thread) }
    }

    func closeTerminal(thread: String, session: String) async -> Result<Void, SettingsFailureBox> {
        await write { api throws(DaemonRequestError) in try await api.closeTerminal(thread: thread, session: session) }
    }
}
