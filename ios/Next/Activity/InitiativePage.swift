import DotEngine
import SwiftUI

/// Dot's own initiative (item 715, the web's `initiativecard.js`): the switch, the mode its tasks start in, and the
/// list of what Dot means to do on its own while the Mac is idle: a thing to do can be taken off, one let go put back,
/// one being done or done opens its chat, and the owner adds one at the foot.
struct InitiativePage: View {
    let actions: ActivityActions
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<InitiativeView> = .loading
    @State private var reads = PageReads()
    @State private var problem: SettingsFailure?
    @State private var busy: Bool = false
    @State private var newThing: String = ""
    @FocusState private var typing: Bool

    /// The fewest characters a thing of the list has (the daemon's `TodoRequest`).
    private let fewestCharacters: Int = 3
    private let mostCharacters: Int = 200

    var body: some View {
        SettingsScroll(title: String(localized: "On its own", comment: "Activity: Dot's own initiative while the Mac is idle")) {
            if let problem { FailureBanner(failure: problem, retry: nil) }
            LoadedPage(state: state, retry: { Task { await load() } }) { view in
                GroupedSection(header: nil, footer: lead(view)) {
                    ToggleRow(
                        systemImage: "wand.and.stars", title: String(localized: "Work on its own while the Mac is idle", comment: "Own initiative: the switch"),
                        description: initiativeLine(view), isOn: Binding(get: { view.enabled }, set: { on in Task { await setEnabled(view, on) } }), footnote: nil
                    )
                    .disabled(busy)
                }
                if view.enabled && !view.idleReadable {
                    Notice(
                        tone: .warn,
                        message: String(
                            localized: "macOS isn't reporting how long the Mac has been idle, so Dot won't start work on its own. Dot's logs have more details.",
                            comment: "Own initiative: the Mac's idle time cannot be read"),
                        dismiss: nil)
                }
                list(view)
                addSection
            }
        }
        .task { await load() }
        .pullsToRefresh { await load() }
    }

    private func lead(_ view: InitiativeView) -> String {
        var parts: [String] = [
            String(
                localized: "While the Mac is idle, Dot does on its own what is on this list, each in a chat of its own; with nothing on it, it looks for work that helps you now and then.",
                comment: "Own initiative: what the switch does"),
            initiativeModeWords(view.approvals),
        ]
        if view.peakHoursUtc.count == 2 {
            parts.append(
                String(
                    localized: "On weekdays it starts nothing from \(localHour(view.peakHoursUtc[0])) to \(localHour(view.peakHoursUtc[1])), the provider's dearer hours, but a thing marked [URGENT].",
                    comment: "Own initiative: the weekday hours its tasks wait in, in the phone's time"))
        }
        return parts.joined(separator: " ")
    }

    /// An hour of the day in UTC as this phone's clock shows it today.
    private func localHour(_ utcHour: Int) -> String {
        var calendar: Calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC") ?? .current
        let moment: Date = calendar.date(bySettingHour: utcHour, minute: 0, second: 0, of: .now) ?? .now
        return moment.formatted(.dateTime.hour().minute())
    }

