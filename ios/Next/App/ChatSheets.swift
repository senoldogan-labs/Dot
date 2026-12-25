import DotEngine
import SwiftUI

/// Only a live chat with its own run at work can send a queued message into that task right away. Pure.
func canSteerFromQueue(_ chat: ChatProjection?, online: Bool, transport: Transport) -> Bool {
    guard online, transport == .up, let chat, chat.freshness == .live, let newest: RunDetail = chat.view?.newest,
        newest.active, newest.run.threadId == chat.threadId, newest.run.status == "running" || newest.run.status == "blocked"
    else { return false }
    // The stream can report the end before the new view replaces its old, active run detail.
    return chat.runs[newest.run.id]?.events.contains { $0.kind == "run_finished" } != true
}

/// Whether the queued `message` can go into the task at work that it waits for, as the picture `chat` of the screen it is
/// listed on says: the chat's own run, or the run of the task whose message it is (item 4045). Pure.
func canSteerFromQueue(_ message: QueuedMessageView, listedIn chat: ChatProjection?, online: Bool, transport: Transport) -> Bool {
    guard let chat, message.threadId != chat.threadId else { return canSteerFromQueue(chat, online: online, transport: transport) }
    guard online, transport == .up, chat.freshness == .live else { return false }
    return chat.taskRuns.contains { run in
        run.threadId == message.threadId && (run.status == "running" || run.status == "blocked")
            && !chat.shownEvents.contains { $0.runId == run.id && $0.kind == "run_finished" }
    }
}

/// A missing or unreadable answer is not proof the message stayed in the queue.
func queuedSteerFailureWords(_ error: DaemonRequestError) -> String {
    if let problem: String = proofWords(error) { return problem }
    switch error {
    case .status(_, 409, _) where ["no run works on the chat to steer", "the run is not active"].contains(error.detail):
        return failureWords(.runEnded(detail: error.detail))
    case .status(_, let code, _) where code < 500 && code != 408:
        return failureWords(.refused(code: code, detail: error.detail))
    default: return failureWords(.deliveryUnconfirmed)
    }
}

/// The chat's queue: each message a card with its whole words (item 3967), a tap edits it, a swipe removes it, a drag
/// reorders. Under the words, what may be done with it now, each a quiet chip: add it to the task at work (an online
/// steer keeps that task running), run it beside that task, or stop the task and start it.
struct QueueSheet: View {
    let thread: String
    /// Takes a message into the message box to edit it; `nil` in a task's sheet, which has none (item 4046).
    let edit: ((QueuedMessageView) -> Void)?
    let close: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    /// The messages taken out here (removed, or started as a task of their own), hidden until the Mac's queue no longer
    /// holds them.
    @State private var leaving: Set<String> = []
    /// The messages whose "Run separately" waits for the Mac's answer.
    @State private var parting: Set<String> = []
    @State private var toast: ToastMessage?
    @State private var steerProblem: String?

    private var view: ThreadView? { model.chat(thread)?.view }
    /// The chat's own messages, then those waiting for one of its tasks (item 4045).
    private var messages: [QueuedMessageView] { shownQueue(in: view, leaving: leaving, outbox: model.outbox) }

    var body: some View {
        Group {
            if messages.isEmpty {
                EmptyState(
                    title: String(localized: "Nothing queued", comment: "Queue sheet empty state"), systemImage: "list.number",
                    detail: String(localized: "Messages sent while Dot is busy wait here.", comment: "Queue sheet empty state detail"),
                    actionTitle: nil, action: {})
            } else {
                List {
                    if !heldQueues(view).isEmpty {
                        HStack(spacing: Space.s) {
                            Text(String(localized: "Queue paused.", comment: "Queue sheet: the queue is held"))
                                .textRole(.footnote).foregroundStyle(Tone.secondary)
                            Spacer(minLength: 0)
                            Button(String(localized: "Resume queue", comment: "Queue sheet: lets a held queue go on")) {
                                for held in heldQueues(view) { model.perform(.resumeQueue(thread: held)) }
                            }
                            .buttonStyle(SecondaryButtonStyle())
                        }
                        .listRowBackground(Color.clear)
                    }
                    ForEach(messages.filter { $0.threadId == thread }, id: \.id) { listed($0) }
                        .onMove { from, to in
                            var ids: [String] = ownIds
                            ids.move(fromOffsets: from, toOffset: to)
                            model.perform(.reorder(thread: thread, ids: ids))
                        }
                    ForEach(messages.filter { $0.threadId != thread }, id: \.id) { listed($0) }
                }
                .listStyle(.plain)
            }
        }
        .safeAreaInset(edge: .bottom) {
            if let steerProblem {
                Notice(tone: .failure, message: steerProblem, dismiss: { self.steerProblem = nil })
                    .padding(.horizontal, Space.l)
                    .accessibilityIdentifier("queue.steer.failure")
            }
        }
        .toastHost($toast, seconds: 4) { _ in }
        // A removal the Mac refused (item 3639): the message will still run, so it shows again, and why is said.
        .onChange(of: model.refusedDoings(in: thread), initial: true) { _, refused in
            leaving.subtract(refused.compactMap(\.keptInQueue))
            if let said = model.tellRefused(refused) { toast = said }
        }
        // What the Mac's queue no longer holds needs no hiding.
        .onChange(of: chatQueue(view).map(\.id)) { _, ids in leaving.formIntersection(ids) }
        .inspectorSheet(title: String(localized: "Queued", comment: "Title of the queue sheet"), close: close)
    }

