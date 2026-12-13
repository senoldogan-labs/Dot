import DotEngine
import DotLook
import SwiftUI

struct ChatView: View {
    @Bindable var model: Workspace
    let thread: String
    let showsMascot: Bool
    let onMascotCue: (WorkspaceMascotCue?) -> Void
    @State private var chat = Conversation()
    @AppStorage("workspace.log") private var mode: ToolCallMode = .hideAll
    @State private var loading = false
    @Environment(\.locale) private var locale

    var body: some View {
        VStack(spacing: 0) {
            if showsMascot { WorkspaceMascotSpace(place: .activeChat) }
            if chat.view == nil {
                if model.transport == .up || model.transport == .connecting {
                    ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    ContentUnavailableView("Waiting for Dot", systemImage: "network.slash")
                }
            } else {
                Timeline(chat: chat, open: openChat, present: model.present) {
                    if chat.earlier {
                        Button("Load earlier messages") { loadEarlier() }.disabled(loading)
                    }
                    if chat.unreadable > 0 {
                        Button("Some steps could not be displayed. Open full chat", action: openChat)
                    }
                }
            }
            VStack(alignment: .leading, spacing: 10) {
                if let entry = chat.entries.first {
                    AskPanel(model: model, thread: thread, entry: entry, live: chat.live, count: chat.entries.count)
                        .id(entry.id)
                } else if let run = chat.running, let latest = chat.latest {
                    HStack {
                        ProgressView().controlSize(.small)
                        WorkLabel(work: chat.work).lineLimit(1).truncationMode(.middle)
                        Text(Date(timeIntervalSince1970: latest.createdAt), style: .timer).monospacedDigit()
                        Spacer()
                        Button("Show steps") { model.present("#/runs/\(run)") }
                    }.dotType(.caption).foregroundStyle(.secondary)
                }
                if let queue = chat.view?.queue, !queue.messages.isEmpty {
                    QueueActions(model: model, thread: thread, queue: queue)
                }
                Composer(model: model, draft: model.draft(for: .thread(thread)), target: .thread(thread), running: chat.running)
                    .disabled(chat.view == nil || chat.entries.contains { !canRespondHere($0.ask) })
            }
            .padding(.horizontal, 24).padding(.bottom, 18).padding(.top, 8).frame(maxWidth: 850)
        }
        .navigationTitle(Text(verbatim: chat.view?.thread.title ?? model.rows.first { $0.summary.id == thread }?.summary.title ?? localized("Chat", in: locale)))
        .toolbar {
            ToolbarItem {
                Menu {
                    Picker("Work log", selection: $mode) {
                        Text("All steps").tag(ToolCallMode.showAll)
                        Text("Hide successful steps").tag(ToolCallMode.hideSuccessful)
                        Text("Conversation").tag(ToolCallMode.hideAll)
                        Text("Answers only").tag(ToolCallMode.zen)
                    }
                    Divider()
                    Button("Open full chat", action: openChat)
                } label: {
                    WorkspaceIconLabel("Show work", .list)
                }.help("Work log and full chat")
            }
            ToolbarItem {
                Button { model.inspector.toggle() } label: { WorkspaceIconLabel("Chat details", .panelRight) }
                    .keyboardShortcut("i", modifiers: [.command, .option]).help("Chat details (⌥⌘I)")
            }
        }
        .inspector(isPresented: $model.inspector) {
            ChatInspector(chat: chat, model: model)
                .inspectorColumnWidth(min: 235, ideal: 280, max: 380)
        }
        .onChange(of: chat.mascotCue, initial: true) { _, cue in onMascotCue(cue) }
        .task(id: model.visible ? mode : nil) {
            guard model.visible else { return }
            await watchChat(thread, engine: model.engine, mode: mode, target: chat)
        }
    }

    private func openChat() {
        if let run = chat.latest?.id { model.present("#/runs/\(run)") }
        else { model.present("") }
    }

    private func loadEarlier() {
        loading = true
        Task {
            defer { loading = false }
            do { try await model.engine.loadEarlier(thread) }
            catch { model.notice = String(describing: error) }
        }
    }
}

