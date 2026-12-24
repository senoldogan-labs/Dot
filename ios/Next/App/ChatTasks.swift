import DotEngine
import SwiftUI

// A chat's tasks on the phone (item 2013, slice 3 of item 1982): the sheet the capsule's "N tasks" opens, and the toast that says where a message sent to a chat with several tasks
// went, with Open and Move. The web shows the same words.

extension EnvironmentValues {
    /// The chat whose screen pushed this one (a task opened from its chat's sheet): opening that chat again goes back to
    /// it instead of pushing it again. `nil` for a screen the list opened.
    @Entry var pushedFrom: String? = nil
}

/// A message sent from `thread`'s screen that went somewhere the owner did not pick, with the chat's tasks as they stood
/// after it (the titles, and where **Move** can send it).
struct RoutedSend: Identifiable, Equatable, Sendable {
    let id: UUID
    let thread: String
    let notice: RouteNotice
    let tasks: TasksView
}

/// The routed message the chat of `thread` says next: the oldest of its own, and none while one is `shown` (pure).
func nextRouted(_ sends: [RoutedSend], shown: RoutedSend?, thread: String) -> RoutedSend? {
    shown == nil ? sends.first { $0.thread == thread } : nil
}

// MARK: Words

/// A task's state as its row says it.
func taskPhaseWords(_ phase: TaskPhase) -> String {
    switch phase {
    case .working: String(localized: "Working", comment: "Status word: a run is at work")
    case .waits: String(localized: "Waits for you", comment: "Tasks sheet: the task's run ended asking the owner something")
    case .done: String(localized: "Done", comment: "Status word: the run finished")
    case .stopped: String(localized: "task.stopped", defaultValue: "Stopped", comment: "Tasks sheet: the task's run was stopped")
    case .failed: String(localized: "Failed", comment: "Status word: the run failed")
    }
}

/// Older daemons omit the worker; a known worker ID without a name is unavailable, not necessarily deleted.
func taskWorkerWords(_ task: ChatTaskView) -> String? {
    guard task.agentId != nil else { return nil }
    return task.agentName ?? String(localized: "Unavailable bot", comment: "Work order: its bot name is unavailable")
}

/// A task's name in the sheet and the Move picker: "This chat" for the chat's own.
func taskTitleWords(_ task: ChatTaskView) -> String {
    task.own ? String(localized: "This chat", comment: "Title of the run inspector") : task.title
}

/// What the toast says of where a message went.
func routeNoticeWords(_ notice: RouteNotice) -> String {
    switch notice {
    case .startedNew(let title, _, _):
        String(localized: "Started a new task: \(title)", comment: "Toast: the message started a task of its own; the argument is its title")
    case .sentTo(let title, _, _, _):
        String(localized: "Sent to \(title)", comment: "Toast: the message went to another task of the chat; the argument is its title")
    case .stoppedAll:
        String(localized: "Stopped every task", comment: "Toast: the message was a stop and stopped every task of the chat")
    case .stopped(let title):
        String(localized: "Stopped \(title)", comment: "Toast: the message was a stop of one task; the argument is its title")
    }
}

// MARK: A task in its chat

/// The line under the owner's message that a task works on (item 4045): how the task stands, after its title where the
/// message does not say the same; a tap opens the task's own screen.
struct TaskLineRow: View {
    let line: ChatTaskLine
    let open: () -> Void

    private var ink: Color {
        switch line.phase {
        case .waits: ChatStatus.waitingOnYou.tone.color
        case .failed: Tone.failure
        case .working, .done, .stopped: Tone.secondary
        }
    }

