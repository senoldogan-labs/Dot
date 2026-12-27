import DotEngine
import DotLook
import SwiftUI

// MARK: Scheduled tasks

/// A schedule's rhythm in words, as the web's `rhythm.js` says it ("Every 30 minutes", "Every day at 08:00", "Weekdays
/// at 09:30", "Every Monday at 09:00", "Mon, Wed at 18:30", "Once, 17 Nov at 12:00"); `nil` for a cron form that has no
/// words (a day of the month, a range of minutes), where the daemon's own `when` stands (pure).
func rhythmWords(cron: String?, runAt: Double?, locale: Locale) -> String? {
    if let runAt {
        let date: String = Date(timeIntervalSince1970: runAt).formatted(.dateTime.day().month(.abbreviated).hour().minute().locale(locale))
        return String(localized: "Once, \(date)", comment: "Schedule rhythm: runs once at a date and time")
    }
    guard let cron else { return nil }
    let fields: [String] = cron.split(separator: " ", omittingEmptySubsequences: true).map(String.init)
    guard fields.count == 5 else { return nil }
    func number(_ text: String, after prefix: String) -> Int? { text.hasPrefix(prefix) ? Int(text.dropFirst(prefix.count)) : nil }
    if fields[1] == "*", fields[2] == "*", fields[3] == "*", fields[4] == "*" {
        if let every = number(fields[0], after: "*/") { return String(localized: "Every \(every) minutes", comment: "Schedule rhythm") }
    }
    if fields[2] == "*", fields[3] == "*", fields[4] == "*", fields[0] == "0" {
        if fields[1] == "*" { return String(localized: "Every hour", comment: "Schedule rhythm") }
        if let every = number(fields[1], after: "*/") { return String(localized: "Every \(every) hours", comment: "Schedule rhythm") }
    }
    guard fields[2] == "*", fields[3] == "*", let minute = Int(fields[0]), (0..<60).contains(minute) else { return nil }
    let hours: [Int] = fields[1].split(separator: ",").compactMap { Int($0) }
    guard !hours.isEmpty, hours.count == fields[1].split(separator: ",").count, hours.allSatisfy({ (0..<24).contains($0) }) else { return nil }
    let times: String = Array(Set(hours)).sorted().map { String(format: "%02d:%02d", $0, minute) }.joined(separator: ", ")
    var calendar: Calendar = Calendar(identifier: .gregorian)
    calendar.locale = locale
    switch fields[4] {
    case "*": return String(localized: "Every day at \(times)", comment: "Schedule rhythm; the argument is one or more clock times")
    case "1-5": return String(localized: "Weekdays at \(times)", comment: "Schedule rhythm; the argument is one or more clock times")
    default:
        let days: [Int] = fields[4].split(separator: ",").compactMap { Int($0) }.map { $0 % 7 }
        guard !days.isEmpty, days.count == fields[4].split(separator: ",").count, days.allSatisfy({ (0..<7).contains($0) }) else { return nil }
        let ordered: [Int] = Array(Set(days)).sorted { ($0 + 6) % 7 < ($1 + 6) % 7 }
        if ordered == [6, 0] { return String(localized: "Weekends at \(times)", comment: "Schedule rhythm; the argument is one or more clock times") }
        if ordered.count == 1 {
            return String(localized: "Every \(calendar.weekdaySymbols[ordered[0]]) at \(times)", comment: "Schedule rhythm; a weekday's name, then clock times")
        }
        let names: String = ordered.map { calendar.shortWeekdaySymbols[$0] }.joined(separator: ", ")
        return String(localized: "\(names) at \(times)", comment: "Schedule rhythm; short weekday names, then clock times")
    }
}

/// Why the daemon says a firing of a schedule started no task, from its last status; `nil` for any other status (pure).
func unstartedReason(_ lastStatus: String) -> String? {
    for prefix in ["failed to fire: ", "failed to start: "] where lastStatus.hasPrefix(prefix) {
        return String(lastStatus.dropFirst(prefix.count))
    }
    return nil
}

/// Whether a schedule's last status says that its last attempt failed (pure): its task failed or was cut off, or none
/// could start.
func scheduleFailed(_ lastStatus: String) -> Bool {
    lastStatus == "failed" || lastStatus == "interrupted" || unstartedReason(lastStatus) != nil
}

/// What a schedule's History says of a last attempt that its list of started tasks may not show (pure): one that started
/// no task, or one cut off; `nil` otherwise.
func historyFailureWords(_ lastStatus: String) -> String? {
    if let reason = unstartedReason(lastStatus) {
        return String(localized: "Its last attempt could not start: \(reason)", comment: "Schedule history: the newest time started no task; the argument is why, in the Mac's words")
    }
    if lastStatus == "interrupted" {
        return String(localized: "Its last attempt was cut off before it finished.", comment: "Schedule history: the newest task was stopped by Dot's own restart or crash")
    }
    return nil
}

/// What a schedule's row says of its switch-off or of a task not tried again, from its last status, whatever its
/// notices (item 3732, pure); `nil` for any other status.
func scheduleStoppedWords(_ lastStatus: String) -> String? {
    let switchedOff: String = "switched off: "
    if let row = lastStatus.wholeMatch(of: /switched off: its last (\d+) tasks failed/), let count: Int = Int(row.1) {
        return String(localized: "Switched off after \(count) failed tasks in a row", comment: "Schedule: Dot switched it off for its failures")
    }
    if lastStatus.hasPrefix(switchedOff) {
        let reason: String = String(lastStatus.dropFirst(switchedOff.count))
        return String(localized: "Switched off: \(reason)", comment: "Schedule: Dot switched it off; the argument is why, in the Mac's words")
    }
    let notTried: String = "not tried again: "
    if lastStatus.hasPrefix(notTried) {
        let reason: String = String(lastStatus.dropFirst(notTried.count))
        return String(localized: "Not tried again: \(reason)", comment: "Schedule: its last task was not tried again; the argument is why, in the Mac's words")
    }
    return nil
}

/// What a schedule's History says of a time that ran nothing, from the status the Mac kept (item 3732, pure).
func scheduleNoteWords(_ status: String) -> String {
    switch status {
    case "skipped: the previous task was still going":
        return String(localized: "Skipped: its previous task was still going", comment: "Schedule history: why a time started no task")
    case "skipped: the emergency stop is engaged":
        return String(localized: "Skipped: the emergency stop was on", comment: "Schedule history: why a time started no task")
    default: break
    }
    if let paused = status.wholeMatch(of: /skipped: (.+) is paused/) {
        return String(localized: "Skipped: \(String(paused.1)) was paused", comment: "Schedule history: why a time started no task; the argument is a bot's name")
    }
    let skipped: String = "skipped: "
    if status.hasPrefix(skipped) {
        return String(localized: "Skipped: \(String(status.dropFirst(skipped.count)))", comment: "Schedule history: a time started no task; the argument is why, in the Mac's words")
    }
    return scheduleStoppedWords(status) ?? status
}

