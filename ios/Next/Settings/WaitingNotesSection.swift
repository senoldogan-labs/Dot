import DotEngine
import SwiftUI

/// Where a held note came from: the kind of task that proposed it.
private func waitingOriginWords(_ origin: String) -> String {
    switch origin {
    case "schedule": String(localized: "Scheduled task", comment: "Memory waiting notes: a scheduled task proposed it")
    case "watcher": String(localized: "Watcher", comment: "Memory waiting notes: a watcher's task proposed it")
    case "helper": String(localized: "Helper", comment: "Memory waiting notes: a helper proposed it")
    default: String(localized: "Task", comment: "New schedule mode: do the job")
    }
}

/// The notes scheduled tasks, watchers' tasks and helpers held back for the owner (item 1865): each with its words
/// whole, where it came from, and Save or Dismiss.
struct WaitingNotesSection: View {
    let notes: [WaitingNote]
    /// The note whose decision is on its way.
    let deciding: String?
    let save: (WaitingNote) -> Void
    let dismiss: (WaitingNote) -> Void
    @Environment(\.locale) private var locale: Locale

    var body: some View {
        GroupedSection(header: String(localized: "Proposed notes", comment: "Memory: notes tasks held back for the owner"), footer: nil) {
            ForEach(notes) { note in card(note) }
        }
    }

    private func card(_ note: WaitingNote) -> some View {
        VStack(alignment: .leading, spacing: Space.s) {
            Text(note.text).textRole(.body).foregroundStyle(Tone.text)
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text([waitingOriginWords(note.origin), Date(timeIntervalSince1970: note.at).formatted(.relative(presentation: .named).locale(locale))].joined(separator: " · "))
                Text(note.goal).lineLimit(2)
            }
            .textRole(.footnote).foregroundStyle(Tone.secondary)
            if note.tainted {
                Text(String(localized: "From outside content", comment: "Memory proposal: the run had read outside content")).textRole(.label).foregroundStyle(Tone.warn)
                    .padding(.horizontal, Space.xs).padding(.vertical, 2).background(Tone.attentionFill, in: Capsule())
            }
            HStack(spacing: Space.s) {
                Button(String(localized: "Save", comment: "Edit sheet toolbar: keeps the edits")) { save(note) }
                    .buttonStyle(PrimaryButtonStyle())
                    .accessibilityIdentifier("memory.waiting.save")
                Button(String(localized: "memory.waiting.dismiss", defaultValue: "Dismiss", comment: "Memory: a held note is not saved")) { dismiss(note) }
                    .buttonStyle(SecondaryButtonStyle())
                    .accessibilityIdentifier("memory.waiting.dismiss")
            }
            .disabled(deciding == note.id)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(Space.groupedGutter)
        .accessibilityElement(children: .contain)
    }
}

/// Whether a part of the page is known to hold nothing (pure): one the Mac is too old for holds nothing (item 4147);
/// one still loading, or that could not be read, is not known.
func holdsNothing<Part: Sendable>(_ part: Loadable<Part>, _ isEmpty: (Part) -> Bool) -> Bool {
    switch part {
    case .loaded(let read): isEmpty(read)
    case .failed(.daemonTooOld): true
    case .loading, .failed: false
    }
}

