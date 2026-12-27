import DotEngine
import SwiftUI

// MARK: Saved (item 2870)

/// When a saved output or revision changed, in words (pure): "yesterday", "3 days ago".
func savedWhen(_ time: Double, locale: Locale) -> String {
    Date(timeIntervalSince1970: time).formatted(.relative(presentation: .named).locale(locale))
}

/// The line under a saved page's title in the list: its current revision and when it changed (pure).
func savedMeta(_ output: SavedOutput, locale: Locale) -> String {
    if output.kind != "page" { return savedWhen(output.updatedAt, locale: locale) }
    return String(localized: "Revision \(output.revision), changed \(savedWhen(output.updatedAt, locale: locale))", comment: "Saved: the line under a saved page; the arguments are its current revision and when it changed")
}

/// A revision's name in the picker, by how it came to be: saved, updated by Dot (it showed the page again) or restored
/// from an earlier one; the current one says so (pure).
func savedRevisionWords(_ revision: SavedRevision, current: Int, locale: Locale) -> String {
    let when: String = savedWhen(revision.createdAt, locale: locale)
    let words: String
    switch revision.source {
    case "update": words = String(localized: "Revision \(revision.revision), updated by Dot \(when)", comment: "Saved: a revision Dot made by showing the page again; the arguments are its number and when")
    case "restore": words = String(localized: "Revision \(revision.revision), restored \(when)", comment: "Saved: a revision made by restoring an earlier one; the arguments are its number and when")
    default: words = String(localized: "Revision \(revision.revision), saved \(when)", comment: "Saved: the revision made when the owner saved the page; the arguments are its number and when")
    }
    return revision.revision == current ? String(localized: "\(words) (current)", comment: "Saved: marks the revision that is the page now; the argument is its name") : words
}

/// Whether Restore is offered: only for a revision that is not the current one (pure).
func savedCanRestore(viewing: Int, current: Int) -> Bool { viewing != current }

/// A restore answered 409: another change came between the owner's look and their tap, so nothing was written (pure).
func savedRestoreWasStale(_ error: DaemonRequestError) -> Bool { error.statusCode == 409 }

/// A missing copy is already removed. An unknown route is not: that Mac needs an update.
func savedRemovalFailure(_ error: DaemonRequestError) -> SettingsFailure? {
    error.statusCode == 404 && error.detail == "saved output not found" ? nil : settingsFailure(error)
}

/// The saved outputs for a search: the daemon keeps the order, the pinned ones first, then the latest changed (pure).
func savedQuery(_ text: String) -> String { text.trimmingCharacters(in: .whitespacesAndNewlines) }

/// Only the newest read of the current search may publish, even if an old search text comes back.
struct SavedReads {
    private var generation = 0
    private(set) var searchVersion = 0

    mutating func changedSearch() {
        searchVersion += 1
        generation += 1
    }

    mutating func begin(_ search: String) -> (generation: Int, query: String) {
        generation += 1
        return (generation, savedQuery(search))
    }

    func accepts(_ read: (Int, String), search: String) -> Bool {
        read == (generation, savedQuery(search))
    }
}

/// Pin and remove share a notice and a refresh. A second gesture must not start another write until both finish.
struct SavedWrite {
    private(set) var id: String?

    mutating func claim(_ id: String) -> Bool {
        guard self.id == nil else { return false }
        self.id = id
        return true
    }

    mutating func finish() { id = nil }
}

// MARK: The list

