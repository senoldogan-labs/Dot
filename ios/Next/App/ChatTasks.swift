import DotEngine
import SwiftUI

// A chat's tasks on the phone (item 2013, slice 3 of item 1982): the line of a task in its chat, the sheet the capsule's
// "N tasks" opens on a Mac that tells no rows of its tasks, and the toast of a message that stopped tasks.

extension EnvironmentValues {
    /// The chat whose screen pushed this one (a task opened from its chat's sheet): opening that chat again goes back to
    /// it instead of pushing it again. `nil` for a screen the list opened.
    @Entry var pushedFrom: String? = nil
    /// The chat a task's sheet stands over (item 4046); `nil` on every other screen.
    @Entry var taskSheet: TaskSheetHost? = nil
}

/// What a task's sheet hands the chat under it (item 4046). A screen given one has no message box of its own: words meant
/// for a box go to that chat's, which sends them on to the task, and the sheet closes. Equal by the chat, so that a new
/// drawing of the chat alone draws the sheet no more.
struct TaskSheetHost: Equatable, Sendable {
    let chat: String
    let say: @MainActor @Sendable (String) -> Void
    let takeBack: @MainActor @Sendable (String, [ComposerAttachment]) -> DraftKeep
    let quote: @MainActor @Sendable (String) -> Void

    static func == (lhs: TaskSheetHost, rhs: TaskSheetHost) -> Bool { lhs.chat == rhs.chat }
}

/// A message sent from `thread`'s screen that stopped tasks of its chat.
struct RoutedSend: Identifiable, Equatable, Sendable {
    let id: UUID
    let thread: String
    let notice: RouteNotice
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

/// A task's name in the tasks sheet: "This chat" for the chat's own.
func taskTitleWords(_ task: ChatTaskView) -> String {
    task.own ? String(localized: "This chat", comment: "Title of the run inspector") : task.title
}

/// What the toast says of what a message stopped.
func routeNoticeWords(_ notice: RouteNotice) -> String {
    switch notice {
    case .stoppedAll:
        String(localized: "Stopped every task", comment: "Toast: the message was a stop and stopped every task of the chat")
    case .stopped(let title):
        String(localized: "Stopped \(title)", comment: "Toast: the message was a stop of one task; the argument is its title")
    }
}

// MARK: A task in its chat

/// A live task borrows its own stream while its row is on screen. The parent stays the visible
/// chat for replies and notifications. Only an explicit request for details opens the sheet.
struct WorkingTaskRow: View {
    let line: ChatTaskLine
    let stopping: Bool
    let stop: () -> Void
    let details: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.dynamicTypeSize) private var typeSize: DynamicTypeSize
    @State private var expanded: Bool = false
    @State private var opening: Task<Supervisor, Never>?

    private var progress: String {
        if stopping { return String(localized: "Stopping", comment: "Work line: Stop was pressed and the run has not ended") }
        guard let chat = model.chat(line.thread), chat.freshness == .live, let timeline = chat.runs[line.run],
            let now = workNow(of: chat, run: line.run, stopping: false)
        else { return taskPhaseWords(.working) }
        if case .told(let words) = now { return words }
        if summarySays(now), let summary = workSummary(of: chat, run: line.run) { return summary }
        if now == .typing || now == .thinking,
            let first = timeline.events.last(where: { $0.kind == "first_words" || $0.kind == "assistant" }),
            first.kind == "first_words", let words = first.data["text"]?.string
        {
            return firstWordsText(words)
        }
        return workLineWords(now, wordsInSight: false) ?? taskPhaseWords(.waits)
    }

