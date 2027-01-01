import DotEngine
import SwiftUI

// Settings › Maintenance (item 1790, the owner's T3 reference).

func programSupportWords(_ support: String) -> String {
    switch support {
    case "supported": String(localized: "Measured with Dot", comment: "Maintenance: Dot was measured on this version")
    case "graceful": String(localized: "Older than measured", comment: "Maintenance: the version is older than Dot was measured on")
    case "broken": String(localized: "Does not work with Dot", comment: "Maintenance: Dot refuses runs on this version")
    case "missing": String(localized: "Not installed", comment: "Maintenance: the program is not on the Mac")
    default: String(localized: "Not measured", comment: "Maintenance: Dot keeps no measure of this version")
    }
}

struct MaintenancePicture: Sendable {
    let status: StatusView
    let health: HealthView?
    let programs: ProgramsView?
    /// Where the programs Dot updates stand (item 3406); `nil` from a daemon before it.
    let updates: UpdatesView?
    /// This phone's performance record as the Mac keeps it (item 1926); `nil` from a daemon before it.
    let performance: PhoneMetricsSummary?
}

/// A number of the performance record with at most one decimal, in the owner's locale.
private func short(_ value: Double) -> String { value.formatted(.number.precision(.fractionLength(0...1))) }

/// The performance section's rows: what each measure came to over the last days, plainly. Pure.
func performanceRows(_ summary: PhoneMetricsSummary) -> [PerformanceRow] {
    var rows: [PerformanceRow] = []
    if summary.foregroundMin > 0 || summary.cpuS > 0 {
        rows.append(PerformanceRow(
            id: "cpu", symbol: "cpu", title: String(localized: "Processor", comment: "Maintenance › Performance: CPU time row"),
            detail: String(localized: "\(short(summary.cpuS)) s in \(short(summary.foregroundMin)) min open", comment: "Maintenance › Performance: CPU seconds used over minutes on screen")))
    }
    rows.append(PerformanceRow(
        id: "hangs", symbol: "hourglass", title: String(localized: "Hangs", comment: "Maintenance › Performance: the app froze"),
        detail: summary.hangReports == 0 && summary.hangS == 0
            ? String(localized: "None", comment: "Maintenance › Performance: no hang, no crash")
            : String(localized: "\(summary.hangReports) reported · \(short(summary.hangS)) s", comment: "Maintenance › Performance: hang reports and their total time")))
    rows.append(PerformanceRow(
        id: "crashes", symbol: "exclamationmark.triangle", title: String(localized: "Crashes", comment: "Maintenance › Performance: crash reports row"),
        detail: summary.crashes == 0 ? String(localized: "None", comment: "Maintenance › Performance: no hang, no crash") : "\(summary.crashes)"))
    if let launch = summary.launchMs {
        rows.append(PerformanceRow(
            id: "launch", symbol: "bolt", title: String(localized: "Launch", comment: "Maintenance › Performance: time to the first frame"),
            detail: String(localized: "\(short(launch)) ms", comment: "Maintenance › Performance: milliseconds")))
    }
    rows += launchRows(summary)
    if let memory = summary.peakMemoryMb {
        rows.append(PerformanceRow(
            id: "memory", symbol: "memorychip", title: String(localized: "Memory at most", comment: "Maintenance › Performance: peak memory row"),
            detail: String(localized: "\(short(memory)) MB", comment: "Maintenance › Performance: megabytes")))
    }
    rows.append(PerformanceRow(
        id: "data", symbol: "arrow.up.arrow.down", title: String(localized: "Data with your Mac", comment: "Maintenance › Performance: bytes read from and sent to the Mac"),
        detail: String(localized: "\(short(summary.dotInMb)) MB in · \(short(summary.dotOutMb)) MB out", comment: "Maintenance › Performance: megabytes read and sent")))
    rows.append(PerformanceRow(
        id: "reconnects", symbol: "arrow.triangle.2.circlepath", title: String(localized: "Reconnects", comment: "Maintenance › Performance: live streams that broke"),
        detail: String(localized: "\(summary.reconnects) in \(short(summary.openMin)) min", comment: "Maintenance › Performance: stream breaks over minutes open")))
    if let redraws = summary.redrawsPerMin {
        rows.append(PerformanceRow(
            id: "redraws", symbol: "rectangle.on.rectangle", title: String(localized: "Redraws", comment: "Maintenance › Performance: how often a chat was drawn again"),
            detail: String(localized: "\(short(redraws)) a minute", comment: "Maintenance › Performance: redraws per minute")))
    }
    return rows + messageRows(summary)
}

