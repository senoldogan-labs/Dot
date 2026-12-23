import DotEngine
import SwiftUI

/// What the line form does: add a new line, or change the line at an index.
private enum LineEdit: Identifiable {
    case add
    case change(Int)

    var id: String {
        switch self {
        case .add: "add"
        case .change(let index): "change-\(index)"
        }
    }
}

/// Memory's "What Dot knows about you" (item 2211), the phone's side of the web's Memory › About you: your own lines,
/// kept as you write them and never rewritten (at most 20 lines of up to 300 characters). Every change writes all your lines at once
/// (`PUT /api/memories/owner`). Reads its own route once when Memory opens, and leads it (item 2297).
struct OwnerLinesSection: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var section: OwnerSection?
    @State private var reads: PageReads = PageReads()
    @State private var problem: SettingsFailure?
    @State private var busy: Bool = false
    @State private var deleting: (index: Int, line: String)?
    @State private var editing: LineEdit?
    @State private var text: String = ""

    var body: some View {
        // A stack, not a Group: a Group passes `.task` to its children, and with none before the read it never ran
        // (item 2297).
        VStack(alignment: .leading, spacing: Space.groupedGutter) {
            if let problem { FailureBanner(failure: problem, retry: nil) }
            if let section {
                GroupedSection(
                    header: String(localized: "What Dot knows about you", comment: "Memory section: the owner section (item 2211)"),
                    footer: String(
                        localized: "Your lines are kept as you write them.",
                        comment: "Memory: how Dot's and the owner's lines differ")
                ) {
                    ForEach(Array(section.ownerLines.enumerated()), id: \.offset) { index, line in
                        lineRow(index: index, line: line)
                    }
                    Button {
                        text = ""
                        editing = .add
                    } label: {
                        ListRow(systemImage: "plus", title: String(localized: "Tell Dot something about you", comment: "Memory: adds one of the owner's own lines"), description: nil, accessory: .none)
                    }
                    .buttonStyle(RowPressStyle())
                    .disabled(busy || section.ownerLines.count >= OwnerSection.mostLines)
                    .accessibilityIdentifier("memory.addOwnerLine")
                }
                .disabled(busy)
            }
        }
        .task { await load() }
        .alert(
            String(localized: "A line about you", comment: "Memory: the title of the owner's line form"),
            isPresented: Binding(get: { editing != nil }, set: { if !$0 { editing = nil } }), presenting: editing
        ) { edit in
            TextField(String(localized: "One fact, like: I work from Oulu", comment: "Memory: the owner's line field"), text: $text)
            Button(String(localized: "Cancel", comment: "Browser: close the profile form"), role: .cancel) {}
            if case .change(let index) = edit {
                Button(String(localized: "Delete", comment: "Browser: delete the profile"), role: .destructive) {
                    if let lines = section?.ownerLines, lines.indices.contains(index) { askOnceFormIsGone(index: index, line: lines[index]) }
                }
            }
            Button(String(localized: "Save", comment: "Web search: saves the key")) {
                let line: String = String(text.trimmingCharacters(in: .whitespacesAndNewlines).prefix(OwnerSection.mostCharacters))
                var lines: [String] = section?.ownerLines ?? []
                switch edit {
                case .add: lines.append(line)
                case .change(let index) where lines.indices.contains(index): lines[index] = line
                case .change: break
                }
                Task { await save(lines) }
            }
            .disabled(text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        } message: { _ in
            Text(String(localized: "Up to 300 characters.", comment: "Memory: the length limit of an owner's line"))
        }
    }

    /// One of the owner's lines. The question before it goes stands on its own row.
    private func lineRow(index: Int, line: String) -> some View {
        let asked: Binding<Bool> = Binding(get: { deleting?.index == index }, set: { if !$0 { deleting = nil } })
        return Button {
            text = line
            editing = .change(index)
        } label: {
            ListRow(systemImage: "person", title: line, description: nil, accessory: .chevron)
        }
        .buttonStyle(RowPressStyle())
        .accessibilityIdentifier("memory.ownerLine")
        .contextMenu {
            Button(role: .destructive) {
                requestDelete(index: index, line: line)
            } label: { AppMenuLabel(String(localized: "Delete", comment: "Browser: delete the profile"), systemImage: "trash") }
        }
        .confirmationDialog(
            String(localized: "Delete this line about you?", comment: "Memory: confirms removing an owner line"),
            isPresented: asked,
            titleVisibility: .visible, presenting: deleting
        ) { target in
            Button(String(localized: "Delete line", comment: "Memory: confirms removal of one owner line"), role: .destructive) {
                guard var lines = section?.ownerLines, lines.indices.contains(target.index), lines[target.index] == target.line else { return }
                lines.remove(at: target.index)
                Task { await save(lines) }
            }
            Button(String(localized: "Cancel", comment: "Memory: keep the owner line"), role: .cancel) {}
        } message: { target in
            Text(String(localized: "The line “\(target.line)” will be removed. It will not go to Trash.", comment: "Memory: names the removed owner line and its consequence"))
        }
    }

    /// Delete in the line's form asks once the form has gone: a question put while an alert leaves is never shown.
    private func askOnceFormIsGone(index: Int, line: String) {
        Task {
            do { try await Task.sleep(for: .milliseconds(500)) } catch { return }
            requestDelete(index: index, line: line)
        }
    }

    private func requestDelete(index: Int, line: String) {
        deleting = (index, line)
    }

    /// Reads the owner's lines when Memory opens, and again when the owner comes back to it. The lines already
    /// shown stay editable while that read is on its way, so only the newest ask may land: a read asked before a
    /// save must not put the lines from before it back (item 3995).
    private func load() async {
        guard let fresh: Loadable<OwnerSection> = await $reads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.ownerSection() }
        }) else { return }
        switch fresh {
        case .loaded(let read): section = read
        case .failed(.daemonTooOld), .failed(.unreachable), .loading: section = nil
        case .failed(let failure): problem = failure
        }
    }

    private func save(_ lines: [String]) async {
        busy = true
        let result: Result<OwnerSection, SettingsFailureBox> = await model.write { api throws(DaemonRequestError) in
            try await api.setOwnerLines(lines)
        }
        // The save has landed, so a read still on its way was asked before it and no longer speaks for the lines.
        _ = reads.begin()
        switch result {
        case .success(let saved):
            section = saved
            problem = nil
        case .failure(let box): problem = box.failure
        }
        busy = false
    }
}
