import DotEngine
import SwiftUI

/// What the Save button knows of a shown page: not yet asked, saved or not, being saved or removed. A tap saves an
/// unsaved page and removes a saved one from Saved; while either runs, a tap does nothing.
enum SaveState: Equatable {
    case unknown
    case unsaved
    case saving
    case saved
    case removing

    /// The state a tap moves to, or `nil` when a tap does nothing (not yet known, or already at work).
    func tapped() -> SaveState? {
        switch self {
        case .unsaved: .saving
        case .saved: .removing
        case .unknown, .saving, .removing: nil
        }
    }

    /// The state the work a tap started ends in: done, or back where it was when it failed.
    func finished(_ done: Bool) -> SaveState {
        switch self {
        case .saving: done ? .saved : .unsaved
        case .removing: done ? .unsaved : .saved
        case .unknown, .unsaved, .saved: self
        }
    }
}

/// Saves the page shown in the chat to Saved (item 2870): a bookmark on the card, filled once the page is saved,
/// and a second tap removes it from Saved again. It asks the Mac whether the page is saved when it appears, so the
/// card of a page saved before shows it so. A page Dot shows again under a saved title becomes that page's next
/// revision without any tap.
struct SavePageButton: View {
    let page: ShownPage
    @Environment(AppModel.self) private var model: AppModel
    @State private var save: SaveState = .unknown
    /// The saved output this page is a revision of, when it is saved: what removing deletes.
    @State private var savedId: String?
    @State private var problem: SettingsFailure?
    @State private var problemRemoving: Bool = false

    var body: some View {
        Button {
            Task { await toggle() }
        } label: {
            Image(systemName: save == .saved || save == .removing ? "bookmark.fill" : "bookmark")
                .font(.body)
                .frame(width: Metric.hit, height: Metric.hit)
                .background(Tone.nested, in: Circle())
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .foregroundStyle(Tone.text)
        .disabled(save.tapped() == nil)
        .opacity(save == .unknown ? 0 : 1)
        .allowsHitTesting(save != .unknown)
        .accessibilityHidden(save == .unknown)
        .accessibilityLabel(
            save == .saved || save == .removing
                ? String(localized: "Remove from Saved", comment: "Saved: removes the saved page and its revisions")
                : String(localized: "Save this page", comment: "Shown page: VoiceOver on the bookmark that puts the page on the Saved list"))
        .accessibilityHint(page.title)
        .accessibilityIdentifier("shownPage.save")
        .task { await check() }
        .alert(
            problemRemoving
                ? String(localized: "The page was not removed", comment: "Shown page: removing the page from Saved failed")
                : String(localized: "The page was not saved", comment: "Shown page: saving the page to Saved failed"),
            isPresented: Binding(get: { problem != nil }, set: { if !$0 { problem = nil } })
        ) {
            Button(String(localized: "OK", comment: "Button that dismisses an alert")) { problem = nil }
        } message: {
            Text(problem.map { failureWords($0, macPlace: String(localized: "Saved", comment: "Settings row and page: the pages the owner saved from a chat; also where on the Mac")) } ?? "")
        }
    }

    private func check() async {
        switch await model.read({ api throws(DaemonRequestError) in try await api.savedOutputs(ofPage: page.id) }) {
        case .loaded(let outputs):
            savedId = outputs.first?.id
            save = outputs.isEmpty ? .unsaved : .saved
        // Without an answer the button stays out of sight rather than offer what may not work.
        case .failed, .loading: save = .unknown
        }
    }

    private func toggle() async {
        guard let working: SaveState = save.tapped() else { return }
        save = working
        problemRemoving = working == .removing
        if working == .saving {
            switch await model.write({ api throws(DaemonRequestError) in try await api.savePage(page.id) }) {
            case .success(let output):
                savedId = output.id
                save = working.finished(true)
            case .failure(let box):
                save = working.finished(false)
                problem = box.failure
            }
        } else {
            await remove(working)
        }
    }

    private func remove(_ working: SaveState) async {
        // The id is known from the check or the save; read it again only when neither gave one.
        var id: String? = savedId
        if id == nil {
            switch await model.read({ api throws(DaemonRequestError) in try await api.savedOutputs(ofPage: page.id) }) {
            case .loaded(let outputs): id = outputs.first?.id
            case .failed(let failure):
                save = working.finished(false)
                problem = failure
                return
            case .loading:
                save = working.finished(false)
                return
            }
        }
        guard let id else {
            // Nothing saved holds this page any more: it is unsaved already.
            save = working.finished(true)
            return
        }
        switch await model.write({ api throws(DaemonRequestError) in try await api.deleteSaved(id) }) {
        case .success:
            savedId = nil
            save = working.finished(true)
        case .failure(let box):
            save = working.finished(false)
            problem = box.failure
        }
    }
}
