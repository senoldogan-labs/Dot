import DotEngine
import SwiftUI

// MARK: Memory (items 1759, 1773)

/// Tags as typed: split at commas, trimmed, blanks dropped, each once (pure; the web's `parseTags`).
func parsedTags(_ text: String) -> [String] {
    var seen: [String] = []
    for part in text.split(separator: ",") {
        let tag: String = part.trimmingCharacters(in: .whitespaces)
        if !tag.isEmpty, !seen.contains(tag) { seen.append(tag) }
    }
    return seen
}

/// The notes read so far, and how many there are in all.
struct NotesState: Sendable {
    let items: [MemoryNote]
    let total: Int
    let sections: [String: String]
    let resting: Set<String>
}

/// Settings › Access › Memory is one document grouped like the web. It still shows owner lines, proposals and trash,
/// which use the same notes and editing tools.
struct MemoryPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var proposals: Loadable<[MemoryNote]> = .loading
    @State private var waiting: Loadable<[WaitingNote]> = .loading
    @State private var notes: Loadable<NotesState> = .loading
    @State private var query: String = ""
    @State private var hits: Loadable<[MemoryHit]>?
    @State private var opened: MemoryNote?
    @State private var problem: SettingsFailure?
    @State private var deciding: String?
    @State private var adding: Bool = false
    @State private var notice: String?
    @State private var about: Loadable<AboutYouNotes> = .loading
    @State private var embeddings: Loadable<MemoryEmbeddingsView> = .loading
    @State private var switchingEmbeddings: Bool = false
    @State private var editingAbout: MemoryNote?
    @State private var forgetting: MemoryNote?
    /// Which read of each part is the newest asked for (item 3995): a pull's read is never cancelled, so an older answer
    /// landing after a newer ask must not write over it. Each part counts its own, so that a search or a change to one
    /// part never drops the read of another, which nothing would ask for again.
    @State private var waitingReads = PageReads()
    @State private var noteReads = PageReads()
    @State private var aboutReads = PageReads()
    @State private var embeddingReads = PageReads()
    @State private var proposalReads = PageReads()
    @State private var hitReads = PageReads()

    private let pageSize: Int = 30
    @Environment(\.dynamicTypeSize) private var typeSize: DynamicTypeSize

    var body: some View {
        SettingsScroll(title: String(localized: "Memory", comment: "Settings row")) {
            if let problem { FailureBanner(failure: problem, retry: nil) }
            if let notice {
                Text(notice).textRole(.footnote).foregroundStyle(Tone.secondary).frame(maxWidth: .infinity, alignment: .leading).padding(.horizontal, Space.groupedGutter)
            }
            Text(String(localized: "This is what Dot remembers. At the start of a conversation, Dot looks here for what fits. A nightly tidy sets aside exact copies and old expired notes. You can edit anything below or ask Dot to forget it.", comment: "Memory: explanation at the top of the document"))
                .textRole(.body).foregroundStyle(Tone.secondary).frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, Space.groupedGutter)
            waitingNotes
            GroupedSection(header: nil, footer: nil) {
                HStack(spacing: Space.s) {
                    Symbol(name: "magnifyingglass", context: .row).foregroundStyle(Tone.secondary)
                    TextField(String(localized: "Search what Dot remembers", comment: "Memory: the search field"), text: $query)
                        .submitLabel(.search).textRole(.body)
                        .onSubmit { Task { await search() } }
                        .onChange(of: query) { if query.isEmpty { clearSearch() } }
                }
                .padding(.horizontal, Space.groupedGutter).frame(minHeight: Metric.row)
            }
            if let hits {
                LoadedPage(state: hits, retry: { Task { await search() } }) { found in
                    if found.isEmpty {
                        SearchEmptyState(query: query)
                    } else {
                        GroupedSection(header: String(localized: "\(found.count) notes", comment: "Memory: the number of search hits"), footer: nil) {
                            ForEach(found, id: \.record.id) { hit in noteRow(hit.record) }
                        }
                    }
                }
            } else {
                LoadedPage(state: notes, retry: { Task { await loadNotes(count: pageSize) } }) { state in
                    if state.items.isEmpty {
                        EmptyState(
                            title: String(localized: "Nothing remembered yet", comment: "Memory: no notes"), systemImage: "brain",
                            detail: String(localized: "Ask Dot to remember something during a task.", comment: "Memory: how a note is made"), actionTitle: nil, action: {}).fillsScrollPage()
                    } else {
                        ForEach(MemorySection.allCases, id: \.self) { section in
                            let entries = section.notes(in: state.items, sections: state.sections, resting: state.resting)
                            if !entries.isEmpty {
                                GroupedSection(header: sectionTitle(section), footer: nil) {
                                    ForEach(entries) { note in noteRow(note, inDocument: section != .resting) }
                                }
                            }
                        }
                        if state.items.count < state.total {
                            GroupedSection(header: nil, footer: nil) {
                                Button { Task { await loadNotes(count: state.items.count + pageSize) } } label: {
                                    ListRow(systemImage: nil, title: String(localized: "Show more notes", comment: "Memory: reads the next notes"), description: nil, accessory: .none)
                                }
                                .buttonStyle(RowPressStyle())
                            }
                        }
                    }
                }
            }
            OwnerLinesSection()
            switch about {
            case .loaded(let notes):
                AboutYouNotesSection(
                    about: notes, deciding: deciding,
                    right: { note in Task { await vouch(note) } },
                    edit: { note in editingAbout = note },
                    forget: { note in forgetting = note })
            // A Mac older than item 2297 has no notes about you to show; the rest of the page is there.
            case .failed(.daemonTooOld), .loading: EmptyView()
            case .failed(let failure): FailureBanner(failure: failure, retry: { Task { await loadAbout() } })
            }
            LoadedPage(state: proposals, retry: { Task { await load() } }) { list in
                GroupedSection(
                    header: String(localized: "Proposed changes", comment: "Memory: runs' rewrites of the owner's notes"),
                    footer: list.isEmpty
                        ? String(localized: "None waits. When a task wants to change a note you wrote, it waits here.", comment: "Memory: no proposals")
                        : String(localized: "A task wants to change a note you wrote or approved. Your words stay until you choose.", comment: "Memory: what a proposal is")
                ) {
                    ForEach(list) { note in proposalCard(note) }
                }
            }
            switch embeddings {
            case .loaded(let state):
                embeddingsSection(state)
            case .failed(.daemonTooOld), .loading: EmptyView()
            case .failed(let failure): FailureBanner(failure: failure, retry: { Task { await loadEmbeddings() } })
            }
            GroupedSection(header: nil, footer: String(localized: "A forgotten note waits here for a while, and can be brought back.", comment: "Memory: what the trash is")) {
                NavigationLink(value: SettingsPage.memoryTrash) {
                    ListRow(systemImage: "trash", title: String(localized: "Trash", comment: "Memory: the notes that were forgotten"), description: nil, accessory: .chevron)
                }
                .buttonStyle(RowPressStyle())
            }
        }
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button { adding = true } label: { AppLabel(String(localized: "New note", comment: "Memory: adds a note"), systemImage: "plus", textStyle: .body) }
            }
        }
        .sheet(item: $opened) { note in
            MemoryNoteSheet(note: note, startsEditing: false) { change in await apply(change, to: note) }
        }
        .sheet(item: $editingAbout) { note in
            MemoryNoteSheet(note: note, startsEditing: true) { change in await apply(change, to: note) }
        }
        .confirmationDialog(
            String(localized: "Forget this note?", comment: "Memory: confirm forgetting a note"),
            isPresented: Binding(get: { forgetting != nil }, set: { if !$0 { forgetting = nil } }), titleVisibility: .visible, presenting: forgetting
        ) { note in
            Button(String(localized: "Forget", comment: "Memory: sends a note to the trash"), role: .destructive) {
                Task {
                    if let failure = await apply(.forget, to: note) { problem = failure }
                }
            }
        } message: { _ in
            Text(String(localized: "It goes to the trash, where it can be restored for a while.", comment: "Memory: what forgetting does"))
        }
        .sheet(isPresented: $adding) {
            MemoryNewNoteSheet { write in await add(write) }
        }
        .task { await load() }
        .pullsToRefresh { await load() }
    }

    /// Nothing stands here while no note waits (or on a Mac too old to hold any).
    @ViewBuilder private var waitingNotes: some View {
        switch waiting {
        case .loaded(let notes) where !notes.isEmpty:
            WaitingNotesSection(
                notes: notes, deciding: deciding,
                save: { note in Task { await saveWaiting(note) } },
                dismiss: { note in Task { await dismissWaiting(note) } })
        case .loaded, .loading, .failed(.daemonTooOld): EmptyView()
        case .failed(let failure): FailureBanner(failure: failure, retry: { Task { await loadWaiting() } })
        }
    }

    private func loadWaiting() async {
        guard let fresh: Loadable<[WaitingNote]> = await $waitingReads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.waitingNotes() }
        }) else { return }
        waiting = fresh
    }

    private func saveWaiting(_ note: WaitingNote) async {
        await settle(note) { api throws(DaemonRequestError) in try await api.saveWaitingNote(note) }
        await loadNotes(count: max(notes.value?.items.count ?? pageSize, pageSize))
    }

    private func dismissWaiting(_ note: WaitingNote) async {
        await settle(note) { api throws(DaemonRequestError) in try await api.dismissWaitingNote(note) }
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

    private func embeddingsSection(_ state: MemoryEmbeddingsView) -> some View {
        GroupedSection(
            header: nil,
            footer: state.restartNeeded
                ? String(localized: "Restart Dot on your Mac for this change to take effect.", comment: "Memory: memory embeddings changed and waits for a daemon restart")
                : String(localized: "Changes take effect after Dot restarts.", comment: "Memory: changing memory embeddings requires restarting Dot")
        ) {
            ToggleRow(
                systemImage: nil,
                title: String(localized: "Memory embeddings", comment: "Memory: switch for finding notes by meaning"),
                description: String(localized: "When off, search falls back to words only and nothing is deleted.", comment: "Memory: what turning off memory embeddings changes"),
                isOn: Binding(get: { state.embedEnabled }, set: { on in Task { await switchEmbeddings(on) } }), footnote: nil
            )
            .disabled(switchingEmbeddings)
            .accessibilityIdentifier("memory.embeddings")
        }
    }

    private func sectionTitle(_ section: MemorySection) -> String {
        switch section {
        case .facts: String(localized: "Facts", comment: "Memory document: factual notes heading")
        case .preferences: String(localized: "Preferences", comment: "Memory document: preferences heading")
        case .commitments: String(localized: "Commitments", comment: "Memory document: commitments heading")
        case .resting: String(localized: "Resting", comment: "Memory: notes not normally recalled")
        }
    }

    private func noteRow(_ note: MemoryNote, inDocument: Bool = false) -> some View {
        Button { opened = note } label: {
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(note.content).textRole(.body).foregroundStyle(Tone.text).lineLimit(inDocument || typeSize.isAccessibilitySize ? nil : 2).multilineTextAlignment(.leading)
                if note.pinnedAt != nil || !note.tags.isEmpty {
                    Text(((note.pinnedAt != nil ? [String(localized: "Pinned", comment: "Memory: a pinned note")] : []) + note.tags.prefix(3).map { "#\($0)" }).joined(separator: " · "))
                        .textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(typeSize.isAccessibilitySize ? nil : 1)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, Space.groupedGutter).padding(.vertical, Space.s)
            .frame(minHeight: Metric.row)
            .contentShape(Rectangle())
        }
        .buttonStyle(RowPressStyle())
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

    private func load() async {
        notice = nil
        await loadWaiting()
        await loadNotes(count: max(notes.value?.items.count ?? pageSize, pageSize))
        await loadAbout()
        await loadEmbeddings()
        await loadProposals()
        if hits != nil { await search() }
    }

    private func loadAbout() async {
        guard let fresh: Loadable<AboutYouNotes> = await $aboutReads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.aboutYou() }
        }) else { return }
        about = fresh
    }

    private func loadEmbeddings() async {
        guard let fresh: Loadable<MemoryEmbeddingsView> = await $embeddingReads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.memoryEmbeddings() }
        }) else { return }
        embeddings = fresh
    }

    private func loadProposals() async {
        guard let fresh: Loadable<[MemoryNote]> = await $proposalReads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.proposedNotes() }
        }) else { return }
        proposals = fresh
    }

    private func switchEmbeddings(_ on: Bool) async {
        guard !switchingEmbeddings else { return }
        switchingEmbeddings = true
        defer { switchingEmbeddings = false }
        let result: Result<MemoryEmbeddingsView, SettingsFailureBox> = await model.write({ api throws(DaemonRequestError) in try await api.setMemoryEmbeddings(on) })
        _ = embeddingReads.begin()
        switch result {
        case .success(let saved):
            problem = nil
            embeddings = .loaded(saved)
        case .failure(let box):
            problem = box.failure
        }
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
        await loadNotes(count: max(notes.value?.items.count ?? pageSize, pageSize))
        deciding = nil
    }

    /// Reads the first `count` notes, the newest change first, in pages of at most 200 (the daemon's most).
    private func loadNotes(count: Int) async {
        let mine: Int = noteReads.begin()
        var items: [MemoryNote] = []
        var sections: [String: String] = [:]
        var resting: Set<String> = []
        var total: Int = 0
        repeat {
            let offset: Int = items.count
            let limit: Int = min(count - offset, 200)
            let read: Loadable<MemoryList> = await model.read { api throws(DaemonRequestError) in try await api.memories(limit: limit, offset: offset, order: .changed) }
            guard noteReads.accepts(mine) else { return }
            switch read {
            case .loaded(let list):
                items += list.items
                sections.merge(list.sections ?? [:]) { _, newer in newer }
                resting.formUnion(list.resting)
                total = list.total
                if list.items.isEmpty { total = items.count }
            case .failed(let failure):
                notes = .failed(failure)
                return
            case .loading:
                return
            }
        } while items.count < min(count, total)
        notes = .loaded(NotesState(items: items, total: total, sections: sections, resting: resting))
    }

    private func search() async {
        let words: String = query.trimmingCharacters(in: .whitespaces)
        guard !words.isEmpty else { return clearSearch() }
        hits = .loading
        guard let fresh: Loadable<[MemoryHit]> = await $hitReads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.searchMemory(words, limit: 30) }
        }) else { return }
        hits = fresh
    }

    /// An emptied field shows the notes again; the answer of a search still on its way lands nowhere.
    private func clearSearch() {
        _ = hitReads.begin()
        hits = nil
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
            await loadNotes(count: max(notes.value?.items.count ?? pageSize, pageSize))
        case .failure(let box):
            problem = box.failure
            await loadProposals()
        }
        deciding = nil
    }

    /// Does what the open note's sheet asked; `nil` when the Mac did it (the sheet closes), else why not.
    private func apply(_ change: NoteChange, to note: MemoryNote) async -> SettingsFailure? {
        let id: String = note.id
        let shown = note.updatedAt
        let result: Result<MemoryNote, SettingsFailureBox> =
            switch change {
            case .edit(let write): await model.write { api throws(DaemonRequestError) in try await api.editMemory(id, note: write, updatedAt: shown) }
            case .forget: await model.write { api throws(DaemonRequestError) in try await api.forgetMemory(id, updatedAt: shown) }
            case .pin(let pinned): await model.write { api throws(DaemonRequestError) in try await api.pinMemory(id, pinned: pinned) }
            }
        switch result {
        case .success:
            problem = nil
            notice = nil
            await loadAbout()
            await loadNotes(count: max(notes.value?.items.count ?? pageSize, pageSize))
            if hits != nil { await search() }
            return nil
        case .failure(let box): return box.failure
        }
    }

    /// Saves a note the owner wrote; `nil` when the Mac kept it (the sheet closes), else why not.
    private func add(_ write: MemoryWrite) async -> SettingsFailure? {
        let result: Result<SavedNote, SettingsFailureBox> = await model.write { api throws(DaemonRequestError) in try await api.addMemory(write) }
        switch result {
        case .success(let saved):
            problem = nil
            notice = saved.created ? nil : String(localized: "Dot already had a note with these words.", comment: "Memory: the note added was already held")
            await loadNotes(count: max(notes.value?.items.count ?? pageSize, pageSize))
            if hits != nil { await search() }
            return nil
        case .failure(let box): return box.failure
        }
    }
}

