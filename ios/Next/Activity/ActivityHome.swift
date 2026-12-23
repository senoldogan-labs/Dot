import DotEngine
import SwiftUI

// Activity (item 1826, P1-gaps §8 under the phone scope of PLAN §26): what Dot did while the owner was away, the
// drafts that wait, the plugins the scout proposes, what is in motion today, and the ways Dot comes to the owner (the
// morning brief, the evening check-in, its own initiative, the watchers), each on the daemon's own routes. The setup of
// those (times, the watchers' choices) is the Mac's. `ActivityScreen` stands alone (PLAN §27: Dot's profile opens it
// whole, an agent's profile scoped to its own work); `ActivityTab` is only the standalone scene's wrapper (item 3601).

/// What the screens of Activity ask of the one that holds them: open a run's chat, open a chat, say something in the
/// toast.
struct ActivityActions {
    let openRun: (_ run: String, _ rootThread: String?) -> Void
    let openChat: (_ thread: String) -> Void
    let say: (_ words: String, _ symbol: String) -> Void
}

/// The standalone scene's wrapper: a stack holding the whole screen, for the `activity` launch scene (item 3601).
struct ActivityTab: View {
    var body: some View {
        NavigationStack { ActivityScreen(scope: .all) }
    }
}

/// Activity as a screen of its own, pushed in any navigation stack. `.all` shows all of Dot's (the standalone scene, Dot's profile);
/// an agent's scope only that agent's runs and rows (its profile), and a group chat's the runs of its team's chats (its
/// profile, item 2289), each without what belongs to Dot as a whole (the drafts, the proposals, the brief, the check-in,
/// its own initiative, the watchers).
struct ActivityScreen: View {
    let scope: ActivityScope
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.clearNestedPushes) private var clearPushes: Bool
    @State private var openedChat: BotRoute?
    @State private var toast: ToastMessage?
    /// The run whose chat could not be reached, for the toast's Retry.
    @State private var retrying: (run: String, rootThread: String?)?

    var body: some View {
        ActivityHome(scope: scope, actions: actions)
            .navigationDestination(item: $openedChat) { route in PushedBotChat(route: route) { openedChat = nil } }
            // A failure's Diagnose opens This Mac here too (`FailureBanner`).
            .navigationDestination(for: SettingsPage.self) { page in
                if case .mac = page { MacPage().pushedPageChrome(clearPushes) }
            }
            .toastHost($toast, seconds: 6) { _ in
                if let retry = retrying { Task { await openRun(retry.run, rootThread: retry.rootThread) } }
            }
    }

    private var actions: ActivityActions {
        ActivityActions(
            openRun: { run, root in Task { await openRun(run, rootThread: root) } },
            openChat: { thread in openedChat = model.route(for: thread, knownOwner: nil) },
            say: { words, symbol in toast = ToastMessage(id: UUID(), text: words, systemImage: symbol, actionTitle: nil) })
    }

    private func openRun(_ run: String, rootThread: String?) async {
        switch await model.resolveRun(run, rootThread: rootThread) {
        case .success(let target): openedChat = model.route(for: target.thread, knownOwner: target.agent)
        case .failure(let box):
            // The Mac out of reach says so, with a Retry that opens the run again (item 2845).
            retrying = (run, rootThread)
            toast = ToastMessage(
                id: UUID(), text: failureWords(box.failure, macPlace: activityMacPlace), systemImage: "exclamationmark.triangle",
                actionTitle: box.failure == .unreachable ? String(localized: "Retry", comment: "Toast action: tries again to open the run that could not be reached") : nil)
        }
    }
}

/// Where the same things are on the Mac, for a refusal's continuation.
let activityMacPlace: String = String(localized: "the web app's Home and Settings › Scheduled tasks", comment: "Where on the Mac: the activity, the brief, the watchers")