    @ViewBuilder private func list(_ view: InitiativeView) -> some View {
        GroupedSection(header: String(localized: "Its list", comment: "Own initiative: the list of what Dot means to do"), footer: nil) {
            if view.todos.isEmpty {
                ListRow(systemImage: nil, title: String(localized: "Nothing on the list yet.", comment: "Own initiative: the list is empty"), description: nil, accessory: .none)
            }
            ForEach(view.todos) { todo in
                HStack(spacing: 0) {
                    ActivityItem(
                        symbol: todoStateWords(todo.status).symbol, title: todo.title, line: todoLine(todo), tone: .neutral, opens: todo.runId != nil
                    ) {
                        if let run = todo.runId { actions.openRun(run, nil) }
                    }
                    if todo.status == "open" {
                        Button(String(localized: "Remove", comment: "Own initiative: takes a thing off the list")) { Task { await change(todo, drop: true) } }
                            .buttonStyle(.borderless).foregroundStyle(Tone.text).textRole(.footnote).fontWeight(.medium)
                            .frame(minWidth: Metric.hit, minHeight: Metric.hit).padding(.trailing, Space.groupedGutter)
                            .disabled(busy)
                            .accessibilityLabel(String(localized: "Take \(todo.title) off the list", comment: "VoiceOver: removes a thing from Dot's list"))
                    } else if todo.status == "dropped" {
                        Button(String(localized: "Again", comment: "Own initiative: puts a thing that was let go back on the list")) { Task { await change(todo, drop: false) } }
                            .buttonStyle(.borderless).foregroundStyle(Tone.text).textRole(.footnote).fontWeight(.medium)
                            .frame(minWidth: Metric.hit, minHeight: Metric.hit).padding(.trailing, Space.groupedGutter)
                            .disabled(busy)
                            .accessibilityLabel(String(localized: "Put \(todo.title) back on the list", comment: "VoiceOver: puts a thing back on Dot's list"))
                    }
                }
            }
        }
    }

    private var addSection: some View {
        GroupedSection(
            header: String(localized: "Add to the list", comment: "Own initiative: the field of a new thing"),
            footer: String(
                localized: "What Dot finds in a mail or a page while at it is handled as untrusted: what would reach others asks you first.",
                comment: "Own initiative: how content others wrote is handled")
        ) {
            HStack(spacing: Space.s) {
                TextField(String(localized: "Something Dot can do for you on its own", comment: "Own initiative: the placeholder of a new thing"), text: $newThing, axis: .vertical)
                    .lineLimit(1...3).textRole(.body).focused($typing).submitLabel(.done)
                    .onChange(of: newThing) { _, text in if text.count > mostCharacters { newThing = String(text.prefix(mostCharacters)) } }
                Button(String(localized: "Add", comment: "Own initiative: adds a thing to the list")) { Task { await add() } }
                    .buttonStyle(SecondaryButtonStyle())
                    .disabled(busy || newThing.trimmingCharacters(in: .whitespacesAndNewlines).count < fewestCharacters)
            }
            .padding(.leading, Space.groupedGutter).padding(.trailing, Space.s).padding(.vertical, Space.s)
        }
    }

    private func load() async {
        guard let fresh: Loadable<InitiativeView> = await $reads.newest({
            await model.read { api throws(DaemonRequestError) in try await api.initiative() }
        }) else { return }
        state = state.keeping(fresh)
        problem = fresh.failure.flatMap { state.value == nil ? nil : $0 }
    }

    /// Sends a change whose answer is the list as it stands, and shows it.
    private func apply(_ said: String, _ call: (DaemonAPI) async throws(DaemonRequestError) -> InitiativeView) async -> Bool {
        busy = true
        defer { busy = false }
        let result: Result<InitiativeView, SettingsFailureBox> = await model.write(call)
        // The change's answer is the newest word on the list: a read asked before it must not land over it.
        _ = reads.begin()
        switch result {
        case .success(let view):
            state = .loaded(view)
            problem = nil
            actions.say(said, "checkmark")
            return true
        case .failure(let box):
            problem = box.failure
            return false
        }
    }

    private func setEnabled(_ view: InitiativeView, _ on: Bool) async {
        _ = await apply(
            on
                ? String(localized: "Dot works on its own while the Mac is idle.", comment: "Own initiative: switched on")
                : String(localized: "Dot no longer works on its own.", comment: "Own initiative: switched off")
        ) { api throws(DaemonRequestError) in try await api.setInitiative(enabled: on) }
    }

    private func change(_ todo: InitiativeTodo, drop: Bool) async {
        if drop {
            _ = await apply(String(localized: "Taken off the list.", comment: "Own initiative: a thing was removed")) { api throws(DaemonRequestError) in
                try await api.dropTodo(todo.id)
            }
        } else {
            _ = await apply(String(localized: "Back on the list.", comment: "Own initiative: a thing was put back")) { api throws(DaemonRequestError) in
                try await api.todoAgain(todo.id)
            }
        }
    }

