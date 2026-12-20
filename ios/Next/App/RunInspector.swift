import DotEngine
import DotLook
import SwiftUI

private struct InspectorReadKey: Equatable {
    let run: String
    let latest: Bool
    let parts: Set<InspectorPart>
}

private struct InspectorReads {
    var key: InspectorReadKey?
    var actions: RunActions?
    var changes: RunChanges?
    var recap: Loadable<RecapView> = .loading
    var costs: Loadable<RunCosts> = .loading
    var terminals: [TerminalView] = []
}

private struct InspectorUndo {
    let run: String
    let file: FileChange
}

/// The run inspector, "This chat" (plan §4.1, the owner's shots `dotnext-inspector-problem.png` and of 2026-11-26): plain
/// sections on the sheet's own ground (no card, a hairline between rows, a small header close above them), one text style
/// for every label (body, ink) and every value (body, secondary, tabular), rows of the 44 pt floor and no taller. What it
/// holds, each on the web's own route (§26):
/// - the run: state, started, took, approval mode; the model as the owner reads it (its name and
///   level on one row, "Opus 5.5 · Medium", its provider on a row of its own);
/// - the recap (`/runs/{id}/recap`) with Write a new one;
/// - the cost (`/runs/{id}/stats`): its header the one figure the web's Cost card gives, the dollars estimated from the
///   models' prices (item 1856; the tokens from a Mac that gives no estimate), then time, where it went, tokens in (with
///   the cached share) and out, steps, against the cap and what like tasks spend;
/// - the helpers, each the app's one helper row (`HelperRowView`), opening its own chat (the plan is the pill's Plan n/m and its sheet, not a section here: the
///   owner's word of 2026-11-27, item 1996);
/// - the changes, each file opening on its change read by its format (`ChangeSheet`; an image or a PDF in the file
///   preview) and, for a file as the runs left it, Undo (asked first);
/// - the commands that run in the background with Stop (`DELETE /threads/{id}/terminals/{sid}`);
/// - Mac at a glance (`/system/stats`, item 2834): the Mac's processor load, memory and disk, read every five seconds
///   only while the section is open and the app is in front (`MacStatsSection.swift`).
///
/// Every section starts folded, its header a row led by its glyph as Settings' rows are (the model's by its provider's
/// mark), with its count or its one fact (item 2017: the owner's shot of
/// 2026-11-27, a sheet that was all Changes); a tap opens it. What is open is kept while the sheet is up (a helper's
/// chat opened from it and closed again finds it as it was) and forgotten when it closes, as iOS's own disclosure rows
/// in a sheet are.
struct RunInspector: View {
    let thread: String
    let close: () -> Void
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.locale) private var locale: Locale
    @State private var reads = InspectorReads()
    @State private var readID = 0
    @State private var picked: RunRecord?
    @State private var choosingRun = false
    @State private var shownChange: ShownChange?
    @State private var shownFile: OpenedFile?
    @State private var opened: Set<InspectorPart> = []
    @State private var undoing: InspectorUndo?
    @State private var undone: [String: Set<String>] = [:]
    @State private var stopped: Set<String> = []
    @State private var writingRecap: Bool = false
    @AppStorage(PrefKey.showSteps) private var showStepsEverywhere: Bool = true
    @State private var failure: String?
    /// The helper whose chat the sheet shows, from This chat › Helpers.
    @State private var openedHelper: String?
    /// The viewer's order of the sections and which of them show (item 2174), as JSON (`SectionChoice`); "" for none.
    @AppStorage(PrefKey.chatSections) private var keptSections: String = ""
    @State private var customizing: Bool = false

    private var view: ThreadView? { model.chat(thread)?.view }
    private var history: [RunRecord] { inspectorRunHistory(thread: thread, chat: model.chat(thread)) }
    private var selection: RunRecord? { inspectorSelectedRun(in: history, picked: picked?.threadId == thread ? picked : nil) }
    private var run: RunRecord? { selection.flatMap { selected in history.first { $0.id == selected.id } } }
    private var isLatest: Bool { run?.id != nil && run?.id == history.first?.id }
    private var visibleReads: InspectorReads { reads.key == loadKey ? reads : InspectorReads() }
    private var macPlace: String { String(localized: "the chat on the web", comment: "Where on the Mac a chat's action is done") }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                if let failure { Notice(tone: .failure, message: failure, dismiss: { self.failure = nil }).padding(.vertical, Space.xs) }
                if run == nil, selection != nil {
                    Notice(tone: .warn, message: String(localized: "This task is no longer in the loaded history.", comment: "Inspector: the selected run is not in the chat’s currently loaded records"), dismiss: { picked = nil })
                } else if run == nil {
                    EmptyState(
                        title: String(localized: "Nothing ran yet", comment: "Inspector: the chat has no run"), systemImage: "list.bullet.rectangle",
                        detail: String(localized: "What a task did and what it cost shows here once one started.", comment: "Inspector empty state detail"), actionTitle: nil, action: {})
                }
                // The sections in the viewer's order, those it hid left out (item 2174).
                ForEach(shownParts, id: \.self) { part in section(part) }
            }
            .padding(.horizontal, Space.gutter)
            .padding(.bottom, Space.m)
            .readableColumn()
        }
        .textArea(.details)
        .refreshable { await load() }
        // A section brought back is read as it comes; one hidden reads nothing.
        .task(id: loadKey) { await load() }
        .onChange(of: run?.id) { undoing = nil; failure = nil }
        .onChange(of: isLatest) { if !isLatest { undoing = nil } }
        .sheet(isPresented: $choosingRun) {
            InspectorRunHistorySheet(thread: thread, picked: selection, choose: { picked = $0; choosingRun = false }, close: { choosingRun = false })
        }
        .navigationDestination(item: $openedHelper) { helperThread in
            ChatScreen(thread: helperThread, initialPanel: nil, editsFirstQueued: false, find: nil)
        }
        .sheet(item: $shownChange) { shown in ChangeSheet(file: shown.file, close: { shownChange = nil }) }
        .sheet(item: $shownFile) { shown in FilePreviewSheet(path: shown.path, close: { shownFile = nil }) }
        .confirmationDialog(
            String(localized: "Undo the change to this file?", comment: "Inspector: confirmation of a file's undo"),
            isPresented: Binding(get: { undoing != nil }, set: { if !$0 { undoing = nil } }), titleVisibility: .visible, presenting: undoing
        ) { request in
            Button(String(localized: "Undo the change", comment: "Inspector: takes a file back to before the runs changed it"), role: .destructive) { undo(request) }
        } message: { request in
            Text(
                request.file.created
                    ? String(localized: "The task made this file; undo deletes it.", comment: "Inspector: what the undo of a created file does")
                    : String(localized: "The file goes back to how it was before the task changed it.", comment: "Inspector: what the undo of a changed file does"))
        }
        .toolbar {
            ToolbarItemGroup(placement: .primaryAction) {
                if let selection, inspectorOffersRunPicker(history, selection: selection) {
                    Button(inspectorHistoryTitle, systemImage: "clock.arrow.circlepath") { choosingRun = true }
                        .accessibilityValue(inspectorRunLabel(selection, locale: locale))
                        .accessibilityIdentifier("inspector.runPicker")
                }
                Button { customizing = true } label: { AppLabel(InspectorPart.listTitle, systemImage: "slider.horizontal.3", textStyle: .body) }
                    .accessibilityIdentifier("inspector.customize")
            }
        }
        .sheet(isPresented: $customizing) {
            InspectorSectionsSheet(choices: choices, change: { keptSections = encodeChoices(withLeftOut($0, all: allChoices)) }, close: { customizing = false })
        }
        .inspectorSheet(title: String(localized: "This chat", comment: "Title of the run inspector"), close: close)
    }

    // MARK: Sections

    private var allChoices: [SectionChoice] { arrangeSections(InspectorPart.defaults, saved: parseChoices(keptSections)) }
    /// The sections in the viewer's order; off, developer mode (item 3020) leaves out the model, the cost, the helpers and
    /// Mac at a glance, from the sheet and from its list of sections alike, and a change of the list keeps their choice.
    private var choices: [SectionChoice] {
        allChoices.filter { model.developerMode || !(InspectorPart(rawValue: $0.id)?.developerOnly ?? false) }
    }
    private var shownParts: [InspectorPart] { choices.filter(\.shown).compactMap { InspectorPart(rawValue: $0.id) } }
    /// A reorder alone reads nothing again. When a selection becomes historical, drop chat-wide actions and reads.
    private var loadKey: InspectorReadKey? { run.map { InspectorReadKey(run: $0.id, latest: isLatest, parts: Set(shownParts)) } }

    @ViewBuilder private func section(_ part: InspectorPart) -> some View {
        switch part {
        case .messages: messagesSection
        case .run: if let run { runSection(run) }
        case .model: if let run { modelSection(run) }
        case .recap: if let run { recapSection(run) }
        case .cost: if run != nil { costSection }
        case .helpers: helpersSection
        case .changes: if run != nil && (isLatest || visibleReads.changes != nil) { changesSection }
        case .background: if isLatest { backgroundSection }
        case .macStats: macStatsSection
        }
    }

    private var messagesSection: some View {
        FoldSection(
            icon: .symbol("bubble.left.and.bubble.right"),
            header: InspectorPart.messages.title, badge: showsSteps ? onWord : offWord, footer: nil,
            open: isOpen(.messages)
        ) {
            ToggleRow(
                systemImage: "list.bullet.indent", title: String(localized: "Show steps", comment: "Settings switch: a chat shows its runs' tool calls and thoughts (item 1915)"),
                description: String(localized: "For this chat; Settings › Chat sets it for every chat.", comment: "This chat sheet: the Show steps switch is this chat's own (item 1915)"),
                isOn: Binding(get: { showsSteps }, set: { model.stepsOverrides[thread] = $0 }), footnote: nil)
            .accessibilityIdentifier("inspector.showSteps")
        }
    }

    private func runSection(_ run: RunRecord) -> some View {
        FoldSection(icon: .symbol("play.circle"), header: InspectorPart.run.title, badge: inspectorRunOutcome(run), footer: nil, open: isOpen(.run)) {
            FactRow(title: String(localized: "State", comment: "Inspector row: the run's status"), value: inspectorRunOutcome(run))
                .accessibilityIdentifier("inspector.taskState.\(run.id)")
            FactRow(
                title: String(localized: "Started", comment: "Inspector row: when the run started"),
                value: Date(timeIntervalSince1970: run.createdAt).formatted(date: .abbreviated, time: .shortened))
            FactRow(
                title: String(localized: "Took", comment: "Inspector row: how long the run worked"),
                value: durationWords(Int((run.finishedAt ?? Date().timeIntervalSince1970) - run.createdAt), locale: locale))
            if let approvals = run.approvals {
                FactRow(title: String(localized: "Approval mode", comment: "Inspector row: the run's approval mode"), value: approvalWords(approvals))
            }
            // The model the run worked on, which the chat's own choice below may not be (item 2071); developer mode's
            // (item 3020).
            if model.developerMode {
                FactRow(title: String(localized: "Model used", comment: "Inspector row: the model recorded on the selected run"), value: model.modelLabel(run.model))
            }
            // What the goal check made of the run's end: its words are this sheet's, never the answer's (item 2130).
            if let note = goalCheckNote(run.result) {
                NoteRow(title: String(localized: "Did Dot reach the goal?", comment: "Inspector row: what the goal check made of the run's end (item 2130)"), note: note)
            }
        }
    }

    private func modelSection(_ run: RunRecord) -> some View {
        // The chat's choices as the composer's chip and its settings read them; the run's own when none are kept.
        let choices: ChatChoices? = isLatest && view?.newest?.run.id == run.id ? view?.newest?.choices : nil
        let ref: String = choices.flatMap { effectiveModel($0, defaultRef: model.chatDefaults?.model) } ?? run.model
        let parts: ModelParts = modelParts(ref)
        let label: String = model.models.flatMap(\.models).first { $0.ref == ref }?.label ?? parts.model
        let effort: String? = choices.map(\.effort) ?? run.effort
        return FoldSection(icon: .provider(parts.provider ?? ""), header: isLatest ? InspectorPart.model.title : String(localized: "Model for this task", comment: "Inspector history section: the model recorded on this earlier run"), badge: label, footer: nil, open: isOpen(.model)) {
            // "DeepSeek V4.1 Flash · Max", and who serves it on a row of its own.
            FactRow(
                title: String(localized: "Model", comment: "Inspector row: the model and reasoning level of this chat"),
                value: [label, effort.flatMap { $0.isEmpty ? nil : effortTitle($0) }].compactMap { $0 }.joined(separator: " · "))
            if let provider = parts.provider {
                FactRow(title: String(localized: "Service", comment: "Inspector row: who serves the model"), value: providerTitle(provider))
            }
            if let meter = contextMeter {
                FactRow(title: String(localized: "Chat space used", comment: "Inspector row: how full the model's context is"), value: meter.formatted(.percent.precision(.fractionLength(0))))
            }
        }
    }

    @ViewBuilder private func recapSection(_ run: RunRecord) -> some View {
        if case .loaded(let read) = visibleReads.recap, read.enabled {
            FoldSection(icon: .symbol("text.alignleft"), header: InspectorPart.recap.title, badge: nil, footer: recapFooter(read), open: isOpen(.recap)) {
                if let written = read.recap {
                    Text(written.text).textRole(.body).foregroundStyle(Tone.text).textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.vertical, Space.s)
                } else {
                    Text(String(localized: "No recap yet.", comment: "Inspector: the run has no recap"))
                        .textRole(.body).foregroundStyle(Tone.secondary).rowInsets()
                }
                if isLatest {
                    RowButton(
                        title: read.recap == nil
                            ? String(localized: "Write a recap", comment: "Inspector: asks for a recap of the run now")
                            : String(localized: "Write a new recap", comment: "Inspector: asks for a fresh recap of the run"),
                        busy: writingRecap
                    ) { writeRecap(run) }
                    .accessibilityIdentifier("inspector.recap")
                }
            }
        }
    }

    private func recapFooter(_ read: RecapView) -> String? {
        guard let written = read.recap else { return nil }
        return String(
            localized: "Written \(Date(timeIntervalSince1970: written.writtenAt).formatted(.relative(presentation: .named))) after \(written.steps) steps",
            comment: "Inspector: when the recap was written; first argument a relative time, second the steps it covers")
    }

    @ViewBuilder private var costSection: some View {
        switch visibleReads.costs {
        case .loading:
            EmptyView()
        case .failed:
            EmptyView()
        case .loaded(let cost):
            FoldSection(
                icon: .symbol("chart.bar"),
                header: InspectorPart.cost.title, badge: costWords(runCostLine(cost)),
                footer: cost.cost == nil
                    ? nil
                    : String(localized: "An estimate from the models' public prices.", comment: "Inspector: the dollars of a run are an estimate (item 1856)"),
                open: isOpen(.cost)
            ) {
                FactRow(title: String(localized: "Time", comment: "Inspector cost row: the run's wall time"), value: durationWords(Int(cost.minutes * 60), locale: locale))
                if cost.stats.time.modelSeconds > 0 {
                    FactRow(title: String(localized: "Model", comment: "Inspector cost row: the seconds the model took"), value: durationWords(Int(cost.stats.time.modelSeconds), locale: locale))
                }
                if cost.toolSeconds > 0 {
                    FactRow(title: String(localized: "Actions", comment: "Inspector cost row: the seconds the tools took"), value: durationWords(Int(cost.toolSeconds), locale: locale))
                }
                if cost.waitedS >= 1 {
                    FactRow(title: String(localized: "Waited for you", comment: "Inspector cost row: the time spent waiting for the owner"), value: durationWords(Int(cost.waitedS), locale: locale))
                }
                FactRow(title: String(localized: "Steps", comment: "Inspector cost row: how many times Dot went back to the model"), value: cost.stats.steps.formatted(.number.locale(locale)))
                FactRow(title: String(localized: "Text in", comment: "Inspector cost row: what was sent to the model"), value: tokensIn(cost))
                FactRow(title: String(localized: "Text out", comment: "Inspector cost row: what the model wrote"), value: tokenWords(cost.stats.outputTokens, locale: locale))
            }
        }
    }

    @ViewBuilder private var helpersSection: some View {
        let id = run?.id
        let helpers: [HelperView] = isLatest ? view?.helpers ?? [] : view?.helpers.filter { id != nil && $0.parentRunId == id } ?? []
        if !helpers.isEmpty {
            FoldSection(
                icon: .symbol("person.2"),
                header: InspectorPart.helpers.title, badge: helpers.count.formatted(.number.locale(locale)), footer: nil,
                open: isOpen(.helpers)
            ) {
                // The one helper row of the app (owner 2026-11-28): as the stream's group draws it.
                ForEach(helpers, id: \.runId) { helper in
                    HelperRowView(
                        line: helperRowLine(helperRowFacts(helper, stopsAsked: []), agents: model.agents),
                        open: { openedHelper = helper.threadId }, stop: nil)
                }
            }
        }
    }

    @ViewBuilder private var changesSection: some View {
        let files: [FileChange] = visibleReads.changes?.files ?? []
        let id = run?.id
        FoldSection(
            icon: .symbol("doc.text"),
            header: isLatest ? InspectorPart.changes.title : String(localized: "Changes vs. current files", comment: "Inspector history: these diffs compare files tracked through this run with the files on the Mac now"), badge: files.count.formatted(.number.locale(locale)),
            footer: unrecoverableWords, open: isOpen(.changes)
        ) {
            if files.isEmpty {
                Text(String(localized: "No file changed yet.", comment: "Inspector: no changes")).textRole(.body).foregroundStyle(Tone.secondary).rowInsets()
            }
            ForEach(files, id: \.path) { file in
                HStack(spacing: Space.s) {
                    Button { if run?.id == id { show(file) } } label: {
                        HStack(spacing: Space.s) {
                            VStack(alignment: .leading, spacing: 2) {
                                Text((file.path as NSString).lastPathComponent).textRole(.body).foregroundStyle(Tone.text).lineLimit(1)
                                Text(fileLine(file)).textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(1).truncationMode(.head)
                            }
                            Spacer(minLength: Space.s)
                            Text(verbatim: "+\(file.added) −\(file.removed)").textRole(.body).foregroundStyle(Tone.secondary).tabularNumbers()
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityHint(String(localized: "Shows the change", comment: "VoiceOver hint of a changed file row"))
                    .accessibilityIdentifier("inspector.change")
                    if let id = run?.id, undone[id]?.contains(file.path) == true {
                        Text(String(localized: "Undone", comment: "Inspector: a file's change was taken back")).textRole(.body).foregroundStyle(Tone.secondary)
                    } else if let id = run?.id, canUndo(file) {
                        Button(String(localized: "Undo", comment: "Inspector: takes a file's change back")) { undoing = InspectorUndo(run: id, file: file) }
                            .textRole(.body).fontWeight(.medium).foregroundStyle(Tone.text)
                            .frame(minWidth: Metric.hit, minHeight: Metric.hit)
                            .accessibilityIdentifier("inspector.undo")
                    }
                }
                .rowInsets()
            }
        }
    }

    /// The Mac's load, memory and disk (item 2834): its rows read the daemon only while the section is open and shown.
    private var macStatsSection: some View {
        FoldSection(icon: .symbol("laptopcomputer"), header: InspectorPart.macStats.title, badge: nil, footer: nil, open: isOpen(.macStats)) {
            MacStatsRows()
        }
    }

    @ViewBuilder private var backgroundSection: some View {
        let commands: [TerminalView] = visibleReads.terminals.filter { $0.background && !$0.ended && !stopped.contains($0.id) }
        let others: [DotEngine.BackgroundWork] = (view?.background ?? []).filter { $0.kind != "command" }
        if !commands.isEmpty || !others.isEmpty {
            FoldSection(
                icon: .symbol("terminal"),
                header: InspectorPart.background.title,
                badge: (commands.count + others.count).formatted(.number.locale(locale)), footer: nil, open: isOpen(.background)
            ) {
                ForEach(commands) { command in
                    HStack(spacing: Space.s) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(command.command).dotRole(.code).foregroundStyle(Tone.text).lineLimit(1).truncationMode(.tail)
                            Text(sinceWords(command.startedAt)).textRole(.footnote).foregroundStyle(Tone.secondary)
                        }
                        Spacer(minLength: Space.s)
                        Button(String(localized: "Stop", comment: "Chat toolbar: stops the run at work")) { stop(command) }
                            .textRole(.body).fontWeight(.medium).foregroundStyle(Tone.failure)
                            .frame(minWidth: Metric.hit, minHeight: Metric.hit)
                            .accessibilityIdentifier("inspector.stopCommand")
                    }
                    .rowInsets()
                }
                ForEach(others, id: \.id) { work in
                    HStack(spacing: Space.s) {
                        Text(work.title).textRole(.body).foregroundStyle(Tone.text).lineLimit(1)
                        Spacer(minLength: Space.s)
                        Text(
                            work.kind == "loop"
                                ? String(localized: "Loop", comment: "Background work kind: a repeating message of the chat")
                                : String(localized: "Helper", comment: "Background work kind: a helper let go to the background")
                        )
                        .textRole(.body).foregroundStyle(Tone.secondary)
                    }
                    .rowInsets()
                }
            }
        }
    }

    // MARK: Reads and doings

    /// Publish one run's reads together, only if this is still the newest read for the same selection.
    private func load() async {
        guard let key = loadKey else { return }
        readID += 1
        let tick = readID
        async let acted: RunActions? = key.latest && key.parts.contains(.changes) ? model.actions(of: key.run) : nil
        async let changed: RunChanges? = key.parts.contains(.changes) ? model.changes(of: key.run) : nil
        async let recapped: Loadable<RecapView> = key.parts.contains(.recap) ? model.recap(of: key.run) : .loading
        async let costed: Loadable<RunCosts> = key.parts.contains(.cost) ? model.costs(of: key.run) : .loading
        async let sessions: Loadable<[TerminalView]> = key.latest && key.parts.contains(.background) ? model.terminals(of: thread) : .loading
        let next = await InspectorReads(key: key, actions: acted, changes: changed, recap: recapped, costs: costed, terminals: sessions.value ?? [])
        guard !Task.isCancelled, tick == readID, key == loadKey else { return }
        reads = next
    }

    private func writeRecap(_ run: RunRecord) {
        guard isLatest, self.run?.id == run.id, !writingRecap else { return }
        writingRecap = true
        Task {
            defer { writingRecap = false }
            guard isLatest, self.run?.id == run.id else { return }
            let outcome: Result<RecapView, SettingsFailureBox> = await model.writeRecap(of: run.id)
            guard self.run?.id == run.id else { return }
            switch outcome {
            case .success(let fresh):
                if reads.key == loadKey { readID += 1; reads.recap = .loaded(fresh) }
            case .failure(let box): failure = failureWords(box.failure, macPlace: macPlace)
            }
        }
    }

    private func undo(_ request: InspectorUndo) {
        Task {
            guard isLatest, run?.id == request.run, canUndo(request.file) else { return }
            switch await model.undo(run: request.run, path: request.file.path) {
            case .success:
                undone[request.run, default: []].insert(request.file.path)
                if run?.id == request.run { await load() }
            case .failure(let box):
                if run?.id == request.run { failure = failureWords(box.failure, macPlace: macPlace) }
            }
        }
    }

    private func stop(_ command: TerminalView) {
        guard isLatest, let id = run?.id else { return }
        stopped.insert(command.id)
        Task {
            guard isLatest, run?.id == id else { stopped.remove(command.id); return }
            if case .failure(let box) = await model.closeTerminal(thread: thread, session: command.id) {
                stopped.remove(command.id)
                if run?.id == id { failure = failureWords(box.failure, macPlace: macPlace) }
            }
        }
    }

    // MARK: Words

    /// Whether one tap takes the file back: the undo plan holds it as the runs left it (`ready`).
    private func canUndo(_ file: FileChange) -> Bool {
        isLatest && (visibleReads.actions?.edits.contains { $0.path == file.path && $0.state == "ready" } ?? false)
    }

    private var unrecoverableWords: String? {
        guard let actions = visibleReads.actions, actions.unrecoverable > 0 else { return nil }
        return String(localized: "\(actions.unrecoverable) steps no undo can take back", comment: "Inspector: steps that acted outside the undo journal; the argument is how many")
    }

    private func fileLine(_ file: FileChange) -> String {
        let folder: String = (file.path as NSString).deletingLastPathComponent
        if file.created { return String(localized: "New · \(folder)", comment: "Inspector: a file the task made; the argument is its folder") }
        if file.gone { return String(localized: "Deleted · \(folder)", comment: "Inspector: a file the task deleted; the argument is its folder") }
        return folder
    }

    /// The one figure of a run's cost, as the web's Cost card says it: "~$0.42", "~$0.42 + plan", "On a plan", "Cost
    /// unknown", or the tokens from a Mac that gives no estimate.
    private func costWords(_ line: RunCostLine) -> String {
        switch line {
        case .dollars(let usd, let plusPlan):
            plusPlan
                ? String(localized: "~\(dollarWords(usd)) + plan", comment: "Inspector: a run's estimated dollars, part of it on a subscription; the argument is the dollars")
                : "~" + dollarWords(usd)
        case .onPlan: String(localized: "On a plan", comment: "Inspector: the run ran on a subscription, no dollars")
        case .unknown: String(localized: "Cost unknown", comment: "Inspector: a model of the run has no known price")
        case .noPricesYet: String(localized: "Cost unknown (no prices yet)", comment: "Inspector: Dot has fetched no prices yet")
        case .tokens(let count): String(localized: "\(tokenWords(count, locale: locale)) word pieces", comment: "Inspector: a run's tokens in and out, from a Mac that gives no estimate")
        }
    }

    private func tokensIn(_ cost: RunCosts) -> String {
        let read: String = tokenWords(cost.stats.inputTokens, locale: locale)
        guard let share = cost.stats.time.cachedShare, share > 0 else { return read }
        return String(
            localized: "\(read) · \(share.formatted(.percent.precision(.fractionLength(0)).locale(locale))) reused",
            comment: "Inspector cost row: tokens in and the share the provider had cached; first argument the tokens, second the share")
    }

    private func sinceWords(_ startedAt: Double) -> String {
        String(
            localized: "Running for \(durationWords(Int(Date().timeIntervalSince1970 - startedAt), locale: locale))",
            comment: "Inspector: how long a background command has run; the argument is a duration")
    }

    /// The share of the context (the chat's newest run detail names it) the newest step read.
    private var contextMeter: Double? {
        guard isLatest, let run, view?.newest?.run.id == run.id, let events = model.chat(thread)?.runs[run.id]?.events else { return nil }
        guard let used = events.last(where: { $0.data["input_tokens"]?.int != nil })?.data["input_tokens"]?.int else { return nil }
        guard let window = view?.newest?.contextTokens, window > 0 else { return nil }
        return min(1, Double(used) / Double(window))
    }

    /// Opens a change: an image or a PDF as it is now in the file preview, anything else read by its format; so is a file
    /// that has no diff to read (a recording, a video, an archive) while it is still there (item 2781).
    private func show(_ file: FileChange) {
        guard isLatest else { shownChange = ShownChange(file: file); return }
        switch changeLayout(file) {
        case .media:
            shownFile = OpenedFile(path: file.path)
        case .note where !file.gone:
            shownFile = OpenedFile(path: file.path)
        default:
            shownChange = ShownChange(file: file)
        }
    }

    private var showsSteps: Bool { model.showsSteps(of: thread, everywhere: showStepsEverywhere) }
    private var onWord: String { String(localized: "On", comment: "This chat sheet: a folded section's switch is on") }
    private var offWord: String { String(localized: "Off", comment: "This chat sheet: a folded section's switch is off") }

    private func isOpen(_ part: InspectorPart) -> Binding<Bool> {
        Binding(
            get: { opened.contains(part) },
            set: { open in
                if open { opened.insert(part) } else { opened.remove(part) }
            })
    }
}