/// Settings › Saved: the pages the owner saved from a chat, the pinned ones first, searched by title; a row opens the page
/// with its revisions. As the web's Saved list.
struct SavedPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.locale) private var locale: Locale
    @State private var state: Loadable<[SavedOutput]> = .loading
    @State private var search: String = ""
    @State private var reads = SavedReads()
    @State private var removing: SavedOutput?
    @State private var write = SavedWrite()
    @State private var problem: SettingsFailure?

    private var title: String { String(localized: "Saved", comment: "Settings row and page: the pages the owner saved from a chat") }

    var body: some View {
        VStack(spacing: 0) {
            if let problem {
                FailureBanner(failure: problem, retry: nil)
                    .padding(Space.groupedGutter)
            }
            switch state {
            case .loading:
                feedback {
                    LoadingState(message: String(localized: "Reading your Mac…", comment: "Settings: a page waits for its first read"))
                }
            case .failed(let failure):
                feedback {
                    FailureBanner(failure: failure, retry: { Task { await load() } })
                }
            case .loaded(let outputs):
                if !outputs.isEmpty {
                    outputList(outputs)
                } else if savedQuery(search).isEmpty {
                    feedback {
                        EmptyState(
                            title: String(localized: "No saved items yet", comment: "Saved: empty"), systemImage: "bookmark",
                            detail: String(localized: "Save photos, files and pages from chats to find them here.", comment: "Saved: empty"), actionTitle: nil, action: {})
                    }
                } else {
                    feedback { SearchEmptyState(query: savedQuery(search)) }
                }
            }
        }
        .scrollEdgeEffectStyle(.hard, for: .top)
        .background(Tone.ground)
        .navigationTitle(title)
        .navigationBarTitleDisplayMode(.inline)
        .searchable(text: Binding(get: { search }, set: { text in
            // What was found last stays until the new answer is here (item 3919); a failure gives way to the wait.
            if savedQuery(text) != savedQuery(search) {
                reads.changedSearch()
                if state.value == nil { state = .loading }
            }
            search = text
        }), placement: .navigationBarDrawer(displayMode: .always), prompt: String(localized: "Search Saved", comment: "Saved: search by name"))
        .task(id: reads.searchVersion) {
            // A pause after the last key, as the web's search.
            if !savedQuery(search).isEmpty { try? await Task.sleep(for: .milliseconds(250)) }
            if !Task.isCancelled { await load() }
        }
        .pullsToRefresh { await load() }
        .confirmationDialog(
            removing.map { String(localized: "Remove “\($0.title)” from Saved?", comment: "Saved: confirms removing a saved page; the argument is its title") } ?? "",
            isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }), titleVisibility: .visible, presenting: removing
        ) { output in
            Button(String(localized: "Remove from Saved", comment: "Saved: removes the saved page and its revisions"), role: .destructive) {
                guard write.claim(output.id) else { return }
                Task { await remove(output) }
            }
            .accessibilityIdentifier("saved.remove.confirm")
            Button(String(localized: "Cancel", comment: "Edit sheet toolbar: discards the edits"), role: .cancel) {}
        } message: { _ in
            Text(String(localized: "Its revisions are removed. The chat it came from stays.", comment: "Saved: what removing a saved page does"))
        }
    }

    // A native list sizes its cells from their contents. Page feedback belongs in its own scroll view,
    // where short content can be centred and larger content still scrolls without resizing a cell.
    private func feedback<Content: View>(@ViewBuilder _ content: () -> Content) -> some View {
        ScrollView {
            content()
                .frame(maxWidth: .infinity)
                .padding(Space.groupedGutter)
        }
        .defaultScrollAnchor(.center, for: .alignment)
    }

    private func outputList(_ outputs: [SavedOutput]) -> some View {
        List {
            Section {
                ForEach(outputs) { output in row(output) }
            } footer: {
                Text(String(localized: "When a saved page reappears in its chat, Dot saves a new revision. Open the page to view or restore earlier revisions.", comment: "Saved: what the list is"))
                    .textRole(.footnote).foregroundStyle(Tone.tertiary)
                    // The section's insets below have no room at the top: the words stood against the last row.
                    .listRowInsets(EdgeInsets(top: Space.xs, leading: Space.groupedGutter, bottom: 0, trailing: Space.groupedGutter))
            }
            .listRowInsets(EdgeInsets(top: 0, leading: Space.groupedGutter, bottom: 0, trailing: Space.s))
            .listRowBackground(Tone.card).listRowSeparator(.hidden)
        }
        .listStyle(.insetGrouped)
        .scrollContentBackground(.hidden)
    }

    private func row(_ output: SavedOutput) -> some View {
        let pinned: String = String(localized: "This page is pinned", comment: "Saved: VoiceOver on the pin of a pinned saved page")
        return NavigationLink(value: SettingsPage.savedOutput(output.id)) {
            HStack(spacing: Space.s) {
                VStack(alignment: .leading, spacing: Space.xxs) {
                    Text(verbatim: output.title).textRole(.body).foregroundStyle(Tone.text).multilineTextAlignment(.leading)
                        .accessibilityLabel(Text(verbatim: output.pinned ? "\(output.title), \(pinned)" : output.title))
                    Text(verbatim: savedMeta(output, locale: locale)).textRole(.footnote).foregroundStyle(Tone.secondary).multilineTextAlignment(.leading)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                if output.pinned {
                    Image(pen: "pin.fill").font(.footnote).foregroundStyle(Tone.secondary)
                }
            }
            .frame(minHeight: Metric.rowWithDescription)
            .contentShape(Rectangle())
        }
        .accessibilityIdentifier("saved.row.\(output.id)")
        .swipeActions(edge: .trailing, allowsFullSwipe: false) {
            // The action opens a dialog; only its confirmed button is destructive.
            Button { removing = output } label: { removeLabel }
                .accessibilityIdentifier("saved.remove.swipe.\(output.id)")
                .tint(Tone.failure).disabled(write.id != nil)
        }
        .contextMenu {
            Button {
                guard write.claim(output.id) else { return }
                Task { await pin(output) }
            } label: { AppMenuLabel(output.pinned ? String(localized: "Unpin from the top", comment: "Saved: context action that takes the pin off a saved page") : String(localized: "Pin to the top", comment: "Saved: context action that keeps a saved page at the top"), systemImage: output.pinned ? "pin.slash" : "pin") }
                .disabled(write.id != nil)
            Button(role: .destructive) { removing = output } label: { removeLabel }
                .accessibilityIdentifier("saved.remove.menu.\(output.id)")
                .disabled(write.id != nil)
        }
    }

    private var removeLabel: some View {
        AppMenuLabel(String(localized: "Remove from Saved", comment: "Saved: removes the saved page and its revisions"), systemImage: "trash")
    }

    private func load() async {
        guard !Task.isCancelled else { return }
        let ticket = reads.begin(search)
        let answer = await model.read { api throws(DaemonRequestError) in try await api.savedOutputs(matching: ticket.query) }
        guard !Task.isCancelled, reads.accepts(ticket, search: search) else { return }
        state = answer
    }

    private func pin(_ output: SavedOutput) async {
        defer { write.finish() }
        switch await model.write({ api throws(DaemonRequestError) in try await api.pinSaved(output.id, pinned: !output.pinned) }) {
        case .success: problem = nil
        case .failure(let box): problem = box.failure
        }
        await load()
    }

    private func remove(_ output: SavedOutput) async {
        defer { write.finish() }
        guard let api = model.settingsAPI else { problem = .unreachable; return }
        do throws(DaemonRequestError) {
            try await api.deleteSaved(output.id)
            problem = nil
        } catch {
            model.logger.warning("removing a saved page failed id=\(output.id, privacy: .public) error=\(String(describing: error), privacy: .public)")
            problem = savedRemovalFailure(error)
        }
        await load()
    }
}