/// A time beside now, as a schedule's lines say it: "in 1 hour", "yesterday" (pure).
private func scheduleTime(_ seconds: Double, now: Date, locale: Locale) -> String {
    let relative: RelativeDateTimeFormatter = RelativeDateTimeFormatter()
    relative.locale = locale
    relative.dateTimeStyle = .named
    return relative.localizedString(for: Date(timeIntervalSince1970: seconds), relativeTo: now)
}

/// Where a schedule stands: ran once, paused, or its next start; `nil` when it has none (pure).
private func scheduleStanding(_ schedule: ScheduleView, now: Date, locale: Locale) -> String? {
    let record: ScheduleRecord = schedule.record
    if schedule.ranOnce == true {
        return String(localized: "Ran once", comment: "Schedule: a one-time task that ran at its time and has no run left")
    }
    if !record.enabled {
        return scheduleStoppedWords(record.lastStatus) ?? String(localized: "Paused", comment: "Schedule: switched off")
    }
    if schedule.agent?.pausedAt != nil {
        return String(localized: "Its agent is paused", comment: "Schedule: the agent it runs as is paused")
    }
    return record.nextRunAt.map {
        String(localized: "Next start: \(scheduleTime($0, now: now, locale: locale))", comment: "Schedule: when it runs next (relative)")
    }
}

/// How a schedule's last tasks failed; `nil` when they did not (pure).
func scheduleFailureWords(_ record: ScheduleRecord) -> String? {
    guard scheduleFailed(record.lastStatus) else { return nil }
    // The count is of tasks that ran: a time that started none does not add to it, and is told alone.
    return unstartedReason(record.lastStatus) == nil && record.runsFailedInRow > 1
        ? String(localized: "Failed \(record.runsFailedInRow) times in a row", comment: "Schedule: its last runs failed")
        : String(localized: "Last attempt failed", comment: "Schedule: its last run failed")
}

/// The lines under a schedule's name: when it runs, then how it stands (its next start, paused, failed). When it ran last
/// is told only of one with no next start, as the History has every run (item 4360).
func scheduleLine(_ schedule: ScheduleView, now: Date, locale: Locale) -> String {
    let record: ScheduleRecord = schedule.record
    let rhythm: String = rhythmWords(cron: record.cron, runAt: record.cron == nil ? record.runAt : nil, locale: locale) ?? schedule.when
    let standing: String? = scheduleStanding(schedule, now: now, locale: locale)
    let waits: Bool = record.enabled && schedule.ranOnce != true && schedule.agent?.pausedAt == nil && record.nextRunAt != nil
    let last: String? = scheduleFailureWords(record) ?? (waits ? nil : record.lastRunAt).map {
        String(localized: "Last attempt: \(scheduleTime($0, now: now, locale: locale))", comment: "Schedule: when it ran last (relative)")
    }
    let stopped: String? = record.enabled ? scheduleStoppedWords(record.lastStatus) : nil
    let state: String = [standing, stopped, last].compactMap(\.self).joined(separator: " · ")
    return state.isEmpty ? rhythm : rhythm + "\n" + state
}

/// What a verified result cost (item 2139), as the web's `perResult` says it: the dollars of `cost` (every run's,
/// failed ones too) over the `verified` runs; "on a plan" when all of it ran on a subscription, "cost unknown" when a
/// model had no price (pure).
func perResultCost(_ cost: CostEstimate?, verified: Int) -> String {
    let unknown: String = String(localized: "cost unknown", comment: "Usage: a cost with no price known")
    guard let cost, let usd = cost.usd, verified > 0 else { return unknown }
    if !cost.planModels.isEmpty, usd == 0 { return String(localized: "on a plan", comment: "Usage: a cost paid by a subscription") }
    let each: Double = usd / Double(verified)
    let money: String = each == 0 ? "$0" : each < 0.01 ? "<$0.01" : String(format: "$%.2f", each)
    return "~\(money)\(cost.planModels.isEmpty ? "" : " + plan")"
}

/// What runs came to beside their cost (item 2139), as the web's `resultsLine` says it: "3 of 4 tasks done · A verified
/// result: 1M word pieces, ~$0.10 · 2 scheduled checks with no changes, ~2M word pieces saved"; a part with nothing to tell is left out (pure).
func resultsWords(_ results: RunResults, locale: Locale) -> String {
    if results.runs == 0, results.quiet == 0 { return String(localized: "No task ended", comment: "Usage: no run ended in the period") }
    var parts: [String] = []
    if results.runs > 0 {
        parts.append(String(localized: "\(results.verified) of \(results.runs) tasks done", comment: "Usage: runs that ended done of those that ended"))
    }
    if results.verified > 0 {
        let tokens: String = tokenWords(results.tokens / results.verified, locale: locale)
        let cost: String = perResultCost(results.cost, verified: results.verified)
        parts.append(String(localized: "A verified result: \(tokens) word pieces, \(cost)", comment: "Usage: what one run that ended done cost; tokens, then dollars"))
    }
    if results.quiet > 0 {
        let saved: String = tokenWords(results.savedTokens, locale: locale)
        parts.append(String(localized: "\(results.quiet) scheduled checks with no changes, ~\(saved) word pieces saved", comment: "Usage: scheduled times that ran no model, and the tokens that saved"))
    }
    return parts.joined(separator: " · ")
}

/// What the offer of item 2362 says of a schedule's runs, as the web's Scheduled tasks page says it (pure).
func idleOfferWords(_ offer: IdleSchedule) -> String {
    String(
        localized: "This routine found nothing new in \(offer.quiet) of its last \(offer.looked) tasks; run it only when something changes?",
        comment: "Schedules: the offer to run a schedule only when its source changed; runs that found nothing new, of the last ones")
}

/// What the sources an offer names are read as first, with no model (item 2362, pure): the mail the tasks read, or the
/// pages they opened.
func idleSourceWords(_ offer: IdleSchedule) -> String {
    if offer.kind == "mail" {
        return String(
            localized: "Each time, Dot looks at the inboxes of the mail accounts signed in (Settings › Connect apps) first, with no model, and runs it only when they changed.",
            comment: "Schedules: what the offered mail source reads before a run")
    }
    let pages: String = offer.sources.joined(separator: ", ")
    return String(
        localized: "Each time, Dot first reads, with no model: \(pages). It runs only when something there changed.",
        comment: "Schedules: what the offered pages are read as before a run; the argument is their addresses")
}

