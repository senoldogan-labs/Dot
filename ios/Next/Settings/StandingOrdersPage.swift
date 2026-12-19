import DotEngine
import SwiftUI

// MARK: Standing orders

/// A standing order's kind in words, as the web's list says it (pure).
func standingKindWords(_ kind: String) -> String {
    switch kind {
    case "brief": String(localized: "Morning brief", comment: "Activity: the brief Dot writes each morning")
    case "checkin": String(localized: "Evening check-in", comment: "Activity: what Dot writes at the end of the day")
    case "schedule": String(localized: "Schedule", comment: "Standing orders: the kind of a schedule")
    case "loop": String(localized: "Loop", comment: "Background work kind: a repeating message of the chat")
    case "watcher": String(localized: "Watcher", comment: "Standing orders: the kind of a watcher")
    case "hook": String(localized: "Hook", comment: "Standing orders: the kind of a hook")
    default: kind
    }
}

/// What sets a standing order off, in words (pure).
func standingTriggerWords(_ trigger: String) -> String {
    switch trigger {
    case "time": String(localized: "On a time", comment: "Standing orders: it starts at a time")
    case "mail": String(localized: "When mail comes", comment: "Standing orders: it starts on new mail")
    case "calendar": String(localized: "Before an event", comment: "Standing orders: it starts before a calendar event")
    case "github": String(localized: "On GitHub news", comment: "Standing orders: it starts on a GitHub notification")
    case "check": String(localized: "When your check says so", comment: "Standing orders: it starts when the owner's check script says to wake")
    case "webhook": String(localized: "When a service calls", comment: "Standing orders: it starts when a service calls a hook")
    case "web_change": String(localized: "When a page changes", comment: "Standing orders: it starts when a watched page changes")
    default: trigger
    }
}

/// What it does, and the bot a task runs as when it is not Dot (pure).
func standingActionWords(_ order: StandingOrder) -> String {
    if order.action == "tell" { return String(localized: "Tells you", comment: "Standing orders: it tells the owner") }
    guard let bot = order.bot else { return String(localized: "Starts a task", comment: "Watcher: it starts a task of the owner's goal for what came in") }
    return String(localized: "Starts a task as \(bot)", comment: "Standing orders: it starts a task as a bot; the argument is the bot's name")
}

/// When or how often it fires, in words: a schedule's rhythm (the cron as it stands when it has no words), a watcher's
/// minutes, a hook's call (pure).
func standingWhenWords(_ order: StandingOrder, locale: Locale) -> String {
    if let cron = order.cron { return rhythmWords(cron: cron, runAt: nil, locale: locale) ?? cron }
    if let runAt = order.runAt { return rhythmWords(cron: nil, runAt: runAt, locale: locale) ?? "" }
    if let minutes = order.minutes {
        return order.trigger == "calendar"
            ? String(localized: "\(minutes) minutes before an event", comment: "Watcher: how long before an event a calendar watcher tells")
            : String(localized: "Every \(minutes) minutes", comment: "Schedule rhythm")
    }
    return String(localized: "When called", comment: "Standing orders: a hook fires when it is called")
}

/// The second line of a row: when, what it does, last and next firing, and paused or failing with why (pure).
func standingOrderLine(_ order: StandingOrder, now: Date, locale: Locale) -> String {
    let relative: RelativeDateTimeFormatter = RelativeDateTimeFormatter()
    relative.locale = locale
    relative.dateTimeStyle = .named
    func ago(_ seconds: Double) -> String { relative.localizedString(for: Date(timeIntervalSince1970: seconds), relativeTo: now) }
    var parts: [String] = [standingWhenWords(order, locale: locale), standingActionWords(order)]
    if let last = order.lastAt {
        parts.append(String(localized: "Fired \(ago(last))", comment: "Standing orders: when it fired last (relative)"))
    } else {
        parts.append(String(localized: "Has not fired yet", comment: "Standing orders: it never fired"))
    }
    if order.state == "on", let next = order.nextAt { parts.append(String(localized: "Next \(ago(next))", comment: "Brief: when it is written next")) }
    if order.state == "paused" { parts.append(String(localized: "Paused", comment: "Schedule: switched off")) }
    if order.state == "failing" { parts.append(String(localized: "Failing", comment: "Health checks: a required check failed")) }
    if order.state != "on", !order.note.isEmpty { parts.append(order.note) }
    return parts.joined(separator: " · ")
}