/// Everything the tab reads, each part on its own route: one that fails leaves the others on screen.
struct ActivityPicture: Sendable {
    var activity: Loadable<ActivityView>
    /// `nil`: nothing happened while the owner was away (or they marked it read).
    var away: Loadable<AwayView?>
    var drafts: Loadable<[DraftView]>
    var brief: Loadable<BriefView>
    var checkin: Loadable<CheckinView>
    var initiative: Loadable<InitiativeView>
    var watchers: Loadable<[WatcherView]>

    static let loading: ActivityPicture = ActivityPicture(
        activity: .loading, away: .loading, drafts: .loading, brief: .loading, checkin: .loading, initiative: .loading,
        watchers: .loading)

    /// Whether the parts every view of the screen reads are still on their way.
    var cold: Bool {
        if case .loading = activity, case .loading = away { return true }
        return false
    }
}

extension Loadable {
    var failure: SettingsFailure? {
        if case .failed(let failure) = self { return failure }
        return nil
    }

    /// `fresh`, unless it failed where `self` holds a value: that value stays.
    func keeping(_ fresh: Loadable<Value>) -> Loadable<Value> {
        if case .failed = fresh, case .loaded = self { return self }
        return fresh
    }
}

/// How many drafts the tab reads at most.
private let draftsRead: Int = 50
/// How long a page waits after a lifecycle event for the next before it reads, in milliseconds.
private let wakeSettle: Int = 400

/// What makes Activity and the lists of schedules read again: a lifecycle event heard, or the list's stream up again.
struct ActivityWake: Equatable {
    let heard: Int
    let live: Bool

    /// Waits until a burst of events is over; false when another one came meanwhile, whose own wait reads.
    static func settled() async -> Bool {
        do {
            try await Task.sleep(for: .milliseconds(wakeSettle))
            return true
        } catch is CancellationError {
            return false
        } catch {
            preconditionFailure("Task.sleep throws only CancellationError: \(error)")
        }
    }
}

