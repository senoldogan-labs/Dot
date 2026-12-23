import DotEngine
import SwiftUI

// The Tasks root (items 3604, 3615 and 3626): Dot at work now and recent chats, from the thread rows Home already
// holds, and the scheduled tasks between them, which it reads. It stands as the floating bar's middle root, where
// Today stood; chats that wait on the owner stand on Chats, and Chats is the full list.

/// One chat of a Tasks section: the chat, the bot or group chat it opens under, and that owner's name where the row wears it.
struct TodayChat: Identifiable, Equatable {
    let owner: String
    let row: ThreadRow
    let ownerName: String?
    var id: String { row.summary.id }
}

/// The sections from the thread rows (pure, item 3604): waits on you from the one live source
/// (`waitingChats`, the `needsOwner` rule), Dot at work now as the Working filter lists it (`homeChatsAtWork`,
/// item 3891), and recent chats newest first, capped at three, hidden chats and those at work aside. A chat
/// stands once in each section, by id, however many owners hold it; a chat that waits also stands among the
/// recent ones and is counted once, in the waits alone. A bot's recent chats are its conversations
/// (`isConversation`); a group's are as they stand, under the group and wearing its name.
struct TodayDay: Equatable {
    let waiting: [TodayChat]
    let working: [TodayChat]
    let recent: [TodayChat]
    /// How many chats wait on the owner, each once, however many sections it stands in.
    var waitingCount: Int { waiting.count }
}

func todayDay(bots: [Bot], groups: [GroupChat]) -> TodayDay {
    func named(_ chat: UnreadChat, nameBot: Bool) -> TodayChat {
        let name: String? = groups.first { $0.id == chat.owner }?.team.record.name
            ?? (nameBot ? bots.first { $0.id == chat.owner && !$0.isDot }?.record.name : nil)
        return TodayChat(owner: chat.owner, row: chat.row, ownerName: name)
    }
    func once(_ chats: [TodayChat]) -> [TodayChat] {
        var seen: Set<String> = []
        return chats.filter { seen.insert($0.id).inserted }
            .sorted { ($0.row.summary.updatedAt, $0.id) > ($1.row.summary.updatedAt, $1.id) }
    }
    let waiting: [TodayChat] = once(waitingChats(bots: bots, groups: groups).map { named($0, nameBot: false) })
    let working: [TodayChat] = homeChatsAtWork(bots: bots, groups: groups).map { named($0, nameBot: true) }
    let atWork: Set<String> = Set(working.map(\.id))
    // A group's chats first, so a chat two owners hold stands recent under its group.
    let conversations: [UnreadChat] = groups.flatMap { group in group.chats.map { UnreadChat(owner: group.id, row: $0) } }
        + bots.flatMap { bot in bot.chats.filter { isConversation($0.summary) }.map { UnreadChat(owner: bot.id, row: $0) } }
    let recent: [TodayChat] = Array(once(conversations.filter { $0.row.summary.hiddenAt == nil && !atWork.contains($0.id) }
        .map { named($0, nameBot: false) }).prefix(3))
    return TodayDay(waiting: waiting, working: working, recent: recent)
}

/// What stands in place of everything on Tasks (pure, item 3933): that nothing is there only once the Mac has said it
/// holds no schedule, as the list of them comes after the chats; until then, that the page is being read.
enum TasksEmpty { case reading, nothing }

func tasksEmpty(_ day: TodayDay, schedules: Loadable<[ScheduleView]>) -> TasksEmpty? {
    guard day.working.isEmpty, day.recent.isEmpty else { return nil }
    return switch schedules {
    case .loading: .reading
    case .failed: nil
    case .loaded(let all): schedulesOnTasks(all).isEmpty ? .nothing : nil
    }
}

/// Whether Stop on a chat at work ends something (pure, item 3905): its own run, or the helpers it waits on or let go. One
/// that only keeps a command, a loop or a watcher at work has nothing a stop of the chat ends.
func stopsFromItsRow(_ row: ThreadRow) -> Bool {
    chatHoldsWork(row) || (row.helpers ?? 0) > 0 || (row.background ?? []).contains { $0.kind == "helper" }
}

/// What Tasks reads of its own (item 3946). The home list holds it, as Tasks leaves the tree for every other root: what
/// was read last stands at once when the owner comes back.
struct TasksReads {
    /// Set by a read (`take`) and by the owner's own change, which an answer already on its way must not undo.
    var schedules: Loadable<[ScheduleView]> = .loading { didSet { schedulesAsked += 1 } }
    var failsafe: Loadable<FailsafeState> = .loading { didSet { failsafeAsked += 1 } }
    /// What the schedules were last read at; `nil` before the first read.
    private(set) var schedulesReadAt: ActivityWake?
    /// Counts of the reads asked for and the changes made since: an answer counts only while its own is the newest.
    private(set) var schedulesAsked: Int = 0
    private(set) var failsafeAsked: Int = 0

