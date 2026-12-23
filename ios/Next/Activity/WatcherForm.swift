import DotEngine
import SwiftUI

/// What a watcher's form still needs before Add or Save can work (item 3696), first the top of the form.
enum WatcherLack: Equatable {
    case name, unreadAccounts, account, gitHub, check, words, goal

    var sentence: String {
        switch self {
        case .name: String(localized: "Give it a name first.", comment: "Watcher form: why Add does not work yet")
        case .unreadAccounts: String(localized: "The accounts on your Mac could not be read yet.", comment: "Watcher form: why Add does not work yet")
        case .account: String(localized: "Connect an account first.", comment: "Watcher form: why Add does not work yet")
        case .gitHub: String(localized: "Connect GitHub first.", comment: "Watcher form: why Add does not work yet")
        case .check: String(localized: "Name your check file first.", comment: "Watcher form: why Add does not work yet")
        case .words: String(localized: "Say what you want to hear of first.", comment: "Watcher form: why Add does not work yet")
        case .goal: String(localized: "Say what the task should do first.", comment: "Watcher form: why Add does not work yet")
        }
    }
}

/// The first thing the daemon's `checked` would refuse in `request`, or `nil` when it can be sent (pure).
func watcherLack(_ request: WatcherRequest, options: WatcherOptions?) -> WatcherLack? {
    if request.name.isEmpty { return .name }
    switch request.kind {
    case "mail", "calendar":
        if request.account.isEmpty { return options == nil ? .unreadAccounts : .account }
        if request.kind == "mail" && request.words.isEmpty { return .words }
    case "github":
        if options?.github == false { return .gitHub }
    case "check":
        if request.check.isEmpty { return .check }
    default: break
    }
    return request.action == "run" && request.goal.isEmpty ? .goal : nil
}

/// A watcher made or changed on the phone (item 3443): every field `WatcherRequest` takes has one control here (name,
/// kind, account, words, check file, minutes, tell-or-run with its goal, switch). The choices the Mac offers come from
/// `GET /api/watchers/options`; a field its kind does not use is sent empty, as the daemon's `checked` keeps it.
struct WatcherFormSheet: View {
    /// The watcher being changed; `nil` makes a new one.
    let watcher: WatcherView?
    let save: (WatcherRequest) async -> SettingsFailure?
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var name: String
    @State private var kind: String
    @State private var enabled: Bool
    @State private var account: String
    @State private var words: String
    @State private var minutes: Int
    @State private var action: String
    @State private var goal: String
    @State private var check: String
    @State private var opened: WatcherRequest
    @State private var options: WatcherOptions?
    @State private var saving: Bool = false
    @State private var problem: SettingsFailure?
    /// The choices of the Mac could not be read; apart from `problem`, since it is the read that is tried again.
    @State private var optionsProblem: SettingsFailure?
    @State private var readingOptions: Bool = false
    /// Connect apps lies over the form, so what was typed is still there when it closes.
    @State private var connecting: Bool = false
    @State private var discardAsked: Bool = false
    /// The owner moved the minutes stepper: the options loading late must not overwrite that choice, even back at 5.
    @State private var minutesTouched: Bool = false

    init(watcher: WatcherView?, save: @escaping (WatcherRequest) async -> SettingsFailure?) {
        self.watcher = watcher
        self.save = save
        let first: WatcherRequest =
            watcher?.request(enabled: watcher?.enabled ?? true)
            ?? WatcherRequest(name: "", kind: "mail", enabled: true, account: "", words: "", minutes: 5, action: "tell", goal: "", check: "")
        _name = State(initialValue: first.name)
        _kind = State(initialValue: first.kind)
        _enabled = State(initialValue: first.enabled)
        _account = State(initialValue: first.account)
        _words = State(initialValue: first.words)
        _minutes = State(initialValue: first.minutes)
        _action = State(initialValue: first.action)
        _goal = State(initialValue: first.goal)
        _check = State(initialValue: first.check)
        _opened = State(initialValue: first)
    }

