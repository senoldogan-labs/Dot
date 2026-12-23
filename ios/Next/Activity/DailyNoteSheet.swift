import DotEngine
import SwiftUI

/// The two notes Dot writes the owner by itself each day.
enum DailyNote: Identifiable {
    case brief(BriefView)
    case checkin(CheckinView)

    var id: String {
        switch self {
        case .brief: "brief"
        case .checkin: "checkin"
        }
    }

    var time: String {
        switch self {
        case .brief(let view): view.time
        case .checkin(let view): view.time
        }
    }

    var days: String {
        switch self {
        case .brief(let view): view.days
        case .checkin(let view): view.days
        }
    }

    var zone: String {
        switch self {
        case .brief(let view): view.zone
        case .checkin(let view): view.zone
        }
    }

    var custom: Bool {
        switch self {
        case .brief(let view): view.custom
        case .checkin(let view): view.custom
        }
    }

    /// The owner's own lines, which the brief alone has.
    var lines: [String]? {
        switch self {
        case .brief(let view): view.lines
        case .checkin: nil
        }
    }

    var title: String {
        switch self {
        case .brief: String(localized: "Morning brief", comment: "Activity: the brief Dot writes each morning")
        case .checkin: String(localized: "Evening check-in", comment: "Activity: what Dot writes at the end of the day")
        }
    }
}

/// When the morning brief or the evening check-in is written, and what the brief also tells about (item 3857; the web's
/// two cards). Whether it is on stays the row's switch.
struct DailyNoteSheet: View {
    let note: DailyNote
    let saved: (DailyNote) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var time: Date
    @State private var days: String
    @State private var lines: String
    @State private var saving: Bool = false
    @State private var askingClose: Bool = false
    @State private var problem: SettingsFailure?

    init(note: DailyNote, saved: @escaping (DailyNote) -> Void) {
        self.note = note
        self.saved = saved
        _time = State(initialValue: clockDate(note.time))
        _days = State(initialValue: note.days)
        _lines = State(initialValue: (note.lines ?? []).joined(separator: "\n"))
    }

    private var changed: Bool { clockText(time) != note.time || days != note.days || ownLines(lines) != (note.lines ?? []) }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.groupedGutter) {
                if let problem { FailureBanner(failure: problem, retry: nil) }
                GroupedSection(header: nil, footer: whenFooter) {
                    DatePicker(String(localized: "Time of day", comment: "New schedule: the clock time it runs at"), selection: $time, displayedComponents: [.hourAndMinute])
                        .environment(\.timeZone, .gmt)
                        .textRole(.body).padding(.horizontal, Space.groupedGutter).frame(minHeight: Metric.row)
                        .accessibilityIdentifier("dailyNote.time")
                    MenuPickerRow(
                        title: String(localized: "Days", comment: "Morning brief and evening check-in: on which days it is written"),
                        choices: [
                            MenuChoice(value: "every", title: String(localized: "Every day", comment: "New schedule: repeats every day")),
                            MenuChoice(value: "weekdays", title: String(localized: "Weekdays", comment: "New schedule: repeats Monday to Friday")),
                        ],
                        selection: $days)
                        .accessibilityIdentifier("dailyNote.days")
                }
                if note.lines != nil {
                    GroupedSection(
                        header: String(localized: "Also tell me about", comment: "Morning brief: the owner's own lines"),
                        footer: String(localized: "One thing a line. Dot adds what it knows of itself, your calendar and your mail.", comment: "Morning brief: what the owner's own lines are")
                    ) {
                        TextField(
                            String(localized: "The roof repair, anything from the visa office", comment: "Morning brief: an example of the owner's own lines"), text: $lines, axis: .vertical
                        )
                        .lineLimit(3...12).textRole(.body).padding(Space.groupedGutter)
                        .accessibilityLabel(String(localized: "Also tell me about", comment: "Morning brief: the owner's own lines"))
                        .accessibilityIdentifier("dailyNote.lines")
                    }
                }
            }
            .padding(Space.gutter)
            .readableColumn()
            .disabled(saving)
        }
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                if saving {
                    ProgressView().accessibilityLabel(String(localized: "Saving…", comment: "A sheet's change is on its way to the Mac"))
                } else {
                    Button { Task { await save() } } label: {
                        AppLabel(String(localized: "Save", comment: "Edit sheet toolbar: keeps the edits"), systemImage: "checkmark", textStyle: .body)
                    }
                    .disabled(!changed)
                    .accessibilityIdentifier("dailyNote.save")
                }
            }
        }
        .fullSheet(title: note.title, busy: saving) { if changed { askingClose = true } else { dismiss() } }
        .interactiveDismissDisabled(saving || changed)
        .confirmationDialog(String(localized: "Discard your changes?", comment: "Edit sheet: cancel with unsaved changes"), isPresented: $askingClose, titleVisibility: .visible) {
            Button(String(localized: "Discard", comment: "Edit sheet: throws the changes away"), role: .destructive) { dismiss() }
        }
    }

    private var whenFooter: String {
        note.custom
            ? String(localized: "It is written at times this page cannot show, and stays so unless you change the time or the days.", comment: "Morning brief and evening check-in: its schedule was changed to times the page has no form for")
            : String(localized: "In your Mac's time zone, \(note.zone).", comment: "Morning brief and evening check-in: the zone its time is read in")
    }

    private func save() async {
        saving = true
        problem = nil
        defer { saving = false }
        let (time, days, lines): (String, String, [String]) = (clockText(time), days, ownLines(lines))
        let outcome: Result<DailyNote, SettingsFailureBox> = await model.write { api throws(DaemonRequestError) in
            switch note {
            case .brief: .brief(try await api.retimeBrief(time: time, days: days, lines: lines))
            case .checkin: .checkin(try await api.retimeCheckin(time: time, days: days))
            }
        }
        switch outcome {
        case .success(let fresh):
            saved(fresh)
            dismiss()
        case .failure(let box): problem = box.failure
        }
    }
}

/// `HH:MM` as the moment of the first day a time picker in GMT shows it at; midnight for words of another form (pure).
func clockDate(_ time: String) -> Date {
    let parts: [Int] = time.split(separator: ":").compactMap { Int($0) }
    guard parts.count == 2 else { return Date(timeIntervalSince1970: 0) }
    return Date(timeIntervalSince1970: TimeInterval(parts[0] * 3600 + parts[1] * 60))
}

/// The `HH:MM` of a moment a time picker in GMT gave (pure).
func clockText(_ date: Date) -> String {
    let minutes: Int = Int(date.timeIntervalSince1970 / 60) % 1440
    return String(format: "%02d:%02d", minutes / 60, minutes % 60)
}

/// The owner's lines as the Mac keeps them: each one trimmed, empty ones dropped (pure).
func ownLines(_ words: String) -> [String] {
    words.split(whereSeparator: \.isNewline).map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
}
