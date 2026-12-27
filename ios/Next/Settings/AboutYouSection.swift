import DotEngine
import SwiftUI

/// What a note about the owner is, by its kind (item 2297).
func aboutKindWord(_ kind: String?) -> String {
    switch kind {
    case "profile": String(localized: "About you", comment: "Memory: a note about who the owner is (kind profile)")
    case "rule": String(localized: "Rule", comment: "Memory: a note of how the owner wants things done (kind rule)")
    case "fact": String(localized: "Fact", comment: "Memory: a note of what is so for the owner (kind fact)")
    default: kind ?? ""
    }
}

/// Memory's notes about you (item 2297), under the owner's lines, the phone's side of the web's Memory › What Dot knows
/// about you: the notes of kind `profile`, `rule`, then `fact`, each the one changed last first. A note a task saved while
/// reading a page is handed to no task until the owner says it is right, so it stands whole: **Right** says so in one
/// tap (`POST /api/memories/{id}/vouch`), **Edit** opens the note's editor and **Forget** sends it to the trash. Any
/// other note is a short row that opens (item 4132).
struct AboutYouNotesSection: View {
    let notes: [MemoryNote]
    /// The note whose Right is on its way, if any.
    let deciding: String?
    let right: (MemoryNote) -> Void
    let open: (MemoryNote) -> Void
    let edit: (MemoryNote) -> Void
    let forget: (MemoryNote) -> Void
    @Environment(\.locale) private var locale: Locale

    var body: some View {
        GroupedSection(
            header: String(localized: "Notes about you", comment: "Memory section: the notes about the owner (item 2297)"),
            footer: String(
                localized: "What tasks saved about who you are, newest first. A note saved from a page Dot read is not handed to tasks until you say it is right.",
                comment: "Memory: what the notes about the owner are")
        ) {
            if notes.isEmpty {
                Text(String(localized: "No notes about you yet. Dot saves them as it learns who you are.", comment: "Memory: no notes about the owner"))
                    .textRole(.body).foregroundStyle(Tone.secondary)
                    .frame(maxWidth: .infinity, alignment: .leading).padding(Space.groupedGutter)
            }
            ForEach(notes) { note in
                if note.tainted {
                    card(note)
                } else {
                    MemoryNoteRow(note: note) { open(note) }
                        .accessibilityIdentifier("memory.aboutNote")
                }
            }
        }
    }

    /// A note saved from a page, whole: the owner judges its words.
    private func card(_ note: MemoryNote) -> some View {
        VStack(alignment: .leading, spacing: Space.s) {
            Text(note.content).textRole(.body).foregroundStyle(Tone.text).frame(maxWidth: .infinity, alignment: .leading)
            Text(verbatim: "\(aboutKindWord(note.kind)) · \(Date(timeIntervalSince1970: note.updatedAt).formatted(.relative(presentation: .named).locale(locale)))")
                .textRole(.footnote).foregroundStyle(Tone.secondary)
            HStack(alignment: .firstTextBaseline, spacing: Space.xs) {
                Symbol(name: "exclamationmark.triangle", context: .status)
                Text(String(localized: "Saved from a page Dot read — is it right?", comment: "Memory: a note about the owner a task saved while reading a page"))
                    .textRole(.footnote)
            }
            .foregroundStyle(Tone.warn)
            .accessibilityElement(children: .combine)
            ViewThatFits(in: .horizontal) {
                HStack(spacing: Space.s) { buttons(note) }
                VStack(alignment: .leading, spacing: Space.s) { buttons(note) }
            }
            .disabled(deciding == note.id)
        }
        .padding(Space.groupedGutter)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("memory.aboutNote")
    }

    @ViewBuilder private func buttons(_ note: MemoryNote) -> some View {
        Button(String(localized: "Right", comment: "Memory: says a note about the owner is right as it stands")) { right(note) }
            .buttonStyle(PrimaryButtonStyle())
            .accessibilityIdentifier("memory.rightNote")
        Button(String(localized: "Edit", comment: "Schedule menu: edit")) { edit(note) }
            .buttonStyle(SecondaryButtonStyle())
        Button(String(localized: "Forget", comment: "Memory: sends a note to the trash")) { forget(note) }
            .buttonStyle(SecondaryButtonStyle())
    }
}

extension View {
    /// Asks before a note goes to the trash.
    func forgetQuestion(_ note: Binding<MemoryNote?>, forget: @escaping @MainActor (MemoryNote) async -> Void) -> some View {
        confirmationDialog(
            String(localized: "Forget this note?", comment: "Memory: confirm forgetting a note"),
            isPresented: Binding(get: { note.wrappedValue != nil }, set: { if !$0 { note.wrappedValue = nil } }), titleVisibility: .visible, presenting: note.wrappedValue
        ) { asked in
            Button(String(localized: "Forget", comment: "Memory: sends a note to the trash"), role: .destructive) { Task { await forget(asked) } }
        } message: { _ in
            Text(String(localized: "It goes to the trash, where it can be restored for a while.", comment: "Memory: what forgetting does"))
        }
    }
}

/// Memory › About you (items 2211, 2297 and 4132): Dot's and the owner's lines, then the notes about the owner, apart
/// from what Dot learned.
struct MemoryAboutPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var about: Loadable<AboutYouNotes> = .loading
    @State private var opened: MemoryNote?
    @State private var editing: MemoryNote?
    @State private var forgetting: MemoryNote?
    @State private var deciding: String?
    @State private var notice: String?
    @State private var problem: SettingsFailure?
    /// Which read is the newest asked for (item 3995), as on the Memory page.
    @State private var reads = PageReads()

    var body: some View {
        SettingsScroll(title: String(localized: "About you", comment: "Memory: a note about who the owner is (kind profile)")) {
            if let problem { FailureBanner(failure: problem, retry: nil) }
            if let notice { MemoryNotice(words: notice) }
            OwnerLinesSection()
            switch about {
            case .loaded(let read):
                AboutYouNotesSection(
                    notes: read.notes, deciding: deciding,
                    right: { note in Task { await vouch(note) } },
                    open: { note in opened = note },
                    edit: { note in editing = note },
                    forget: { note in forgetting = note })
            // A Mac older than item 2297 has no notes about you to show; your lines are there.
            case .failed(.daemonTooOld), .loading: EmptyView()
            case .failed(let failure): FailureBanner(failure: failure, retry: { Task { await load() } })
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

    private func load() async {
        guard let fresh: Loadable<AboutYouNotes> = await $reads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.aboutYou() }
        }) else { return }
        about = fresh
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
        await load()
        deciding = nil
    }

    private func apply(_ change: NoteChange, to note: MemoryNote) async -> SettingsFailure? {
        if let failure = await changeNote(model, change, to: note) { return failure }
        problem = nil
        notice = nil
        await load()
        return nil
    }
}