    var body: some View {
        NavigationStack {
            SettingsScroll(
                title: watcher == nil
                    ? String(localized: "New watcher", comment: "Title of the new watcher sheet")
                    : String(localized: "Watcher", comment: "Standing orders: the kind of a watcher")
            ) {
                if let problem { FailureBanner(failure: problem, macPlace: activityMacPlace, retry: nil) }
                if let optionsProblem {
                    FailureBanner(failure: optionsProblem, macPlace: activityMacPlace) { Task { await loadOptions() } }
                        .disabled(readingOptions)
                }
                GroupedSection(header: String(localized: "Name", comment: "Schedule edit: the name"), footer: nil) {
                    TextField(String(localized: "Name", comment: "Schedule edit: the name"), text: $name).textRole(.body)
                        .padding(Space.groupedGutter).accessibilityIdentifier("watcherForm.name")
                }
                watches
                GroupedSection(header: String(localized: "When", comment: "New schedule: when it runs"), footer: nil) {
                    Stepper(value: Binding(get: { minutes }, set: { minutes = $0; minutesTouched = true }), in: 1...1440) {
                        Text(kind == "calendar"
                            ? String(localized: "\(minutes) minutes before an event", comment: "Watcher: how long before an event a calendar watcher tells")
                            : String(localized: "Looks every \(minutes) minutes", comment: "Watcher: how often it looks")).textRole(.body)
                    }
                    .padding(.horizontal, Space.groupedGutter).frame(minHeight: Metric.row).accessibilityIdentifier("watcherForm.minutes")
                }
                GroupedSection(header: String(localized: "What it does", comment: "Plugin proposal: what it does"), footer: lack?.sentence) {
                    RadioRow(title: String(localized: "Tells you", comment: "Standing orders: it tells the owner"), description: nil, isSelected: action == "tell") { action = "tell" }
                    RadioRow(
                        title: String(localized: "Starts a task", comment: "Watcher: it starts a task of the owner's goal for what came in"),
                        description: nil, isSelected: action == "run") { action = "run" }
                    if action == "run" {
                        TextField(String(localized: "Read my mail and tell me what needs me", comment: "New schedule: the goal's placeholder"), text: $goal, axis: .vertical)
                            .lineLimit(3...10).textRole(.body).padding(Space.groupedGutter).accessibilityIdentifier("watcherForm.goal")
                    }
                    ToggleRow(systemImage: nil, title: String(localized: "On", comment: "A switch's on state"), description: nil, isOn: $enabled, footnote: nil)
                        .accessibilityIdentifier("watcherForm.enabled")
                }
            }
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(String(localized: "Cancel", comment: "Edit sheet toolbar: discards the edits"), systemImage: "xmark") {
                        if dirty { discardAsked = true } else { dismiss() }
                    }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(
                        watcher == nil ? String(localized: "Add", comment: "New schedule toolbar: makes it") : String(localized: "Save", comment: "Edit sheet toolbar: keeps the edits"),
                        systemImage: "checkmark") { Task { await commit() } }
                        .disabled(saving || lack != nil).accessibilityIdentifier("watcherForm.save")
                }
            }
            .confirmationDialog(String(localized: "Discard your changes?", comment: "Edit sheet: cancel with unsaved changes"), isPresented: $discardAsked, titleVisibility: .visible) {
                Button(String(localized: "Discard", comment: "Edit sheet: throws the changes away"), role: .destructive) { dismiss() }
            }
        }
        .presentationDetents([.large])
        .interactiveDismissDisabled(dirty || saving)
        .task { await loadOptions() }
        .sheet(isPresented: $connecting, onDismiss: { Task { await loadOptions() } }) { ConnectAppsSheet(opensDetail: kind == "github" ? "github" : nil) }
    }

    /// What it watches: the kind, then the one or two controls that kind needs.
    private var watches: some View {
        GroupedSection(header: String(localized: "Source", comment: "Change sheet: a Markdown file shown as it is written"), footer: watchesFooter) {
            Picker(String(localized: "Watcher", comment: "Standing orders: the kind of a watcher"), selection: $kind) {
                ForEach(["mail", "calendar", "github", "check"], id: \.self) { one in Text(watcherKindWords(one).word).tag(one) }
            }
            .pickerStyle(.menu).textRole(.body).tint(Tone.secondary).padding(.horizontal, Space.groupedGutter).frame(minHeight: Metric.row)
            .accessibilityIdentifier("watcherForm.kind")
            .onChange(of: kind) { _, new in
                if watcher == nil { minutes = options?.minutes[new] ?? minutes }
                // A kind that looks in an account opens on the first one signed in, so the picker never shows blank.
                if (new == "mail" || new == "calendar") && account.isEmpty { account = options?.accounts.first?.address ?? "" }
            }
            if kind == "mail" || kind == "calendar" {
                Picker(String(localized: "Account", comment: "Watcher form: the account it looks in"), selection: $account) {
                    ForEach(accountChoices, id: \.self) { address in Text(address).tag(address) }
                }
                .pickerStyle(.menu).textRole(.body).tint(Tone.secondary).padding(.horizontal, Space.groupedGutter).frame(minHeight: Metric.row)
                .accessibilityIdentifier("watcherForm.account")
            }
            if kind == "check" {
                TextField(String(localized: "Your check", comment: "Watcher kind: a check file of the owner's, run without a model"), text: $check)
                    .textRole(.body).padding(Space.groupedGutter).accessibilityIdentifier("watcherForm.check")
                    .autocorrectionDisabled().textInputAutocapitalization(.never)
            }
            if watchesFooter != nil {
                SectionActionRow(title: String(localized: "Connect apps", comment: "Home: opens the sheet that connects apps"), systemImage: "square.grid.2x2", destructive: false) { connecting = true }
                    .accessibilityIdentifier("watcherForm.connect")
            }
            TextField(String(localized: "What you want to hear of", comment: "Watcher form: the owner's words for what it tells of"), text: $words, axis: .vertical)
                .lineLimit(2...6).textRole(.body).padding(Space.groupedGutter).accessibilityIdentifier("watcherForm.words")
        }
    }

    /// The accounts it may look in: signed in on the Mac, plus its own when that one is not, so opening never loses it.
    private var accountChoices: [String] {
        let known: [String] = options?.accounts.map(\.address) ?? []
        return account.isEmpty || known.contains(account) ? known : known + [account]
    }

    /// What its kind still needs from the Mac, said here instead of failing on save.
    private var watchesFooter: String? {
        if options == nil { return nil }
        if (kind == "mail" || kind == "calendar") && accountChoices.isEmpty {
            return String(localized: "No account is signed in on your Mac.", comment: "Watcher form: a mail or calendar watcher needs an account")
        }
        if kind == "github" && options?.github == false {
            return String(localized: "GitHub is not connected on your Mac.", comment: "Watcher form: a GitHub watcher needs the connection")
        }
        return nil
    }

    private var trimmedName: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var trimmedWords: String { words.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var trimmedGoal: String { goal.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var trimmedCheck: String { check.trimmingCharacters(in: .whitespacesAndNewlines) }

    /// The whole of its choices, as the daemon takes them: a field its kind or action does not use goes empty.
    private var request: WatcherRequest {
        WatcherRequest(
            name: trimmedName, kind: kind, enabled: enabled,
            account: kind == "mail" || kind == "calendar" ? account : "",
            words: trimmedWords, minutes: minutes, action: action,
            goal: action == "run" ? trimmedGoal : "", check: kind == "check" ? trimmedCheck : "")
    }

    /// What keeps Add from working, said under the form instead of failing on the Mac.
    private var lack: WatcherLack? { watcherLack(request, options: options) }

    private var dirty: Bool { request != opened }

    private func loadOptions() async {
        guard !readingOptions else { return }
        readingOptions = true
        defer { readingOptions = false }
        let read: Loadable<WatcherOptions> = await model.read { api throws(DaemonRequestError) in try await api.watcherOptions() }
        optionsProblem = read.failure
        // A read that fails after Connect apps keeps the choices already here.
        guard let options = read.value else { return }
        self.options = options
        guard watcher == nil else {
            // A watcher turned to mail or calendar before any account was signed in takes the first one now.
            if (kind == "mail" || kind == "calendar") && account.isEmpty { account = options.accounts.first?.address ?? "" }
            return
        }
        // A new watcher opens on the Mac's defaults for its kind and its first account; that opening is not a change,
        // so only these two fields move into the baseline, never what the owner typed while the options loaded.
        let baseAccount: String = opened.account.isEmpty ? options.accounts.first?.address ?? "" : opened.account
        let baseMinutes: Int = options.minutes[opened.kind] ?? opened.minutes
        if account == opened.account { account = baseAccount }
        if minutes == opened.minutes && !minutesTouched { minutes = options.minutes[kind] ?? minutes }
        opened = WatcherRequest(
            name: opened.name, kind: opened.kind, enabled: opened.enabled, account: baseAccount, words: opened.words, minutes: baseMinutes,
            action: opened.action, goal: opened.goal, check: opened.check)
    }

    private func commit() async {
        saving = true
        problem = await save(request)
        saving = false
        if problem == nil { dismiss() }
    }
}