    var body: some View {
        let state: String = taskPhaseWords(line.phase)
        Button(action: open) {
            HStack(spacing: Space.xxs) {
                if let title = line.title {
                    Text(verbatim: "\(title) ·").foregroundStyle(Tone.secondary).lineLimit(1).truncationMode(.tail)
                }
                Text(state).foregroundStyle(ink).lineLimit(1).layoutPriority(1)
                Symbol(name: "chevron.right", context: .chevron).foregroundStyle(Tone.glyph)
            }
            .textRole(.footnote)
            .frame(maxWidth: .infinity, minHeight: Metric.hit, alignment: .trailing)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(line.title ?? String(localized: "Task", comment: "Chat mode: Dot does the job on the Mac"))
        .accessibilityValue(state)
        .accessibilityAddTraits(.isButton)
        .accessibilityIdentifier("task.line")
    }
}

// MARK: The tasks sheet

/// Every task of the chat (the capsule's "N tasks"): the face and name of the bot at work on it (item 2760), its name,
/// its state, Stop on one at work, a tap opens its thread.
struct TasksSheet: View {
    let thread: String
    let open: (String) -> Void
    let close: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    /// The tasks read while the sheet is open, again after each change of the chat list: a task's state moves on in its
    /// own thread, which this chat's view may not have been read again for.
    @State private var fresh: TasksView?

    private var tasks: [ChatTaskView] { (fresh ?? model.chat(thread)?.view?.tasks)?.tasks ?? [] }

    var body: some View {
        SheetCard(header: nil) {
            ForEach(tasks) { task in row(task) }
        }
        .task(id: model.list.revision) {
            // Changes come in bursts; one that is overtaken in the wait is not read.
            if fresh != nil { do { try await Task.sleep(for: .milliseconds(300)) } catch { return } }
            if let read: TasksView = await model.tasks(of: thread) { fresh = read }
        }
        .inspectorSheet(title: String(localized: "This chat's tasks", comment: "Title of the sheet of a chat's tasks"), close: close)
    }

    private func row(_ task: ChatTaskView) -> some View {
        let phase: TaskPhase = taskPhase(task)
        let unread: Bool = task.unread == true && !task.own
        return HStack(alignment: .top, spacing: 0) {
            Button { open(task.threadId) } label: {
                WorkRow(
                    faceId: task.agentId, look: task.agentId.flatMap { lookOf($0, in: model.agents) },
                    title: taskTitleWords(task), detail: nil, state: taskPhaseWords(phase),
                    stateInk: phase == .waits ? ChatStatus.waitingOnYou.tone.color : phase == .failed ? Tone.failure : Tone.secondary, doing: taskWorkerWords(task)
                ) {
                    // A task whose end the owner has not seen (item 2756): its chat's row is unread for it until it opens.
                    if unread { Circle().fill(Tone.action).frame(width: 10, height: 10) }
                }
            }
            .buttonStyle(.plain)
            .accessibilityElement(children: .combine)
            .accessibilityValue(unread ? String(localized: "task.unread", defaultValue: "Unread", comment: "Tasks sheet and capsule: a task whose end the owner has not seen") : "")
            if phase == .working {
                RowStop(name: taskTitleWords(task), identifier: "tasks.stop") { model.perform(.stop(run: task.runId, thread: task.threadId)) }
            }
        }
        .padding(.leading, Space.m)
        .padding(.trailing, phase == .working ? 0 : Space.m)
        .accessibilityIdentifier("tasks.row")
    }
}

// MARK: The toast of a routed message

/// Where a message went, as a toast with **Open** (the task) and, for one sent to another task, **Move**.
struct RouteToastView: View {
    let notice: RouteNotice
    let open: (() -> Void)?
    let move: (() -> Void)?
    let dismiss: () -> Void

    var body: some View {
        HStack(spacing: Space.s) {
            HStack(spacing: Space.xs) {
                Symbol(name: "square.stack", context: .feedback).foregroundStyle(Tone.text)
                Text(routeNoticeWords(notice)).textRole(.footnote).fontWeight(.semibold).foregroundStyle(Tone.text).lineLimit(2)
            }
            if let open { action(String(localized: "task.open", defaultValue: "Open", comment: "Toast of a routed message: opens the task it went to"), open) }
            if let move { action(String(localized: "Move", comment: "Toast of a routed message: sends it to another task"), move) }
        }
        .padding(.leading, Space.m)
        .padding(.trailing, open == nil && move == nil ? Space.m : Space.xxs)
        .padding(.vertical, Space.xxs)
        .frame(minHeight: Metric.hit + Space.xs)
        .background(Tone.glassFallback, in: AnyShape(rounded(Radius.bubble)))
        .accessibilityElement(children: .contain)
        .accessibilityAction(.escape, dismiss)
        .accessibilityIdentifier("route.toast")
    }