private struct Timeline<Header: View>: View {
    let chat: Conversation
    let open: () -> Void
    let present: (String) -> Void
    @ViewBuilder let header: () -> Header
    @State private var following = true
    @State private var scrolling = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        ScrollViewReader { reader in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 18) {
                    header()
                    ForEach(chat.items) { item in
                        MessageRow(item: item) {
                            if let run = runOfFinalAnswer(item.id) ?? runOfOwnerMessage(item.id) ?? runOfEndCard(item.id) {
                                present("#/runs/\(run)")
                            } else {
                                open()
                            }
                        }.equatable()
                    }
                    Color.clear.frame(height: 1).id("end")
                }
                .padding(.horizontal, 28).padding(.top, 24)
                .frame(maxWidth: 850, alignment: .leading)
                .frame(maxWidth: .infinity)
            }
            .defaultScrollAnchor(.bottom, for: .initialOffset)
            .onScrollPhaseChange { _, phase in
                scrolling = phase == .interacting || phase == .decelerating || phase == .tracking
            }
            .onScrollGeometryChange(for: CGFloat.self) { geometry in
                geometry.contentSize.height + geometry.contentInsets.bottom - geometry.visibleRect.maxY
            } action: { previous, distance in
                let next = followsAfterScroll(following: following, atEnd: isAtEnd(distanceFromEnd: distance),
                                              ownerScrolls: scrolling, ownerMovedUp: distance > previous)
                if next != following { following = next }
            }
            .onChange(of: chat.items.last) {
                if following && !scrolling { reader.scrollTo("end", anchor: .bottom) }
            }
            .overlay(alignment: .bottom) {
                if !following {
                    Button {
                        following = true
                        withAnimation(reduceMotion ? nil : .snappy(duration: 0.18)) {
                            reader.scrollTo("end", anchor: .bottom)
                        }
                    } label: {
                        Label { Text("Latest message") } icon: { DotIcon.arrowUp.view(size: 16).rotationEffect(.degrees(180)) }
                    }.buttonStyle(.glass).padding(.bottom, 8)
                }
            }
        }
    }
}

private struct QueueActions: View {
    let model: Workspace
    let thread: String
    let queue: QueueView

    var body: some View {
        Menu {
            if queue.held { Button("Resume queue") { act(.resumeQueue(thread: thread)) } }
            ForEach(queue.messages, id: \.id) { message in
                Menu(message.text) {
                    Button("Send to current task") { act(.steerQueued(thread: thread, message: message.id)) }
                    Button("Remove", role: .destructive) { act(.removeQueued(thread: thread, message: message.id)) }
                }
            }
        } label: { WorkspaceIconLabel("Queued · \(queue.messages.count)", .fileText) }
        .menuStyle(.borderlessButton).fixedSize()
    }

    private func act(_ action: OutboxItem.Action) { Task { await model.perform(action) } }
}

private struct ChatInspector: View {
    let chat: Conversation
    let model: Workspace

    var body: some View {
        List {
            if let run = chat.latest {
                Section("Current task") {
                    Text(run.goal).textSelection(.enabled)
                    LabeledContent("Status", value: shownStatus(run.status, endReason: run.endReason))
                    LabeledContent("Model", value: run.model)
                    if let input = run.inputTokens, let output = run.outputTokens {
                        LabeledContent("Tokens", value: (input + output).formatted())
                    }
                    Button { model.present("#/runs/\(run.id)") } label: { WorkspaceIconLabel("Open full chat", .appWindow) }
                }
            }
            if let tasks = chat.view?.tasks, !tasks.tasks.isEmpty {
                Section("Tasks") {
                    ForEach(tasks.tasks) { task in
                        Button {
                            model.destination = .thread(task.threadId)
                        } label: {
                            VStack(alignment: .leading, spacing: 3) {
                                Text(task.title)
                                Text(taskPhase(task).rawValue.capitalized).font(.caption).foregroundStyle(.secondary)
                            }
                        }.buttonStyle(.plain)
                    }
                    if openTaskCount(tasks) > 0 {
                        Button("Stop all tasks", role: .destructive) {
                            Task { await model.perform(.stopChat(thread: tasks.chatId)) }
                        }
                    }
                }
            }
            if let view = chat.view {
                Section("History") {
                    ForEach(ownRuns(of: view).reversed(), id: \.id) { run in
                        Button {
                            model.present("#/runs/\(run.id)")
                        } label: {
                            VStack(alignment: .leading, spacing: 4) {
                                Text(run.goal).lineLimit(2)
                                Text(Date(timeIntervalSince1970: run.createdAt), style: .date)
                                    .font(.caption).foregroundStyle(.secondary)
                            }
                        }.buttonStyle(.plain)
                    }
                }
            }
        }.listStyle(.inset)
    }
}

private struct WorkLabel: View {
    let work: WorkNow?

    var body: some View {
        switch work {
        case .queued: Text("Queued")
        case .thinking: Text("Thinking")
        case .typing, .writing: Text("Writing")
        case .tool(let step): Text(step.tool + " " + step.target)
        case .handoff(let agent): Text(agent)
        case .told(let text): Text(text)
        case .waitingForYou: Text("Needs you")
        case .waitingAway: Text("Waiting for you to step away")
        case .stopping: Text("Stopping…")
        case nil: Text("Working")
        }
    }
}