    private func add() async {
        let title: String = newThing.trimmingCharacters(in: .whitespacesAndNewlines)
        guard title.count >= fewestCharacters else { return }
        if await apply(String(localized: "On Dot's list.", comment: "Own initiative: a thing was added"), { api throws(DaemonRequestError) in try await api.addTodo(title: title) }) {
            newThing = ""
            typing = false
        }
    }
}

/// Keep the list and write receipts in order without comparing opaque choice digests.
struct WatcherPageReads {
    private var reads = PageReads()
    private var writing: Set<String?> = []  // nil is a new watcher's form.

    func busy(_ id: String) -> Bool { writing.contains(id) }

    mutating func beginRead() -> Int? {
        guard writing.isEmpty else { return nil }
        return reads.begin()
    }

    func accepts(_ read: Int) -> Bool { writing.isEmpty && reads.accepts(read) }

    mutating func beginWrite(_ id: String?) -> Bool {
        guard writing.insert(id).inserted else { return false }
        _ = reads.begin()
        return true
    }

    /// The last receipt, success or failure, must be followed by a fresh read of the list.
    mutating func finishWrite(_ id: String?) -> Bool {
        _ = reads.begin()
        writing.remove(id)
        return writing.isEmpty
    }
}

/// The watchers (item 571, the web's `watcherspanel.js`): what Dot keeps an eye on for the owner (new mail, an event
/// about to start, GitHub notifications), how each one's looks go, and its switch. One is added, changed (item 3443,
/// `WatcherFormSheet`) and deleted after a confirmation here; its name opens the form, as a schedule's does, and its
/// menu edits or deletes it.
struct WatchersPage: View {
    let actions: ActivityActions
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.locale) private var locale: Locale
    @State private var state: Loadable<[WatcherView]> = .loading
    @State private var reads = WatcherPageReads()
    @State private var problem: SettingsFailure?
    @State private var creating: Bool = false
    @State private var editing: WatcherView?
    @State private var deleting: WatcherView?

    var body: some View {
        SettingsScroll(title: String(localized: "Watchers", comment: "Activity: what Dot keeps an eye on for the owner")) {
            if let problem { FailureBanner(failure: problem, retry: nil) }
            LoadedPage(state: state, retry: { Task { await load() } }) { watchers in
                if watchers.isEmpty {
                    EmptyState(
                        title: String(localized: "No watchers", comment: "Watchers: none"), systemImage: "eye",
                        detail: String(localized: "Dot tells you when a mail, an event or a GitHub notification you care about comes.", comment: "Watchers: what one does"),
                        actionTitle: String(localized: "New watcher", comment: "Title of the new watcher sheet"), action: { creating = true }).fillsScrollPage()
                } else {
                    GroupedSection(
                        header: nil,
                        footer: String(localized: "Dot tells you when a mail, an event or a GitHub notification you care about comes.", comment: "Watchers: what one does")) {
                        ForEach(watchers) { watcher in row(watcher) }
                    }
                }
            }
        }
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button(String(localized: "New watcher", comment: "Title of the new watcher sheet"), systemImage: "plus") { creating = true }
                    .accessibilityIdentifier("watchers.new")
            }
        }
        .confirmationDialog(
            String(localized: "Delete this watcher?", comment: "Watchers: confirm a delete"), isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }),
            titleVisibility: .visible, presenting: deleting
        ) { watcher in
            Button(String(localized: "Delete", comment: "Schedule menu: delete"), role: .destructive) { Task { await delete(watcher) } }
        } message: { watcher in
            Text(String(localized: "“\(watcher.name)” will not look again.", comment: "Watchers: what a delete does; the argument is its name"))
        }
        .sheet(isPresented: $creating) {
            WatcherFormSheet(watcher: nil) { request in
                guard reads.beginWrite(nil) else { return watcherBusyFailure() }
                let result = await model.write { api throws(DaemonRequestError) in try await api.createWatcher(request) }
                let refresh = reads.finishWrite(nil)
                switch result {
                case .success(let made):
                    // If the list was not loaded, wait for a fresh read rather than show just the created watcher.
                    if let all = state.value { state = .loaded(all + [made]) }
                    problem = nil
                    actions.say(made.enabled ? String(localized: "\(made.name) is on.", comment: "Watchers: one was switched on") : String(localized: "\(made.name) is off.", comment: "Watchers: one was switched off"), "eye")
                    if refresh { Task { await load(keepingProblem: true) } }
                    return nil
                case .failure(let box):
                    if refresh { Task { await load(keepingProblem: true) } }
                    return box.failure
                }
            }
        }
        .sheet(item: $editing) { watcher in
            WatcherFormSheet(watcher: watcher) { request in
                guard let revision = watcher.revision else { return .daemonTooOld }
                guard reads.beginWrite(watcher.id) else { return watcherBusyFailure() }
                let result = await model.write { api throws(DaemonRequestError) in
                    try await api.changeWatcher(watcher.id, revision: revision, choices: request)
                }
                let refresh = reads.finishWrite(watcher.id)
                switch result {
                case .success(let saved):
                    replace(saved)
                    problem = nil
                    actions.say(saved.enabled ? String(localized: "\(saved.name) is on.", comment: "Watchers: one was switched on") : String(localized: "\(saved.name) is off.", comment: "Watchers: one was switched off"), "eye")
                    if refresh { Task { await load(keepingProblem: true) } }
                    return nil
                case .failure(let box):
                    let failure = watcherEditFailure(box.failure)
                    if refresh {
                        if failure != box.failure { await load(keepingProblem: true) }
                        else { Task { await load(keepingProblem: true) } }
                    }
                    return failure
                }
            }
        }
        .task { await load() }
        .pullsToRefresh { await load() }
    }

    private func row(_ watcher: WatcherView) -> some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            HStack(spacing: Space.s) {
                Button { editing = watcher } label: {
                    HStack(spacing: Space.s) {
                        Symbol(name: watcherKindWords(watcher.kind).symbol, context: .row).foregroundStyle(Tone.text).frame(minWidth: Metric.iconSlot)
                        VStack(alignment: .leading, spacing: Space.xxs) {
                            Text(watcher.name).textRole(.body).foregroundStyle(watcher.enabled ? Tone.text : Tone.secondary).multilineTextAlignment(.leading)
                            Text(watcherLine(watcher, now: .now, locale: locale)).textRole(.footnote)
                                .foregroundStyle(Tone.secondary).multilineTextAlignment(.leading)
                        }
                        Spacer(minLength: 0)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityHint(String(localized: "Opens the edit", comment: "VoiceOver: a schedule's name opens its edit sheet"))
                .accessibilityIdentifier("watchers.row")
                .disabled(reads.busy(watcher.id))
                // The ink switch draws its label, so the label is empty and VoiceOver hears the name.
                Toggle(isOn: Binding(get: { watcher.enabled }, set: { on in Task { await setEnabled(watcher, on) } })) { EmptyView() }
                    .toggleStyle(InkSwitchStyle())
                    .fixedSize()
                    .accessibilityLabel(String(localized: "\(watcher.name) on", comment: "VoiceOver: a schedule's switch; the argument is its name"))
                    .disabled(reads.busy(watcher.id))
                Menu {
                    Button(String(localized: "Edit", comment: "Schedule menu: edit"), systemImage: "pencil") { editing = watcher }
                    Button(String(localized: "Delete", comment: "Schedule menu: delete"), systemImage: "trash", role: .destructive) { deleting = watcher }
                        .accessibilityIdentifier("watchers.delete")
                } label: {
                    Image(systemName: "ellipsis").font(.body.weight(.medium)).foregroundStyle(Tone.text).frame(width: Metric.hit, height: Metric.hit)
                }
                .accessibilityLabel(String(localized: "Actions", comment: "VoiceOver: a row's menu of actions"))
                .accessibilityIdentifier("watchers.actions")
                .disabled(reads.busy(watcher.id))
            }
            .padding(.leading, Space.groupedGutter).padding(.trailing, Space.xs).padding(.top, Space.s)
            .frame(minHeight: Metric.rowWithDescription)
            if !watcher.words.isEmpty {
                Text(watcher.words).textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(3)
                    .padding(.leading, Space.groupedGutter + Metric.iconSlot + Space.s).padding(.trailing, Space.groupedGutter)
            }
            if let error = watcher.error {
                Notice(
                    tone: .failure,
                    message: watcher.lookedAt == nil
                        ? String(localized: "It has not looked yet: \(error)", comment: "Watcher: why its first look failed")
                        : String(localized: "Its last look failed: \(error)", comment: "Watcher: why its last look failed"),
                    dismiss: nil
                )
                .padding(.horizontal, Space.groupedGutter)
            }
        }
        .padding(.bottom, Space.xs)
    }

    private func load() async { await load(keepingProblem: false) }

    private func load(keepingProblem: Bool) async {
        guard let mine = reads.beginRead() else { return }
        let fresh: Loadable<[WatcherView]> = await model.read { api throws(DaemonRequestError) in try await api.watchers() }
        guard reads.accepts(mine) else { return }
        state = state.keeping(fresh)
        // An automatic read after a failed switch/delete must not hide that write's error.
        if !keepingProblem || problem == nil {
            problem = fresh.failure.flatMap { state.value == nil ? nil : $0 }
        }
    }

    private func replace(_ saved: WatcherView) {
        if var all = state.value, let index = all.firstIndex(where: { $0.id == saved.id }) {
            all[index] = saved
            state = .loaded(all)
        }
    }

    private func delete(_ watcher: WatcherView) async {
        guard reads.beginWrite(watcher.id) else { return }
        let result: Result<WatcherView, SettingsFailureBox> = await model.write { api throws(DaemonRequestError) in try await api.deleteWatcher(watcher.id) }
        let refresh = reads.finishWrite(watcher.id)
        switch result {
        case .success:
            state = .loaded((state.value ?? []).filter { $0.id != watcher.id })
            problem = nil
        case .failure(let box): problem = box.failure
        }
        if refresh { Task { await load(keepingProblem: true) } }
    }

    private func setEnabled(_ watcher: WatcherView, _ on: Bool) async {
        guard watcher.revision != nil else {
            problem = .daemonTooOld
            return
        }
        guard reads.beginWrite(watcher.id) else { return }
        let result: Result<WatcherView, SettingsFailureBox> = await model.write { api throws(DaemonRequestError) in
            try await api.setWatcherEnabled(watcher.id, enabled: on)
        }
        let refresh = reads.finishWrite(watcher.id)
        switch result {
        case .success(let saved):
            replace(saved)
            problem = nil
            actions.say(
                saved.enabled
                    ? String(localized: "\(saved.name) is on.", comment: "Watchers: one was switched on")
                    : String(localized: "\(saved.name) is off.", comment: "Watchers: one was switched off"), "eye")
        case .failure(let box): problem = box.failure
        }
        if refresh { Task { await load(keepingProblem: true) } }
    }
}

/// A conflicting edit remains a failed save, with its draft intact, while the list behind it is refreshed.
func watcherEditFailure(_ failure: SettingsFailure) -> SettingsFailure {
    guard failure == .other("this watcher changed; refresh the list and reopen the form") else { return failure }
    return .other(String(localized: "the watcher changed. Close this form, refresh the list and reopen it.", comment: "Watcher edit: conflict; follows “That did not work: ”"))
}

private func watcherBusyFailure() -> SettingsFailure {
    .other(String(localized: "a watcher change is already in progress. Try again.", comment: "Watcher edit: another save is pending; follows “That did not work: ”"))
}
