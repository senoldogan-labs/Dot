import DotEngine
import SwiftUI
import Synchronization

// MARK: Next 7 days

// These are mutable Foundation classes. Keep them behind one lock and cache at most the last UI locale.
private struct AgendaFormatters {
    let parser: DateFormatter = DateFormatter()
    let day: DateFormatter = DateFormatter()
    let names: ListFormatter = ListFormatter()
    var locale: Locale?

    init() {
        parser.locale = Locale(identifier: "en_US_POSIX")
        parser.timeZone = TimeZone(identifier: "UTC")
        parser.dateFormat = "yyyy-MM-dd"
        day.timeZone = parser.timeZone
    }

    mutating func use(_ locale: Locale) {
        guard self.locale != locale else { return }
        self.locale = locale
        day.locale = locale
        day.setLocalizedDateFormatFromTemplate("EEEEdMMMM")
        names.locale = locale
    }
}

private let agendaFormatters: Mutex<AgendaFormatters> = Mutex(AgendaFormatters())

/// The daemon's day in the Mac's zone, read as that date wherever the phone is: "Friday 15 January" (pure).
func agendaDayWords(_ date: String, locale: Locale) -> String {
    agendaFormatters.withLock { formatters in
        guard let day = formatters.parser.date(from: date) else { return date }
        formatters.use(locale)
        return formatters.day.string(from: day)
    }
}

/// How late a firing missed while the Mac slept may still start, in words: "6 hours" (pure).
func agendaWindowWords(seconds: Int, locale: Locale) -> String {
    let formatter: DateComponentsFormatter = DateComponentsFormatter()
    var calendar: Calendar = Calendar(identifier: .gregorian)
    calendar.locale = locale
    formatter.calendar = calendar
    formatter.unitsStyle = .full
    formatter.allowedUnits = [.hour, .minute]
    formatter.maximumUnitCount = 2
    return formatter.string(from: TimeInterval(seconds)) ?? "\(seconds) s"
}

/// Names read as a list the language's way: "a, b and c" (pure).
func agendaNames(_ names: [String], locale: Locale) -> String {
    agendaFormatters.withLock { formatters in
        formatters.use(locale)
        return formatters.names.string(from: names) ?? names.joined(separator: ", ")
    }
}

/// What may stop a run starting, in words, as the web's marks say it (pure).
func agendaCautionWords(_ kind: String) -> String {
    switch kind {
    case "watch": String(localized: "May not start: watched sources", comment: "Next 7 days: the schedule looks at its watched sources first and may start no run")
    case "check": String(localized: "May not start: your check", comment: "Next 7 days: the schedule runs the owner's check first, which may say not to start a run")
    case "asleep": String(localized: "May not start: Mac asleep", comment: "Next 7 days: a run due while the Mac sleeps starts late or not at all")
    default: kind
    }
}

/// A run's second line: its time, that it is scheduled and the bot it runs as (Dot when it has none) (pure).
func agendaRunLine(_ run: AgendaRun) -> String {
    let bot: String = run.bot.map { String(localized: "as \($0)", comment: "Next 7 days: the bot a run runs as; the argument is its name") }
        ?? String(localized: "Dot", comment: "The assistant's name in a chat's subtitle")
    return [run.time, String(localized: "Scheduled", comment: "Next 7 days: a run that has not started, only a time"), bot].joined(separator: " · ")
}

/// The line that names the schedules a run overlaps, or `nil` when it overlaps none (pure).
func agendaOverlapLine(_ run: AgendaRun, locale: Locale) -> String? {
    run.overlaps.isEmpty ? nil : String(localized: "Overlaps \(agendaNames(run.overlaps, locale: locale))", comment: "Next 7 days: runs of other schedules fall within a few minutes of this one; the argument names them")
}