struct ActivityHome: View {
    let scope: ActivityScope
    let actions: ActivityActions
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.clearNestedPushes) private var clearPushes: Bool
    @Environment(\.locale) private var locale: Locale
    @State private var picture: ActivityPicture = .loading
    @State private var failures: [ActivityPart: SettingsFailure] = [:]
    @State private var latest: [ActivityPart: UUID] = [:]
    /// Write failures stay separate from read failures so a section refresh cannot hide one.
    @State private var writeIssue: (part: ActivityPart, failure: SettingsFailure)?
    @State private var showsAllAway: Bool = false
    @State private var draft: DraftView?
    @State private var briefActions: Bool = false
    @State private var checkinActions: Bool = false
    /// The brief or the check-in whose time is being changed (item 3857).
    @State private var retimed: DailyNote?
    /// Counts the pulls and the page's own Retry, for the plugins section, which reads for itself.
    @State private var timesReadAgain: Int = 0

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.groupedGutter) {
                if picture.cold {
                    LoadingState(message: String(localized: "Reading your Mac…", comment: "Settings: a page waits for its first read")).fillsScrollPage()
                } else {
                    if let issue = writeIssue {
                        FailureBanner(failure: issue.failure, macPlace: activityMacPlace, retry: nil)
                        Button(String(localized: "Dismiss", comment: "Activity: dismiss a failed action without repeating it")) {
                            dismissWriteIssue(issue.part)
                        }
                        .buttonStyle(SecondaryButtonStyle())
                        .accessibilityIdentifier("activity.dismissWriteIssue")
                    }
                    if let connectionFailure {
                        FailureBanner(failure: connectionFailure, macPlace: activityMacPlace, retry: { Task { await readAgain() } })
                    }
                    content
                }
            }
            .padding(.horizontal, Space.gutter)
            .padding(.vertical, Space.groupedGutter)
            .readableColumn()
        }
        .background(Tone.ground)
        .navigationTitle(String(localized: "Activity", comment: "Title of the Activity screen"))
        .navigationBarTitleDisplayMode(.inline)
        .refreshable { await readAgain() }
        // Read when the screen opens, again when the list's stream tells a run, an ask, a draft or a queue moved (no
        // timer: the stream pushes them), and when the stream is up again after a break.
        .task(id: ActivityWake(heard: model.heard, live: model.transport == .up)) { await readOnWake() }
        .sheet(item: $retimed) { note in DailyNoteSheet(note: note, saved: keepRetimed) }
        .sheet(item: $draft) { shown in
            DraftSheet(draft: shown, actions: actions) { settled in
                picture.drafts = picture.drafts.value.map { all in .loaded(all.filter { $0.id != settled }) } ?? picture.drafts
            }
        }
    }

    @ViewBuilder private var content: some View {
        readIssueCard(.away)
        if case .loaded(let whole?) = picture.away {
            let away: AwayView = scope.scoped(whole)
            if !awayLine(away).isEmpty {
                AwayCard(view: away, showsAll: $showsAllAway, open: { actions.openRun($0, nil) }, markRead: scope == .all ? { await markRead(whole) } : nil)
            }
        }
        if scope == .all {
            readIssueCard(.drafts)
            if let drafts = picture.drafts.value, !drafts.isEmpty { readySection(drafts) }
            PluginProposalsSection(
                wake: PluginProposalsWake(heard: model.heard, live: model.transport == .up, readAgain: timesReadAgain),
                saidByThePage: connectionFailure, say: actions.say
            )
        }
        readIssueCard(.activity)
        if let whole = picture.activity.value { activitySections(scope.scoped(whole)) }
        if scope == .all {
            if picture.brief.value != nil || picture.checkin.value != nil || picture.initiative.value != nil || picture.watchers.value != nil
                || [ActivityPart.brief, .checkin, .initiative, .watchers].contains(where: { ownFailure($0) != nil }) {
                comesToYouSection
            }
            watchSection
        }
    }

    // MARK: Ready

    private func readySection(_ drafts: [DraftView]) -> some View {
        GroupedSection(
            header: String(localized: "Ready", comment: "Activity: the drafts that wait for the owner"),
            footer: String(localized: "Nothing goes out until you send it.", comment: "Activity: what a draft does until the owner sends it")
        ) {
            ForEach(drafts) { shown in
                ActivityItem(
                    symbol: shown.channel == "message" ? "message" : "envelope", title: draftTitle(shown), line: draftLine(shown),
                    tone: shown.status == "failed" ? .failure : .neutral, opens: true
                ) { draft = shown }
            }
        }
    }

    // MARK: In motion

    @ViewBuilder private func activitySections(_ view: ActivityView) -> some View {
        if view.isEmpty {
            GroupedSection(header: String(localized: "Today", comment: "Activity: the section of today's runs"), footer: nil) {
                ListRow(
                    systemImage: "clock.arrow.circlepath", title: String(localized: "No activity today", comment: "Activity: no run works, waits, ended or is due today"),
                    description: nil, accessory: .none)
            }
        }
        rows(String(localized: "Needs you", comment: "Chat list section: chats that wait for the owner"), view.waiting, tone: .warn)
        rows(String(localized: "Working", comment: "Chat list section: chats with a run at work"), view.working + view.endedDelegated, tone: .neutral)
        rows(String(localized: "Later today", comment: "Activity: the schedules due before the day ends"), view.due, tone: .neutral)
        rows(String(localized: "Earlier today", comment: "Activity: the runs that ended today"), view.recent, tone: .neutral)
    }

    @ViewBuilder private func rows(_ header: String, _ shown: [ActivityRow], tone: StatusTone) -> some View {
        if !shown.isEmpty {
            GroupedSection(header: header, footer: nil) {
                ForEach(shown) { row in
                    let run: String? = runOpened(by: row)
                    VStack(alignment: .leading, spacing: 0) {
                        ActivityItem(
                            symbol: activitySymbol(row), title: row.title, line: activityLine(row, now: .now, locale: locale),
                            tone: row.status == "failed" ? .failure : tone, opens: run != nil
                        ) {
                            if let run { actions.openRun(run, row.rootThreadId) }
                        }
                        if row.status == "failed", let reason = row.failureReason {
                            // A separate text element: the button keeps its existing opening action and VoiceOver label.
                            Text(verbatim: reason)
                                .textRole(.footnote).foregroundStyle(Tone.secondary)
                                .fixedSize(horizontal: false, vertical: true)
                                .padding(.leading, Space.groupedGutter + Metric.iconSlot + Space.s)
                                .padding(.trailing, Space.groupedGutter).padding(.bottom, Space.s)
                                .accessibilityIdentifier("activity.failureReason.\(row.id)")
                        }
                    }
                }
            }
        }
    }

    // MARK: Dot comes to you

    private var comesToYouSection: some View {
        GroupedSection(
            header: String(localized: "Dot comes to you", comment: "Activity: the brief, the check-in, its own initiative and the watchers"),
            footer: String(localized: "Tap the morning brief or the evening check-in to change its time.", comment: "Activity: how the brief and check-in times are set")
        ) {
            readIssue(.brief)
            if let brief = picture.brief.value {
                SwitchItem(
                    symbol: "sun.max", title: String(localized: "Morning brief", comment: "Activity: the brief Dot writes each morning"),
                    line: [briefLine(brief), brief.enabled ? brief.nextLocal.map { String(localized: "Next \($0)", comment: "Brief: when it is written next") } : nil]
                        .compactMap { $0 }.joined(separator: " · "),
                    isOn: Binding(get: { brief.enabled }, set: { on in Task { await setBrief(brief, on) } }),
                    tap: { if brief.scheduleId != nil || brief.lastRunId != nil { briefActions = true } else { retimed = .brief(brief) } }
                )
                .confirmationDialog(String(localized: "Morning brief", comment: "Activity: the brief Dot writes each morning"), isPresented: $briefActions) {
                    Button(String(localized: "Time and days", comment: "Morning brief and evening check-in: opens when it is written")) { retimed = .brief(brief) }
                    if let schedule = brief.scheduleId {
                        Button(String(localized: "Write one now", comment: "Brief: writes a brief at once")) { Task { await writeBriefNow(schedule) } }
                    }
                    if let last = brief.lastRunId {
                        Button(String(localized: "Open the last brief", comment: "Brief: opens the chat of the last one")) { actions.openRun(last, nil) }
                    }
                }
            }
            readIssue(.checkin)
            if let checkin = picture.checkin.value {
                SwitchItem(
                    symbol: "moon", title: String(localized: "Evening check-in", comment: "Activity: what Dot writes at the end of the day"), line: checkinLine(checkin),
                    isOn: Binding(get: { checkin.enabled }, set: { on in Task { await setCheckin(checkin, on) } }),
                    tap: { if checkin.lastRunId != nil { checkinActions = true } else { retimed = .checkin(checkin) } }
                )
                .confirmationDialog(String(localized: "Evening check-in", comment: "Activity: what Dot writes at the end of the day"), isPresented: $checkinActions) {
                    Button(String(localized: "Time and days", comment: "Morning brief and evening check-in: opens when it is written")) { retimed = .checkin(checkin) }
                    if let last = checkin.lastRunId {
                        Button(String(localized: "Open the last check-in", comment: "Check-in: opens the chat of the last one")) { actions.openRun(last, nil) }
                    }
                }
            }
            readIssue(.initiative)
            if let initiative = picture.initiative.value {
                NavigationLink {
                    InitiativePage(actions: actions).pushedPageChrome(clearPushes)
                } label: {
                    ListRow(
                        systemImage: "wand.and.stars", title: String(localized: "On its own", comment: "Activity: Dot's own initiative while the Mac is idle"),
                        description: initiativeLine(initiative), accessory: .chevron)
                }
                .buttonStyle(RowPressStyle())
            }
            readIssue(.watchers)
            if let watchers = picture.watchers.value {
                NavigationLink {
                    WatchersPage(actions: actions).pushedPageChrome(clearPushes)
                } label: {
                    ListRow(
                        systemImage: "eye", title: String(localized: "Watchers", comment: "Activity: what Dot keeps an eye on for the owner"),
                        description: watchersLine(watchers), accessory: .chevron)
                }
                .buttonStyle(RowPressStyle())
            }
        }
    }

    private func watchersLine(_ watchers: [WatcherView]) -> String {
        if watchers.isEmpty { return String(localized: "None yet", comment: "Activity: no watchers") }
        let on: Int = watchers.filter(\.enabled).count
        return String(localized: "\(on) of \(watchers.count) on", comment: "Activity: how many watchers are switched on, of all")
    }

    private var watchSection: some View {
        GroupedSection(header: nil, footer: String(localized: "Opens the Mac's live screen; nothing plays until you open it.", comment: "Activity screen: footer under Watch the Mac")) {
            WatchMacRow()
        }
    }

    // MARK: Reads and writes

    /// Reads everything again; a burst of events (a run's start, its queue, its asks) is read once, after it settles.
    private func readOnWake() async {
        if !picture.cold {
            guard await ActivityWake.settled() else { return }
        }
        await load()
    }

    private var connectionFailure: SettingsFailure? { activityConnectionFailure(failures) }

    /// Why this part alone could not be read: nothing while the page says the same over all of them.
    private func ownFailure(_ part: ActivityPart) -> SettingsFailure? {
        failures[part].flatMap { $0 == connectionFailure ? nil : $0 }
    }

    @ViewBuilder private func readIssue(_ part: ActivityPart) -> some View {
        if let failure = ownFailure(part) {
            ActivityReadIssue(part: part, failure: failure) { Task { await reload(part) } }
        }
    }

    @ViewBuilder private func readIssueCard(_ part: ActivityPart) -> some View {
        if let failure = ownFailure(part) {
            ActivityReadIssueCard(part: part, failure: failure) { Task { await reload(part) } }
        }
    }

    private func readAgain() async {
        timesReadAgain += 1
        await load()
    }

    private func load() async {
        async let activity: Void = reload(.activity)
        async let away: Void = reload(.away)
        if scope == .all {
            async let drafts: Void = reload(.drafts)
            async let brief: Void = reload(.brief)
            async let checkin: Void = reload(.checkin)
            async let initiative: Void = reload(.initiative)
            async let watchers: Void = reload(.watchers)
            _ = await (drafts, brief, checkin, initiative, watchers)
        }
        _ = await (activity, away)
    }

    private func reload(_ part: ActivityPart) async {
        let request = UUID()
        latest[part] = request
        switch part {
        case .activity:
            let fresh = await model.read { api throws(DaemonRequestError) in try await api.activity() }
            finish(part, request, \.activity, fresh)
        case .away:
            let fresh = scope == .all ? await model.awayCard() : await readAwayUnmarked()
            finish(part, request, \.away, fresh)
        case .drafts:
            let fresh = await model.read { api throws(DaemonRequestError) in try await api.waitingDrafts(limit: draftsRead) }
            finish(part, request, \.drafts, fresh)
        case .brief:
            let fresh = await model.read { api throws(DaemonRequestError) in try await api.brief() }
            finish(part, request, \.brief, fresh)
        case .checkin:
            let fresh = await model.read { api throws(DaemonRequestError) in try await api.checkin() }
            finish(part, request, \.checkin, fresh)
        case .initiative:
            let fresh = await model.read { api throws(DaemonRequestError) in try await api.initiative() }
            finish(part, request, \.initiative, fresh)
        case .watchers:
            let fresh = await model.read { api throws(DaemonRequestError) in try await api.watchers() }
            finish(part, request, \.watchers, fresh)
        case .proposals, .servers: break // These two reads belong to PluginProposalsSection.
        }
    }

    private func finish<Value: Sendable>(
        _ part: ActivityPart, _ request: UUID, _ key: WritableKeyPath<ActivityPicture, Loadable<Value>>, _ fresh: Loadable<Value>
    ) {
        guard !Task.isCancelled, latest[part] == request else { return }
        failures[part] = fresh.failure
        picture[keyPath: key] = picture[keyPath: key].keeping(fresh)
    }

    /// "While you were away" from the moment a device marked, or nothing before any did: it never marks the moment.
    private func readAwayUnmarked() async -> Loadable<AwayView?> {
        switch await model.awayMarked() {
        case .loaded(nil): return .loaded(nil)
        case .loaded(let since?):
            switch await model.read({ api throws(DaemonRequestError) in try await api.away(since: since) }) {
            case .loaded(let view): return .loaded(view)
            case .loading: return .loading
            case .failed(let failure): return .failed(failure)
            }
        case .loading: return .loading
        case .failed(let failure): return .failed(failure)
        }
    }

    private func dismissWriteIssue(_ part: ActivityPart) {
        if writeIssue?.part == part { writeIssue = nil }
    }

    private func markRead(_ away: AwayView) async {
        switch await model.write({ api throws(DaemonRequestError) in try await api.markAwayRead(until: away.until) }) {
        case .success:
            dismissWriteIssue(.away)
            picture.away = .loaded(nil)
            showsAllAway = false
        case .failure(let box): writeIssue = (.away, box.failure)
        }
    }

    private func setBrief(_ brief: BriefView, _ on: Bool) async {
        picture.brief = .loaded(brief.switched(on))
        switch await model.write({ api throws(DaemonRequestError) in try await api.switchBrief(brief, on: on) }) {
        case .success(let saved):
            dismissWriteIssue(.brief)
            picture.brief = .loaded(saved)
            actions.say(
                saved.enabled
                    ? briefOnWords(saved)
                    : String(localized: "Morning brief switched off.", comment: "Brief: switched off"), "sun.max")
        case .failure(let box):
            picture.brief = .loaded(brief)
            writeIssue = (.brief, box.failure)
        }
    }

    /// Shows the brief or the check-in as the Mac saved it with its new time, and says when one that is on is written.
    private func keepRetimed(_ note: DailyNote) {
        switch note {
        case .brief(let saved):
            dismissWriteIssue(.brief)
            picture.brief = .loaded(saved)
            if saved.enabled { actions.say(briefOnWords(saved), "sun.max") }
        case .checkin(let saved):
            dismissWriteIssue(.checkin)
            picture.checkin = .loaded(saved)
            if saved.enabled { actions.say(checkinOnWords(saved), "moon") }
        }
    }

    private func briefOnWords(_ brief: BriefView) -> String {
        String(localized: "Morning brief on, \(daysAtWords(days: brief.days, time: brief.time)).", comment: "Brief: switched on; the argument says when")
    }

    private func checkinOnWords(_ checkin: CheckinView) -> String {
        String(localized: "Evening check-in on, \(daysAtWords(days: checkin.days, time: checkin.time)).", comment: "Check-in: switched on; the argument says when")
    }

    private func writeBriefNow(_ schedule: String) async {
        switch await model.write({ api throws(DaemonRequestError) in try await api.runScheduleNow(schedule) }) {
        case .success(let run):
            dismissWriteIssue(.brief)
            actions.say(String(localized: "Writing a brief now.", comment: "Brief: a brief is being written at once"), "sun.max")
            actions.openChat(run.threadId)
        case .failure(let box): writeIssue = (.brief, box.failure)
        }
    }

    private func setCheckin(_ checkin: CheckinView, _ on: Bool) async {
        picture.checkin = .loaded(checkin.switched(on))
        switch await model.write({ api throws(DaemonRequestError) in try await api.switchCheckin(checkin, on: on) }) {
        case .success(let saved):
            dismissWriteIssue(.checkin)
            picture.checkin = .loaded(saved)
            actions.say(
                saved.enabled
                    ? checkinOnWords(saved)
                    : String(localized: "Evening check-in switched off.", comment: "Check-in: switched off"), "moon")
        case .failure(let box):
            picture.checkin = .loaded(checkin)
            writeIssue = (.checkin, box.failure)
        }
    }
}