    mutating func askSchedules() -> Int {
        schedulesAsked += 1
        return schedulesAsked
    }

    mutating func askFailsafe() -> Int {
        failsafeAsked += 1
        return failsafeAsked
    }

    /// The answer of the read `asked`. A failure leaves what an earlier read said. While nothing was read yet an older
    /// answer is better than none, and the newer read still counts after it.
    mutating func take(_ read: Loadable<[ScheduleView]>, asked: Int, at wake: ActivityWake) {
        let held: Bool = schedules.value != nil
        guard asked == schedulesAsked || !held else { return }
        schedulesReadAt = wake
        guard read.value != nil || !held else { return }
        let newest: Int = schedulesAsked
        schedules = read
        schedulesAsked = newest
    }

    mutating func take(_ read: Loadable<FailsafeState>, asked: Int) {
        guard asked == failsafeAsked, read.value != nil || failsafe.value == nil else { return }
        failsafe = read
    }
}

/// Tasks itself (item 3626): Dot at work now, each with Stop (item 3905), capped at two rows behind "Show N more" as the
/// new chat's strip caps its own (item 3553), then recent chats. An empty section shows no heading; both empty is the
/// empty state. The scheduled tasks stand between them (`TasksSchedules`). A row opens its chat under its owner. While Dot works, Stop everything stands at the foot. No waiting
/// section and no pinned faces: waiting chats stand on Chats.
struct TasksRoot: View {
    let bots: [Bot]
    let groups: [GroupChat]
    @Binding var reads: TasksReads
    let open: (BotRoute) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dynamicTypeSize) private var textSize: DynamicTypeSize
    @State private var expanded: Set<String> = []
    /// The run asked to stop from here, by its chat: the button says so until the row has changed or the Mac refused.
    @State private var stopping: [String: String] = [:]

    var body: some View {
        let day: TodayDay = todayDay(bots: bots, groups: groups)
        VStack(alignment: .leading, spacing: Space.groupedGutter) {
            let scheduled: Bool = !schedulesOnTasks(reads.schedules.value ?? []).isEmpty
            switch tasksEmpty(day, schedules: reads.schedules) {
            case nil: EmptyView()
            case .reading:
                LoadingState(message: String(localized: "Reading your Mac…", comment: "Settings: a page waits for its first read"))
                    .containerRelativeFrame(.vertical) { length, _ in max(length - Metric.hit, 0) }
            case .nothing:
                EmptyState(
                    title: String(localized: "No tasks yet", comment: "Tasks: the empty state title (item 3626)"),
                    systemImage: "checklist",
                    detail: String(
                        localized: "Chats Dot is working on and recently finished chats stand here.",
                        comment: "Tasks: the empty state sentence (item 3626)"),
                    actionTitle: nil, action: {})
                // Centred in the root's area, as a whole page's empty state is (item 3562).
                .containerRelativeFrame(.vertical) { length, _ in max(length - Metric.hit, 0) }
            }
            if !day.working.isEmpty {
                section(
                    "working", header: String(localized: "Dot is working now", comment: "Tasks: the heading over the chats at work now"),
                    chats: day.working)
            }
            if let schedulesProblem {
                FailureBanner(failure: schedulesProblem, retry: { readSchedules() })
                    .environment(\.openDiagnosis, { model.open(place: .settings([.mac])) })
            } else if scheduled {
                TasksSchedules(all: $reads.schedules)
            }
            if !day.recent.isEmpty {
                GroupedSection(header: String(localized: "Recent chats", comment: "Tasks: the heading over the newest chats"), footer: nil) {
                    ForEach(day.recent) { chat in row(chat, line: stateLine(chat)) }
                }
            }
            if reads.failsafe.value?.engaged == true {
                EverythingStopped(failsafe: $reads.failsafe)
            } else if !day.working.isEmpty {
                StopEverythingButton(failsafe: $reads.failsafe)
            }
        }
        .padding(.horizontal, Space.gutter).padding(.vertical, Space.s)
        .accessibilityElement(children: .contain).accessibilityIdentifier("home.tasks")
        // Read again when what works changes: a stop of everything pressed on the Mac ends the work of this page.
        .task(id: day.working.map(\.id)) { readFailsafe() }
        // Read as the page comes and again on what the Mac tells, as the page of all is (item 3662).
        .task(id: ActivityWake(heard: model.heard, live: model.transport == .up)) { readSchedules() }
        // A stop the Mac refused may be pressed again; opening the chat says why it did not go.
        .onChange(of: model.refusedDoings) { _, refused in
            for doing in refused { stopping[doing.thread] = nil }
        }
    }

    /// Why the scheduled tasks could not be read at all.
    private var schedulesProblem: SettingsFailure? {
        if case .failed(let failure) = reads.schedules { failure } else { nil }
    }

    // The two reads run in tasks of their own (item 3946). From Settings, Tasks comes into the tree while the system still
    // changes the tab, and the system cancels the page's own task then and starts it no second time.

    private func readFailsafe() {
        let reads: Binding<TasksReads> = $reads
        let asked: Int = reads.wrappedValue.askFailsafe()
        Task {
            let read: Loadable<FailsafeState> = await model.read { api throws(DaemonRequestError) in try await api.failsafe() }
            reads.wrappedValue.take(read, asked: asked)
        }
    }

    private func readSchedules() {
        let reads: Binding<TasksReads> = $reads
        let wake: ActivityWake = ActivityWake(heard: model.heard, live: model.transport == .up)
        let settles: Bool = reads.wrappedValue.schedulesReadAt.map { $0 != wake } ?? false
        let asked: Int = reads.wrappedValue.askSchedules()
        Task {
            if settles {
                guard await ActivityWake.settled(), reads.wrappedValue.schedulesAsked == asked else { return }
            }
            let read: Loadable<[ScheduleView]> = await model.read { api throws(DaemonRequestError) in try await api.schedules() }
            reads.wrappedValue.take(read, asked: asked, at: wake)
        }
    }

    /// One capped section: two rows, the rest behind "Show N more".
    private func section(_ key: String, header: String, chats: [TodayChat]) -> some View {
        let open: Bool = expanded.contains(key)
        return GroupedSection(header: header, footer: nil) {
            ForEach(open ? chats : Array(chats.prefix(homeDayRowsShown))) { chat in
                workingRow(chat)
            }
            if chats.count > homeDayRowsShown, !open {
                Button(String(localized: "Show \(chats.count - homeDayRowsShown) more", comment: "Tasks: shows the rest of a section")) {
                    expanded.insert(key)
                }
                .buttonStyle(SecondaryButtonStyle())
                .padding(.horizontal, Space.groupedGutter).padding(.vertical, Space.s)
                .accessibilityIdentifier("home.tasks.more.\(key)")
            }
        }
    }

    /// A chat at work: its row, with Stop beside it, or under it at the accessibility text sizes. Stop ends what the
    /// composer's Stop ends in that chat: its run, its tasks and their helpers. It goes through the outbox as that one.
    private func workingRow(_ chat: TodayChat) -> some View {
        let run: String = chat.row.summary.latestRunId
        let asked: Bool = stopping[chat.id] == run
        let layout: AnyLayout = textSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 0)) : AnyLayout(HStackLayout(spacing: 0))
        return layout {
            row(chat, line: stateLine(chat))
            if stopsFromItsRow(chat.row) {
                Button {
                    stopping[chat.id] = run
                    model.perform(.stopChat(thread: chat.id))
                } label: {
                    Text(asked
                        ? String(localized: "Stopping…", comment: "A stop is on its way to the Mac")
                        : String(localized: "Stop", comment: "Chat toolbar: stops the run at work"))
                    .fixedSize()
                }
                .buttonStyle(SecondaryButtonStyle())
                .disabled(asked)
                .accessibilityLabel(String(localized: "Stop \(chat.row.summary.title)", comment: "VoiceOver on Stop beside a chat at work; the argument is the chat's title"))
                .accessibilityIdentifier("home.tasks.stop.\(chat.id)")
                .padding(textSize.isAccessibilitySize ? .leading : .trailing, Space.groupedGutter)
                .padding(.bottom, textSize.isAccessibilitySize ? Space.s : 0)
            }
        }
    }

    /// A row's second line: where the chat stands, else its last line, with its owner's name before it where the row
    /// wears one.
    private func stateLine(_ chat: TodayChat) -> String {
        let words: String = rowStateWords(rowState(chat.row)) ?? chat.row.summary.lastMessage
        return [chat.ownerName, words].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")
    }

    /// One chat row: its title, its line and its time as one VoiceOver element, opening the chat under its owner.
    private func row(_ chat: TodayChat, line: String) -> some View {
        let time: String = rowTime(chat.row.summary.updatedAt, now: .now)
        return Button { open(BotRoute(bot: chat.owner, thread: chat.id, find: nil)) } label: {
            HStack(alignment: .firstTextBaseline, spacing: Space.s) {
                VStack(alignment: .leading, spacing: Space.xxs) {
                    Text(chat.row.summary.title).textRole(.body).fontWeight(.medium).foregroundStyle(Tone.text).lineLimit(2)
                    if !line.isEmpty {
                        Text(line).textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(2)
                    }
                }
                Spacer(minLength: Space.xs)
                RowTrailing(time: time)
            }
            .padding(.horizontal, Space.groupedGutter).padding(.vertical, Space.s)
            .frame(minHeight: Metric.hit).contentShape(Rectangle())
        }
        .buttonStyle(RowPressStyle()).accessibilityElement(children: .ignore)
        .accessibilityLabel([chat.row.summary.title, line, time].filter { !$0.isEmpty }.joined(separator: ", "))
        .accessibilityIdentifier("home.tasks.chat.\(chat.id)")
    }
}