/// A fact of the inspector: the label in body ink at the leading edge, the value in body secondary at the trailing edge
/// (tabular), on one 44 pt row; at the accessibility sizes the value stands under the label.
/// A label over a few lines of words (the goal check's note): too long for a value at a row's end.
struct NoteRow: View {
    let title: String
    let note: String

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xxs) {
            Text(title).textRole(.body).foregroundStyle(Tone.text)
            Text(note).textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(6)
        }
        .frame(maxWidth: .infinity, minHeight: Metric.hit, alignment: .leading)
        .padding(.vertical, Space.xs)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("inspector.goalCheck")
    }
}

struct FactRow: View {
    let title: String
    let value: String
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize

    var body: some View {
        let layout: AnyLayout =
            dynamicTypeSize.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading, spacing: 2)) : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: Space.s))
        layout {
            Text(title).textRole(.body).foregroundStyle(Tone.text)
            if !dynamicTypeSize.isAccessibilitySize { Spacer(minLength: Space.s) }
            Text(value).textRole(.body).foregroundStyle(Tone.secondary).tabularNumbers().multilineTextAlignment(.trailing)
        }
        .rowInsets()
        .accessibilityElement(children: .combine)
    }
}

/// An action as a row of its own: the words in ink, a spinner while it works.
struct RowButton: View {
    let title: String
    let busy: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: Space.s) {
                Text(title).textRole(.body).fontWeight(.medium).foregroundStyle(Tone.text)
                Spacer(minLength: 0)
                if busy { ProgressView().controlSize(.small) }
            }
            .rowInsets()
            .contentShape(Rectangle())
        }
        .buttonStyle(RowPressStyle())
        .disabled(busy)
    }
}