    /// The chat's own messages in their order, which the owner may change; a task's wait in that task's queue.
    private var ownIds: [String] { messages.filter { $0.threadId == thread }.map(\.id) }

    private func listed(_ message: QueuedMessageView) -> some View {
        row(message)
            .listRowBackground(Color.clear)
            .listRowSeparator(.hidden)
            .listRowInsets(EdgeInsets(top: Space.xxs, leading: Space.gutter, bottom: Space.xxs, trailing: Space.gutter))
            .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                Button(role: .destructive) { remove(message) } label: { AppMenuLabel(String(localized: "Remove", comment: "Queue sheet: removes a queued message"), systemImage: "trash") }
                    .tint(Tone.failure)
                    .disabled(model.steeringQueued.contains(message.id))
            }
    }

    private func row(_ message: QueuedMessageView) -> some View {
        let place: Int = messages.firstIndex { $0.id == message.id } ?? 0
        let ids: [String] = ownIds
        let at: Int? = ids.firstIndex(of: message.id)
        let edit: ((QueuedMessageView) -> Void)? = at == nil ? nil : self.edit
        return VStack(alignment: .leading, spacing: 0) {
            if let edit {
                Button { edit(message) } label: { words(message) }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("queue.row")
                    .disabled(model.steeringQueued.contains(message.id))
                    .accessibilityHint(String(localized: "Edits it in the composer", comment: "VoiceOver hint of a queued message"))
            } else {
                words(message).accessibilityIdentifier("queue.row")
            }
            // Whole at the accessibility sizes: two tasks' titles may differ only at their ends (item 4204).
            if let task = task(of: message) {
                Text(task.title).textRole(.footnote).foregroundStyle(Tone.secondary)
                    .lineLimit(dynamicTypeSize.isAccessibilitySize ? nil : 1)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.bottom, Space.xs)
            }
            WrappingRow(spacing: Space.xs) {
                if model.offersQueuedSteer(message, listedIn: thread) { steerButton(message) }
                if message.separate { apartButton(message) }
                nowButton(message)
            }
        }
        .padding(.horizontal, Space.m)
        .padding(.vertical, Space.xs)
        .background(Tone.card, in: rounded(Radius.section))
        .accessibilityElement(children: .contain)
        .accessibilityLabel(named(String(localized: "Queued \(place + 1) of \(messages.count): \(message.text)", comment: "VoiceOver: a queued message; the arguments are its place, the count and its words"), for: message))
        .accessibilityActions {
            if !model.steeringQueued.contains(message.id) {
                Button(sendNowWords(message)) { model.perform(.sendQueuedNow(thread: message.threadId, message: message.id)) }
                if let edit {
                    Button(String(localized: "Edit", comment: "Under a refused message: puts its words back in the composer")) { edit(message) }
                }
                Button(String(localized: "Remove", comment: "Queue sheet: removes a queued message")) { remove(message) }
            }
            if let at, at > 0 {
                Button(String(localized: "Move up", comment: "VoiceOver action: moves a queued message one place earlier")) {
                    model.perform(.reorder(thread: thread, ids: reordered(ids, moving: message.id, to: at - 1)))
                }
            }
            if let at, at < ids.count - 1 {
                Button(String(localized: "Move down", comment: "VoiceOver action: moves a queued message one place later")) {
                    model.perform(.reorder(thread: thread, ids: reordered(ids, moving: message.id, to: at + 1)))
                }
            }
        }
    }

    private func words(_ message: QueuedMessageView) -> some View {
        Text(message.text).textRole(.body).foregroundStyle(Tone.text).multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, minHeight: Metric.hit, alignment: .leading).contentShape(Rectangle())
    }

    /// The task whose queue the message waits in; `nil` for one of the chat's own.
    private func task(of message: QueuedMessageView) -> ChatTaskView? {
        message.threadId == thread ? nil : view?.tasks?.tasks.first { $0.threadId == message.threadId }
    }

    /// `words` with the title of the task the message waits for: the same words may wait for two tasks.
    private func named(_ words: String, for message: QueuedMessageView) -> String { namingTarget(words, task(of: message)?.title) }

    /// Whether what the message waits for is at work, which **Send now** stops.
    private func atWork(_ message: QueuedMessageView) -> Bool {
        if let task = task(of: message) { return taskPhase(task) == .working }
        return message.threadId == thread && view?.newest?.active == true
    }

    /// What VoiceOver says of Send now: that it stops the task at work too.
    private func sendNowWords(_ message: QueuedMessageView) -> String {
        if atWork(message) {
            return String(localized: "Stop task and send now", comment: "Queue sheet: stops any running task and starts a queued message now")
        }
        return String(localized: "Send now", comment: "Queue sheet: starts a queued message now when no task is shown at work")
    }

    private func nowButton(_ message: QueuedMessageView) -> some View {
        Button { model.perform(.sendQueuedNow(thread: message.threadId, message: message.id)) } label: {
            Text(
                atWork(message)
                    ? String(localized: "Stop and send", comment: "Queue sheet, a short button: stops the running task and starts the queued message now")
                    : String(localized: "Send now", comment: "Queue sheet: starts a queued message now when no task is shown at work"))
        }
        .buttonStyle(ChipButtonStyle())
        .disabled(model.steeringQueued.contains(message.id))
        .accessibilityLabel(named(sendNowWords(message), for: message))
        .accessibilityIdentifier("queue.now")
    }

    private func steerButton(_ message: QueuedMessageView) -> some View {
        Button {
            steerProblem = nil
            model.steerQueued(message, listedIn: thread) { problem in
                steerProblem = problem
                if problem == nil { leaving.insert(message.id) }
            }
        } label: {
            Text(String(localized: "Add to task", comment: "Queue sheet, a short button: sends a queued message into the running task without stopping it"))
        }
        .buttonStyle(ChipButtonStyle())
        .disabled(model.steeringQueued.contains(message.id) || parting.contains(message.id))
        .accessibilityLabel(named(String(localized: "Add to current task", comment: "Queue sheet: sends a queued message into the running task without stopping it"), for: message))
        .accessibilityIdentifier("queue.steer")
    }

    /// **Run separately** (item 2131): the message starts as a task of its own, beside the one at work.
    private func apartButton(_ message: QueuedMessageView) -> some View {
        Button { runApart(message) } label: {
            Text(String(localized: "Run separately", comment: "Queue sheet: starts a queued message now as a task of its own, beside the one at work"))
        }
        .buttonStyle(ChipButtonStyle())
        .disabled(parting.contains(message.id) || model.steeringQueued.contains(message.id))
        .accessibilityLabel(named(String(localized: "Run separately", comment: "Queue sheet: starts a queued message now as a task of its own, beside the one at work"), for: message))
        .accessibilityIdentifier("queue.apart")
        .accessibilityHint(String(localized: "Starts it now as a separate task, beside the one at work", comment: "VoiceOver hint of Run separately in the queue sheet"))
    }

    /// Starts the message now as a task of its own (`POST /api/queue/{id}/move`, no task): the chat shows it with its line;
    /// a refusal is said here, and the message stays.
    private func runApart(_ message: QueuedMessageView) {
        parting.insert(message.id)
        Task {
            let problem: String? = await model.moveToNewTask(message.id)
            parting.remove(message.id)
            if let problem {
                toast = ToastMessage(
                    id: UUID(), text: String(localized: "It did not start: \(problem)", comment: "Queue sheet: Run separately was refused; the argument is the Mac's words"),
                    systemImage: "exclamationmark.triangle", actionTitle: nil)
                return
            }
            leaving.insert(message.id)
        }
    }

    /// Takes the message out of the queue now (item 2134): before, the removal waited for the Undo toast to go, and a
    /// sheet closed within its 4 seconds never sent it, so the message started after all.
    private func remove(_ message: QueuedMessageView) {
        leaving.insert(message.id)
        model.perform(.removeQueued(thread: message.threadId, message: message.id))
        AccessibilityNotification.Announcement(String(localized: "Removed from the queue", comment: "Toast after removing a queued message")).post()
    }
}
