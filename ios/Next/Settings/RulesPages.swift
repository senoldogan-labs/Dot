import DotEngine
import SwiftUI

// MARK: Rules (items 1759, 1772)

/// What asks in an approval mode, in one line (the web's `approvals.*Hint`, shortened).
func approvalSummary(_ mode: String) -> String {
    switch mode {
    case "supervised": String(localized: "You approve every change: files, commands, clicks, messages.", comment: "Rules: what asks in supervised mode")
    case "ask": String(localized: "Edits and everyday work go ahead; Dot asks you about the rest.", comment: "Rules: what asks in ask mode")
    case "auto": String(localized: "A second AI answers for you; you are asked only what it is unsure about.", comment: "Rules: what asks in auto mode")
    case "yolo": String(localized: "Dot asks only before a payment. A task you started by voice also waits for your tap before it sends, posts, puts live or deletes.", comment: "Rules: what asks in yolo mode")
    default: mode
    }
}

/// What the Rules page reads: the daemon's approval mode, free mode, the two safety switches (item 2205) and whether
/// tasks register scopes (item 2219); a part an older daemon does not answer is `nil` and left out.
struct RulesPicture: Sendable {
    let approvals: String
    let free: FreeModeView?
    let sandbox: SandboxView?
    let judge: JudgeView?
    let scopes: RunsAddScopesView?

    func with(free: FreeModeView) -> RulesPicture { RulesPicture(approvals: approvals, free: free, sandbox: sandbox, judge: judge, scopes: scopes) }
    func with(sandbox: SandboxView) -> RulesPicture { RulesPicture(approvals: approvals, free: free, sandbox: sandbox, judge: judge, scopes: scopes) }
    func with(judge: JudgeView) -> RulesPicture { RulesPicture(approvals: approvals, free: free, sandbox: sandbox, judge: judge, scopes: scopes) }
    func with(scopes: RunsAddScopesView) -> RulesPicture { RulesPicture(approvals: approvals, free: free, sandbox: sandbox, judge: judge, scopes: scopes) }
}

/// Settings › Agents › Rules: the approval mode Dot's tasks start in, with what asks in it, free mode, the safety
/// switches of the Mac's Settings › Rules and Settings › AI services (item 2205), and the owner's rules. The sandbox is
/// switched on here and off on the Mac alone: the daemon refuses a phone's off (item 678), so a lost phone cannot loosen
/// what guards the Mac. The extra checker switches both ways here (the owner's decision, item 3191), and switching it
/// off asks once, in plain words, what stops happening (item 3195).
struct RulesPage: View {
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: Loadable<RulesPicture> = .loading
    @State private var problem: SettingsFailure?
    @State private var confirmingFree: Bool = false
    @State private var confirmingJudgeOff: Bool = false
    @State private var busy: Bool = false
    /// Which read is the newest asked for (item 3995): a pull's read is never cancelled, so an older answer landing
    /// after a newer one's must not write over it.
    @State private var reads = PageReads()