/// What the open note's sheet asks of the Mac.
enum NoteChange: Sendable {
    case edit(MemoryWrite)
    case forget
    case pin(Bool)
}

/// An open note: its whole words and tags; Edit (words and tags), Pin (it never rests) and Forget (to the Mac's trash,
/// after a confirmation).
struct MemoryNoteSheet: View {
    let note: MemoryNote
    /// Whether the sheet opens on the editor (a note about the owner's Edit, item 2297) rather than on the note.
    let startsEditing: Bool
    let apply: (NoteChange) async -> SettingsFailure?
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var editing: Bool = false
    @State private var content: String = ""
    @State private var tags: String = ""
    @State private var working: Bool = false
    @State private var forgetAsked: Bool = false
    @State private var problem: SettingsFailure?

    var body: some View {
        NavigationStack {
            SettingsScroll(title: editing ? String(localized: "Edit note", comment: "Memory: the edit's title") : String(localized: "Note", comment: "Memory: an open note's title")) {
                if let problem { FailureBanner(failure: problem, retry: nil) }
                if editing {
                    GroupedSection(header: String(localized: "Note", comment: "Memory: an open note's title"), footer: nil) {
                        TextField(String(localized: "Note", comment: "Memory: an open note's title"), text: $content, axis: .vertical).lineLimit(3...14).textRole(.body).padding(Space.groupedGutter)
                    }
                    GroupedSection(header: String(localized: "Tags", comment: "Memory: a note's tags"), footer: String(localized: "Optional, separated by commas.", comment: "Memory: the tags' hint")) {
                        TextField(String(localized: "Tags", comment: "Memory: a note's tags"), text: $tags).textRole(.body).autocorrectionDisabled().textInputAutocapitalization(.never)
                            .padding(.horizontal, Space.groupedGutter).frame(minHeight: Metric.row)
                    }
                } else {
                    GroupedSection(header: nil, footer: nil) {
                        Text(note.content).textRole(.body).foregroundStyle(Tone.text).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading).padding(Space.groupedGutter)
                        if !note.tags.isEmpty {
                            Text(note.tags.map { "#\($0)" }.joined(separator: " ")).textRole(.footnote).foregroundStyle(Tone.secondary).padding([.horizontal, .bottom], Space.groupedGutter)
                        }
                    }
                    GroupedSection(header: nil, footer: nil) {
                        Button { editing = true } label: {
                            ListRow(systemImage: nil, title: String(localized: "Edit", comment: "Schedule menu: edit"), description: nil, accessory: .none)
                        }
                        .buttonStyle(RowPressStyle())
                        .accessibilityIdentifier("memory.note.edit")
                        Button { Task { await run(.pin(note.pinnedAt == nil)) } } label: {
                            ListRow(
                                systemImage: nil,
                                title: note.pinnedAt == nil ? String(localized: "Pin", comment: "Memory: a pinned note never rests") : String(localized: "Unpin", comment: "Memory: takes the pin off a note"),
                                description: nil, accessory: .none)
                        }
                        .buttonStyle(RowPressStyle())
                        .accessibilityIdentifier("memory.note.pin")
                        Button { forgetAsked = true } label: {
                            ListRow(systemImage: nil, title: String(localized: "Forget", comment: "Memory: sends a note to the trash"), description: nil, accessory: .none)
                        }
                        .buttonStyle(RowPressStyle())
                        .accessibilityIdentifier("memory.note.forget")
                    }
                    .disabled(working)
                }
            }
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button { if editing { editing = false } else { dismiss() } } label: { AppLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), systemImage: "xmark", textStyle: .body) }
                }
                if editing {
                    ToolbarItem(placement: .confirmationAction) {
                        Button {
                            Task { await run(.edit(MemoryWrite(content: content.trimmingCharacters(in: .whitespacesAndNewlines), tags: parsedTags(tags)))) }
                        } label: { AppLabel(String(localized: "Save", comment: "Edit sheet toolbar: keeps the edits"), systemImage: "checkmark", textStyle: .body) }
                        .disabled(working || content.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    }
                }
            }
            .confirmationDialog(String(localized: "Forget this note?", comment: "Memory: confirm forgetting a note"), isPresented: $forgetAsked, titleVisibility: .visible) {
                Button(String(localized: "Forget", comment: "Memory: sends a note to the trash"), role: .destructive) { Task { await run(.forget) } }
            } message: {
                Text(String(localized: "It goes to the trash, where it can be restored for a while.", comment: "Memory: what forgetting does"))
            }
        }
        .presentationDetents([.medium, .large])
        .interactiveDismissDisabled(working)
        .onAppear {
            content = note.content
            tags = note.tags.joined(separator: ", ")
            editing = startsEditing
        }
    }

    private func run(_ change: NoteChange) async {
        working = true
        problem = await apply(change)
        working = false
        if problem == nil { dismiss() }
    }
}