/// Whether the phone has an editor for the kind: a schedule, a loop, the brief and the check-in are schedules of
/// Settings › Scheduled tasks, which switch on the row too; a watcher and a hook are changed on the Mac (pure).
func standingEditsOnPhone(_ kind: String) -> Bool { ["schedule", "loop", "brief", "checkin"].contains(kind) }

/// Settings › Scheduled tasks › Standing orders: everything Dot was told to do later or when something happens, read-only, as the web's
/// list at the top of Scheduled tasks. A schedule's switch is its own enable and disable; its row opens Scheduled tasks,
/// where it is edited. A watcher is changed on the Mac (a hook is not listed for a phone's key).
struct StandingOrdersPage: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<[StandingOrder]> = .loading
    @State private var problem: SettingsFailure?
    @State private var switching: Set<String> = []
    @Environment(\.locale) private var locale: Locale

    private var macPlace: String { String(localized: "Settings › Scheduled tasks", comment: "Where on the Mac: the schedules") }

    var body: some View {
        SettingsScroll(title: String(localized: "Standing orders", comment: "Settings row and page: everything Dot does later or when something happens")) {
            if let problem { FailureBanner(failure: problem, macPlace: macPlace, retry: nil) }
            LoadedPage(state: state, macPlace: macPlace, retry: { Task { await load() } }) { orders in
                if orders.isEmpty {
                    EmptyState(
                        title: String(localized: "No standing orders", comment: "Standing orders: empty"), systemImage: "clock",
                        detail: String(localized: "Nothing is set up to run later or when something happens.", comment: "Standing orders: empty"), actionTitle: nil, action: {}
                    ).fillsScrollPage()
                } else {
                    GroupedSection(
                        header: nil,
                        footer: String(localized: "What Dot does later or when something happens. Pause one here.", comment: "Standing orders: what the list is")
                            + (orders.contains { !standingEditsOnPhone($0.kind) } ? " " + String(localized: "A watcher is changed on your Mac: Settings › Scheduled tasks.", comment: "Standing orders: where a watcher is changed") : "")
                    ) {
                        ForEach(orders) { order in row(order) }
                    }
                }
            }
        }
        .task { await load() }
        .refreshable { await load() }
    }

    /// A row: its name and kind, then its line; a schedule's opens Scheduled tasks and has the switch.
    @ViewBuilder private func row(_ order: StandingOrder) -> some View {
        HStack(spacing: Space.s) {
            if standingEditsOnPhone(order.kind) {
                Button { dismiss() } label: { text(order) }.buttonStyle(.plain)
                Toggle(isOn: Binding(get: { order.state != "paused" }, set: { on in Task { await set(order, on) } })) { EmptyView() }
                    .toggleStyle(InkSwitchStyle())
                    .fixedSize()
                    .accessibilityLabel(order.state == "paused" ? String(localized: "Resume \(order.name)", comment: "VoiceOver: a standing order's switch while paused; the argument is its name") : String(localized: "Pause \(order.name)", comment: "VoiceOver: a standing order's switch; the argument is its name"))
                    .disabled(switching.contains(order.id))
            } else {
                text(order)
            }
        }
        .padding(.leading, Space.groupedGutter).padding(.trailing, Space.xs).padding(.vertical, Space.s)
        .frame(minHeight: Metric.rowWithDescription)
    }

    private func text(_ order: StandingOrder) -> some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            Text(verbatim: "\(order.name) · \(standingKindWords(order.kind))").textRole(.body).foregroundStyle(order.state == "paused" ? Tone.secondary : Tone.text).multilineTextAlignment(.leading)
            Text(standingTriggerWords(order.trigger)).textRole(.footnote).foregroundStyle(Tone.secondary)
            Text(standingOrderLine(order, now: .now, locale: locale)).textRole(.footnote)
                .foregroundStyle(order.state == "failing" ? Tone.failure : Tone.secondary).multilineTextAlignment(.leading)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .contentShape(Rectangle())
    }

    private func load() async {
        state = await model.read { api throws(DaemonRequestError) in try await api.standingOrders() }
    }

    private func set(_ order: StandingOrder, _ enabled: Bool) async {
        switching.insert(order.id)
        switch await model.write({ api throws(DaemonRequestError) in try await api.setSchedule(order.ref, enabled: enabled) }) {
        case .success:
            problem = nil
            await load()
        case .failure(let box): problem = box.failure
        }
        switching.remove(order.id)
    }
}