extension BriefView {
    /// The brief as the switch shows it while its write is on the way.
    func switched(_ on: Bool) -> BriefView {
        BriefView(
            enabled: on, time: time, days: days, custom: custom, cron: cron, lines: lines, zone: zone, scheduleId: scheduleId, nextLocal: nextLocal,
            lastLocal: lastLocal, lastStatus: lastStatus, lastRunId: lastRunId, accounts: accounts)
    }
}

extension CheckinView {
    func switched(_ on: Bool) -> CheckinView {
        CheckinView(enabled: on, time: time, days: days, custom: custom, cron: cron, zone: zone, scheduleId: scheduleId, nextLocal: nextLocal, lastLocal: lastLocal, lastRunId: lastRunId)
    }
}

// MARK: Rows

/// A row of the tab: a mark, a title of up to two lines, a line under it, a chevron when it opens something. The mark
/// and the line take amber for what waits on the owner and red for a failure (D5).
struct ActivityItem: View {
    let symbol: String
    let title: String
    let line: String
    let tone: StatusTone
    let opens: Bool
    let action: () -> Void
    @Environment(\.listDensity) private var density: ListDensity

    var body: some View {
        let row: ListRowMetrics = density.metrics
        Button(action: action) {
            // The mark is centred on the row's text block, as `ListRow` and the lists of Apple's apps draw it.
            HStack(spacing: Space.s) {
                Symbol(name: symbol, context: .row).foregroundStyle(tone == .neutral ? Tone.text : tone.color).frame(minWidth: Metric.iconSlot)
                VStack(alignment: .leading, spacing: Space.xxs) {
                    Text(title).textRole(.body).foregroundStyle(Tone.text).lineLimit(2).multilineTextAlignment(.leading)
                    Text(line).textRole(.footnote).foregroundStyle(tone == .neutral ? Tone.secondary : tone.color).multilineTextAlignment(.leading)
                }
                Spacer(minLength: Space.s)
                if opens { Symbol(name: "chevron.right", context: .chevron).foregroundStyle(Tone.glyph) }
            }
            .padding(.horizontal, Space.groupedGutter)
            .padding(.vertical, row.padding)
            .frame(minHeight: row.describedHeight)
            .contentShape(Rectangle())
        }
        .buttonStyle(RowPressStyle())
        .disabled(!opens)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(verbatim: "\(title), \(line)"))
        .accessibilityAddTraits(opens ? .isButton : [])
    }
}

