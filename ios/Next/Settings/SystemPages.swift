import DotEngine
import SwiftUI

/// What System reads at once.
struct SystemPicture: Sendable {
    let health: HealthView
    let status: StatusView?
}

/// Uptime as the owner reads it: "26 h 0 min", "3 d 4 h".
func uptimeWords(_ seconds: Double, locale: Locale) -> String {
    let formatter: DateComponentsFormatter = DateComponentsFormatter()
    formatter.allowedUnits = seconds >= 86400 ? [.day, .hour] : [.hour, .minute]
    formatter.unitsStyle = .short
    var calendar: Calendar = Calendar.current
    calendar.locale = locale
    formatter.calendar = calendar
    return formatter.string(from: seconds) ?? ""
}

/// Settings › System › Health and version: whether Dot answers and how it stands (runs, approvals, scheduler, stop),
/// its version and the app's, its health checks, and restarting Dot when the Mac's service can bring it back.
struct SystemPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<SystemPicture> = .loading
    @State private var service: Loadable<ServiceStatusView?> = .loading
    @State private var serviceReadID = 0
    @State private var restartRead = 0
    @Environment(\.locale) private var locale: Locale

    var body: some View {
        SettingsScroll(title: String(localized: "Health and version", comment: "Settings row: the daemon's health, version, emergency stop")) {
            LoadedPage(state: state, macPlace: String(localized: "Settings › System", comment: "Where on the Mac: the System page"), retry: { Task { await load() } }) { picture in
                GroupedSection(header: String(localized: "Dot on the Mac", comment: "System section: the daemon"), footer: nil) {
                    ListRow(systemImage: picture.health.ok ? "checkmark.circle" : "xmark.circle", title: String(localized: "Health", comment: "System: whether the daemon is well"), description: nil, accessory: .detail(picture.health.ok ? String(localized: "Answers", comment: "System: the daemon answers") : String(localized: "Not well", comment: "System: the daemon reports a problem")))
                    ListRow(systemImage: "info.circle", title: String(localized: "Dot version", comment: "This Mac: the daemon's version"), description: nil, accessory: .detail(picture.health.version))
                    ListRow(systemImage: "bell.badge", title: String(localized: "Notifications service", comment: "System: the push service's state"), description: nil, accessory: .detail(serviceWords(picture.health.notifications)))
                    ListRow(systemImage: "cup.and.saucer", title: String(localized: "Keeping the Mac awake", comment: "System: the keep-awake state"), description: nil, accessory: .detail(awakeWords(picture.health.awake)))
                    if let status = picture.status {
                        ListRow(systemImage: "clock", title: String(localized: "Uptime", comment: "System: the daemon's uptime"), description: nil, accessory: .detail(uptimeWords(status.uptimeS, locale: locale)))
                    }
                }
                if let status = picture.status {
                    GroupedSection(header: String(localized: "Now", comment: "System section: what Dot does now"), footer: nil) {
                        ListRow(systemImage: "bolt", title: String(localized: "Tasks at work", comment: "System: the number of active runs"), description: nil, accessory: .detail("\(status.activeRuns.count)"))
                        ListRow(systemImage: "exclamationmark.bubble", title: String(localized: "Waiting on you", comment: "Status word: a chat waits for the owner's approval or answer"), description: nil, accessory: .detail("\(status.pendingApprovals)"))
                        ListRow(systemImage: "calendar", title: String(localized: "Scheduler", comment: "System: whether schedules fire"), description: nil, accessory: .detail(status.schedulerRunning ? String(localized: "Running", comment: "This Mac: Tailscale runs") : String(localized: "Held", comment: "System: the scheduler is held (emergency stop)")))
                        ListRow(systemImage: "stop.circle", title: String(localized: "Emergency stop", comment: "System: whether the Mac's emergency stop holds"), description: nil, accessory: .detail(status.failsafeEngaged ? String(localized: "On", comment: "VoiceOver value of a switch that is on") : String(localized: "Off", comment: "VoiceOver value of a switch that is off")))
                        ListRow(systemImage: "checkmark.shield", title: String(localized: "Approval mode", comment: "Inspector row: the run's approval mode"), description: nil, accessory: .detail(approvalWords(status.approvals)))
                    }
                }
                SystemRestartRow(refresh: restartRead, reconnected: refreshSystem, serviceChanged: loadService)
                switch service {
                case .loaded(let status?):
                    SystemServiceSection(status: status)
                case .failed(let failure):
                    FailureBanner(failure: failure, macPlace: systemPlace, retry: { Task { await loadService() } })
                        .accessibilityIdentifier("system.service.failed")
                default: EmptyView()
                }
                GroupedSection(
                    header: String(localized: "This app", comment: "System section: DotNext itself"),
                    footer: String(localized: "Updating Dot is done on the Mac: Settings › System.", comment: "System: updating Dot is done on the Mac")
                ) {
                    ListRow(systemImage: "iphone", title: String(localized: "Dot Next version", comment: "System: the app's version"), description: nil, accessory: .detail(appVersionWords()))
                }
            }
        }
        .task { await load() }
        .task { await loadService() }
        .refreshable { await refreshSystem() }
    }

    private func refreshSystem() async {
        await load()
        restartRead += 1
        await loadService()
    }

    private func loadService() async {
        serviceReadID += 1
        let id = serviceReadID
        guard let api = model.settingsAPI else { service = .failed(.unreachable); return }
        let next: Loadable<ServiceStatusView?>
        do throws(DaemonRequestError) {
            next = .loaded(try await api.macServiceStatus())
        } catch {
            // Do not pass an HTTP response body through AppModel.read's public diagnostic.
            next = .failed(settingsFailure(error))
        }
        guard !Task.isCancelled, id == serviceReadID else { return }
        service = next
    }

    private func load() async {
        let health: Loadable<HealthView> = await model.read { api throws(DaemonRequestError) in try await api.health() }
        switch health {
        case .loaded(let value):
            let status: StatusView? = await model.read { api throws(DaemonRequestError) in try await api.fullStatus() }.value
            state = .loaded(SystemPicture(health: value, status: status))
        case .failed(let failure): state = .failed(failure)
        case .loading: state = .loading
        }
    }

    private func serviceWords(_ word: String) -> String {
        switch word {
        case "ok": String(localized: "Working", comment: "System: a service works")
        case "down": String(localized: "Down", comment: "System: a service is down")
        default: String(localized: "Off", comment: "This Mac: Tailscale is off")
        }
    }

    private func awakeWords(_ word: String) -> String {
        switch word {
        case "holding": String(localized: "Now, while Dot works", comment: "System: the Mac is kept awake now")
        case "idle": String(localized: "When Dot works", comment: "System: keep-awake is on, nothing works now")
        default: String(localized: "Off", comment: "This Mac: Tailscale is off")
        }
    }
}