    var body: some View {
        SettingsScroll(title: String(localized: "Rules", comment: "Settings row: what Dot may do without asking")) {
            if let problem { FailureBanner(failure: problem, retry: nil) }
            LoadedPage(state: state, retry: { Task { await load() } }) { picture in
                let free: Bool = picture.free?.free ?? false
                GroupedSection(
                    header: String(localized: "Approval mode", comment: "Rules: the mode tasks start in"),
                    footer: free ? String(localized: "Free mode is on: no task asks you anything but a payment. A task you started by voice still waits for your tap before it sends, posts, puts live or deletes.", comment: "Rules: free mode holds") : approvalSummary(picture.approvals)
                ) {
                    ListRow(systemImage: nil, title: String(localized: "Tasks start in", comment: "Rules: the default approval mode"), description: nil, accessory: .detail(approvalWords(picture.approvals)))
                }
                if let mode = picture.free {
                    GroupedSection(
                        header: nil,
                        footer: String(
                            localized: "On, no task asks you anything but a payment, in any chat and any mode. A task you started by voice still waits for your tap before it sends, posts, puts live or deletes. Switching it on here asks Face ID and tells your Mac.",
                            comment: "Rules: what free mode is")
                    ) {
                        // On asks first (item 2126): the sheet says what it means and asks Face ID; off is one tap.
                        ToggleRow(
                            systemImage: nil, title: String(localized: "Free mode: Dot asks you only before a payment", comment: "Rules: free mode's switch"), description: nil,
                            isOn: Binding(get: { mode.free }, set: { on in if on { confirmingFree = true } else { Task { await switchFreeOff() } } }), footnote: nil)
                    }
                }
                safety(picture)
                if let scopes = picture.scopes {
                    GroupedSection(
                        header: nil,
                        footer: String(
                            localized: "On, a task you ask to test a bug bounty program reads its scope page and adds the hosts it lists; the chat shows them, with Remove. Off, it gives you a Terminal command with Dot's full Python path instead, to add them yourself.",
                            comment: "Rules: what the scope switch does (item 2219)")
                    ) {
                        // The owner's own switch: one tap both ways, from the next task on.
                        ToggleRow(
                            systemImage: nil, title: String(localized: "Tasks register bug bounty scopes", comment: "Rules: the switch that lets tasks add a program's scope"), description: nil,
                            isOn: Binding(get: { scopes.on }, set: { on in Task { await switchScopes(on) } }), footnote: nil)
                    }
                }
            }
            SavedRulesSection()
        }
        .task { await load() }
        .pullsToRefresh { await load() }
        .confirmationDialog(
            String(localized: "Switch the extra checker off?", comment: "Rules: asks before the extra checker goes off"),
            isPresented: $confirmingJudgeOff, titleVisibility: .visible
        ) {
            Button(String(localized: "Switch off", comment: "Rules: switches the extra checker off"), role: .destructive) {
                Task { await switchJudgeOff() }
            }
        } message: {
            Text(String(
                localized: "Dot stops getting a second look at the clicks and steps no rule knows, and at what a task in goal mode claims. Steps the checker would have asked about may go ahead without asking you.",
                comment: "Rules: what stops happening when the extra checker goes off"))
        }
        .sheet(isPresented: $confirmingFree) {
            FreeModeSheet() { free in
                problem = nil
                show(free)
            }
        }
    }

    /// The sandbox of Dot's commands and the extra checker: the sandbox goes on here and off on the Mac (its switch
    /// stands greyed while on); the checker switches both ways here and needs the Google key before it can go on.
    @ViewBuilder private func safety(_ picture: RulesPicture) -> some View {
        if picture.sandbox != nil || picture.judge != nil {
            GroupedSection(
                header: String(localized: "Safety", comment: "Rules section: the sandbox of Dot's commands and the extra checker"),
                footer: String(
                    localized: "The safe box works from the next command on, but not in “Ask only to pay” mode. So that a lost phone cannot loosen it, it is switched off only on your Mac, in config.toml ([shell] sandbox).",
                    comment: "Rules: the safe box goes off only on the Mac, the extra checker both ways here")
            ) {
                if let sandbox = picture.sandbox {
                    ToggleRow(
                        systemImage: "shippingbox", title: String(localized: "Keep Dot's commands in a safe box", comment: "Rules: the switch of the macOS sandbox of Dot's commands"),
                        description: String(localized: "Limits what Dot's commands can reach.", comment: "Rules: what the command sandbox does"),
                        isOn: Binding(get: { sandbox.sandbox }, set: { on in if on { Task { await switchSandboxOn() } } }), footnote: nil
                    )
                    .disabled(busy || sandbox.sandbox)
                    .accessibilityIdentifier("rules.sandbox")
                }
                if let judge = picture.judge {
                    ToggleRow(
                        systemImage: "checkmark.shield", title: String(localized: "Extra checker", comment: "Rules: the switch of the typed judge (Gemini)"),
                        description: judge.keySet || judge.on
                            ? String(localized: "Gemini checks the clicks and steps no rule knows.", comment: "Rules: what the extra checker does")
                            : String(localized: "Needs the Google key first: Settings › AI services.", comment: "Rules: the extra checker cannot be switched on without its key"),
                        // On is one tap; off asks once what stops happening before it is sent.
                        isOn: Binding(get: { judge.on }, set: { on in if on { Task { await switchJudgeOn() } } else { confirmingJudgeOff = true } }), footnote: nil
                    )
                    .disabled(busy || (!judge.on && !judge.keySet))
                    .accessibilityIdentifier("rules.judge")
                }
            }
        }
    }