extension View {
    /// A row of a plain section: the page's own side margin (the section adds none), 7 pt above and below, the 44 pt floor.
    func rowInsets() -> some View {
        padding(.vertical, Space.xs)
            .frame(maxWidth: .infinity, minHeight: Metric.hit, alignment: .leading)
    }
}

/// A section of the inspector: a small header in the quiet ink close above its rows, the rows on the sheet's ground with a
/// hairline between them, an optional footer in the faint ink. No card: the sheet's chrome is the only raised thing.
struct InspectorSection<Content: View>: View {
    let header: String?
    let footer: String?
    @ViewBuilder let content: () -> Content
    @Environment(\.displayScale) private var displayScale: CGFloat

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let header {
                Text(header).textRole(.footnote).fontWeight(.medium).foregroundStyle(Tone.secondary)
                    .frame(maxWidth: .infinity, minHeight: 32, alignment: .bottomLeading)
                    .padding(.bottom, Space.xxs)
                    .accessibilityAddTraits(.isHeader)
            }
            Group(subviews: content()) { subviews in
                ForEach(subviews) { subview in
                    subview
                    if subview.id != subviews.last?.id {
                        Rectangle().fill(Tone.separator).frame(height: 1 / displayScale)
                    }
                }
            }
            if let footer {
                Text(footer).textRole(.footnote).foregroundStyle(Tone.tertiary).padding(.top, Space.xs)
            }
        }
    }
}

