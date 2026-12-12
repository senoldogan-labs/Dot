import DotEngine
import SwiftUI

struct WorkspaceView: View {
    @Bindable var model: Workspace
    @State private var visibility = NavigationSplitViewVisibility.all

    var body: some View {
        NavigationSplitView(columnVisibility: $visibility) {
            Sidebar(model: model)
                .navigationSplitViewColumnWidth(min: 205, ideal: 257, max: 365)
        } detail: {
            detail
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .safeAreaInset(edge: .top, spacing: 0) { DeliveryBar(model: model) }
                .toolbar {
                    ToolbarItem {
                        Button("New chat", systemImage: "square.and.pencil") { model.compose(.dot) }
                            .keyboardShortcut("n")
                            .help("New chat (⌘N)")
                    }
                    ToolbarItem {
                        Menu("More", systemImage: "ellipsis") {
                            Button("Open full interface", systemImage: "macwindow.on.rectangle") { model.present("") }
                                .keyboardShortcut("o", modifiers: [.command, .shift])
                            Divider()
                            Button("Connect apps", systemImage: "puzzlepiece.extension") { model.present("#/settings/connectors") }
                            Button("Memory", systemImage: "brain") { model.present("#/settings/memory") }
                            Button("Settings…", systemImage: "gearshape") { model.present("#/settings/general") }
                                .keyboardShortcut(",")
                        }
                        .help("Full interface and settings")
                    }
                }
        }
        .navigationSplitViewStyle(.balanced)
        .toolbar {
            ToolbarItem(placement: .navigation) {
                Button("Toggle sidebar", systemImage: "sidebar.leading") {
                    withAnimation { visibility = visibility == .detailOnly ? .all : .detailOnly }
                }
                .keyboardShortcut("s", modifiers: [.command, .control])
                .help("Show or hide the sidebar (⌃⌘S)")
            }
        }
        .alert("Dot", isPresented: Binding(get: { model.notice != nil }, set: { if !$0 { model.notice = nil } })) {
            Button("OK") { model.notice = nil }
        } message: { Text(model.notice ?? "") }
        .onChange(of: model.destination) { _, _ in model.focusRequest += 1 }
    }

    @ViewBuilder private var detail: some View {
        switch model.destination {
        case .compose(let recipient):
            NewChat(model: model, recipient: recipient).id(recipient)
        case .pending(let key):
            VStack(spacing: 16) {
                if let message = model.pending.first(where: { $0.key == key }) {
                    Text(message.text).lineLimit(5).textSelection(.enabled).frame(maxWidth: 480)
                }
                if model.failed.contains(where: { $0.id == key }) {
                    Label("Message not sent", systemImage: "exclamationmark.triangle")
                } else {
                    ProgressView("Sending…")
                }
            }.localTitle("New chat")
        case .thread(let id): ChatView(model: model, thread: id).id(id)
        case .activity: ActivityPage(model: model)
        case .routines: RoutinesPage(model: model)
        case .agents: AgentsPage(model: model)
        }
    }
}

private struct DeliveryBar: View {
    let model: Workspace

    var body: some View {
        VStack(spacing: 8) {
            if let reset = model.reset {
                HStack {
                    Label("Dot’s data was reset. Recover unsent text in a new chat.", systemImage: "arrow.counterclockwise")
                    if reset.photosLeft { Text("Reattach any files.") }
                    Spacer()
                    Button("Recover") { Task { await model.recover(reset) } }
                }.padding().background(.regularMaterial)
            }
            ForEach(model.failed) { item in
                HStack {
                    Image(systemName: "exclamationmark.circle.fill").foregroundStyle(.orange)
                    VStack(alignment: .leading) {
                        Text(item.text ?? "Action failed").fontWeight(.medium).lineLimit(1)
                        failureMessage(item.failure).foregroundStyle(.secondary).textSelection(.enabled)
                    }
                    Spacer()
                    if item.failure == .noAnswer || item.failure == .uploadCancelled || item.failure == .macDiskFull {
                        Button("Try again") { Task { await model.engine.outbox.retry(item.id) } }
                    }
                    if let text = item.text {
                        Button("Copy") { copyText(text) }
                    }
                    Button("Discard") { Task { await model.discard(item) } }
                }.padding().background(.regularMaterial)
            }
        }
    }

    private func failureMessage(_ failure: OutboxItem.Failure?) -> Text {
        switch failure {
        case .refused(_, let detail), .runEnded(let detail): Text(verbatim: detail)
        case .tooOld, .deliveryUnconfirmed: Text("Delivery could not be confirmed. Check the chat before resending.")
        case .photoMissing(let name), .attachmentMissing(let name): Text("Attach \(name) again.")
        case .macDiskFull: Text("Free up some disk space and try again.")
        case .noAnswer: Text("The service did not respond.")
        case .uploadCancelled: Text("Upload cancelled.")
        case .unreadable, nil: Text("Dot could not read the response.")
        }
    }
}

@MainActor func copyText(_ text: String) {
    NSPasteboard.general.clearContents()
    NSPasteboard.general.setString(text, forType: .string)
}
