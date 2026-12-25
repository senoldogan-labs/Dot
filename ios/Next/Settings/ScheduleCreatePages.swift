import DotEngine
import SwiftUI

// MARK: New scheduled task

/// How often a new schedule runs, as the form's picker offers it (the web form's presets, a single time, or a cron form).
enum RhythmKind: String, CaseIterable, Identifiable, Sendable {
    case daily
    case weekdays
    case weekly
    case hourly
    case once
    case custom

    var id: String { rawValue }

    var title: String {
        switch self {
        case .daily: String(localized: "Every day", comment: "New schedule: runs every day")
        case .weekdays: String(localized: "Weekdays", comment: "New schedule: runs Monday to Friday")
        case .weekly: String(localized: "Every week", comment: "New schedule: runs on one weekday")
        case .hourly: String(localized: "Every hour", comment: "Schedule rhythm")
        case .once: String(localized: "Once", comment: "New schedule: runs a single time")
        case .custom: String(localized: "Custom times", comment: "New schedule: a cron form typed by hand")
        }
    }
}

/// The same timing choices drive both sheets. A repeat is a wall clock, so use a fixed offset to store its picker
/// value regardless of the phone's zone or today's clock change. A one-off is an absolute date.
struct ScheduleRhythmDraft {
    var kind: RhythmKind = .daily
    var time: Date = Date(timeIntervalSince1970: 9 * 3600)
    var weekday: Int = 1
    var day: Date = Date.now.addingTimeInterval(3600)
    var cron: String = ""

    init(selection: ScheduleRhythm = .daily(hour: 9, minute: 0)) {
        switch selection {
        case .hourly: kind = .hourly
        case .daily(let hour, let minute): clock(.daily, hour: hour, minute: minute)
        case .weekdays(let hour, let minute): clock(.weekdays, hour: hour, minute: minute)
        case .weekly(let day, let hour, let minute):
            weekday = day
            clock(.weekly, hour: hour, minute: minute)
        case .once(let date):
            kind = .once
            day = date
        case .custom(let text):
            kind = .custom
            cron = text
        }
    }

    private mutating func clock(_ kind: RhythmKind, hour: Int, minute: Int) {
        self.kind = kind
        time = Date(timeIntervalSince1970: TimeInterval(hour * 3600 + minute * 60))
    }

    var selection: ScheduleRhythm {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = .gmt
        let parts = calendar.dateComponents([.hour, .minute], from: time)
        let hour = parts.hour ?? 9
        let minute = parts.minute ?? 0
        switch kind {
        case .daily: return .daily(hour: hour, minute: minute)
        case .weekdays: return .weekdays(hour: hour, minute: minute)
        case .weekly: return .weekly(weekday: weekday, hour: hour, minute: minute)
        case .hourly: return .hourly
        case .once: return .once(day)
        case .custom: return .custom(cron)
        }
    }

    var complete: Bool { kind != .custom || selection.cron?.split(separator: " ").count == 5 }
}

/// The two forms show identical cadence controls. An edit also names the saved schedule's effective repeat zone.
struct ScheduleWhen: View {
    @Binding var draft: ScheduleRhythmDraft
    let repeatZone: String?
    let onceZone: TimeZone?
    let originalDay: Date?
    let repeatId: String
    var onceFooter: String? = nil
    @Environment(\.locale) private var locale: Locale

    /// When it runs: the rhythm, then the one control it needs; the footer says it in words, as the list will.
    var body: some View {
        GroupedSection(header: String(localized: "When", comment: "New schedule: when it runs"), footer: whenFooter) {
            MenuPickerRow(
                title: String(localized: "Repeat", comment: "New schedule: how often it runs"),
                choices: RhythmKind.allCases.map { MenuChoice(value: $0, title: $0.title) }, selection: $draft.kind
            )
            .accessibilityIdentifier(repeatId)
            switch draft.kind {
            case .daily, .weekdays:
                timeRow
            case .weekly:
                MenuPickerRow(
                    title: String(localized: "Day", comment: "New schedule: the weekday it runs on"),
                    choices: weekdayOrder.map { MenuChoice(value: $0, title: weekdayCalendar.weekdaySymbols[$0]) }, selection: $draft.weekday)
                timeRow
            case .hourly:
                EmptyView()
            case .once:
                DatePicker(String(localized: "Date and time", comment: "New schedule: the moment of a single run"), selection: $draft.day, in: earliestDay..., displayedComponents: [.date, .hourAndMinute])
                    .environment(\.timeZone, onceZone ?? .current)
                    .textRole(.body).padding(.horizontal, Space.groupedGutter).frame(minHeight: Metric.row)
            case .custom:
                TextField(String("0 9 * * 1-5"), text: $draft.cron).textRole(.body).monospaced().textInputAutocapitalization(.never).autocorrectionDisabled()
                    .padding(Space.groupedGutter)
                    .accessibilityLabel(String(localized: "Custom time form", comment: "VoiceOver: the custom timing field"))
            }
        }
    }