/// A section of "This chat", for which of them are open.
/// The sections of This chat, in the order a viewer who chose nothing sees them; each viewer may hide or move them
/// (item 2174, the phone's side of the web panel's item 2173).
enum InspectorPart: String, CaseIterable, Hashable {
    case messages
    case run
    case model
    case recap
    case cost
    case helpers
    case changes
    case background
    case macStats

    static let defaults: [SectionDefault] = allCases.map { SectionDefault(id: $0.rawValue, shownAtFirst: true) }

    /// Whether only developer mode shows the section (item 3020): the chat's model with its service and chat space, the
    /// cost, Mac at a glance and the helpers (the web's Lineage: the runs the model delegated, which an owner who does
    /// not read the technical side has no use for; a helper that asks something still shows in the conversation).
    var developerOnly: Bool {
        switch self {
        case .model, .cost, .macStats, .helpers: true
        case .messages, .run, .recap, .changes, .background: false
        }
    }

    /// The name of the list of what This chat shows, and of its button.
    static var listTitle: String { String(localized: "Show in This chat", comment: "This chat sheet: the button and list that choose its sections and their order (item 2174)") }

    var title: String {
        switch self {
        case .messages: String(localized: "Messages", comment: "Chat settings section: what a chat shows")
        case .run: String(localized: "Task", comment: "Inspector section: the newest run")
        case .model: String(localized: "Model for this chat", comment: "Inspector section: the chat's model")
        case .recap: String(localized: "Recap", comment: "Inspector section: the run's recap")
        case .cost: String(localized: "Cost", comment: "Inspector section: what the run cost")
        case .helpers: String(localized: "Helpers", comment: "Inspector section: the chat's helpers")
        case .changes: String(localized: "Changes", comment: "Inspector section: what the runs changed")
        case .background: String(localized: "Working in the background", comment: "Inspector section: the chat's background commands, helpers and loops")
        case .macStats: String(localized: "Mac at a glance", comment: "Inspector section: the Mac's processor load, memory and disk (item 2834)")
        }
    }
}