// MARK: One saved page

/// What the viewer says after a restore.
private enum SavedNote: Equatable {
    case restored(Int)
    case changedMeanwhile
    case failed(SettingsFailure)
}

/// A saved page: the page in the sandboxed viewer the chat's pages open in, a picker of its revisions (the newest first,
/// the current one marked) and Restore, which publishes an earlier revision as the new current one. The restore names the
/// revision the owner saw as current; a change in between answers 409, nothing is written and the page is read again.
struct SavedViewerPage: View {
    let id: String
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.locale) private var locale: Locale
    @State private var state: Loadable<SavedOutputDetail> = .loading
    /// The revision shown; `nil` while the current one is.
    @State private var viewing: Int?
    @State private var restoring: Bool = false
    @State private var note: SavedNote?

    private var title: String { String(localized: "Saved", comment: "Settings row and page: the pages the owner saved from a chat") }

    var body: some View {
        Group {
            switch state {
            case .loading:
                LoadingState(message: String(localized: "Reading your Mac…", comment: "Settings: a page waits for its first read"))
            case .failed(let failure):
                ScrollView { FailureBanner(failure: failure, retry: { Task { await load() } }).padding(Space.gutter) }
            case .loaded(let detail):
                if detail.output.kind == "page" { viewer(detail) } else { savedFile(detail.output) }
            }
        }
        .background(Tone.ground)
        .navigationTitle(state.value?.output.title ?? title)
        .navigationBarTitleDisplayMode(.inline)
        .task { await load() }
    }

    private func savedFile(_ output: SavedOutput) -> some View {
        let photo = output.kind == "image"
        return VStack(spacing: Space.m) {
            if photo {
                GalleryPicture(transfer: .saved(output.id), name: output.title)
            } else {
                AppLabel(output.title, systemImage: output.kind == "video" ? "film" : "doc", textStyle: .body)
                    .font(.headline)
            }
            GalleryFileActions(transfer: .saved(output.id), name: output.title, image: photo)
        }
        .padding(Space.gutter)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    @ViewBuilder
    private func viewer(_ detail: SavedOutputDetail) -> some View {
        let current: Int = detail.output.revision
        let shown: SavedRevision? = detail.revisions.first { $0.revision == (viewing ?? current) } ?? detail.revisions.first
        VStack(spacing: Space.s) {
            if let shown {
                HStack(spacing: Space.s) {
                    Menu {
                        Picker(String(localized: "Revision", comment: "Saved: the picker of a saved page's revisions"), selection: Binding(get: { shown.revision }, set: { viewing = $0 == current ? nil : $0 })) {
                            ForEach(detail.revisions) { revision in
                                Text(verbatim: savedRevisionWords(revision, current: current, locale: locale)).tag(revision.revision)
                            }
                        }
                    } label: {
                        HStack(spacing: Space.xs) {
                            Text(verbatim: savedRevisionWords(shown, current: current, locale: locale)).textRole(.footnote).lineLimit(2).multilineTextAlignment(.leading)
                            Image(pen: "chevron.up.chevron.down").font(.caption2)
                        }
                        .frame(minHeight: Metric.hit)
                    }
                    .accessibilityIdentifier("saved.revisions")
                    Spacer(minLength: 0)
                    if savedCanRestore(viewing: shown.revision, current: current) {
                        Button(String(localized: "Restore", comment: "Memory: brings a forgotten note back")) { Task { await restore(shown.revision, in: detail) } }
                            .buttonStyle(SecondaryButtonStyle())
                            .disabled(restoring)
                            .accessibilityHint(String(localized: "Publishes this revision as the new current one; no revision is removed", comment: "Saved: VoiceOver hint of Restore"))
                            .accessibilityIdentifier("saved.restore")
                    }
                }
                .padding(.horizontal, Space.gutter)
                if let note { Notice(tone: noteTone(note), message: noteWords(note), dismiss: { self.note = nil }).padding(.horizontal, Space.gutter) }
                if let page = ShownPage(id: shown.pageId, title: detail.output.title), let host = model.pageHost {
                    // The viewer admits one address: a revision is another page, so it is made again for each.
                    PageSurface(url: page.url(on: host), answer: nil).id(shown.pageId)
                }
            }
        }
    }

    private func noteTone(_ note: SavedNote) -> NoticeTone {
        switch note {
        case .restored: .info
        case .changedMeanwhile: .warn
        case .failed: .failure
        }
    }

    private func noteWords(_ note: SavedNote) -> String {
        switch note {
        case .restored(let number): String(localized: "Restored as revision \(number)", comment: "Saved: after a restore; the argument is the new current revision")
        case .changedMeanwhile: String(localized: "This page changed since you opened it, so nothing was restored. It is shown as it is now; pick the revision again.", comment: "Saved: a restore was refused because the page changed meanwhile (409)")
        case .failed(let failure): failureWords(failure)
        }
    }

    private func load() async {
        state = await model.read { api throws(DaemonRequestError) in try await api.savedDetail(id) }
    }

    private func restore(_ revision: Int, in detail: SavedOutputDetail) async {
        guard let api: DaemonAPI = model.settingsAPI else {
            note = .failed(.unreachable)
            return
        }
        restoring = true
        defer { restoring = false }
        do throws(DaemonRequestError) {
            let updated: SavedOutputDetail = try await api.restoreSaved(id, revision: revision, expected: detail.output.revision)
            state = .loaded(updated)
            viewing = nil
            note = .restored(updated.output.revision)
        } catch {
            if savedRestoreWasStale(error) {
                note = .changedMeanwhile
                viewing = nil
                await load()
            } else {
                note = .failed(settingsFailure(error))
            }
        }
    }
}