    private func load() async {
        let mine: Int = reads.begin()
        let status: Loadable<StatusView> = await model.read { api throws(DaemonRequestError) in try await api.fullStatus() }
        guard case .loaded(let current) = status else {
            if case .failed(let failure) = status, reads.accepts(mine) { state = .failed(failure) }
            return
        }
        async let free: Loadable<FreeModeView> = model.read { api throws(DaemonRequestError) in try await api.freeMode() }
        async let sandbox: Loadable<SandboxView> = model.read { api throws(DaemonRequestError) in try await api.sandbox() }
        async let judge: Loadable<JudgeView> = model.read { api throws(DaemonRequestError) in try await api.judge() }
        async let scopes: Loadable<RunsAddScopesView> = model.read { api throws(DaemonRequestError) in try await api.runsAddScopes() }
        let parts: (Loadable<FreeModeView>, Loadable<SandboxView>, Loadable<JudgeView>, Loadable<RunsAddScopesView>) = (
            await free, await sandbox, await judge, await scopes)
        guard reads.accepts(mine) else { return }
        // A part an older daemon lacks is left out; any other failure of one is said above the page.
        problem = [failureToSay(parts.0), failureToSay(parts.1), failureToSay(parts.2), failureToSay(parts.3)].compactMap { $0 }.first
        state = .loaded(RulesPicture(approvals: current.approvals, free: parts.0.value, sandbox: parts.1.value, judge: parts.2.value, scopes: parts.3.value))
    }

    /// The failure of one part's read worth saying: none for a part an older daemon lacks (or a Mac the page already
    /// says is unreachable).
    private func failureToSay<Value: Sendable>(_ read: Loadable<Value>) -> SettingsFailure? {
        switch read {
        case .failed(.daemonTooOld), .failed(.unreachable), .loaded, .loading: nil
        case .failed(let failure): failure
        }
    }

    private func switchScopes(_ on: Bool) async {
        let result = await model.write({ api throws(DaemonRequestError) in try await api.switchRunsAddScopes(on) })
        _ = reads.begin()
        switch result {
        case .success(let scopes):
            problem = nil
            if let picture = state.value { state = .loaded(picture.with(scopes: scopes)) }
        case .failure(let box): problem = box.failure
        }
    }

    private func switchFreeOff() async {
        switch await model.write({ api throws(DaemonRequestError) in try await api.switchFreeModeOff() }) {
        case .success(let free):
            problem = nil
            show(free)
        case .failure(let box): problem = box.failure
        }
    }

    private func switchSandboxOn() async {
        busy = true
        let result = await model.write({ api throws(DaemonRequestError) in try await api.switchSandboxOn() })
        _ = reads.begin()
        switch result {
        case .success(let sandbox):
            problem = nil
            if let picture = state.value { state = .loaded(picture.with(sandbox: sandbox)) }
        case .failure(let box): problem = box.failure
        }
        busy = false
    }

    private func switchJudgeOn() async {
        busy = true
        let result = await model.write({ api throws(DaemonRequestError) in try await api.switchJudgeOn() })
        _ = reads.begin()
        switch result {
        case .success(let judge):
            problem = nil
            if let picture = state.value { state = .loaded(picture.with(judge: judge)) }
        case .failure(let box): problem = box.failure
        }
        busy = false
    }

    private func switchJudgeOff() async {
        busy = true
        let result = await model.write({ api throws(DaemonRequestError) in try await api.switchJudgeOff() })
        _ = reads.begin()
        switch result {
        case .success(let judge):
            problem = nil
            if let picture = state.value { state = .loaded(picture.with(judge: judge)) }
        case .failure(let box): problem = box.failure
        }
        busy = false
    }

    private func show(_ free: FreeModeView) {
        _ = reads.begin()
        if let picture = state.value { state = .loaded(picture.with(free: free)) }
    }
}