    private func action(_ title: String, _ run: @escaping () -> Void) -> some View {
        Button(title, action: run)
            .textRole(.footnote).fontWeight(.semibold)
            .foregroundStyle(Tone.onAction)
            .padding(.horizontal, Space.m)
            .frame(minHeight: 32)
            .background(Tone.action, in: Capsule())
            .frame(minHeight: Metric.hit)
            .contentShape(Rectangle())
            .buttonStyle(.plain)
    }
}

// MARK: The model's side

extension AppModel {
    /// The tasks of the chat of `thread`, read now; `nil` when they could not be read (logged).
    func tasks(of thread: String) async -> TasksView? {
        guard let engine else { return nil }
        do throws(DaemonRequestError) {
            return try await engine.api.tasks(of: thread)
        } catch {
            logger.warning("the tasks could not be read thread=\(thread, privacy: .public) error=\(error.description, privacy: .public)")
            return nil
        }
    }

    /// A message sent from `thread` went where `routed` says: the chat's tasks are read for its title, and the notice is
    /// kept for that chat's screen. Nothing is kept when it went to `thread` itself or its task is unknown.
    func heard(_ routed: RoutedMessage, from thread: String) async {
        guard let tasks: TasksView = await tasks(of: thread) else { return }
        guard let notice: RouteNotice = routeNotice(routed, shown: thread, tasks: tasks) else {
            if routed.threadId != thread {
                logger.warning("a routed message names no task of its chat thread=\(thread, privacy: .public) task=\(routed.threadId, privacy: .public)")
            }
            return
        }
        routedSends.append(RoutedSend(id: UUID(), thread: thread, notice: notice, tasks: tasks))
    }

    /// The chat's screen said the notice.
    func routedSaid(_ id: UUID) {
        routedSends.removeAll { $0.id == id }
    }

    /// **Send to the chat** (item 2759): the newest result of the task `thread` goes to the chat it is a task of. The toast
    /// says where it went, that it had gone before, or the Mac's words when it did not go.
    func sendTaskResult(of thread: String) async -> ToastMessage {
        guard let engine else {
            return ToastMessage(id: UUID(), text: String(localized: "Not paired with a Mac", comment: "A call that needs the Mac when this phone is not paired"), systemImage: "exclamationmark.triangle", actionTitle: nil)
        }
        do throws(DaemonRequestError) {
            let sent: TaskResultSent = try await engine.api.sendTaskResult(thread: thread)
            let text: String =
                sent.sent
                ? String(localized: "The result went to \(sent.chatTitle)", comment: "Toast: Send to the chat handed the task's result; the argument is the chat's title")
                : String(localized: "This result was already sent to \(sent.chatTitle)", comment: "Toast: Send to the chat found the task's result handed before; the argument is the chat's title")
            return ToastMessage(id: UUID(), text: text, systemImage: "checkmark", actionTitle: nil)
        } catch {
            logger.error("the task's result was not sent thread=\(thread, privacy: .public) error=\(error.description, privacy: .public)")
            return ToastMessage(
                id: UUID(), text: String(localized: "Not sent: \(proofWords(error) ?? error.detail)", comment: "Toast: Send to the chat failed; the argument is the Mac's words"),
                systemImage: "exclamationmark.triangle", actionTitle: nil)
        }
    }