/// The list of This chat's sections (item 2174): a check by each one shown, a tap to show or hide it, the rows dragged
/// by their handles to change the order, and Reset to default; each change is kept at once.
struct InspectorSectionsSheet: View {
    let choices: [SectionChoice]
    let change: ([SectionChoice]) -> Void
    let close: () -> Void

    var body: some View {
        List {
            Section {
                ForEach(choices, id: \.id) { choice in
                    let part: InspectorPart? = InspectorPart(rawValue: choice.id)
                    Button {
                        change(withShown(choices, id: choice.id, shown: !choice.shown))
                    } label: {
                        HStack(spacing: Space.s) {
                            Image(systemName: "checkmark").font(.body.weight(.semibold)).foregroundStyle(Tone.text).opacity(choice.shown ? 1 : 0)
                                .accessibilityHidden(true)
                            Text(part?.title ?? choice.id).textRole(.body).foregroundStyle(Tone.text)
                            Spacer(minLength: 0)
                        }
                        .frame(minHeight: Metric.hit)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(choice.shown ? .isSelected : [])
                    .accessibilityIdentifier("inspector.sectionChoice")
                }
                .onMove { from, to in change(withMoved(choices, from: from, to: to)) }
            } footer: {
                Text(String(localized: "Drag a row by its handle to change the order.", comment: "This chat's section list: how to reorder (item 2174)"))
            }
            Section {
                Button(String(localized: "Reset to default", comment: "This chat's section list: back to the app's order with every section shown (item 2174)")) {
                    change(defaultChoices(InspectorPart.defaults))
                }
                .foregroundStyle(Tone.text)
                .accessibilityIdentifier("inspector.resetSections")
            }
        }
        .environment(\.editMode, .constant(.active))
        .inspectorSheet(title: InspectorPart.listTitle, close: close)
    }
}

/// A change opened in its sheet.
struct ShownChange: Identifiable {
    let file: FileChange
    var id: String { file.path }
}

/// The leading glyph of a This chat row, as Settings' rows lead with theirs (owner 2026-11-28): an SF Symbol, or for the
/// model the chosen model's provider mark.
enum FoldIcon: Equatable, Sendable {
    case symbol(String)
    case provider(String)
}

/// A `FoldIcon` in the 22 pt slot of a list row's glyph, in ink, at the row's text scale.
struct FoldIconView: View {
    let icon: FoldIcon
    @ScaledMetric(relativeTo: .body) private var mark: CGFloat = 18