/// The watched sources a box holds (item 2138), one a line, blank lines left out (pure).
func watchedSources(_ text: String) -> [String] {
    text.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
}

/// What the box of watched sources shows while empty: an address, not words to translate.
let watchPlaceholder: String = "https://example.com/jobs"

/// The check and the watched sources a repeating, non-command schedule can run first (items 2138 and 3516), as the
/// web form offers them in its When section: one plain row for the check file's name, then the sources one a line.
/// Both forms show the same two sections; the caller decides when they stand and what a save sends. The daemon
/// refuses the two together, and its refusal is what the form then shows, as on the web.
struct ScheduleCheckFields: View {
    @Binding var precheck: String
    @Binding var watch: String
    let precheckId: String
    let watchId: String

    var body: some View {
        GroupedSection(
            header: String(localized: "Check first", comment: "Schedule: the check file that runs before the task"),
            footer: String(
                localized: "A script in Dot's “checks” folder that runs first, without a model. A last line of {\"wake\": true} starts the task; {\"wake\": false} skips it.",
                comment: "Schedule: what the check file does"),
            experimental: true
        ) {
            TextField(String("price-drop.sh"), text: $precheck).textRole(.body).monospaced()
                .textInputAutocapitalization(.never).autocorrectionDisabled().padding(Space.groupedGutter)
                .accessibilityIdentifier(precheckId)
                .accessibilityLabel(String(localized: "Check file", comment: "Schedule: the check file's name"))
                // The daemon takes at most 80 characters, as the web field holds it.
                .onChange(of: precheck) { if precheck.count > 80 { precheck = String(precheck.prefix(80)) } }
        }
        GroupedSection(
            header: String(localized: "Run only when something changed", comment: "Schedule edit: the watched sources"),
            footer: String(
                localized: "One per line: a page's address, “mail” or “github”. Each time reads them first, without a model, and starts the task only when one changed since its last finished task or could not be read; at least one time in six starts the model runs anyway.",
                comment: "Schedule edit: what the watched sources do")
        ) {
            TextField(watchPlaceholder, text: $watch, axis: .vertical).lineLimit(2...6).textRole(.body)
                .textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.URL).padding(Space.groupedGutter)
                .accessibilityIdentifier(watchId)
        }
    }
}

/// Whose schedules a page of them shows: all, Dot's own (those of no agent), one agent's (a bot's Routines) or those of
/// some chats (a group chat's Routines, item 2289: the schedules that go on in its team's chats).
enum ScheduleScope: Equatable, Sendable {
    case all
    case dot
    case agent(String)
    case chats(Set<String>)

    func holds(_ schedule: ScheduleView) -> Bool {
        switch self {
        case .all: true
        case .dot: schedule.agentId == nil
        case .agent(let id): schedule.agentId == id
        case .chats(let ids): schedule.record.threadId.map(ids.contains) ?? false
        }
    }

    /// The agent a schedule made on the page is for, `nil` for Dot's and for the page of all.
    var newAgentId: String? {
        if case .agent(let id) = self { return id }
        return nil
    }

    /// Whether the page makes new ones: a schedule is made in a chat of a group (asked for there), as the
    /// new schedule sheet names no chat.
    var makesNew: Bool {
        if case .chats = self { return false }
        return true
    }
}

/// The same titles, destinations and order in Scheduled tasks and in Settings search.
struct ScheduleLink: Identifiable {
    let id: String
    let page: SettingsPage
    let symbol: String
    let title: String
    let keywords: String

    static var heading: String { String(localized: "Routines", comment: "Related views in Scheduled tasks") }

    static var links: [ScheduleLink] {
        [
            ScheduleLink(id: "unscheduled", page: .unscheduled, symbol: "tray",
                         title: String(localized: "Unscheduled", comment: "Settings row and page: what Dot keeps for the owner that no time or event starts"), keywords: "unscheduled"),
        ]
    }
}

/// Settings › Agents › Scheduled tasks (the owner's reference shot): each with its rhythm, its next or last run and its
/// switch on the row, so which run and which wait is seen at once; its menu edits it, runs it now, opens its history or
/// deletes it; + makes a new one.
struct SchedulesPage: View {
    @Environment(\.clearNestedPushes) private var clearPushes: Bool
    let editsFirst: Bool
    /// The debug scene opens the new-schedule sheet at once, scrolled to its run choices (item 3563).
    var createsNew: Bool = false
    let scope: ScheduleScope
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<[ScheduleView]> = .loading
    /// Which read of the list is the newest asked for (items 3990 and 3995): an older answer lands nowhere.
    @State private var reads = PageReads()
    /// What the list was last read at (item 3662); `nil` before the page was shown.
    @State private var readAt: ActivityWake?
    @State private var editing: ScheduleView?
    @State private var problem: SettingsFailure?
    /// Why the last change was not kept. It is apart from a read's `problem`, so no read clears it (item 4007): the next
    /// change does, or the owner pulling the page down.
    @State private var refused: SettingsFailure?
    @State private var switching: Set<String> = []
    @State private var deleting: ScheduleView?
    @State private var said: String?
    @State private var creating: Bool = false
    @State private var history: ScheduleView?
    /// Each schedule's runs of the last seven days by its id (item 2139), read with the list.
    @State private var results: [String: RunResults] = [:]
    /// The offers to run a schedule only when something changed (item 2362), read with the list.
    @State private var offers: [IdleSchedule] = []