    /// **Move**: the queued message (or else the run) to the task of `to`, or to a new task (`nil`); where it went next
    /// is said as a routed message is. `nil` when it moved, else the daemon's words.
    func move(message: String?, run: String?, to: String?, from thread: String) async -> String? {
        guard let engine else { return String(localized: "Not paired with a Mac", comment: "A call that needs the Mac when this phone is not paired") }
        do throws(DaemonRequestError) {
            let routed: RoutedMessage
            if let message {
                routed = try await engine.api.moveQueued(message, to: to)
            } else if let run {
                routed = try await engine.api.moveRun(run, to: to)
            } else {
                preconditionFailure("a routed message to move names its queued message or its run")
            }
            await heard(routed, from: thread)
            return nil
        } catch {
            logger.error("a move failed thread=\(thread, privacy: .public) to=\(to ?? "new", privacy: .public) error=\(error.description, privacy: .public)")
            return proofWords(error) ?? error.detail
        }
    }
}

/// Shows the toast of a message this chat's screen sent that went to another task (item 2013), and the "Move to" picker
/// of its Move.
struct RouteToastHost: ViewModifier {
    let thread: String
    @Binding var routeToast: RoutedSend?
    @Binding var moving: RoutedSend?
    let open: (String) -> Void
    let tell: (ToastMessage) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool

    func body(content: Content) -> some View {
        content
            .overlay(alignment: .bottom) {
                if let shown = routeToast {
                    RouteToastView(
                        notice: shown.notice, open: opened(shown.notice).map { task in { routeToast = nil; open(task) } },
                        move: movable(shown.notice) ? { routeToast = nil; moving = shown } : nil, dismiss: { routeToast = nil }
                    )
                    .padding(.horizontal, Space.gutter)
                    .padding(.bottom, Space.xs)
                    .transition(reduceMotion ? .opacity : .move(edge: .bottom).combined(with: .opacity))
                    .task(id: shown.id) {
                        AccessibilityNotification.Announcement(routeNoticeWords(shown.notice)).post()
                        do { try await Task.sleep(for: .seconds(6)) } catch { return }
                        if routeToast?.id == shown.id { routeToast = nil }
                    }
                }
            }
            .onChange(of: model.routedSends, initial: true) { sayNext() }
            .onChange(of: routeToast) { sayNext() }
            .confirmationDialog(
                String(localized: "Move to", comment: "Title of the picker of where Move sends a routed message"),
                isPresented: Binding(get: { moving != nil }, set: { if !$0 { moving = nil } }), titleVisibility: .visible, presenting: moving
            ) { send in
                if let source = moveSource(send.notice) {
                    ForEach(moveTargets(from: source.thread, tasks: send.tasks)) { task in
                        Button(taskTitleWords(task)) { move(message: source.message, run: source.run, to: task.threadId) }
                    }
                    if source.toNewTask {
                        Button(String(localized: "New task", comment: "Move to: a task of its own")) {
                            move(message: source.message, run: source.run, to: nil)
                        }
                    }
                }
            }
    }

    /// Says the next routed message once the one on screen is gone, so that each keeps its Open and Move.
    private func sayNext() {
        guard let next = nextRouted(model.routedSends, shown: routeToast, thread: thread) else { return }
        routeToast = next
        model.routedSaid(next.id)
    }

    private func move(message: String?, run: String?, to: String?) {
        Task {
            if let problem = await model.move(message: message, run: run, to: to, from: thread) {
                tell(ToastMessage(id: UUID(), text: String(localized: "Not moved: \(problem)", comment: "Toast: Move failed; the argument is the Mac's words"), systemImage: "exclamationmark.triangle", actionTitle: nil))
            }
        }
    }

    /// The task Open opens, `nil` for a notice that names none to open.
    private func opened(_ notice: RouteNotice) -> String? {
        switch notice {
        case .startedNew(_, let thread, _), .sentTo(_, let thread, _, _): thread
        case .stoppedAll, .stopped: nil
        }
    }

    private func movable(_ notice: RouteNotice) -> Bool {
        moveSource(notice) != nil
    }
}