    var body: some View {
        Group {
            switch icon {
            case .symbol(let name):
                Symbol(name: name, context: .row)
            case .provider(let provider):
                Image(providerMarkAsset(provider)).resizable().renderingMode(.template).scaledToFit()
                    .frame(width: mark, height: mark)
                    .accessibilityHidden(true)
            }
        }
        .foregroundStyle(Tone.text)
        .frame(minWidth: Metric.iconSlot)
    }
}

/// A section that starts folded (item 2017): its header is a 44 pt row, the name in ink, its count or its one fact
/// in the secondary ink and a chevron that turns as it opens; open, its rows follow as `InspectorSection` draws them. A
/// hairline closes each section.
struct FoldSection<Content: View>: View {
    let icon: FoldIcon
    let header: String
    let badge: String?
    let footer: String?
    @Binding var open: Bool
    @ViewBuilder let content: () -> Content
    @Environment(\.displayScale) private var displayScale: CGFloat
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Button {
                withAnimation(reduceMotion ? nil : .snappy(duration: 0.25)) { open.toggle() }
            } label: {
                HStack(spacing: Space.s) {
                    FoldIconView(icon: icon)
                    Text(header).textRole(.body).fontWeight(.medium).foregroundStyle(Tone.text)
                    Spacer(minLength: Space.s)
                    if let badge {
                        Text(badge).textRole(.body).foregroundStyle(Tone.secondary).tabularNumbers().lineLimit(1)
                    }
                    Symbol(name: "chevron.right", context: .chevron).foregroundStyle(Tone.glyph)
                        .rotationEffect(.degrees(open ? 90 : 0))
                }
                .rowInsets()
                .contentShape(Rectangle())
            }
            .buttonStyle(RowPressStyle())
            .accessibilityLabel(badge.map { "\(header), \($0)" } ?? header)
            .accessibilityValue(
                open
                    ? String(localized: "Expanded", comment: "VoiceOver: a folded section of This chat is open")
                    : String(localized: "Collapsed", comment: "VoiceOver: a folded section of This chat is closed")
            )
            .accessibilityAddTraits(.isHeader)
            .accessibilityIdentifier("inspector.section")
            if open {
                InspectorSection(header: nil, footer: footer, content: content)
                    .padding(.bottom, Space.xs)
            }
            Rectangle().fill(Tone.separator).frame(height: 1 / displayScale)
        }
    }
}