/// Memory › Waiting for your yes (item 4132): the notes tasks held back, the notes about the owner saved from a page,
/// and the rewrites of the owner's notes that a task proposed, each whole with its buttons.
struct MemoryWaitingPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var waiting: Loadable<[WaitingNote]> = .loading
    @State private var about: Loadable<AboutYouNotes> = .loading
    @State private var proposals: Loadable<[MemoryNote]> = .loading
    @State private var opened: MemoryNote?
    @State private var editing: MemoryNote?
    @State private var forgetting: MemoryNote?
    @State private var deciding: String?
    @State private var notice: String?
    @State private var problem: SettingsFailure?
    /// Which read of each part is the newest asked for (item 3995), as on the Memory page.
    @State private var waitingReads = PageReads()
    @State private var aboutReads = PageReads()
    @State private var proposalReads = PageReads()

    var body: some View {
        SettingsScroll(title: String(localized: "Waiting for your yes", comment: "Memory: the row and page of notes the owner has to decide on")) {
            if let problem { FailureBanner(failure: problem, retry: nil) }
            if let notice { MemoryNotice(words: notice) }
            switch waiting {
            case .loaded(let notes) where !notes.isEmpty:
                WaitingNotesSection(
                    notes: notes, deciding: deciding,
                    save: { note in Task { await settle(note) { api throws(DaemonRequestError) in try await api.saveWaitingNote(note) } } },
                    dismiss: { note in Task { await settle(note) { api throws(DaemonRequestError) in try await api.dismissWaitingNote(note) } } })
            case .loaded, .loading, .failed(.daemonTooOld): EmptyView()
            case .failed(let failure): FailureBanner(failure: failure, retry: { Task { await loadWaiting() } })
            }
            switch about {
            case .loaded(let read):
                let unsure: [MemoryNote] = read.notes.filter(\.tainted)
                if !unsure.isEmpty {
                    AboutYouNotesSection(
                        notes: unsure, deciding: deciding,
                        right: { note in Task { await vouch(note) } },
                        open: { note in opened = note },
                        edit: { note in editing = note },
                        forget: { note in forgetting = note })
                }
            case .failed(.daemonTooOld), .loading: EmptyView()
            case .failed(let failure): FailureBanner(failure: failure, retry: { Task { await loadAbout() } })
            }
            LoadedPage(state: proposals, retry: { Task { await loadProposals() } }) { list in
                if !list.isEmpty {
                    GroupedSection(
                        header: String(localized: "Proposed changes", comment: "Memory: runs' rewrites of the owner's notes"),
                        footer: String(localized: "A task wants to change a note you wrote or approved. Your words stay until you choose.", comment: "Memory: what a proposal is")
                    ) {
                        ForEach(list) { note in proposalCard(note) }
                    }
                }
            }
            if nothingWaits {
                EmptyState(
                    title: String(localized: "Nothing waits for you", comment: "Memory: no note waits for the owner's yes"), systemImage: "tray",
                    detail: String(localized: "Notes that need your yes show here.", comment: "Memory: what the waiting page holds"), actionTitle: nil, action: {})
            }
        }
        .sheet(item: $opened) { note in
            MemoryNoteSheet(note: note, startsEditing: false) { change in await apply(change, to: note) }
        }
        .sheet(item: $editing) { note in
            MemoryNoteSheet(note: note, startsEditing: true) { change in await apply(change, to: note) }
        }
        .forgetQuestion($forgetting) { note in
            if let failure = await apply(.forget, to: note) { problem = failure }
        }
        .task { await load() }
        .pullsToRefresh { await load() }
    }

    private var nothingWaits: Bool {
        holdsNothing(waiting, \.isEmpty) && holdsNothing(proposals, \.isEmpty)
            && holdsNothing(about) { !$0.notes.contains(where: \.tainted) }
    }

    private func load() async {
        notice = nil
        await loadWaiting()
        await loadAbout()
        await loadProposals()
    }

    private func loadWaiting() async {
        guard let fresh: Loadable<[WaitingNote]> = await $waitingReads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.waitingNotes() }
        }) else { return }
        waiting = fresh
    }

    private func loadAbout() async {
        guard let fresh: Loadable<AboutYouNotes> = await $aboutReads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.aboutYou() }
        }) else { return }
        about = fresh
    }

    private func loadProposals() async {
        guard let fresh: Loadable<[MemoryNote]> = await $proposalReads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.proposedNotes() }
        }) else { return }
        proposals = fresh
    }

    /// One decision on a held note: the Mac answers what still waits; a refused one reads the list again.
    private func settle(_ note: WaitingNote, _ call: (DaemonAPI) async throws(DaemonRequestError) -> [WaitingNote]) async {
        deciding = note.id
        let result: Result<[WaitingNote], SettingsFailureBox> = await model.write(call)
        _ = waitingReads.begin()
        switch result {
        case .success(let left):
            problem = nil
            waiting = .loaded(left)
        case .failure(let box):
            problem = box.failure
            await loadWaiting()
        }
        deciding = nil
    }

    /// Says a note about the owner is right as it was shown (item 2297): tasks are handed it again. A note changed since
    /// is refused (409), and the notes about the owner are read again either way.
    private func vouch(_ note: MemoryNote) async {
        deciding = note.id
        let id: String = note.id
        let shown: Double = note.updatedAt
        let result: Result<MemoryNote, SettingsFailureBox> = await model.write({ api throws(DaemonRequestError) in try await api.vouchMemory(id, updatedAt: shown) })
        switch result {
        case .success:
            problem = nil
            notice = String(localized: "Tasks are handed this note again.", comment: "Memory: a note about the owner was said to be right")
        case .failure(let box): problem = box.failure
        }
        await loadAbout()
        deciding = nil
    }

    private func apply(_ change: NoteChange, to note: MemoryNote) async -> SettingsFailure? {
        if let failure = await changeNote(model, change, to: note) { return failure }
        problem = nil
        notice = nil
        await loadAbout()
        await loadProposals()
        return nil
    }

    private func decide(_ note: MemoryNote, take: Bool) async {
        guard let at = note.proposed?.at else { return }
        deciding = note.id
        let id: String = note.id
        let result: Result<MemoryNote, SettingsFailureBox> = await model.write { api throws(DaemonRequestError) in
            take ? try await api.takeProposal(note: id, at: at) : try await api.dropProposal(note: id, at: at)
        }
        _ = proposalReads.begin()
        switch result {
        case .success:
            if var all = proposals.value {
                all.removeAll { $0.id == id }
                proposals = .loaded(all)
            }
            problem = nil
        case .failure(let box):
            problem = box.failure
            await loadProposals()
        }
        deciding = nil
    }

    @ViewBuilder private func proposalCard(_ note: MemoryNote) -> some View {
        if let proposed = note.proposed {
            VStack(alignment: .leading, spacing: Space.s) {
                Text(String(localized: "Now", comment: "Memory proposal: the note's words as they stand")).textRole(.label).foregroundStyle(Tone.secondary)
                Text(note.content).textRole(.body).foregroundStyle(Tone.secondary)
                HStack(spacing: Space.xs) {
                    Text(String(localized: "Proposed", comment: "Memory proposal: the run's words")).textRole(.label).foregroundStyle(Tone.secondary)
                    if proposed.tainted {
                        Text(String(localized: "From outside content", comment: "Memory proposal: the run had read outside content")).textRole(.label).foregroundStyle(Tone.warn)
                            .padding(.horizontal, Space.xs).padding(.vertical, 2).background(Tone.attentionFill, in: Capsule())
                    }
                }
                Text(proposed.content).textRole(.body).foregroundStyle(Tone.text)
                HStack(spacing: Space.s) {
                    Button(String(localized: "Use", comment: "Memory proposal: take the run's words")) { Task { await decide(note, take: true) } }
                        .buttonStyle(PrimaryButtonStyle())
                    Button(String(localized: "Drop", comment: "Memory proposal: keep the owner's words")) { Task { await decide(note, take: false) } }
                        .buttonStyle(SecondaryButtonStyle())
                }
                .disabled(deciding == note.id)
            }
            .padding(Space.groupedGutter)
            .accessibilityElement(children: .contain)
        }
    }
}
