import DotEngine
import SwiftUI

/// How many scheduled tasks stand on Tasks before "Show N more".
let tasksSchedulesShown: Int = 5

/// The scheduled tasks as Tasks lists them (pure, item 3626): the next to start first, those with no time to come after
/// them and the paused last. A one-time task that ran has nothing left to do: it stays on the page of all.
func schedulesOnTasks(_ all: [ScheduleView]) -> [ScheduleView] {
    func order(_ schedule: ScheduleView) -> (Int, Double, String) {
        let record: ScheduleRecord = schedule.record
        guard record.enabled else { return (2, 0, record.name) }
        return record.nextRunAt.map { (0, $0, record.name) } ?? (1, 0, record.name)
    }
    return all.filter { $0.ranOnce != true }.sorted { order($0) < order($1) }
}

/// The scheduled tasks on Tasks (item 3626): each with its next start, or that it failed, and its switch. A tap opens its edit
/// sheet; the last row opens the page of all, where one is made, run now, deleted or looked back on.
struct TasksSchedules: View {
    @Binding var all: Loadable<[ScheduleView]>
    @Environment(AppModel.self) private var model: AppModel
    @State private var showsAll: Bool = false
    @State private var editing: ScheduleView?
    @State private var switching: Set<String> = []
    @State private var problem: SettingsFailure?

    var body: some View {
        let schedules: [ScheduleView] = schedulesOnTasks(all.value ?? [])
        let shown: [ScheduleView] = showsAll ? schedules : Array(schedules.prefix(tasksSchedulesShown))
        VStack(alignment: .leading, spacing: Space.s) {
            if let problem {
                FailureBanner(failure: problem, retry: nil).environment(\.openDiagnosis, { model.open(place: .settings([.mac])) })
            }
            GroupedSection(header: String(localized: "Scheduled tasks", comment: "Settings row"), footer: nil) {
                ForEach(shown) { schedule in row(schedule) }
                if schedules.count > shown.count {
                    Button(String(localized: "Show \(schedules.count - shown.count) more", comment: "Tasks: shows the rest of a section")) { showsAll = true }
                        .buttonStyle(SecondaryButtonStyle())
                        .padding(.horizontal, Space.groupedGutter).padding(.vertical, Space.s)
                        .accessibilityIdentifier("home.tasks.more.schedules")
                }
                Button { model.open(place: .settings([.schedules])) } label: {
                    ListRow(
                        systemImage: "clock", title: String(localized: "Manage scheduled tasks", comment: "Tasks: opens the page of all scheduled tasks"),
                        description: nil, accessory: .chevron)
                }
                .buttonStyle(RowPressStyle())
                .accessibilityIdentifier("home.tasks.schedules.manage")
            }
        }
        .sheet(item: $editing) { schedule in
            ScheduleEditSheet(schedule: schedule, results: nil) { edit in
                switch await model.write({ api throws(DaemonRequestError) in try await api.editSchedule(schedule.id, edit: edit) }) {
                case .success(let saved):
                    replace(saved)
                    return nil
                case .failure(let box): return scheduleEditFailure(box.failure)
                }
            }
        }
    }

    private func row(_ schedule: ScheduleView) -> some View {
        HStack(spacing: Space.s) {
            Button { editing = schedule } label: { ScheduleWords(schedule: schedule, line: scheduleTasksLine) }
                .buttonStyle(.plain)
                .accessibilityHint(String(localized: "Opens the edit", comment: "VoiceOver: a schedule's name opens its edit sheet"))
            // The ink switch draws its label, so the label is empty and VoiceOver hears the name.
            Toggle(isOn: Binding(get: { schedule.record.enabled }, set: { on in Task { await setEnabled(schedule, on) } })) { EmptyView() }
                .toggleStyle(InkSwitchStyle())
                .fixedSize()
                .accessibilityLabel(String(localized: "\(schedule.record.name) on", comment: "VoiceOver: a schedule's switch; the argument is its name"))
                .disabled(switching.contains(schedule.id))
        }
        .padding(.horizontal, Space.groupedGutter).padding(.vertical, Space.s)
        .frame(minHeight: Metric.rowWithDescription)
        .accessibilityElement(children: .contain).accessibilityIdentifier("home.tasks.schedule.\(schedule.id)")
    }

    private func replace(_ saved: ScheduleView) {
        all = .loaded((all.value ?? []).map { $0.id == saved.id ? saved : $0 })
    }

    private func setEnabled(_ schedule: ScheduleView, _ enabled: Bool) async {
        switching.insert(schedule.id)
        switch await model.write({ api throws(DaemonRequestError) in try await api.setSchedule(schedule.id, enabled: enabled) }) {
        case .success(let saved):
            replace(saved)
            problem = nil
        case .failure(let box): problem = box.failure
        }
        switching.remove(schedule.id)
    }
}

/// A schedule's name over the line its page says of it: Tasks one thing, the page of all everything.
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