/// Seconds of a time in milliseconds, with at most one decimal.
private func seconds(_ ms: Double) -> String { short(ms / 1000) }

/// How long the app's starts from nothing took, as the app timed them (item 4482). Pure.
private func launchRows(_ summary: PhoneMetricsSummary) -> [PerformanceRow] {
    func row(_ id: String, _ symbol: String, _ title: String, _ median: Double?, _ slow: Double?) -> PerformanceRow? {
        guard let median, let slow else { return nil }
        return PerformanceRow(
            id: id, symbol: symbol, title: title,
            detail: String(localized: "\(seconds(median)) s · 95% \(seconds(slow)) s", comment: "Maintenance › Performance: the median and the 95th percentile, in seconds"))
    }
    return [
        row("launchFrame", "iphone", String(localized: "Launch to first frame", comment: "Maintenance › Performance: from the start of the app until it draws something"),
            summary.launchFrameP50Ms, summary.launchFrameP95Ms),
        row("launchChat", "text.bubble", String(localized: "Launch to chat", comment: "Maintenance › Performance: from the start of the app until the messages of the last chat stand"),
            summary.launchChatP50Ms, summary.launchChatP95Ms),
        row("launchList", "bubble.left.and.bubble.right", String(localized: "Launch to chat list", comment: "Maintenance › Performance: from the start of the app until the chat list stands"),
            summary.launchListP50Ms, summary.launchListP95Ms),
    ].compactMap(\.self)
}

/// How long the owner's messages waited for their answers (item 3890). Pure.
private func messageRows(_ summary: PhoneMetricsSummary) -> [PerformanceRow] {
    guard let timed: Int = summary.messagesTimed, let untimed: Int = summary.messagesUntimed, timed + untimed > 0 else { return [] }
    var rows: [PerformanceRow] = [
        PerformanceRow(
            id: "messages", symbol: "paperplane", title: String(localized: "Messages timed", comment: "Maintenance › Performance: how many messages' time to the answer was measured"),
            detail: untimed == 0 ? "\(timed)" : String(localized: "\(timed) · \(untimed) not timed", comment: "Maintenance › Performance: messages timed, then those whose answer was not on screen"))
    ]
    if let median: Double = summary.answerP50Ms, let slow: Double = summary.answerP95Ms {
        rows.append(PerformanceRow(
            id: "answer", symbol: "text.bubble", title: String(localized: "To Dot's answer", comment: "Maintenance › Performance: from Send to the answer's first words"),
            detail: String(localized: "\(seconds(median)) s · 95% \(seconds(slow)) s", comment: "Maintenance › Performance: the median and the 95th percentile, in seconds")))
    }
    if let median: Double = summary.earlyLineP50Ms, let slow: Double = summary.earlyLineP95Ms {
        rows.append(PerformanceRow(
            id: "earlyLine", symbol: "ellipsis.bubble", title: String(localized: "To Dot's first line", comment: "Maintenance › Performance: from Send to the line Dot says before its answer"),
            detail: String(localized: "\(seconds(median)) s · 95% \(seconds(slow)) s", comment: "Maintenance › Performance: the median and the 95th percentile, in seconds")))
    }
    return rows
}

/// One row of the performance section.
struct PerformanceRow: Identifiable, Equatable, Sendable {
    let id: String
    let symbol: String
    let title: String
    let detail: String
}

/// One row of the updates section (item 3394).
struct MaintenanceUpdateRow: Identifiable, Equatable, Sendable {
    let id: String, symbol: String, title: String, description: String?, detail: String
}

func maintenanceUpdateInstallWords(_ locale: Locale = .current) -> String { String(localized: "Updates are installed on your Mac, not from this iPhone; pinned packages move only with a Dot update.", bundle: wordsBundle(locale), locale: locale, comment: "Maintenance: updates are installed on the Mac only and pins move with Dot") }