/// A note the owner writes: its words, and tags separated by commas. The Mac keeps it as the owner's own.
struct MemoryNewNoteSheet: View {
    let save: (MemoryWrite) async -> SettingsFailure?
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var content: String = ""
    @State private var tags: String = ""
    @State private var working: Bool = false
    @State private var problem: SettingsFailure?

    private var words: String { content.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        NavigationStack {
            SettingsScroll(title: String(localized: "New note", comment: "Memory: adds a note")) {
                if let problem { FailureBanner(failure: problem, retry: nil) }
                GroupedSection(header: String(localized: "Note", comment: "Memory: an open note's title"), footer: nil) {
                    TextField(String(localized: "What should Dot remember?", comment: "Memory: the new note's field"), text: $content, axis: .vertical)
                        .lineLimit(3...14).textRole(.body).padding(Space.groupedGutter)
                }
                GroupedSection(header: String(localized: "Tags", comment: "Memory: a note's tags"), footer: String(localized: "Optional, separated by commas.", comment: "Memory: the tags' hint")) {
                    TextField(String(localized: "Tags", comment: "Memory: a note's tags"), text: $tags).textRole(.body).autocorrectionDisabled().textInputAutocapitalization(.never)
                        .padding(.horizontal, Space.groupedGutter).frame(minHeight: Metric.row)
                }
            }
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button { dismiss() } label: { AppLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), systemImage: "xmark", textStyle: .body) }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button { Task { await run() } } label: { AppLabel(String(localized: "Save", comment: "Edit sheet toolbar: keeps the edits"), systemImage: "checkmark", textStyle: .body) }
                        .disabled(working || words.isEmpty)
                }
            }
        }
        .presentationDetents([.medium, .large])
        .interactiveDismissDisabled(working)
    }

    private func run() async {
        working = true
        problem = await save(MemoryWrite(content: words, tags: parsedTags(tags)))
        working = false
        if problem == nil { dismiss() }
    }
}