/// What the page says once, under the days: whether Dot keeps the Mac awake, and what a sleeping Mac does to a run (pure).
func agendaNote(_ agenda: RoutineAgenda, locale: Locale) -> String {
    let window: String = agendaWindowWords(seconds: agenda.catchUpS, locale: locale)
    return agenda.heldAwake
        ? String(localized: "Dot keeps the Mac awake around its work, but a Mac that is already asleep, or has its lid closed, stays asleep: a run due then starts late when it wakes, within \(window), or not at all.", comment: "Next 7 days: what a sleeping Mac does to a run while Dot holds it awake; the argument is how late it may still start")
        : String(localized: "Dot is set not to keep the Mac awake. A run due while it sleeps starts late when it wakes, within \(window), or not at all.", comment: "Next 7 days: what a sleeping Mac does to a run; the argument is how late it may still start")
}

/// Settings › Scheduled tasks › Next 7 days: the coming week's runs of every enabled schedule, by day, read-only, as the web's section at the
/// top of Scheduled tasks. Nothing here starts, moves or switches a run.
struct RoutineAgendaPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<RoutineAgenda> = .loading
    @Environment(\.locale) private var locale: Locale

    private var macPlace: String { String(localized: "Settings › Scheduled tasks", comment: "Where on the Mac: the schedules") }

    var body: some View {
        SettingsScroll(title: String(localized: "Next 7 days", comment: "Settings row and page: the coming week's runs of the schedules")) {
            LoadedPage(state: state, macPlace: macPlace, retry: { Task { await load() } }) { agenda in
                if agenda.days.isEmpty {
                    EmptyState(
                        title: String(localized: "No run in the next 7 days", comment: "Next 7 days: empty"), systemImage: "calendar",
                        detail: String(localized: "No schedule is switched on to run in the next 7 days.", comment: "Next 7 days: empty"), actionTitle: nil, action: {}
                    ).fillsScrollPage()
                } else {
                    VStack(alignment: .leading, spacing: Space.groupedGutter) {
                        ForEach(agenda.days) { day in
                            GroupedSection(header: agendaDayWords(day.date, locale: locale), footer: nil) {
                                ForEach(day.runs) { run in row(run) }
                            }
                        }
                        if !agenda.more.isEmpty {
                            Text(String(localized: "More runs of \(agendaNames(agenda.more, locale: locale)) are not listed: it fires very often.", comment: "Next 7 days: a schedule that fires very often has more runs than are listed; the argument names the schedules"))
                                .textRole(.footnote).foregroundStyle(Tone.tertiary).padding(.horizontal, Space.groupedGutter)
                        }
                        Text(agendaNote(agenda, locale: locale)).textRole(.footnote).foregroundStyle(Tone.tertiary).padding(.horizontal, Space.groupedGutter)
                    }
                }
            }
        }
        .task { await load() }
        .refreshable { await load() }
    }

    /// A run: its name, its line, then what may stop it and what it overlaps, each in the warning ink.
    private func row(_ run: AgendaRun) -> some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            Text(verbatim: run.name).textRole(.body).foregroundStyle(Tone.text).multilineTextAlignment(.leading)
            Text(verbatim: agendaRunLine(run)).textRole(.footnote).foregroundStyle(Tone.secondary)
            ForEach(run.cautions, id: \.self) { kind in
                Text(verbatim: agendaCautionWords(kind)).textRole(.footnote).foregroundStyle(Tone.warn).multilineTextAlignment(.leading)
            }
            if let overlap = agendaOverlapLine(run, locale: locale) {
                Text(verbatim: overlap).textRole(.footnote).foregroundStyle(Tone.warn).multilineTextAlignment(.leading)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.leading, Space.groupedGutter).padding(.trailing, Space.xs).padding(.vertical, Space.s)
        .frame(minHeight: Metric.rowWithDescription)
        .accessibilityElement(children: .combine)
    }

    private func load() async {
        state = await model.read { api throws(DaemonRequestError) in try await api.routineAgenda() }
    }
}