    var body: some View {
        let words: String = progress
        let bot: String = model.chat(line.thread)?.view?.thread.agentId ?? dotAgentId
        VStack(alignment: .leading, spacing: 0) {
            Button { expanded.toggle() } label: {
                HStack(spacing: Space.xs) {
                    LivingBotFace(id: bot, look: model.look(of: bot), size: Metric.slotFace, alive: !stopping).iconSlot()
                    Text(words).textRole(.footnote).foregroundStyle(Tone.secondary)
                        .lineLimit(expanded || typeSize.isAccessibilitySize ? nil : 2)
                        .multilineTextAlignment(.leading)
                    Symbol(name: "chevron.down", context: .chevron).foregroundStyle(Tone.glyph)
                        .rotationEffect(.degrees(expanded ? 180 : 0))
                }
                .frame(maxWidth: .infinity, minHeight: Metric.hit, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel([line.title, words].compactMap { $0 }.joined(separator: ", "))
            .accessibilityValue(
                expanded ? String(localized: "Expanded", comment: "VoiceOver value of an open disclosure")
                    : String(localized: "Collapsed", comment: "VoiceOver value of a closed disclosure"))
            .accessibilityIdentifier("task.line")
            if expanded {
                VStack(alignment: .leading, spacing: 0) {
                    if let title = line.title, title != words {
                        Text(title).textRole(.footnote).foregroundStyle(Tone.secondary)
                    }
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: Space.m) { actions }.fixedSize(horizontal: true, vertical: false)
                        VStack(alignment: .leading, spacing: 0) { actions }
                    }
                }
                .iconSlotIndent()
            }
        }
        .loneStepLine()
        .animation(motionAnimation(.disclosure, reduceMotion: reduceMotion), value: expanded)
        .onAppear {
            guard opening == nil, let supervisor = model.engine?.supervisor else { return }
            opening = Task {
                await supervisor.openChat(line.thread)
                return supervisor
            }
        }
        .onDisappear {
            // A fast scroll can remove the row before the stream has even opened.
            guard let started = opening else { return }
            opening = nil
            Task { await started.value.closeChat(line.thread) }
        }
    }

    @ViewBuilder private var actions: some View {
        Button(String(localized: "Details", comment: "Waiting line: opens the run inspector"), action: details)
            .buttonStyle(PlainRowButtonStyle())
            .accessibilityIdentifier("task.details")
        if !stopping {
            Button(String(localized: "Stop the task", comment: "Chat menu: stops the whole task at work, keeping the draft in the composer"), action: stop)
                .buttonStyle(PlainRowButtonStyle())
                .accessibilityIdentifier("task.stop")
        }
    }
}

/// A task that waits or has ended (item 4045). A tap opens its cards and history.
struct TaskLineRow: View {
    let line: ChatTaskLine
    let open: () -> Void
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize

    private var ink: Color {
        switch line.phase {
        case .waits: ChatStatus.waitingOnYou.tone.color
        case .failed: Tone.failure
        case .working, .done, .stopped: Tone.secondary
        }
    }

    var body: some View {
        let state: String = taskPhaseWords(line.phase)
        // At the accessibility sizes the title beside the state left a few of its letters: the two stand one under the other.
        let large: Bool = dynamicTypeSize.isAccessibilitySize
        let words: AnyLayout =
            large ? AnyLayout(VStackLayout(alignment: .trailing, spacing: 0)) : AnyLayout(HStackLayout(spacing: Space.xxs))
        Button(action: open) {
            HStack(spacing: Space.xxs) {
                words {
                    if let title = line.title {
                        Text(verbatim: large ? title : "\(title) ·").foregroundStyle(Tone.secondary).lineLimit(large ? 2 : 1)
                            .truncationMode(.tail).multilineTextAlignment(.trailing)
                    }
                    Text(state).foregroundStyle(ink).lineLimit(large ? nil : 1).layoutPriority(1)
                }
                Symbol(name: "chevron.right", context: .chevron).foregroundStyle(Tone.glyph)
            }
            .textRole(.footnote)
            .frame(maxWidth: .infinity, minHeight: Metric.hit, alignment: .topTrailing)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        // The words stand under their message as a message's own note does; the room to tap is below them, in part under
        // the next row, which is drawn over it.
        .padding(.top, Space.xxs - Space.m)
        .padding(.bottom, large ? 0 : -Space.s)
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
            // One that waits for the owner is at work too (item 4213): its run still holds its place.
            if taskIsActive(task) {
                RowStop(name: taskTitleWords(task), identifier: "tasks.stop") { model.perform(.stop(run: task.runId, thread: task.threadId)) }
            }
        }
        .padding(.leading, Space.m)
        .padding(.trailing, taskIsActive(task) ? 0 : Space.m)
        .accessibilityIdentifier("tasks.row")
    }
}

