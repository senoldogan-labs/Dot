import DotEngine
import DotLook
import SwiftUI

struct ChatGroups: Equatable {
    let waiting: [ThreadRow]
    let pinned: [ThreadRow]
    let recent: [ThreadRow]

    init(rows: [ThreadRow], query: String) {
        let term = query.trimmingCharacters(in: .whitespacesAndNewlines)
        let matches = rows.filter {
            term.isEmpty || $0.summary.title.localizedStandardContains(term) || $0.summary.lastMessage.localizedStandardContains(term)
        }
        waiting = matches.filter(needsOwner)
        pinned = matches.filter { !needsOwner($0) && $0.summary.pinnedAt != nil }
        recent = matches.filter { !needsOwner($0) && $0.summary.pinnedAt == nil }
    }
}

struct Sidebar: View {
    @Bindable var model: Workspace
    let showsMascot: Bool
    @State private var editing: ThreadSummary?
    @State private var proposed = ""
    @State private var removing: ThreadSummary?
    @FocusState private var searching: Bool

    var body: some View {
        let groups = ChatGroups(rows: model.rows, query: model.query)
        List(selection: Binding<Destination?>(
            get: { model.destination },
            set: { if let next = $0 { model.destination = next } }
        )) {
            if model.query.isEmpty {
                WorkspaceIconLabel("New chat", .squarePen).tag(Destination.compose(.dot))
                Label("Activity", systemImage: "waveform.path.ecg").tag(Destination.activity)
                WorkspaceIconLabel("Routines", .calendar).tag(Destination.routines)
                WorkspaceIconLabel("Agents", .users).tag(Destination.agents)
                ForEach(model.pending) { pending in
                    Label { Text(pending.text) } icon: { DotIcon.clock.view(size: 16) }.lineLimit(1).tag(Destination.pending(pending.key))
                }
            }
            chats("Needs you", groups.waiting)
            chats("Pinned", groups.pinned)
            chats("Chats", groups.recent)
            if !model.query.isEmpty && groups.waiting.isEmpty && groups.pinned.isEmpty && groups.recent.isEmpty {
                Text("No matching chats").foregroundStyle(.secondary)
            }
            if ChatListWindow.mayHaveMore(shown: model.rows.count, limit: model.limit) {
                Button("Show more chats") { Task { await model.moreChats() } }
            }
        }
        .listStyle(.sidebar)
        .scrollEdgeEffectStyle(.hard, for: .bottom)
        .safeAreaInset(edge: .top, spacing: 0) {
            VStack(spacing: 0) {
                if showsMascot { WorkspaceMascotSpace(place: .sidebar).padding(.top, 8) }
                searchField
            }
        }
        .safeAreaBar(edge: .bottom) {
            HStack(spacing: 9) {
                Circle().fill(model.transport == .up ? Color.green : .orange).frame(width: 8, height: 8)
                Text(connectionLabel).dotType(.caption).foregroundStyle(.secondary)
                Spacer()
                Button { model.present("") } label: { WorkspaceIconLabel("Open full interface", .appWindow) }
                    .help("Open full interface")
                Button { model.present("#/settings/general") } label: { WorkspaceIconLabel("Settings", .settings) }
                    .help("Settings (⌘,)")
            }
            .labelStyle(.iconOnly).buttonStyle(.borderless)
            .padding(.horizontal, 18).padding(.bottom, 14)
        }
        .background {
            Button("Search chats") { searching = true }
                .keyboardShortcut("f")
                .opacity(0).frame(width: 0, height: 0).accessibilityHidden(true)
        }
        .alert("Rename chat", isPresented: showing($editing)) {
            TextField("Name", text: $proposed)
            Button("Rename") {
                if let id = editing?.id {
                    let title = proposed.trimmingCharacters(in: .whitespacesAndNewlines)
                    Task { await model.perform(.rename(thread: id, title: title)) }
                }
            }.disabled(proposed.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            Button("Cancel", role: .cancel) {}
        }
        .confirmationDialog("Delete this chat?", isPresented: showing($removing), presenting: removing) { chat in
            Button("Delete chat", role: .destructive) { Task { await model.perform(.delete(thread: chat.id)) } }
        } message: { chat in Text(chat.title) }
    }

    private var searchField: some View {
        HStack(spacing: 8) {
            DotIcon.search.view(size: 15).foregroundStyle(.secondary)
            TextField("Search chats", text: $model.query)
                .textFieldStyle(.plain)
                .dotType(.body)
                .focused($searching)
                .onExitCommand { model.query = ""; searching = false }
            if !model.query.isEmpty {
                Button { model.query = "" } label: { WorkspaceIconLabel("Clear search", .x) }
                    .labelStyle(.iconOnly).buttonStyle(.borderless)
            }
        }
        .padding(8)
        .background(.quaternary, in: .rect(cornerRadius: 8))
        .padding(.horizontal, 12).padding(.bottom, 6)
    }

    private func showing(_ value: Binding<ThreadSummary?>) -> Binding<Bool> {
        Binding(get: { value.wrappedValue != nil }, set: { if !$0 { value.wrappedValue = nil } })
    }

    @ViewBuilder private func chats(_ heading: LocalizedStringKey, _ rows: [ThreadRow]) -> some View {
        if !rows.isEmpty {
            Section {
                ForEach(rows, id: \.summary.id) { row in
                    let chat = row.summary
                    SidebarRow(row: row).tag(Destination.thread(chat.id))
                        .contextMenu {
                            Button(chat.pinnedAt == nil ? "Pin" : "Unpin", systemImage: "pin") {
                                Task { await model.perform(.pin(thread: chat.id, pinned: chat.pinnedAt == nil)) }
                            }
                            Button { proposed = chat.title; editing = chat } label: { WorkspaceIconLabel("Rename…", .pencil) }
                            Button { model.present("#/runs/\(chat.latestRunId)") } label: { WorkspaceIconLabel("Open full chat", .appWindow) }
                            Divider()
                            Button("Hide", systemImage: "eye.slash") { Task { await model.perform(.hide(thread: chat.id, hidden: true)) } }
                            Button("Delete…", systemImage: "trash", role: .destructive) { removing = chat }
                        }
                }
            } header: {
                Text(heading).dotType(.sectionHeader).textCase(.uppercase).foregroundStyle(.secondary)
            }
        }
    }

    private var connectionLabel: LocalizedStringKey {
        switch model.transport {
        case .up: "Connected"
        case .connecting: "Connecting…"
        case .offline: "Offline"
        case .reconnecting: "Reconnecting…"
        case .keyRefused: "Key refused"
        case .notYourDot: "Unverified service"
        case .daemonTooOld: "Update Dot"
        }
    }
}

private struct SidebarRow: View {
    let row: ThreadRow

    var body: some View {
        let chat = row.summary
        HStack(spacing: 9) {
            Group {
                switch rowState(row) {
                case .needsYou: DotIcon.circleAlert.view(size: 16).foregroundStyle(.orange)
                case .working, .waitingOnHelpers: Image(systemName: "waveform").foregroundStyle(.tint)
                case .waiting: DotIcon.clock.view(size: 16)
                case .rest:
                    if chat.hasUnread { Circle().fill(.tint).frame(width: 8, height: 8) }
                    else if chat.pinnedAt == nil { DotIcon.messageCircle.view(size: 16).foregroundStyle(.secondary) }
                    else { Image(systemName: "pin").foregroundStyle(.secondary) }
                }
            }.frame(width: 18)
            VStack(alignment: .leading, spacing: 3) {
                Text(chat.title.isEmpty ? "Untitled chat" : chat.title).dotType(chat.hasUnread ? .rowTitle : .body)
                if !chat.lastMessage.isEmpty {
                    Text(chat.lastMessage.prefix(160)).dotType(.rowSubtitle).foregroundStyle(.secondary)
                }
            }.lineLimit(1)
        }
        .padding(.vertical, 3)
        .help(chat.title)
    }
}
