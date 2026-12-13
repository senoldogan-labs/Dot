import DotEngine
import DotLook
import SwiftUI

struct WorkspaceView: View {
    @Bindable var model: Workspace
    @AppStorage("showMascot") private var showsMascot: Bool = true
    @State private var visibility = NavigationSplitViewVisibility.all
    @State private var mascotInput = WorkspaceMascotInput()

    private var mascotPlace: WorkspaceMascotPlacement? {
        WorkspaceMascotPlacement.place(
            sidebarOpen: visibility != .detailOnly, destination: model.destination, showsMascot: showsMascot)
    }

    var body: some View {
        NavigationSplitView(columnVisibility: $visibility) {
            Sidebar(model: model, mascot: mascotSpace(.sidebar))
                .navigationSplitViewColumnWidth(min: 205, ideal: 257, max: 365)
        } detail: {
            detail
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .safeAreaInset(edge: .top, spacing: 0) { DeliveryBar(model: model) }
                .toolbar {
                    ToolbarItem {
                        Button { model.compose(.dot) } label: { WorkspaceIconLabel("New chat", .squarePen) }
                            .keyboardShortcut("n")
                            .help("New chat (⌘N)")
                    }
                    ToolbarItem {
                        Menu {
                            Button { model.present("") } label: { WorkspaceIconLabel("Open full interface", .appWindow) }
                                .keyboardShortcut("o", modifiers: [.command, .shift])
                            Divider()
                            Toggle("Show Dot in chats", isOn: $showsMascot)
                            Button { model.present("#/settings/connectors") } label: { WorkspaceIconLabel("Connect apps", .plug) }
                            Button("Memory", systemImage: "brain") { model.present("#/settings/memory") }
                            Button { model.present("#/settings/general") } label: { WorkspaceIconLabel("Settings…", .settings) }
                                .keyboardShortcut(",")
                        } label: {
                            WorkspaceIconLabel("More", .ellipsis)
                        }
                        .help("Full interface and settings")
                    }
                }
        }
        .navigationSplitViewStyle(.balanced)
        .overlay {
            GeometryReader { _ in
                WorkspaceMascotLayer(place: mascotPlace, input: mascotInput, transport: model.transport)
            }
            .background { WorkspaceMascotFrameProbe(frame: .overlay, input: mascotInput) }
            .clipped()
            .allowsHitTesting(false)
        }
        .toolbar {
            ToolbarItem(placement: .navigation) {
                Button {
                    withAnimation { visibility = visibility == .detailOnly ? .all : .detailOnly }
                } label: {
                    Label { Text("Toggle sidebar") } icon: { DotIcon.panelRight.view(size: 16).scaleEffect(x: -1, y: 1) }
                }
                .keyboardShortcut("s", modifiers: [.command, .control])
                .help("Show or hide the sidebar (⌃⌘S)")
            }
        }
        .alert("Dot", isPresented: Binding(get: { model.notice != nil }, set: { if !$0 { model.notice = nil } })) {
            Button("OK") { model.notice = nil }
        } message: { Text(model.notice ?? "") }
        .onChange(of: model.destination) { _, destination in
            if mascotInput.cue?.threadID != destination.thread { mascotInput.cue = nil }
            model.focusRequest += 1
        }
    }

    private func mascotSpace(_ place: WorkspaceMascotPlacement) -> WorkspaceMascotSpace? {
        showsMascot ? WorkspaceMascotSpace(place: place, input: mascotInput) : nil
    }

    @ViewBuilder private var detail: some View {
        switch model.destination {
        case .compose(let recipient):
            NewChat(model: model, recipient: recipient, mascot: mascotPlace == .emptyChat ? mascotSpace(.emptyChat) : nil).id(recipient)
        case .pending(let key):
            VStack(spacing: 16) {
                mascotSpace(.activeChat)
                if let message = model.pending.first(where: { $0.key == key }) {
                    Text(message.text).lineLimit(5).textSelection(.enabled).frame(maxWidth: 480)
                }
                if model.failed.contains(where: { $0.id == key }) {
                    WorkspaceIconLabel("Message not sent", .circleAlert)
                } else {
                    ProgressView("Sending…")
                }
            }.localTitle("New chat")
        case .thread(let id):
            ChatView(model: model, thread: id, mascot: mascotSpace(.activeChat)) { cue in
                if model.destination.thread == id { mascotInput.cue = cue }
            }.id(id)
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
                    WorkspaceIconLabel("Dot’s data was reset. Recover unsent text in a new chat.", .refreshCw)
                    if reset.photosLeft { Text("Reattach any files.") }
                    Spacer()
                    Button("Recover") { Task { await model.recover(reset) } }
                }.padding().background(.regularMaterial)
            }
            ForEach(model.failed) { item in
                HStack {
                    DotIcon.circleAlert.view(size: 16).foregroundStyle(.orange)
                    VStack(alignment: .leading) {
                        Text(item.text ?? "Action failed").dotType(.rowTitle).lineLimit(1)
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