    var body: some View {
        SettingsScroll(title: String(localized: "Scheduled tasks", comment: "Settings row")) {
            if case .all = scope {
                GroupedSection(header: ScheduleLink.heading, footer: nil) {
                    ForEach(ScheduleLink.links) { link in
                        PageRow(page: link.page, systemImage: link.symbol, title: link.title, description: nil, detail: nil)
                    }
                }
            }
            // Both stand at once (item 4009): why the last change was refused, over why the last read failed.
            if let refused { FailureBanner(failure: refused, retry: nil) }
            if let problem { FailureBanner(failure: problem, retry: nil) }
            if let said { Notice(tone: .info, message: said, dismiss: { self.said = nil }) }
            LoadedPage(state: state, retry: { Task { await load() } }) { schedules in
                if schedules.isEmpty {
                    if scope.makesNew {
                        EmptyState(
                            title: String(localized: "No scheduled tasks", comment: "Schedules: empty"), systemImage: "clock",
                            detail: String(localized: "Dot does a task by itself, every morning or once at a time you pick.", comment: "Schedules: what one is"),
                            actionTitle: String(localized: "New scheduled task", comment: "Title of the new schedule sheet"), action: { creating = true }
                        ).fillsScrollPage()
                    } else {
                        EmptyState(
                            title: String(localized: "No scheduled tasks", comment: "Schedules: empty"), systemImage: "clock",
                            detail: chatsWords, actionTitle: nil, action: {}
                        ).fillsScrollPage()
                    }
                } else {
                    VStack(alignment: .leading, spacing: Space.xs) {
                        if let mac = model.macName {
                            AppLabel(mac, systemImage: "laptopcomputer", textStyle: .footnote).textRole(.footnote).foregroundStyle(Tone.secondary).padding(.horizontal, Space.xs)
                        }
                        let shown: [IdleSchedule] = offers.filter { offer in schedules.contains { $0.id == offer.scheduleId } }
                        if !shown.isEmpty {
                            GroupedSection(
                                header: String(localized: "Run only when something changed", comment: "Schedules: the section of the offers to watch a source"),
                                footer: String(localized: "Nothing changes until you choose.", comment: "Schedules: an offer changes no schedule by itself")
                            ) {
                                ForEach(shown) { offer in offerRow(offer) }
                            }
                        }
                        GroupedSection(header: nil, footer: scope.makesNew ? nil : chatsWords) {
                            ForEach(schedules) { schedule in row(schedule) }
                        }
                    }
                }
            }
        }
        .confirmationDialog(
            String(localized: "Delete this schedule?", comment: "Schedules: confirm a delete"), isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }),
            titleVisibility: .visible, presenting: deleting
        ) { schedule in
            Button(String(localized: "Delete", comment: "Schedule menu: delete"), role: .destructive) { Task { await delete(schedule) } }
        } message: { schedule in
            Text(String(localized: "“\(schedule.record.name)” will not run again. Tasks it started earlier stay in the history.", comment: "Schedules: what a delete does; the argument is its name"))
        }
        .sheet(item: $editing) { schedule in
            ScheduleEditSheet(schedule: schedule, results: results[schedule.id]) { edit in
                switch await model.write({ api throws(DaemonRequestError) in try await api.editSchedule(schedule.id, edit: edit) }) {
                case .success(let saved):
                    replace(saved)
                    refused = nil
                    // Read again (item 3995), so that a read asked for before the change cannot put the old one back.
                    Task { await load() }
                    return nil
                case .failure(let box): return scheduleEditFailure(box.failure)
                }
            }
        }
        .sheet(isPresented: $creating) {
            ScheduleCreateSheet(agentId: scope.newAgentId, opensAtRunChoices: createsNew) { body in
                switch await model.write({ api throws(DaemonRequestError) in try await api.createSchedule(body) }) {
                case .success(let made):
                    // A bot's Routines show only its own: one made for another agent goes to that agent's list.
                    if scope.holds(made) { state = .loaded((state.value ?? []) + [made]) }
                    refused = nil
                    Task { await load() }
                    return nil
                case .failure(let box): return box.failure
                }
            }
        }
        .navigationDestination(item: $history) { schedule in ScheduleHistoryPage(schedule: schedule).pushedPageChrome(clearPushes) }
        .toolbar {
            if scope.makesNew {
                ToolbarItem(placement: .primaryAction) {
                    Button { creating = true } label: { AppLabel(String(localized: "New scheduled task", comment: "Title of the new schedule sheet"), systemImage: "plus", textStyle: .body) }
                        .accessibilityIdentifier("schedules.new")
                }
            }
        }
        .task {
            await load()
            if editsFirst, let first = state.value?.first { editing = first }
            if createsNew { creating = true }
        }
        .task(id: wake) {
            // The page's own first read stands above; from then on every change told reads again (item 3662).
            guard let readAt, readAt != wake else {
                readAt = wake
                return
            }
            guard await ActivityWake.settled() else { return }
            self.readAt = wake
            await load()
        }
        .pullsToRefresh {
            refused = nil
            await load()
        }
    }

    private var wake: ActivityWake { ActivityWake(heard: model.heard, live: model.transport == .up) }

    /// Where a group chat's routines come from.
    private var chatsWords: String {
        String(localized: "A group chat's routines are made in its chats: ask Dot for one there.", comment: "Schedules: where a group chat's routines are made")
    }

    /// A schedule: its name and its line open the edit sheet; its switch, on the row itself, pauses or resumes it, so
    /// which run and which wait is seen at once.
    private func row(_ schedule: ScheduleView) -> some View {
        HStack(spacing: Space.s) {
            Button { editing = schedule } label: { ScheduleWords(schedule: schedule, line: scheduleLine) }
            .buttonStyle(.plain)
            .accessibilityHint(String(localized: "Opens the edit", comment: "VoiceOver: a schedule's name opens its edit sheet"))
            // The ink switch draws its label, so the label is empty and VoiceOver hears the name.
            Toggle(isOn: Binding(get: { schedule.record.enabled }, set: { on in Task { await setEnabled(schedule, on) } })) { EmptyView() }
                .toggleStyle(InkSwitchStyle())
                .fixedSize()
                .accessibilityLabel(String(localized: "\(schedule.record.name) on", comment: "VoiceOver: a schedule's switch; the argument is its name"))
                // One that ran at its one time has nothing to switch on: Edit gives it a new time.
                .disabled(switching.contains(schedule.id) || schedule.ranOnce == true)
            Menu {
                Button { editing = schedule } label: { AppMenuLabel(String(localized: "Edit", comment: "Schedule menu: edit"), systemImage: "pencil") }
                Button { Task { await runNow(schedule) } } label: { AppMenuLabel(String(localized: "Run now", comment: "Schedule menu: runs it at once"), systemImage: "play") }
                Button { history = schedule } label: { AppMenuLabel(String(localized: "History", comment: "Schedule: its last runs"), systemImage: "clock.arrow.circlepath") }
                Button(role: .destructive) { deleting = schedule } label: { AppMenuLabel(String(localized: "Delete", comment: "Schedule menu: delete"), systemImage: "trash") }
            } label: {
                Image(systemName: "ellipsis").font(.body.weight(.medium)).foregroundStyle(Tone.text).frame(width: Metric.hit, height: Metric.hit)
            }
            .accessibilityLabel(String(localized: "Actions", comment: "VoiceOver: a row's menu of actions"))
        }
        .padding(.leading, Space.groupedGutter).padding(.trailing, Space.xs).padding(.vertical, Space.s)
        .frame(minHeight: Metric.rowWithDescription)
    }

    /// An offer of item 2362: what the schedule's runs found, what it would look at first, and the two buttons.
    private func offerRow(_ offer: IdleSchedule) -> some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            Text(offer.name).textRole(.body).foregroundStyle(Tone.text)
            Text(idleOfferWords(offer)).textRole(.footnote).foregroundStyle(Tone.text).fixedSize(horizontal: false, vertical: true)
            Text(idleSourceWords(offer)).textRole(.footnote).foregroundStyle(Tone.secondary).fixedSize(horizontal: false, vertical: true)
            // Side by side while both titles fit; at the accessibility sizes the long title would otherwise be cut.
            WrappingRow(spacing: Space.s) {
                Button(String(localized: "Run only when it changes", comment: "Schedules: takes the offer to watch a source")) { Task { await watchIdle(offer) } }
                    .buttonStyle(PrimaryButtonStyle())
                    .accessibilityIdentifier("schedules.idle.watch")
                Button(String(localized: "Dismiss", comment: "Schedules: dismisses the offer to watch a source")) { Task { await dismissIdle(offer) } }
                    .buttonStyle(SecondaryButtonStyle())
                    .accessibilityIdentifier("schedules.idle.dismiss")
            }
            .disabled(switching.contains(offer.scheduleId))
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, Space.groupedGutter).padding(.vertical, Space.s)
    }

    private func watchIdle(_ offer: IdleSchedule) async {
        switching.insert(offer.scheduleId)
        switch await model.write({ api throws(DaemonRequestError) in try await api.watchIdleSchedule(offer.scheduleId) }) {
        case .success(let saved):
            replace(saved)
            offers.removeAll { $0.id == offer.id }
            refused = nil
            said = String(localized: "“\(offer.name)” now runs only when something changed.", comment: "Schedules: an offer was taken; the argument is its name")
            switching.remove(offer.scheduleId)
            await load()
        case .failure(let box):
            refused = box.failure
            switching.remove(offer.scheduleId)
        }
    }

    private func dismissIdle(_ offer: IdleSchedule) async {
        switching.insert(offer.scheduleId)
        switch await model.write({ api throws(DaemonRequestError) in try await api.dismissIdleSchedule(offer.scheduleId) }) {
        case .success:
            offers.removeAll { $0.id == offer.id }
            refused = nil
            switching.remove(offer.scheduleId)
            await load()
        case .failure(let box):
            refused = box.failure
            switching.remove(offer.scheduleId)
        }
    }

    /// Reads the list, then each schedule's results and the offers, in that order. An answer lands only while
    /// this read is still the newest asked for, so an older one cannot undo a newer read or a change the owner
    /// just made (items 3990 and 3995). Such a change reads again at once, above: the newer read lets go of any
    /// read already on its way, and reads what that one had still to read.
    private func load() async {
        let mine: Int = reads.begin()
        let read: Loadable<[ScheduleView]> = await model.read { api throws(DaemonRequestError) in try await api.schedules() }
        // A read given up for a newer one says nothing.
        guard reads.accepts(mine) else { return }
        guard case .loaded(let all) = read else {
            // The list that was read before stays under the reason a later read failed.
            if state.value == nil { state = read } else if case .failed(let failure) = read { problem = failure }
            return
        }
        problem = nil
        state = .loaded(all.filter(scope.holds))
        // A schedule's results only add a section to its edit sheet: a Mac that cannot give them says so above the list.
        switch await model.write({ api throws(DaemonRequestError) in try await api.scheduleResults(days: 7) }) {
        case .success(let week):
            guard reads.accepts(mine) else { return }
            results = Dictionary(uniqueKeysWithValues: week.compactMap { entry in entry.scheduleId.map { ($0, entry) } })
        case .failure(let box):
            guard reads.accepts(mine) else { return }
            problem = box.failure
        }
        // The offers (item 2362) are read on their own; a Mac from before them has none to make, which is no problem.
        switch await model.read({ api throws(DaemonRequestError) in try await api.idleSchedules() }) {
        case .loaded(let found):
            guard reads.accepts(mine) else { return }
            offers = found
        case .failed(.daemonTooOld):
            guard reads.accepts(mine) else { return }
            offers = []
        case .failed(let failure):
            guard reads.accepts(mine) else { return }
            problem = failure
        case .loading: break
        }
    }

    private func replace(_ saved: ScheduleView) {
        guard var all = state.value, let index = all.firstIndex(where: { $0.id == saved.id }) else { return }
        if scope.holds(saved) { all[index] = saved } else { all.remove(at: index) }
        state = .loaded(all)
    }

    private func runNow(_ schedule: ScheduleView) async {
        switch await model.write({ api throws(DaemonRequestError) in try await api.runSchedule(schedule.id) }) {
        case .success:
            refused = nil
            said = String(localized: "“\(schedule.record.name)” is running now; its chat shows it.", comment: "Schedules: a run started at once; the argument is its name")
            // Read again at once (item 4007), as after a delete: a read asked before the run started must
            // not land over it with the row as it was, or with a failure of its own.
            await load()
        case .failure(let box):
            refused = box.failure
        }
    }

    private func delete(_ schedule: ScheduleView) async {
        switch await model.write({ api throws(DaemonRequestError) in try await api.deleteSchedule(schedule.id) }) {
        case .success:
            state = .loaded((state.value ?? []).filter { $0.id != schedule.id })
            refused = nil
            await load()
        case .failure(let box): refused = box.failure
        }
    }

    private func setEnabled(_ schedule: ScheduleView, _ enabled: Bool) async {
        switching.insert(schedule.id)
        switch await model.write({ api throws(DaemonRequestError) in try await api.setSchedule(schedule.id, enabled: enabled) }) {
        case .success(let saved):
            replace(saved)
            refused = nil
            switching.remove(schedule.id)
            await load()
        case .failure(let box):
            refused = box.failure
            switching.remove(schedule.id)
        }
    }
}