/// A row with a switch at its trailing edge; tapping the rest of the row offers its actions when it has some.
struct SwitchItem: View {
    let symbol: String
    let title: String
    let line: String
    @Binding var isOn: Bool
    let tap: (() -> Void)?
    @Environment(\.listDensity) private var density: ListDensity

    var body: some View {
        let row: ListRowMetrics = density.metrics
        HStack(spacing: Space.s) {
            Button { tap?() } label: {
                HStack(spacing: Space.s) {
                    Symbol(name: symbol, context: .row).foregroundStyle(Tone.text).frame(minWidth: Metric.iconSlot)
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        Text(title).textRole(.body).foregroundStyle(Tone.text)
                        Text(line).textRole(.footnote).foregroundStyle(Tone.secondary).multilineTextAlignment(.leading)
                    }
                    Spacer(minLength: 0)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            // Not `disabled`: a row with nothing to offer keeps its full ink, it only takes no tap.
            .allowsHitTesting(tap != nil)
            .accessibilityLabel(Text(verbatim: "\(title), \(line)"))
            // The style draws its label itself: an empty one, the row's title being VoiceOver's.
            Toggle(isOn: $isOn) { EmptyView() }.toggleStyle(InkSwitchStyle()).fixedSize()
                .accessibilityLabel(title)
        }
        // The insets of `ListRow`, so the rows of a section line up (the design bar: equal insets on each side).
        .padding(.horizontal, Space.groupedGutter)
        .padding(.vertical, row.padding)
        .frame(minHeight: row.describedHeight)
    }
}