/// Settings › System › Usage: how full the Claude plan's windows are (item 3765), and the tokens of the last seven days, one
/// bar a day (`/api/usage`).
struct UsagePage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<UsageView> = .loading
    @Environment(\.locale) private var locale: Locale

    var body: some View {
        SettingsScroll(title: String(localized: "Usage", comment: "Settings row: the tokens of the last days")) {
            LoadedPage(state: state, macPlace: String(localized: "Settings › Agents", comment: "Where on the Mac: the Agents page"), retry: { Task { await load() } }) { usage in
                let most: Int = max(usage.days.map { $0.inputTokens + $0.outputTokens }.max() ?? 1, 1)
                if !usage.windows.isEmpty {
                    GroupedSection(
                        header: String(localized: "Claude plan", comment: "Usage: the heading over how full the plan's windows are"),
                        footer: String(localized: "As the last task on the plan saw it.", comment: "Usage: when the plan's figures are from")
                    ) {
                        ForEach(usage.windows, id: \.kind) { window in
                            let words: PlanWindowWords = planWindowWords(window, now: .now, format: TimestampFormat.current(.standard), locale: locale)
                            UsageRow(title: words.title, detail: words.used, line: words.line, share: words.share)
                        }
                    }
                }
                if let results = usage.results {
                    // What the week's tasks came to beside their cost (item 2139), as the web's Usage says it.
                    GroupedSection(
                        header: String(localized: "Verified results", comment: "Usage: runs that ended done and what one cost"),
                        footer: String(
                            localized: "The total cost of all tasks, including failures, is divided by the number of tasks that finished successfully. If a scheduled check finds no changes in the sources it watches, it doesn't use an AI model.",
                            comment: "Schedule edit: what its results count")
                    ) {
                        Text(resultsWords(results, locale: locale)).textRole(.body).foregroundStyle(Tone.text).tabularNumbers()
                            .frame(maxWidth: .infinity, alignment: .leading).padding(Space.groupedGutter)
                            .accessibilityIdentifier("usage.results")
                    }
                }
                GroupedSection(
                    header: String(localized: "Last 7 days", comment: "Usage: the days shown"),
                    footer: String(localized: "Word pieces read and written by every model call, as the Mac counts them.", comment: "Usage: what is counted")
                ) {
                    ForEach(usage.days.reversed(), id: \.day) { day in
                        let total: Int = day.inputTokens + day.outputTokens
                        UsageRow(
                            title: dayWords(day.day),
                            detail: String(localized: "\(tokenWords(total, locale: locale)) · \(day.runs) tasks", comment: "Usage: a day's tokens and tasks"),
                            line: nil, share: Double(total) / Double(most))
                    }
                }
            }
        }
        .task { await load() }
    }

    private func load() async {
        state = await model.read { api throws(DaemonRequestError) in try await api.usage(days: 7) }
    }

    private func dayWords(_ iso: String) -> String {
        guard let date = try? Date(iso, strategy: .iso8601.year().month().day()) else { return iso }
        return date.formatted(.dateTime.weekday(.abbreviated).day().month(.abbreviated).locale(locale))
    }
}