// MARK: A task's sheet

/// The Stop of a task's sheet, where a chat has its message box (item 4046): it stops that task alone.
struct TaskStopButton: View {
    let stop: () -> Void

    var body: some View {
        Button(action: stop) {
            Label(String(localized: "Stop the task", comment: "Chat menu: stops the whole task at work, keeping the draft in the composer"), pen: "stop.fill")
        }
        .buttonStyle(SecondaryButtonStyle())
        .frame(maxWidth: .infinity)
        .accessibilityIdentifier("task.stop")
    }
}

// MARK: The toast of a stop

/// What a message stopped, as a toast.
struct RouteToastView: View {
    let notice: RouteNotice
    let dismiss: () -> Void

    var body: some View {
        HStack(spacing: Space.xs) {
            Symbol(name: "square.stack", context: .feedback).foregroundStyle(Tone.text)
            Text(routeNoticeWords(notice)).textRole(.footnote).fontWeight(.semibold).foregroundStyle(Tone.text).lineLimit(2)
        }
        .padding(.horizontal, Space.m)
        .padding(.vertical, Space.xxs)
        .frame(minHeight: Metric.hit + Space.xs)
        .background(Tone.glassFallback, in: AnyShape(rounded(Radius.bubble)))
        .accessibilityElement(children: .contain)
        .accessibilityAction(.escape, dismiss)
        .accessibilityIdentifier("route.toast")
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

    /// A message sent from `thread` stopped tasks of its chat: the chat's tasks are read for a title, and the notice is
    /// kept for that chat's screen. A message that went anywhere else stands in the chat itself.
    func heard(_ routed: RoutedMessage, from thread: String) async {
        guard routed.kind == "stopped", let tasks: TasksView = await tasks(of: thread) else { return }
        guard let notice: RouteNotice = routeNotice(routed, tasks: tasks) else {
            logger.warning("a stopped task is not of its chat thread=\(thread, privacy: .public) task=\(routed.threadId, privacy: .public)")
            return
        }
        routedSends.append(RoutedSend(id: UUID(), thread: thread, notice: notice))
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

    /// **Run separately**: the queued message starts as a task of its own. `nil` when it did, else the daemon's words.
    func moveToNewTask(_ message: String) async -> String? {
        guard let engine else { return String(localized: "Not paired with a Mac", comment: "A call that needs the Mac when this phone is not paired") }
        do throws(DaemonRequestError) {
            _ = try await engine.api.moveQueued(message, to: nil)
            return nil
        } catch {
            logger.error("a queued message did not start as a task error=\(error.description, privacy: .public)")
            return proofWords(error) ?? error.detail
        }
    }
}

/// Shows the toast of a message this chat's screen sent that stopped tasks (item 2013).
struct RouteToastHost: ViewModifier {
    let thread: String
    @Binding var routeToast: RoutedSend?
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool

    func body(content: Content) -> some View {
        content
            .overlay(alignment: .bottom) {
                if let shown = routeToast {
                    RouteToastView(notice: shown.notice, dismiss: { routeToast = nil })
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
    }

    /// Says the next routed message once the one on screen is gone.
    private func sayNext() {
        guard let next = nextRouted(model.routedSends, shown: routeToast, thread: thread) else { return }
        routeToast = next
        model.routedSaid(next.id)
    }
}