/// Labelled rows for Dot's Mac version, this app's version, the daily updater schedule/check, and pinned packages (pure).
func maintenanceUpdateRows(dotVersion: String, appVersion: String, freshness: MaintenanceFreshness, now: Date, locale: Locale) -> [MaintenanceUpdateRow] {
    let bundle: Bundle = wordsBundle(locale)
    let relative: RelativeDateTimeFormatter = { let fmt = RelativeDateTimeFormatter(); fmt.locale = locale; fmt.dateTimeStyle = .named; return fmt }()
    let notChecked: String = String(localized: "Not checked yet", bundle: bundle, locale: locale, comment: "Maintenance: before the daemon's first daily update check")
    let upToDate: String = String(localized: "Up to date", bundle: bundle, locale: locale, comment: "Maintenance: checked items have no newer version waiting")
    let restartNote: String? = freshness.restartWaiting ? String(localized: "Restart waiting until Dot is idle", bundle: bundle, locale: locale, comment: "Maintenance: a deferred restart of Dot waits on the Mac") : nil
    let (updaterDetail, updaterNote): (String, String?) = switch freshness.updater {
    case .unavailable: ("—", nil)
    case .off: (String(localized: "Off", bundle: bundle, locale: locale, comment: "This Mac: Tailscale is off"), nil)
    case .unreadable(let time): (time, String(localized: "Unknown", bundle: bundle, locale: locale, comment: "Devices: the phone count is not available"))
    case .notCheckedYet(let time): (time, notChecked)
    case .checked(let at, let time, _, let newerPrograms):
        (time, String(localized: "Checked \(relative.localizedString(for: Date(timeIntervalSince1970: at), relativeTo: now))", bundle: bundle, locale: locale, comment: "Maintenance: when updates were last checked (relative)") + " · " + (newerPrograms.isEmpty ? upToDate : String(localized: "Newer waiting: \(newerPrograms.joined(separator: ", "))", bundle: bundle, locale: locale, comment: "Maintenance: managed programs with a newer version waiting")))
    }
    let pinsDetail: String = switch freshness.pins {
    case .notCheckedYet: notChecked
    case .checked(let newer, let total): newer == 0 ? upToDate : String(localized: "\(newer) of \(total) newer", bundle: bundle, locale: locale, comment: "Maintenance: how many pinned packages have a newer upstream release")
    }
    return [
        MaintenanceUpdateRow(id: "dotVersion", symbol: "laptopcomputer", title: String(localized: "Dot version", bundle: bundle, locale: locale, comment: "This Mac: the daemon's version"), description: restartNote, detail: dotVersion),
        MaintenanceUpdateRow(id: "appVersion", symbol: "iphone", title: String(localized: "Dot Next version", bundle: bundle, locale: locale, comment: "System: the app's version"), description: nil, detail: appVersion),
        MaintenanceUpdateRow(id: "programUpdater", symbol: "clock.arrow.circlepath", title: String(localized: "Program updater", bundle: bundle, locale: locale, comment: "Maintenance: the Mac daemon's daily program update schedule and check"), description: updaterNote, detail: updaterDetail),
        MaintenanceUpdateRow(id: "pinnedPackages", symbol: "pin", title: String(localized: "Pinned packages", bundle: bundle, locale: locale, comment: "Maintenance: catalogue and lock packages pinned to fixed versions"), description: nil, detail: pinsDetail),
    ]
}

/// The update rows Maintenance shows (pure): off, developer mode (item 3020) leaves out the two version rows, and the
/// restart-waiting note they carried moves to the updater row so it stays in sight.
func maintenanceVisibleRows(_ rows: [MaintenanceUpdateRow], developerMode: Bool) -> [MaintenanceUpdateRow] {
    if developerMode { return rows }
    let versionIds: Set<String> = ["dotVersion", "appVersion"]
    let note: String? = rows.first { $0.id == "dotVersion" }?.description
    return rows.filter { !versionIds.contains($0.id) }.map { row in
        guard row.id == "programUpdater", let note else { return row }
        let description: String = [note, row.description].compactMap { $0 }.joined(separator: " · ")
        return MaintenanceUpdateRow(id: row.id, symbol: row.symbol, title: row.title, description: description, detail: row.detail)
    }
}