    private var earliestDay: Date {
        let now: Date = .now
        return min(now, originalDay ?? now)
    }

    private var timeRow: some View {
        DatePicker(String(localized: "Time of day", comment: "New schedule: the clock time it runs at"), selection: $draft.time, displayedComponents: [.hourAndMinute])
            .environment(\.timeZone, .gmt)
            .textRole(.body).padding(.horizontal, Space.groupedGutter).frame(minHeight: Metric.row)
    }

    private var whenFooter: String {
        switch draft.kind {
        case .once:
            return onceFooter ?? onceZone?.identifier ?? String(localized: "At this moment in your time.", comment: "New schedule footer: a single run is read in the phone's zone")
        case .custom:
            if let repeatZone {
                return String(localized: "Five parts separated by spaces: minute, hour, day of the month, month, day of the week, in \(repeatZone). Very frequent schedules are refused.",
                              comment: "Schedule edit: the cron form, with the schedule's time zone")
            }
            return String(localized: "Five parts separated by spaces: minute, hour, day of the month, month, day of the week, in your Mac's time zone. Very frequent schedules are refused.",
                          comment: "New schedule footer: the cron form")
        default:
            let summary: String = rhythmWords(cron: draft.selection.cron, runAt: nil, locale: locale) ?? draft.kind.title
            if let repeatZone { return "\(summary) · \(repeatZone)" }
            return String(localized: "\(summary), in your Mac's time zone.", comment: "New schedule footer: the rhythm in words; repeats are read in the Mac's zone")
        }
    }

    /// Weekdays from Monday, as the Mac's lists show them; cron's numbers (0 Sunday).
    private var weekdayOrder: [Int] { [1, 2, 3, 4, 5, 6, 0] }

    private var weekdayCalendar: Calendar {
        var calendar: Calendar = Calendar(identifier: .gregorian)
        calendar.locale = locale
        return calendar
    }
}

/// Settings › Scheduled tasks › +: a new schedule, as the Mac's form makes one, within what a phone is for: its name and
/// what Dot does, when (every day, weekdays, one weekday, every hour, once, or a cron form), the check and the watched
/// sources a repeating one can run first (item 3516), the agent it runs as, task or research, the model and its
/// reasoning, the approvals and goal mode, and the four run choices each firing takes (item 3436, as the web form
/// offers them for a once too). Each choice left on Default takes the Mac's configured one (or the agent's) when it
/// fires and is left out of the body; the time zone choice stays on the Mac's form.
struct ScheduleCreateSheet: View {
    /// The agent a bot's Routines makes it for; `nil`: Dot.
    let agentId: String?
    /// The debug scene (`settings-schedule-new`) opens it scrolled to the run choices (item 3563).
    let opensAtRunChoices: Bool
    let save: (ScheduleCreate) async -> SettingsFailure?
    @Environment(\.dismiss) private var dismiss: DismissAction
    @Environment(AppModel.self) private var model: AppModel
    @State private var name: String = ""
    @State private var goal: String = ""
    @State private var rhythmDraft = ScheduleRhythmDraft()
    /// Its check file (item 3516), empty for none, and its watched sources, one a line.
    @State private var precheck: String = ""
    @State private var watch: String = ""
    @State private var runner: ScheduleRunner
    @State private var approvals: String?
    @State private var goalMode: Bool = false
    @State private var runChoices: ScheduleRunChoices = ScheduleRunChoices()
    @State private var scheduleStatus: Loadable<StatusView> = .loading
    @State private var write: ScheduleDraftWrite = .editing
    @State private var discardAsked: Bool = false

    init(agentId: String?, opensAtRunChoices: Bool = false, save: @escaping (ScheduleCreate) async -> SettingsFailure?) {
        self.agentId = agentId
        self.opensAtRunChoices = opensAtRunChoices
        self.save = save
        _runner = State(initialValue: ScheduleRunner(agentId: agentId))
    }