/// Why an edit was not kept, in the owner's words where the Mac says the schedule was changed since the form was opened
/// (item 3662, pure).
func scheduleEditFailure(_ failure: SettingsFailure) -> SettingsFailure {
    guard failure == .other("this schedule was changed meanwhile; read it again before you change it") else { return failure }
    return .other(
        String(
            localized: "it was changed somewhere else after you opened it. Close this form and open it again.",
            comment: "Schedule edit: a save was refused because the schedule changed meanwhile; follows “That did not work: ”"))
}

/// The approval modes a schedule can start its runs in; nil = the default of Settings › Access › How Dot asks.
let scheduleApprovals: [String?] = [nil, "supervised", "ask", "auto", "yolo"]

/// An approval mode in words: the titles the chat's choices and the web's run modes use (`ApprovalChoice`), so Rules,
/// schedules, the inspector and Access name one mode alike; nil is the Mac's default.
func approvalWords(_ mode: String?) -> String {
    guard let mode else { return String(localized: "As the default", comment: "Schedule edit: the default approval mode") }
    return ApprovalChoice(rawValue: mode)?.title ?? mode
}

/// The four run choices a firing takes (items 3412 and 3436), shared by the edit and new-schedule sheets: earlier
/// tasks it knows, its chat, notifications and switching off after failures. Every row starts where the sheet put it
/// (a new schedule: Default); Default names the configured choice from `GET /api/status` and leaves the key out, or
/// clears it on an edit. While that read is under way Default says only that the Mac's setting is used; once it failed
/// (or the Mac does not say a choice) it says the value is unavailable (item 3475). `saved` carries a custom count
/// already on the schedule into the presets; `idPrefix` is `schedule` on the edit sheet and `scheduleNew` on the new one.
struct ScheduleRunChoicesSection: View {
    @Binding var choices: ScheduleRunChoices
    let status: Loadable<StatusView>
    let saved: ScheduleRunChoices
    let idPrefix: String