/// Settings › Maintenance: versions, updater check, pinned packages, Mac-only install note, and `[agent] resume`.
struct MaintenancePage: View {
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.locale) private var locale: Locale
    @State private var state: Loadable<MaintenancePicture> = .loading
    @State private var problem: SettingsFailure?
    /// Which read is the newest asked for (item 3995): a pull's read is never cancelled, so an older answer landing
    /// after a newer one's must not write over it.
    @State private var reads = PageReads()

    var body: some View {
        SettingsScroll(title: String(localized: "Maintenance", comment: "Settings row: updates and what happens after a restart")) {
            if let problem { FailureBanner(failure: problem, retry: nil) }
            LoadedPage(state: state, retry: { Task { await load() } }) { picture in
                // Off, developer mode (item 3020) leaves out the versions, Diagnostics, Speed and this phone's
                // performance; the updates and the licences stay.
                if model.developerMode {
                    GroupedSection(header: String(localized: "Your Mac", comment: "Maintenance section: the paired Mac"), footer: nil) {
                        NavigationRow(
                            systemImage: "server.rack", title: model.macName ?? String(localized: "This Mac", comment: "Settings row: the paired Mac"),
                            description: String(localized: "Dot and AI program versions", comment: "Maintenance: the Mac row's detail"), detail: nil
                        ) { ProgramsPage(dotVersion: picture.health?.version ?? picture.status.version, programs: picture.programs) }
                    }
                }
                GroupedSection(
                    header: String(localized: "Updates", comment: "Maintenance section: updates and restarts"),
                    footer: maintenanceUpdateInstallWords(locale)
                ) {
                    ForEach(maintenanceVisibleRows(maintenanceUpdateRows(dotVersion: picture.health?.version ?? picture.status.version, appVersion: appVersionWords(), freshness: maintenanceFreshness(picture.updates, restartWaiting: picture.status.restartPending != nil), now: Date(), locale: locale), developerMode: model.developerMode)) { row in
                        ListRow(systemImage: row.symbol, title: row.title, description: row.description, accessory: .detail(row.detail))
                            .accessibilityIdentifier("updates.\(row.id)")
                    }
                    ToggleRow(
                        systemImage: "arrow.uturn.forward", title: String(localized: "Continue after restart", comment: "Maintenance: resume interrupted tasks after a restart"),
                        description: String(localized: "Resume interrupted tasks after an update or restart.", comment: "Maintenance: what continue after restart does"), isOn: resumeBinding(picture), footnote: nil)
                }
                GroupedSection(header: nil, footer: nil) {
                    if model.developerMode {
                        NavigationRow(systemImage: "stethoscope", title: String(localized: "Diagnostics", comment: "Maintenance: diagnose Dot on the Mac"),
                                      description: nil, detail: nil) { DiagnosticsPage() }
                    }
                    if model.developerMode {
                        PageRow(page: .speed, systemImage: "gauge.with.dots.needle.100percent", title: String(localized: "Speed", comment: "Settings: how long Dot's work takes (item 2214)"), description: nil, detail: nil)
                    }
                    PageRow(page: .licences, systemImage: "doc.text", title: String(localized: "Open source licences", comment: "Settings: the licences of what Dot uses (item 2214)"), description: nil, detail: nil)
                }
                if model.developerMode, let performance = picture.performance { performanceSection(performance) }
            }
        }
        .task { await load() }
        .pullsToRefresh { await load() }
    }

    /// This phone's performance over the last days, as the Mac keeps it: measured by iOS and by the app, sent to the Mac
    /// only.
    private func performanceSection(_ summary: PhoneMetricsSummary) -> some View {
        GroupedSection(
            header: String(localized: "This phone's performance", comment: "Maintenance section: the app's own measures"),
            footer: summary.reports == 0
                ? String(localized: "Nothing measured yet. iOS hands its measures about once a day; they go to your Mac only.", comment: "Maintenance › Performance: before the first report")
                : String(localized: "The last \(summary.days) days, measured by iOS and by Dot on this phone. Kept on your Mac only.", comment: "Maintenance › Performance: what the numbers are and where they stay")
        ) {
            if summary.reports > 0 {
                ForEach(performanceRows(summary)) { row in
                    ListRow(systemImage: row.symbol, title: row.title, description: nil, accessory: .detail(row.detail))
                        .accessibilityIdentifier("performance.\(row.id)")
                }
            }
        }
    }

    private func load() async {
        guard let fresh: Loadable<MaintenancePicture> = await $reads.newest({
            switch await model.read({ api throws(DaemonRequestError) in try await api.fullStatus() }) {
            case .loaded(let status):
                async let health: HealthView? = model.read { api throws(DaemonRequestError) in try await api.health() }.value
                async let programs: ProgramsView? = model.read { api throws(DaemonRequestError) in try await api.programs() }.value
                async let updates: UpdatesView? = model.read { api throws(DaemonRequestError) in try await api.updates() }.value
                async let performance: PhoneMetricsSummary? = model.read { api throws(DaemonRequestError) in try await api.metricsSummary() }.value
                return .loaded(MaintenancePicture(status: status, health: await health, programs: await programs, updates: await updates, performance: await performance))
            case .failed(let failure): return .failed(failure)
            case .loading: return .loading
            }
        }) else { return }
        state = fresh
    }

    private func with(_ picture: MaintenancePicture, resume: ResumeConfig) -> MaintenancePicture {
        let status: StatusView = picture.status
        return MaintenancePicture(
            status: StatusView(
                version: status.version, uptimeS: status.uptimeS, activeRuns: status.activeRuns, pendingApprovals: status.pendingApprovals,
                schedulerRunning: status.schedulerRunning, failsafeEngaged: status.failsafeEngaged, approvals: status.approvals, goalMode: status.goalMode, models: status.models, resume: resume, restartPending: status.restartPending),
            health: picture.health, programs: picture.programs, updates: picture.updates, performance: picture.performance)
    }

    private func resumeBinding(_ picture: MaintenancePicture) -> Binding<Bool> {
        Binding(
            get: { (state.value ?? picture).status.resume.resume == "safe" },
            set: { on in
                guard let before = state.value else { return }
                // The switch as set is newer than any read still on its way; none of those may put it back.
                _ = reads.begin()
                state = .loaded(with(before, resume: ResumeConfig(resume: on ? "safe" : "off", resumeWithinS: before.status.resume.resumeWithinS)))
                Task {
                    let result: Result<ResumeConfig, SettingsFailureBox> = await model.write({ api throws(DaemonRequestError) in try await api.setResume(on ? "safe" : "off") })
                    _ = reads.begin()
                    switch result {
                    case .success(let saved):
                        if let now = state.value { state = .loaded(with(now, resume: saved)) }
                        problem = nil
                    case .failure(let box):
                        state = .loaded(before)
                        problem = box.failure
                    }
                }
            })
    }
}