    var body: some View {
        NavigationStack {
            SettingsScroll(
                title: String(localized: "New scheduled task", comment: "Title of the new schedule sheet"), opensAtEnd: opensAtRunChoices
            ) {
                if case .failed(let problem) = write { FailureBanner(failure: problem, retry: nil) }
                GroupedSection(header: String(localized: "Name", comment: "Schedule edit: the name"), footer: nil) {
                    TextField(String(localized: "Weekly report", comment: "New schedule: the name's placeholder"), text: $name).textRole(.body).padding(Space.groupedGutter)
                        .accessibilityIdentifier("scheduleNew.name")
                }
                GroupedSection(header: String(localized: "What Dot does", comment: "Schedule edit: the goal"), footer: nil) {
                    TextField(String(localized: "Read my mail and tell me what needs me", comment: "New schedule: the goal's placeholder"), text: $goal, axis: .vertical)
                        .lineLimit(3...10).textRole(.body).padding(Space.groupedGutter)
                        .accessibilityIdentifier("scheduleNew.goal")
                }
                ScheduleWhen(draft: $rhythmDraft, repeatZone: nil, onceZone: nil, originalDay: nil, repeatId: "scheduleNew.repeat")
                if rhythmDraft.kind != .once {
                    ScheduleCheckFields(precheck: $precheck, watch: $watch, precheckId: "scheduleNew.precheck", watchId: "scheduleNew.watch")
                }
                ScheduleRunnerFields(runner: $runner, savedAgentId: agentId, savedAgentName: nil)
                GroupedSection(header: String(localized: "Approvals", comment: "Schedule edit: the approval mode"), footer: nil) {
                    ForEach(scheduleApprovals, id: \.self) { mode in
                        RadioRow(title: approvalWords(mode), description: nil, isSelected: approvals == mode) { approvals = mode }
                    }
                    ToggleRow(
                        systemImage: nil, title: String(localized: "Goal mode", comment: "Schedule edit: keep working until the goal is met"),
                        description: String(localized: "Keeps working until the goal is met", comment: "Schedule edit: what goal mode does"), isOn: $goalMode, footnote: nil)
                }
                ScheduleRunChoicesSection(choices: $runChoices, status: scheduleStatus, saved: ScheduleRunChoices(), idPrefix: "scheduleNew")
            }
            .disabled(!write.canChange)
            .toolbar {
                ScheduleSheetToolbar(
                    write: write, ready: complete,
                    title: String(localized: "Add", comment: "New schedule toolbar: makes it"),
                    submitID: "scheduleNew.add", cancel: {
                        guard write.canChange else { return }
                        if dirty { discardAsked = true } else { dismiss() }
                    }, submit: commit)
            }
            .confirmationDialog(String(localized: "Discard your changes?", comment: "Edit sheet: cancel with unsaved changes"), isPresented: $discardAsked, titleVisibility: .visible) {
                Button(String(localized: "Discard", comment: "Edit sheet: throws the changes away"), role: .destructive) { if write.canChange { dismiss() } }
                    .disabled(!write.canChange)
            }
        }
        .presentationDetents([.large])
        .interactiveDismissDisabled(dirty || !write.canChange)
        .task {
            scheduleStatus = await model.read { api throws(DaemonRequestError) in try await api.fullStatus() }
        }
    }

    private var trimmedName: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var trimmedGoal: String { goal.trimmingCharacters(in: .whitespacesAndNewlines) }

    private var complete: Bool {
        !trimmedName.isEmpty && !trimmedGoal.isEmpty && rhythmDraft.complete
    }

    /// Any choice moved from where the sheet opened: a swipe or Cancel then asks before throwing it away.
    private var dirty: Bool {
        !name.isEmpty || !goal.isEmpty || rhythmDraft.selection != .daily(hour: 9, minute: 0) || runner != ScheduleRunner(agentId: agentId) || approvals != nil || goalMode
            || runChoices != ScheduleRunChoices() || !precheck.isEmpty || !watch.isEmpty
    }

    private func commit() {
        guard complete, !discardAsked, write.begin() else { return }
        // A repeating schedule only, as the web form sends them; none picked sends neither key (item 3516).
        let repeating: Bool = rhythmDraft.kind != .once
        let trimmedPrecheck: String = precheck.trimmingCharacters(in: .whitespaces)
        let sources: [String] = watchedSources(watch)
        let body: ScheduleCreate = ScheduleCreate(
            name: trimmedName, goal: trimmedGoal, rhythm: rhythmDraft.selection, zone: .current, mode: runner.mode, model: runner.modelRef, effort: runner.effort,
            approvals: approvals, goalMode: goalMode ? true : nil, agentId: runner.agentId, runChoices: runChoices,
            precheck: repeating && !trimmedPrecheck.isEmpty ? trimmedPrecheck : nil,
            watch: repeating && !sources.isEmpty ? sources : nil)
        Task {
            let failure = await save(body)
            write.finish(failure)
            if write == .saved { dismiss() }
        }
    }
}

// MARK: History

/// The first line of a run's answer, for a history row; `nil` when it said nothing (pure).
func firingSummary(_ result: String) -> String? {
    let line: String = result.split(separator: "\n", omittingEmptySubsequences: true).first.map { $0.trimmingCharacters(in: .whitespaces) } ?? ""
    return line.isEmpty ? nil : line
}