    var body: some View {
        GroupedSection(header: String(localized: "For each run", comment: "Schedule edit: the section for choices each firing uses"), footer: nil) {
            runChoice(
                String(localized: "Earlier tasks it knows", comment: "Schedule edit: how many earlier tasks each firing knows"), id: "\(idPrefix).historyRuns",
                selection: $choices.historyRuns, values: runCounts([0, 1, 3, 5, 10], saved: saved.historyRuns), fallback: status.value?.scheduleDefaults.historyRuns
            ) { count in
                switch count {
                case 0: String(localized: "None", comment: "Schedule edit: carries no earlier task history into a firing")
                case 1: String(localized: "The last task", comment: "Schedule edit: carries the most recent task into a firing")
                default: String(localized: "The last \(count) tasks", comment: "Schedule edit: number of earlier tasks a firing knows")
                }
            }
            runChoice(
                String(localized: "Chat", comment: "Settings row: chat preferences"), id: "\(idPrefix).sameChat",
                selection: $choices.sameChat, values: [false, true], fallback: status.value?.scheduleDefaults.sameChat
            ) { same in
                same ? String(localized: "The same chat", comment: "Schedule edit: continues in the same chat")
                    : String(localized: "A new chat each time", comment: "Schedule edit: starts in a fresh chat for every firing")
            }
            runChoice(
                String(localized: "Notifications", comment: "Settings row"), id: "\(idPrefix).notify",
                selection: $choices.notify, values: ["always", "problems", "never"], fallback: status.value?.scheduleDefaults.notify
            ) { level in
                switch level {
                case "always": String(localized: "Always notify", comment: "Schedule edit: tells the owner how every firing ended")
                case "problems": String(localized: "Only when it fails or needs me", comment: "Schedule edit: notifies only for problems")
                case "never": String(localized: "Never notify", comment: "Schedule edit: does not notify about a firing")
                default: level
                }
            }
            runChoice(
                String(localized: "Switch off after", comment: "Schedule edit: the threshold of consecutive failures"), id: "\(idPrefix).stopAfterFailures",
                selection: $choices.stopAfterFailures, values: runCounts([0, 3, 5, 10, 20], saved: saved.stopAfterFailures), fallback: status.value?.scheduleDefaults.stopAfterFailures
            ) { count in
                count == 0 ? String(localized: "Never switch off", comment: "Schedule edit: failures do not switch the schedule off")
                    : String(localized: "\(count) failures in a row", comment: "Schedule edit: number of consecutive failures that switch a repeating schedule off")
            }
        }
    }

    /// The web's presets include any custom count already saved on this schedule.
    private func runCounts(_ presets: [Int], saved: Int?) -> [Int] {
        Set(presets + (saved.map { [$0] } ?? [])).sorted()
    }

    /// One choice as the standard labelled row (item 3563): the title at the left, the chosen value (Default
    /// written out with the Mac's configured choice) and the menu mark at the right, the card's full width.
    private func runChoice<Value: Hashable>(
        _ title: String, id: String, selection: Binding<Value?>, values: [Value], fallback: Value?, label: @escaping (Value) -> String
    ) -> some View {
        MenuPickerRow(
            title: title,
            choices: [MenuChoice(value: Value?.none, title: scheduleDefaultWords(fallback.map(label), status: status))]
                + values.map { MenuChoice(value: Value?.some($0), title: label($0)) },
            selection: selection)
            .accessibilityIdentifier(id)
    }
}

/// The words of a run choice's Default row (items 3412 and 3475): the configured choice once `GET /api/status` named it,
/// only "Use Mac setting" while that read is under way, and "value unavailable" once it failed or the Mac names none.
func scheduleDefaultWords(_ configured: String?, status: Loadable<StatusView>) -> String {
    switch (configured, status) {
    case (.some(let words), _):
        String(localized: "Default (\(words))", comment: "Schedule edit: use the configured choice; the argument is that choice")
    case (.none, .loading):
        String(localized: "Use Mac setting", comment: "Schedule edit: inherit the Mac's setting while its value is still being read")
    case (.none, _):
        String(localized: "Use Mac setting (value unavailable)", comment: "Schedule edit: inherit the Mac's setting without claiming to know its value")
    }
}

/// Edits a schedule without replacing untouched overrides. Timing and agent controls are for task and research goals.
struct ScheduleEditSheet: View {
    let schedule: ScheduleView
    /// What its runs of the last seven days came to (item 2139); `nil` before they are read.
    let results: RunResults?
    let save: (ScheduleEdit) async -> SettingsFailure?
    @Environment(\.dismiss) private var dismiss: DismissAction
    @Environment(AppModel.self) private var model: AppModel
    @State private var runner: ScheduleRunner = ScheduleRunner()
    @State private var didLoadDraft: Bool = false
    @State private var runTimezone: String?
    @State private var name: String = ""
    @State private var goal: String = ""
    @State private var approvals: String?
    @State private var goalMode: Bool = false
    /// Its watched sources (item 2138), one a line.
    @State private var watch: String = ""
    /// Its check file (item 3516), empty for none.
    @State private var precheck: String = ""
    @State private var runChoices: ScheduleRunChoices = ScheduleRunChoices()
    @State private var scheduleStatus: Loadable<StatusView> = .loading
    @State private var rhythmDraft = ScheduleRhythmDraft()
    @State private var write: ScheduleDraftWrite = .editing
    @State private var discardAsked: Bool = false