/// Dot's version and each provider program's, with how Dot fares on it and what to do when it is older than measured.
struct ProgramsPage: View {
    let dotVersion: String
    let programs: ProgramsView?

    var body: some View {
        SettingsScroll(title: String(localized: "Dot and AI program versions", comment: "Maintenance: the Mac row's detail")) {
            GroupedSection(header: nil, footer: nil) {
                ListRow(systemImage: "info.circle", title: String(localized: "Dot version", comment: "This Mac: the daemon's version"), description: nil, accessory: .detail(dotVersion))
            }
            if let programs {
                GroupedSection(
                    header: String(localized: "AI programs", comment: "Maintenance section: claude and opencode on the Mac"),
                    footer: programs.programs.contains { $0.support == "graceful" || $0.support == "broken" }
                        ? String(localized: "Update Claude Code on the Mac with 'claude update'.", comment: "Maintenance: how to update an old Claude Code") : nil
                ) {
                    ForEach(programs.programs) { program in
                        ListRow(
                            systemImage: program.support == "broken" ? "xmark.octagon" : program.support == "missing" ? "circle.dashed" : "terminal",
                            title: program.name, description: program.support == "missing" ? program.command : "\(programSupportWords(program.support)) · \(program.why)",
                            accessory: .detail(program.version ?? programSupportWords(program.support)))
                    }
                }
            } else {
                Notice(tone: .info, message: String(localized: "Update Dot on your Mac to see the AI programs' versions.", comment: "Maintenance: the daemon has no programs route"), dismiss: nil)
            }
        }
    }
}