/// One line of Usage: what it is of, its figure, a bar `share` (0 to 1) full when the figure is known, and more words under it.
private struct UsageRow: View {
    let title: String
    let detail: String?
    let line: String?
    let share: Double?

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            HStack {
                Text(title).textRole(.body).foregroundStyle(Tone.text)
                Spacer()
                if let detail { Text(detail).textRole(.footnote).foregroundStyle(Tone.secondary).tabularNumbers() }
            }
            if let share {
                GeometryReader { proxy in
                    Capsule().fill(Tone.nested).overlay(alignment: .leading) {
                        Capsule().fill(Tone.text).frame(width: max(4, proxy.size.width * CGFloat(share)))
                    }
                }
                .frame(height: 6)
                .accessibilityHidden(true)
            }
            if let line { Text(line).textRole(.footnote).foregroundStyle(Tone.secondary).tabularNumbers() }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, Space.groupedGutter).padding(.vertical, Space.s)
        .accessibilityElement(children: .combine)
    }
}

/// What a window of the Claude plan says on Usage (item 3765).
struct PlanWindowWords: Equatable {
    let title: String
    let used: String?
    let line: String?
    let share: Double?
}

/// The words of `window` at `now` (pure): how much of it is used and when it starts anew. A window that has started anew
/// since it was seen says that alone: its figure is of a time that is over.
func planWindowWords(_ window: UsageWindow, now: Date, format: TimestampFormat, locale: Locale) -> PlanWindowWords {
    let title: String = planWindowName(window.kind)
    let resets: Date? = window.resetsAt.map { Date(timeIntervalSince1970: $0) }
    if let resets, resets <= now {
        return PlanWindowWords(
            title: title, used: nil, line: String(localized: "It has reset since then.", comment: "Usage: a window of the Claude plan began anew after its figure was read"),
            share: nil)
    }
    let share: Double? = window.utilization.map { min(max($0, 0), 1) }
    let used: String = share.map { part in
        String(
            localized: "\(part.formatted(.percent.precision(.fractionLength(0)).locale(locale))) used",
            comment: "Usage: how full a window of the Claude plan is; the argument is a percentage")
    } ?? String(localized: "Not known", comment: "Usage: the Claude plan did not say how full its window is")
    var lines: [String] = []
    if window.status == "rejected" { lines.append(String(localized: "Tasks on the plan cannot run until it resets.", comment: "Usage: a window of the Claude plan is full")) }
    if let resets {
        let clock: String = clockWords(resets, format: format, locale: locale)
        let when: String = Calendar.current.isDate(resets, inSameDayAs: now)
            ? clock : "\(resets.formatted(.dateTime.weekday(.abbreviated).day().month(.abbreviated).locale(locale))) \(clock)"
        lines.append(String(localized: "Resets: \(when)", comment: "Usage: when a window of the Claude plan begins anew; the argument is a time, or a day and a time"))
    }
    return PlanWindowWords(title: title, used: used, line: lines.isEmpty ? nil : lines.joined(separator: " "), share: share)
}

private func planWindowName(_ kind: String) -> String {
    switch kind {
    case "five_hour": String(localized: "5 hours", comment: "Usage: a window of the Claude plan")
    case "seven_day": String(localized: "7 days", comment: "Usage: a window of the Claude plan")
    case "seven_day_opus": String(localized: "7 days, Opus", comment: "Usage: a window of the Claude plan for one model")
    case "seven_day_sonnet": String(localized: "7 days, Sonnet", comment: "Usage: a window of the Claude plan for one model")
    case "overage": String(localized: "Extra usage", comment: "Usage: what the Claude plan lets run past its windows")
    default: kind.replacingOccurrences(of: "_", with: " ")
    }
}