    var body: some View {
        NavigationStack {
            SettingsScroll(title: String(localized: "Edit scheduled task", comment: "Title of the schedule edit sheet")) {
                if case .failed(let problem) = write { FailureBanner(failure: problem, retry: nil) }
                if case .failed(let failure) = scheduleStatus {
                    FailureBanner(
                        failure: failure,
                        retry: { Task { await readScheduleDefaults() } })
                }
                if !editable {
                    Notice(tone: .info, message: String(localized: "This older kind of chat schedule can’t be edited here.", comment: "Schedule edit: older chat-mode schedules are read-only here"), dismiss: nil)
                }
                GroupedSection(header: String(localized: "Name", comment: "Schedule edit: the name"), footer: nil) {
                    TextField(String(localized: "Name", comment: "Schedule edit: the name"), text: $name).textRole(.body).padding(Space.groupedGutter)
                        .accessibilityIdentifier("scheduleEdit.name")
                }
                if let command = schedule.record.options.command {
                    commandSections(command)
                } else {
                    GroupedSection(header: String(localized: "What Dot does", comment: "Schedule edit: the goal"), footer: showsRhythm ? nil : rhythm) {
                        TextField(String(localized: "What Dot does", comment: "Schedule edit: the goal"), text: $goal, axis: .vertical).lineLimit(3...10).textRole(.body).padding(Space.groupedGutter)
                            .accessibilityIdentifier("scheduleEdit.goal")
                    }
                }
                if showsRhythm {
                    ScheduleWhen(
                        draft: $rhythmDraft, repeatZone: repeatZone, onceZone: onceZone, originalDay: originalDay,
                        repeatId: "scheduleEdit.repeat", onceFooter: zoneNote)
                    zoneSection
                }
                GroupedSection(header: String(localized: "Approvals", comment: "Schedule edit: the approval mode"), footer: nil) {
                    ForEach(scheduleApprovals, id: \.self) { mode in
                        RadioRow(title: approvalWords(mode), description: nil, isSelected: approvals == mode) { approvals = mode }
                    }
                    // A command runs with no model: goal mode is none of its (item 2323).
                    if schedule.record.options.command == nil {
                        ToggleRow(
                            systemImage: nil, title: String(localized: "Goal mode", comment: "Schedule edit: keep working until the goal is met"),
                            description: String(localized: "Keeps working until the goal is met", comment: "Schedule edit: what goal mode does"), isOn: $goalMode, footnote: nil)
                    }
                }
                if showsCheckFields {
                    ScheduleCheckFields(precheck: $precheck, watch: $watch, precheckId: "schedule.precheck", watchId: "schedule.watch")
                }
                if editable, schedule.record.options.command == nil {
                    ScheduleRunnerFields(runner: $runner, savedAgentId: schedule.agentId, savedAgentName: schedule.agent?.name)
                }
                if editable {
                    ScheduleRunChoicesSection(
                        choices: $runChoices, status: scheduleStatus, saved: schedule.record.options.runChoices, idPrefix: "schedule")
                }
                if let results {
                    GroupedSection(
                        header: String(localized: "Last 7 days", comment: "Usage: the days shown"),
                        footer: String(
                            localized: "The total cost of all tasks, including failures, is divided by the number of tasks that finished successfully. If a scheduled check finds no changes in the sources it watches, it doesn't use an AI model.",
                            comment: "Schedule edit: what its results count")
                    ) {
                        Text(resultsWords(results, locale: .current)).textRole(.body).foregroundStyle(Tone.text).tabularNumbers()
                            .frame(maxWidth: .infinity, alignment: .leading).padding(Space.groupedGutter)
                            .accessibilityIdentifier("schedule.results")
                    }
                }
            }
            .disabled(!write.canChange)
            .toolbar {
                ScheduleSheetToolbar(
                    write: write, ready: canSave,
                    title: String(localized: "Save", comment: "Edit sheet toolbar: keeps the edits"),
                    submitID: "scheduleEdit.save", cancel: {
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
        .onAppear {
            guard !didLoadDraft else { return }
            didLoadDraft = true
            runner = originalRunner
            runTimezone = schedule.record.options.timezone
            name = schedule.record.name
            goal = schedule.record.goal
            approvals = schedule.record.options.approvals
            goalMode = schedule.record.options.goalMode ?? false
            watch = (schedule.record.options.watch ?? []).joined(separator: "\n")
            precheck = schedule.record.options.precheck ?? ""
            runChoices = schedule.record.options.runChoices
            if let original = timingEdit.original { rhythmDraft = ScheduleRhythmDraft(selection: original) }
        }
        .task { if editable { await readScheduleDefaults() } }
    }

    private func readScheduleDefaults() async {
        scheduleStatus = .loading
        scheduleStatus = await model.read { api throws(DaemonRequestError) in try await api.fullStatus() }
    }

    private var originalRunner: ScheduleRunner {
        ScheduleRunner(agentId: schedule.agentId, mode: schedule.record.mode, modelRef: schedule.record.options.model, effort: schedule.record.options.effort)
    }

    private var zoneSection: some View {
        let zones: [String] = Array(Set(["UTC", TimeZone.current.identifier, schedule.zone] + [schedule.record.options.timezone].compactMap { $0 })).sorted()
        return GroupedSection(header: nil, footer: nil) {
            MenuPickerRow(
                title: String(localized: "Time zone", comment: "Schedule edit: time zone for this schedule"),
                choices: [MenuChoice(value: nil as String?, title: String(localized: "Use the Mac’s time zone", comment: "Schedule edit: no time zone override"))]
                    + zones.map { MenuChoice(value: Optional($0), title: $0) },
                selection: $runTimezone
            )
            .accessibilityIdentifier("schedule.timezone")
        }
    }

    private var repeatZone: String? { runTimezone ?? (schedule.record.options.timezone == nil ? schedule.zone : nil) }

    private var zoneChanged: Bool { runTimezone != schedule.record.options.timezone }
    /// Selecting the already effective zone as an explicit override must not round an unchanged one-off.
    private var clockZoneChanged: Bool { zoneChanged && runTimezone != schedule.zone }

    private var zoneNote: String? {
        guard clockZoneChanged, rhythmDraft.kind == .once else { return nil }
        guard !rhythmChanged, let at = schedule.runAtInput else {
            return String(localized: "The date and clock time you pick will use this time zone.", comment: "Schedule edit: a new one-time date is read in the newly selected zone")
        }
        return String(localized: "If you leave the date unchanged, the saved time (\(at)) uses this zone unless it already includes an offset.", comment: "Schedule edit: a zone-only change keeps the saved clock time when it has no offset")
    }

    /// When it runs, in words, under what it does.
    private var rhythm: String {
        rhythmWords(cron: schedule.record.cron, runAt: schedule.record.cron == nil ? schedule.record.runAt : nil, locale: .current) ?? schedule.when
    }

    /// What a command schedule runs each time with no model (item 2323), where, and how its newest firing ended; the
    /// command itself is changed on the Mac, and an edit here keeps it.
    @ViewBuilder
    private func commandSections(_ command: ScheduleCommand) -> some View {
        let folder: String =
            command.cwd.map { String(localized: "In \($0), stopped after \(command.timeoutS) s", comment: "Schedule edit: a command's folder and time limit") }
            ?? String(localized: "In the working folder, stopped after \(command.timeoutS) s", comment: "Schedule edit: a command run in Dot's workspace, and its time limit")
        GroupedSection(header: String(localized: "Command, no model", comment: "Schedule edit: the command each time runs"), footer: "\(folder) · \(rhythm)", experimental: true) {
            Text(command.command).dotRole(.code).foregroundStyle(Tone.text).textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading).padding(Space.groupedGutter)
                .accessibilityIdentifier("schedule.command")
        }
        if let last = schedule.lastResult {
            GroupedSection(header: String(localized: "Last result", comment: "Schedule edit: how a command's newest run ended"), footer: nil) {
                Text(last).dotRole(.code).foregroundStyle(schedule.record.lastStatus == "failed" ? Tone.failure : Tone.text).textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading).padding(Space.groupedGutter)
                    .accessibilityIdentifier("schedule.lastResult")
            }
        }
    }

    /// The daemon's edit takes `task` or `research`; a chat schedule keeps its mode by not being edited here.
    private var editable: Bool { schedule.record.mode == "task" || schedule.record.mode == "research" }

    private var timingEdit: ScheduleEditTiming {
        ScheduleEditTiming(cron: schedule.record.cron, runAt: schedule.record.runAt)
    }

    private var onceZone: TimeZone? { TimeZone(identifier: schedule.zone) }

    private var showsRhythm: Bool { editable && schedule.record.options.command == nil && timingEdit.original != nil && onceZone != nil }

    private var originalDay: Date? {
        guard case .once(let day)? = timingEdit.original else { return nil }
        return day
    }

    private var rhythmChanged: Bool { showsRhythm && rhythmDraft.selection != timingEdit.original }

    private var timingComplete: Bool { !rhythmChanged || rhythmDraft.complete }

    /// The check and the watched sources stand for a repeating, non-command schedule (item 3516), following the
    /// rhythm the form now picks: a one-off turned repeating gains them, and a repeat turned one-off loses them.
    private var showsCheckFields: Bool {
        schedule.record.options.command == nil && rhythmDraft.kind != .once && (schedule.record.cron != nil || showsRhythm)
    }

    /// What a save sends for the check: the trimmed name, `nil` for none, and `nil` again when the form now makes
    /// it a one-off, as the web form sends; where the fields never stood, the saved check, left out as unchanged.
    private var editedPrecheck: String? {
        guard showsCheckFields || (showsRhythm && rhythmDraft.kind == .once) else { return schedule.record.options.precheck }
        let trimmed: String = precheck.trimmingCharacters(in: .whitespaces)
        return showsCheckFields && !trimmed.isEmpty ? trimmed : nil
    }

    /// What a save sends for the watched sources, on the same terms as the check.
    private var editedWatch: [String] {
        guard showsCheckFields || (showsRhythm && rhythmDraft.kind == .once) else { return schedule.record.options.watch ?? [] }
        return showsCheckFields ? watchedSources(watch) : []
    }

    private var dirty: Bool {
        runner != originalRunner || zoneChanged
            || name != schedule.record.name || goal != schedule.record.goal || approvals != schedule.record.options.approvals || goalMode != (schedule.record.options.goalMode ?? false)
            || editedWatch != (schedule.record.options.watch ?? []) || editedPrecheck != schedule.record.options.precheck
            || runChoices != schedule.record.options.runChoices || rhythmChanged
    }

    private var canSave: Bool {
        dirty && editable && timingComplete && !name.trimmingCharacters(in: .whitespaces).isEmpty && !goal.trimmingCharacters(in: .whitespaces).isEmpty
    }

    private func commit() {
        guard canSave, !discardAsked, write.begin() else { return }
        let record: ScheduleRecord = schedule.record
        let selection: ScheduleRhythm? = showsRhythm ? rhythmDraft.selection : nil
        let shownZone: TimeZone = onceZone ?? .current
        let timing = clockZoneChanged ? timingEdit.valuesAfterZoneChange(for: selection, in: shownZone, keepingClock: schedule.runAtInput)
            : timingEdit.values(for: selection, in: shownZone)
        let editedName = name == record.name ? record.name : name.trimmingCharacters(in: .whitespaces)
        let editedGoal = goal == record.goal ? record.goal : goal.trimmingCharacters(in: .whitespacesAndNewlines)
        let edit: ScheduleEdit = ScheduleEdit(
            name: editedName, goal: editedGoal, cron: timing.cron,
            at: timing.at, mode: runner.mode, model: runner.modelRef, effort: runner.effort, approvals: approvals,
            goalMode: record.options.goalMode == nil && !goalMode ? nil : goalMode, timezone: runTimezone,
            // Sent only when changed, so a Mac before item 2138 is not handed a key it refuses.
            watch: editedWatch == (record.options.watch ?? []) ? nil : editedWatch,
            runChoices: runChoices, originalRunChoices: record.options.runChoices, agentId: runner.agentId, originalAgentId: schedule.agentId,
            // The edit itself sends the check only when it changed, an explicit null clearing it (item 3516).
            precheck: editedPrecheck, originalPrecheck: record.options.precheck,
            revision: schedule.revision)
        Task {
            let failure = await save(edit)
            write.finish(failure)
            if write == .saved { dismiss() }
        }
    }
}

/// A schedule's name over the line its page says of it.
struct ScheduleWords: View {
    let schedule: ScheduleView
    let line: (ScheduleView, Date, Locale) -> String
    @Environment(\.locale) private var locale: Locale

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            Text(schedule.record.name).textRole(.body).foregroundStyle(schedule.record.enabled ? Tone.text : Tone.secondary)
            Text(coloured(line(schedule, .now, locale))).textRole(.footnote).foregroundStyle(Tone.secondary)
        }
        .multilineTextAlignment(.leading)
        .frame(maxWidth: .infinity, minHeight: Metric.hit, alignment: .leading)
        .contentShape(Rectangle())
    }

    /// The line, with only its failure in the failure's colour: when it runs next is no failure (item 3967).
    private func coloured(_ words: String) -> AttributedString {
        var line: AttributedString = AttributedString(words)
        if let wrong: String = scheduleFailureWords(schedule.record), let range = line.range(of: wrong) {
            line[range].foregroundColor = Tone.failure
        }
        return line
    }
}