/// Scheduled tasks › a schedule › History: its last runs, at its time and by hand, newest first, each with how it went,
/// when, and the first line of its answer; a run opens its chat. Above them, why the newest time started no task, or
/// that it was cut off (`historyFailureWords`); below them, what did not run (`ScheduleView.notes`).
struct ScheduleHistoryPage: View {
    let schedule: ScheduleView
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.locale) private var locale: Locale
    @State private var state: Loadable<ScheduleHistory> = .loading
    @State private var reads = PageReads()
    @State private var chat: BotRoute?

    var body: some View {
        SettingsScroll(title: String(localized: "History", comment: "Schedule: its last runs")) {
            LoadedPage(state: state, retry: { Task { await load() } }) { history in
                // The schedule as read with its runs, never the one the page was opened with (item 4202).
                let firings: [ScheduleFiring] = history.firings
                let failure: String? = historyFailureWords(history.schedule.record.lastStatus)
                if let failure {
                    Notice(tone: .failure, message: failure, dismiss: nil).accessibilityIdentifier("scheduleHistory.failed")
                }
                let notes: [ScheduleNote] = history.schedule.notes ?? []
                if firings.isEmpty {
                    if failure == nil && notes.isEmpty {
                        EmptyState(
                            title: String(localized: "Not started yet", comment: "Schedule history: empty"), systemImage: "clock",
                            detail: String(localized: "Its tasks show here once one starts.", comment: "Schedule history: what fills it"), actionTitle: nil, action: {}
                        ).fillsScrollPage()
                    }
                } else {
                    GroupedSection(header: history.schedule.record.name, footer: nil) {
                        ForEach(firings) { firing in row(firing) }
                    }
                }
                if !notes.isEmpty {
                    GroupedSection(header: String(localized: "What did not run", comment: "Schedule history: times it skipped, its switch-off and tasks not tried again"), footer: nil) {
                        ForEach(notes, id: \.self) { note in noteRow(note) }
                    }
                }
            }
        }
        .navigationDestination(item: $chat) { route in PushedBotChat(route: route) { chat = nil } }
        .task { await load() }
        .pullsToRefresh { await load() }
    }

    private func when(_ seconds: Double) -> String {
        Date(timeIntervalSince1970: seconds).formatted(.dateTime.day().month(.abbreviated).hour().minute().locale(locale))
    }

    private func noteRow(_ note: ScheduleNote) -> some View {
        ListRow(systemImage: "forward.end", title: when(note.at), description: scheduleNoteWords(note.status), accessory: .none)
            .accessibilityIdentifier("scheduleHistory.note")
    }

    private func row(_ firing: ScheduleFiring) -> some View {
        let outcome: RunOutcome = RunOutcome(status: firing.run.status)
        let partial: Bool = endedPartial(status: firing.run.status, endReason: firing.run.endReason)
        let word: String = partial ? ChatStatus.partlyDone.word : outcome.word
        let said: String = [word, firingSummary(firing.run.result)].compactMap { $0 }.joined(separator: " · ")
        return Button { chat = model.route(for: firing.run.threadId, knownOwner: firing.run.agentId ?? schedule.agentId) } label: {
            ListRow(systemImage: partial ? "exclamationmark.circle" : outcome.symbol, title: when(firing.run.createdAt), description: said, accessory: .chevron)
        }
        .buttonStyle(RowPressStyle())
        .accessibilityIdentifier("scheduleHistory.run")
        .accessibilityHint(String(localized: "Opens its chat", comment: "VoiceOver: a schedule's run opens its chat"))
    }

    private func load() async {
        let id: String = schedule.id
        guard let fresh: Loadable<ScheduleHistory> = await $reads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.scheduleHistory(id, limit: 20) }
        }) else { return }
        state = fresh
    }
}

/// Shared by the new and edit forms so that both show the same receipt state.
struct ScheduleSheetToolbar: ToolbarContent {
    let write: ScheduleDraftWrite
    let ready: Bool
    let title: String
    let submitID: String
    let cancel: () -> Void
    let submit: () -> Void

    var body: some ToolbarContent {
        ToolbarItem(placement: .cancellationAction) {
            Button(action: cancel) {
                AppLabel(String(localized: "Cancel", comment: "Edit sheet toolbar: discards the edits"), systemImage: "xmark", textStyle: .body)
            }
            .disabled(!write.canChange)
            .accessibilityIdentifier("schedule.cancel")
        }
        ToolbarItem(placement: .confirmationAction) {
            if write == .saving {
                Text(String(localized: "Saving…", comment: "A sheet's change is on its way to the Mac"))
                    .accessibilityIdentifier("schedule.saving")
            } else {
                Button(action: submit) { AppLabel(title, systemImage: "checkmark", textStyle: .body) }
                    .disabled(!ready || !write.canChange)
                    .accessibilityIdentifier(submitID)
            }
        }
    }
}