/// Settings › Access › Memory › Trash: the notes the owner forgot, the newest first, each with when it is deleted for good; a tap
/// opens it to Restore (the web's Restore; Delete for good stays the Mac's).
struct MemoryTrashPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.locale) private var locale: Locale
    @State private var trash: Loadable<MemoryTrash> = .loading
    @State private var opened: TrashedNote?
    @State private var problem: SettingsFailure?
    /// Which read is the newest asked for (item 3995), as on the Memory page.
    @State private var reads = PageReads()
    @Environment(\.dynamicTypeSize) private var typeSize: DynamicTypeSize

    var body: some View {
        SettingsScroll(title: String(localized: "Trash", comment: "Memory: the notes that were forgotten")) {
            if let problem { FailureBanner(failure: problem, retry: nil) }
            LoadedPage(state: trash, retry: { Task { await load() } }) { view in
                if view.items.isEmpty {
                    EmptyState(
                        title: String(localized: "The trash is empty", comment: "Memory: no forgotten notes"), systemImage: "trash",
                        detail: String(localized: "A note you forget waits here, and can be brought back.", comment: "Memory: what the trash holds"), actionTitle: nil, action: {}
                    ).fillsScrollPage()
                } else {
                    GroupedSection(
                        header: String(localized: "\(view.total) notes", comment: "Memory: the number of notes"),
                        footer: String(localized: "A forgotten note waits \(view.trashDays) days here, then it is deleted for good.", comment: "Memory: how long the trash keeps a note")
                    ) {
                        ForEach(view.items) { item in row(item) }
                    }
                }
            }
        }
        .sheet(item: $opened) { item in
            TrashedNoteSheet(item: item) { await restore(item) }
        }
        .task { await load() }
        .pullsToRefresh { await load() }
    }

    private func row(_ item: TrashedNote) -> some View {
        Button { opened = item } label: {
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(item.record.content).textRole(.body).foregroundStyle(Tone.text).lineLimit(typeSize.isAccessibilitySize ? nil : 2).multilineTextAlignment(.leading)
                Text(forgotten(item)).textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(typeSize.isAccessibilitySize ? nil : 1)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, Space.groupedGutter).padding(.vertical, Space.s)
            .frame(minHeight: Metric.row)
            .contentShape(Rectangle())
        }
        .buttonStyle(RowPressStyle())
    }

    private func forgotten(_ item: TrashedNote) -> String {
        String(localized: "Forgotten \(Date(timeIntervalSince1970: item.trashedAt).formatted(.relative(presentation: .named).locale(locale)))", comment: "Memory trash: when the note was forgotten")
    }

    private func load() async {
        guard let fresh: Loadable<MemoryTrash> = await $reads.newest({ await model.read { api throws(DaemonRequestError) in try await api.memoryTrash() } }) else { return }
        trash = fresh
    }

    /// Brings the note back; `nil` when the Mac did it (the sheet closes), else why not.
    private func restore(_ item: TrashedNote) async -> SettingsFailure? {
        let id: String = item.record.id
        let result: Result<MemoryNote, SettingsFailureBox> = await model.write { api throws(DaemonRequestError) in try await api.restoreMemory(id) }
        switch result {
        case .success:
            problem = nil
            await load()
            return nil
        case .failure(let box): return box.failure
        }
    }
}

