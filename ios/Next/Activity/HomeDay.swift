import DotEngine
import SwiftUI

// The day in a new chat with Dot (item 3553, slice 1; the web's `dot.homeDay`, items 72, 124, 364 and 640):
// Settings › Chat › Messages › Show the day in a new chat, off until turned on and kept on this phone, puts one
// line of now over the composer and the Today strip under it (what waits, works, is due and ended today), read
// from the activity the Activity tab already reads (`GET /api/activity`); no new route. It stands only where the
// mascot greeting stands (a new chat with Dot alone, Show Dot in chats on), and with the switch off nothing is
// built and nothing is read. While you were away under the composer is slice 2 of the item.

/// Whether a new chat shows the day: the switch on, and the mascot greeting's own gate (Dot alone, the mascot
/// shown) holding too.
func homeDayShown(switchOn: Bool, mascotGreeting: Bool) -> Bool { switchOn && mascotGreeting }

/// How many rows a section of the strip shows before its "Show N more", as the web's strip (item 364).
let homeDayRowsShown: Int = 2

/// One section of the Today strip: its rows (a run another run delegated is no row of its own, item 1074), the
/// first of them capped and the rest behind "Show N more".
struct HomeDaySection: Identifiable, Equatable {
    let key: String
    let rows: [ActivityRow]
    var id: String { key }
    var capped: [ActivityRow] { Array(rows.prefix(homeDayRowsShown)) }
    var hidden: Int { max(0, rows.count - homeDayRowsShown) }
}

/// The strip's sections that have rows, in the web's order: what waits, works, is due and ended today.
func homeDaySections(_ view: ActivityView) -> [HomeDaySection] {
    [("waiting", view.waiting), ("working", view.working), ("due", view.due), ("recent", view.recent)]
        .compactMap { key, all in
            let rows: [ActivityRow] = all.filter { $0.parentRunId == nil }
            return rows.isEmpty ? nil : HomeDaySection(key: key, rows: rows)
        }
}

/// One line of now from the activity, over the composer: what works, waits, ended and is due; a quiet day says so.
func homeDayNowLine(_ view: ActivityView) -> String {
    var parts: [String] = []
    if !view.working.isEmpty {
        parts.append(String(localized: "\(view.working.count) working", comment: "New chat's day: how many tasks work now"))
    }
    if !view.waiting.isEmpty {
        parts.append(String(localized: "\(view.waiting.count) waiting for you", comment: "New chat's day: how many things wait for the owner"))
    }
    if !view.recent.isEmpty {
        parts.append(String(localized: "\(view.recent.count) ended today", comment: "New chat's day: how many tasks ended today"))
    }
    if !view.due.isEmpty {
        parts.append(String(localized: "\(view.due.count) due today", comment: "New chat's day: how many things are due today"))
    }
    return parts.isEmpty
        ? String(localized: "A quiet day so far", comment: "New chat's day: nothing works, waits, ended or is due today")
        : parts.joined(separator: " · ")
}

/// The day's one read, made only while the day shows: with the switch off (or the greeting's gate shut) `read`
/// is never called, so no activity (and, in slice 2, no away) is read and nothing is marked.
@MainActor
func loadHomeDay(shown: Bool, read: () async -> ActivityView?) async -> ActivityView? {
    guard shown else { return nil }
    return await read()
}

/// The Today strip under the composer: each section capped, its rest behind "Show N more", a row opening its
/// run's chat as Activity's rows do.
struct HomeDayStrip: View {
    let activity: ActivityView
    let open: (ActivityRow) -> Void
    @Environment(\.locale) private var locale: Locale
    @State private var expanded: Set<String> = []

    var body: some View {
        VStack(alignment: .leading, spacing: Space.groupedGutter) {
            ForEach(homeDaySections(activity)) { section in
                GroupedSection(header: title(section.key), footer: nil) {
                    ForEach(expanded.contains(section.key) ? section.rows : section.capped) { row in
                        ActivityItem(
                            symbol: activitySymbol(row), title: row.title, line: activityLine(row, now: .now, locale: locale),
                            tone: row.status == "failed" ? .failure : section.key == "waiting" ? .warn : .neutral,
                            opens: runOpened(by: row) != nil
                        ) { open(row) }
                    }
                    if section.hidden > 0, !expanded.contains(section.key) {
                        Button(String(localized: "Show \(section.hidden) more", comment: "Away card: shows the rest of its lists")) {
                            expanded.insert(section.key)
                        }
                        .buttonStyle(SecondaryButtonStyle())
                        .padding(.horizontal, Space.groupedGutter).padding(.vertical, Space.s)
                    }
                }
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("homeDay.strip")
    }

    private func title(_ key: String) -> String {
        switch key {
        case "waiting": String(localized: "Needs you", comment: "Chat list section: chats that wait for the owner")
        case "working": String(localized: "Working", comment: "Chat list section: chats with a run at work")
        case "due": String(localized: "Later today", comment: "Activity: the schedules due before the day ends")
        default: String(localized: "Earlier today", comment: "Activity: the runs that ended today")
        }
    }
}