/// A forgotten note: its whole words and tags, when it goes for good, and Restore.
struct TrashedNoteSheet: View {
    let item: TrashedNote
    let restore: () async -> SettingsFailure?
    @Environment(\.dismiss) private var dismiss: DismissAction
    @Environment(\.locale) private var locale: Locale
    @State private var working: Bool = false
    @State private var problem: SettingsFailure?

    var body: some View {
        NavigationStack {
            SettingsScroll(title: String(localized: "Note", comment: "Memory: an open note's title")) {
                if let problem { FailureBanner(failure: problem, retry: nil) }
                GroupedSection(
                    header: nil,
                    footer: String(localized: "Deleted for good \(Date(timeIntervalSince1970: item.purgedAt).formatted(.relative(presentation: .named).locale(locale))).", comment: "Memory trash: when the note goes for good")
                ) {
                    Text(item.record.content).textRole(.body).foregroundStyle(Tone.text).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading).padding(Space.groupedGutter)
                    if !item.record.tags.isEmpty {
                        Text(item.record.tags.map { "#\($0)" }.joined(separator: " ")).textRole(.footnote).foregroundStyle(Tone.secondary).padding([.horizontal, .bottom], Space.groupedGutter)
                    }
                }
                GroupedSection(header: nil, footer: nil) {
                    Button { Task { await run() } } label: {
                        ListRow(systemImage: nil, title: String(localized: "Restore", comment: "Memory: brings a forgotten note back"), description: nil, accessory: .none)
                    }
                    .buttonStyle(RowPressStyle())
                    .disabled(working)
                }
            }
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button { dismiss() } label: { AppLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), systemImage: "xmark", textStyle: .body) }
                }
            }
        }
        .presentationDetents([.medium, .large])
        .interactiveDismissDisabled(working)
    }

    private func run() async {
        working = true
        problem = await restore()
        working = false
        if problem == nil { dismiss() }
    }
}
