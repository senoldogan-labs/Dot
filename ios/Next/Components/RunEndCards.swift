import DotEngine
import SwiftUI

/// How a run ended, when not done, with what the owner can do about it on the web's own routes (`views/run.js`):
/// - cut off by a restart of Dot (or the end of its Terminal command): what cut it, and Continue (`/runs/{id}/resume`);
/// - failed: the cause, Continue where the daemon says it can go on, and Retry (rewind to before the message and send
///   it again, item 1185), which asks first whether the files the run changed go back too;
/// - declined by its model (item 3857): another model to start the task again on (`/runs/{id}/restart`), and Retry;
/// - stopped by the Claude plan's usage limit: when the plan resets, and Resume now (the same `/resume`);
/// - waiting on the owner (item 2070): "Waiting for you" and what it needs as a centred plain notice (item 3783),
///   nothing offered (item 2130): its question card stays answerable, and its answer carries the work on;
/// - stopped by the owner: the line alone.
/// Nothing is offered while a run of the chat works, and a card of an older run offers no Continue.
struct RunEndCard: View {
    enum Ending: Equatable {
        case ended(status: String, detail: String)
        case limit(resetsAt: Double?)
    }

    let item: String
    let ending: Ending
    let thread: String
    /// Puts a rewound message's words and files in the composer (item 3535): whether they are in for good, so
    /// the rewind's note may end (item 3531), and the names of the files left out, for the toast.
    let toComposer: (RewindView) async -> (kept: Bool, leftOut: [String])
    let tell: (ToastMessage) -> Void
    @Environment(AppModel.self) private var model: AppModel
    @State private var busy: Bool = false
    @State private var confirmingRetry: Bool = false
    @State private var failure: String?
    @State private var detailsOpen: Bool = false
    @State private var picking: ModelPick?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize

    private var view: ThreadView? { model.chat(thread)?.view }
    private var runID: String? { runOfEndCard(item) }
    private var run: RunRecord? { runID.flatMap { id in view?.runs.first { $0.id == id } } }

    /// What a failed end says (item 3594), a command schedule's in the words of its exit (item 3806); `nil` for every
    /// other end.
    private func endWords(_ offer: EndOffer) -> FailedEndWords? {
        guard case .ended(let status, let detail) = ending else { return nil }
        if status == "failed", let run, let command = commandEnding(of: run) { return commandEndWords(command) }
        return failedEndWords(
            status: status, endReason: run?.endReason, failureReason: run?.failureReason, detail: detail,
            cutOff: offer.cutOff != nil)
    }

    /// The lines under the title: the plain cause and the advice of a failure, else the cause the Mac recorded and what
    /// to do next.
    private func lines(_ offer: EndOffer, words: FailedEndWords?) -> [NoticeLine] {
        let suffix: String = runID.map { ".\($0)" } ?? ""
        if let words {
            return [
                words.plain.map { NoticeLine(text: $0, identifier: "end.failureReason\(suffix)") },
                words.advice.map { NoticeLine(text: $0, identifier: "end.advice\(suffix)") },
            ].compactMap { $0 }
        }
        var lines: [NoticeLine] = []
        if case .ended("failed", _) = ending, let run, run.status == "failed", let reason = run.failureReason {
            let cause: String = failureReasonWords(reason)
            // A restart's title is its cause: said once.
            if cause != title(offer) { lines.append(NoticeLine(text: cause, identifier: "end.failureReason\(suffix)")) }
            // The recorded cause is this end's detail already; only a cut-off run has something to add, how to go on.
            guard offer.cutOff != nil else { return lines }
        }
        if let line = line(offer) { lines.append(NoticeLine(text: line, identifier: nil)) }
        return lines
    }

    private var offer: EndOffer {
        guard let run else { return EndOffer(resume: false, retry: false, cutOff: nil) }
        let offer: EndOffer = endOffer(run: run, newest: view?.newest, chatWorking: view?.runs.contains { $0.isActive } ?? false)
        guard case .ended(let status, _) = ending else { return offer }
        return endOffer(offer, status: status)
    }

    private var otherModel: Bool {
        guard let run else { return false }
        return offersAnotherModel(run: run, newest: view?.newest, chatWorking: view?.runs.contains { $0.isActive } ?? false)
    }

    var body: some View {
        let offer: EndOffer = offer
        let words: FailedEndWords? = endWords(offer)
        let otherModel: Bool = otherModel
        // One notice for every end that is not done (item 3806): a failure, a stop, a cut-off, a limit, a wait on the
        // owner and a result nothing verified differ in their words, not in their drawing.
        ChatNotice(
            title: words?.title ?? title(offer), lines: lines(offer, words: words), titleIdentifier: "end.line", titleTraits: .isHeader
        ) {
            if let failure {
                Text(verbatim: failure).textRole(.footnote).foregroundStyle(Tone.secondary).multilineTextAlignment(.center)
            }
            if otherModel || offer.resume || offer.retry || words?.record != nil {
                // Three buttons do not fit side by side.
                let buttons: AnyLayout = buttonsLayout(stacked: otherModel && offer.retry && words?.record != nil)
                buttons {
                    if otherModel {
                        Button(String(localized: "Try another model", comment: "Run end card: starts a task its model declined again on a model the owner picks")) { Task { await pickModel() } }
                            .buttonStyle(NoticeButtonStyle()).disabled(busy).accessibilityIdentifier("end.otherModel")
                    }
                    actions(offer)
                    if words?.record != nil { RunEndDetailsButton(open: $detailsOpen, runID: runID) }
                }
                .noticeActions()
            }
            if detailsOpen, let record = words?.record { RunEndRecord(text: record, runID: runID) }
        }
        .animation(motionAnimation(.disclosure, reduceMotion: reduceMotion), value: detailsOpen)
        .accessibilityElement(children: .contain)
        .sheet(item: $picking) { pick in ModelPickerSheet(pick: pick, defaultRef: model.chatDefaults?.model ?? "") }
        .confirmationDialog(
            String(localized: "Retry this message?", comment: "Title of the confirmation of Retry"), isPresented: $confirmingRetry, titleVisibility: .visible
        ) {
            Button(String(localized: "Retry", comment: "Run end card: takes the chat back to before the message and sends it again")) { retry(.keep) }
            Button(String(localized: "Undo the file changes and retry", comment: "Retry: also puts back the files the run changed"), role: .destructive) { retry(.revert) }
        } message: {
            Text(
                String(
                    localized: "Take this chat back to before your message and send it again, with its files. The answer and what came after it leave the chat.",
                    comment: "Retry: what it does"))
        }
    }

    /// Continue and Retry, off while one of them is on its way.
    @ViewBuilder private func actions(_ offer: EndOffer) -> some View {
        if offer.resume {
            Button(resumeTitle, action: resume).buttonStyle(NoticeButtonStyle()).disabled(busy).accessibilityIdentifier("end.resume")
        }
        if offer.retry {
            Button(String(localized: "Retry", comment: "Run end card: takes the chat back to before the message and sends it again")) { confirmingRetry = true }
                .buttonStyle(NoticeButtonStyle()).disabled(busy).accessibilityIdentifier("end.retry")
        }
        if busy { ProgressView().controlSize(.small) }
    }

    private func buttonsLayout(stacked: Bool) -> AnyLayout {
        stacked || dynamicTypeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .center, spacing: 0)) : AnyLayout(HStackLayout(spacing: Space.l))
    }

    /// The run ended partly done (item 2581): its answer stands, and the plan the owner asked for was not shown as a page.
    private var partial: Bool {
        guard case .ended(let status, _) = ending else { return false }
        return endedPartial(status: status, endReason: run?.endReason)
    }

    /// The run ended not verified (item 2096): an act of it no call was seen to hold, not a failure of its work.
    private var unverified: Bool {
        guard case .ended(let status, _) = ending else { return false }
        return endedUnverified(status: status, endReason: run?.endReason)
    }

    private var resumeTitle: String {
        if case .limit = ending { return String(localized: "Resume now", comment: "Usage limit card: starts the work again now") }
        return String(localized: "Continue", comment: "Run end card: goes on from where the run stopped")
    }

    private func title(_ offer: EndOffer) -> String {
        if let cut = offer.cutOff { return cutOffWords(cut) }
        switch ending {
        case .limit:
            return String(localized: "The Claude plan's usage limit was reached", comment: "Usage limit card title")
        case .ended(let status, _):
            if partial {
                return String(
                    localized: "Partly done: the plan you asked for was not shown as a page",
                    comment: "Notice at the end of a run whose answer stands and whose plan the owner asked for was not shown as a page (item 2581)")
            }
            if unverified { return unverifiedTitle }
            switch status {
            case "failed": return String(localized: "The task failed", comment: "Notice at the end of a failed run")
            case waitingEnd: return String(localized: "Waiting for you", comment: "Notice at the end of a run that waits on the owner")
            case "cancelled": return String(localized: "The task was stopped", comment: "Notice at the end of a stopped run")
            default: return String(localized: "The task ended", comment: "Notice at the end of a run that ended another way")
            }
        }
    }

    private func line(_ offer: EndOffer) -> String? {
        switch ending {
        case .limit(let resetsAt):
            guard let resetsAt else { return String(localized: "It resets within a few hours.", comment: "Usage limit card when the plan did not say when") }
            let clock: String = clockWords(Date(timeIntervalSince1970: resetsAt), format: TimestampFormat.current(.standard), locale: .current)
            return String(localized: "It resets at \(clock).", comment: "Usage limit card; the argument is the clock time")
        case .ended(_, let detail):
            if offer.cutOff != nil { return String(localized: "Continue picks it up where it was cut off.", comment: "Run end card of a run a restart cut off") }
            return detail.isEmpty ? nil : detail
        }
    }

    /// The title of a not verified end: the check found the evidence not enough (item 2502), or Dot could not confirm
    /// all of it, in the web's words (`messages.js`). The goal check's own trouble has no end card (item 2981).
    private var unverifiedTitle: String {
        if run?.endReason == unmetEvidence {
            return String(localized: "Not verified: the evidence is not enough", comment: "Notice at the end of a run whose goal check did not see the goal reached (item 2502)")
        }
        return String(
            localized: "Not verified: Dot could not confirm all of it",
            comment: "Notice at the end of a run whose acts the record never showed to hold, or whose end Dot's check did not accept (items 2096 and 2249)")
    }

    private func cutOffWords(_ cut: String) -> String {
        switch cut {
        case "daemon_restarted": String(localized: "Dot restarted while this task worked.", comment: "Run end card: a restart of Dot cut the run off")
        case "daemon_shutdown": String(localized: "Dot was shut down while this task worked.", comment: "Run end card: Dot was shut down under the run")
        case "process_ended": String(localized: "Its Terminal command was told to end while this task worked.", comment: "Run end card: the dotx command ended")
        default: String(localized: "Its Terminal command stopped suddenly while this task worked.", comment: "Run end card: the dotx command died")
        }
    }

    private func resume() {
        guard let run else { return }
        busy = true
        failure = nil
        Task {
            let outcome: Result<RunRecord, SettingsFailureBox> = await model.resume(run: run.id)
            busy = false
            switch outcome {
            case .success:
                tell(ToastMessage(id: UUID(), text: String(localized: "Continuing the task…", comment: "Toast: a resumed run started"), systemImage: "checkmark", actionTitle: nil))
            case .failure(let box):
                failure = failureWords(box.failure)
            }
        }
    }

    /// Opens the models that can take the task, but the one that declined it.
    private func pickModel() async {
        guard let run else { return }
        busy = true
        failure = nil
        await model.loadModels()
        busy = false
        if model.models.isEmpty {
            failure = model.modelsProblem
            return
        }
        let others: [ProviderModels] = otherModels(model.models, than: run.model)
        guard !others.isEmpty else {
            failure = String(localized: "No other model can take this task. Add one in Settings › AI services.", comment: "Run end card: the owner asked for another model and the Mac has only the one that declined")
            return
        }
        picking = ModelPick(
            id: run.id, title: String(localized: "Try another model", comment: "Run end card: starts a task its model declined again on a model the owner picks"), current: "",
            effort: nil, candidates: others, none: nil
        ) { ref, _ in await restart(run.id, on: ref) }
    }

    private func restart(_ run: String, on ref: String) async -> SettingsFailure? {
        switch await model.restart(run: run, on: ref) {
        case .success:
            tell(
                ToastMessage(
                    id: UUID(), text: String(localized: "The task starts again on \(modelLabel(ref, in: model.models)).", comment: "Toast: a declined task was given to another model, the argument is its name"),
                    systemImage: "checkmark", actionTitle: nil))
            return nil
        case .failure(let box): return box.failure
        }
    }

    private func retry(_ files: RewindFiles) {
        guard let run else { return }
        busy = true
        failure = nil
        Task {
            let outcome: Result<RetryOutcome, SettingsFailureBox> = await model.retry(run: run, files: files, choices: view?.newest?.choices)
            busy = false
            switch outcome {
            case .success(.sent):
                tell(ToastMessage(id: UUID(), text: String(localized: "Sent again", comment: "Toast: Retry sent the message again"), systemImage: "checkmark", actionTitle: nil))
            case .success(.leftInComposer(let rewound, let cut, let reason)):
                let (kept, leftOut) = await toComposer(cut)
                if kept { model.endRewind(run: rewound) } else { model.releaseRewind(run: rewound) }
                tell(
                    ToastMessage(
                        id: UUID(),
                        text: String(localized: "Your message waits in the box: \(failureWords(reason))", comment: "Toast: Retry rewound but could not send; the argument is why")
                            + leftOutWords(leftOut),
                        systemImage: "exclamationmark.triangle", actionTitle: nil))
            case .failure(let box):
                failure = failureWords(box.failure)
            }
        }
    }
}

/// Opens and folds the raw record at a failed or unverified end (item 3594), closed by default: one of the notice's
/// buttons, its chevron turning, VoiceOver reading Expanded or Collapsed and the hint.
private struct RunEndDetailsButton: View {
    @Binding var open: Bool
    let runID: String?

    var body: some View {
        Button {
            open.toggle()
        } label: {
            HStack(spacing: Space.xxs) {
                Text(String(localized: "Details", comment: "Run end: shows what the run recorded"))
                Symbol(name: "chevron.right", context: .status).foregroundStyle(Tone.glyph)
                    .rotationEffect(.degrees(open ? 90 : 0))
            }
        }
        .buttonStyle(NoticeButtonStyle())
        .haptic(.selection, trigger: open)
        .accessibilityValue(open ? String(localized: "Expanded", comment: "VoiceOver value of an open disclosure") : String(localized: "Collapsed", comment: "VoiceOver value of a closed disclosure"))
        .accessibilityHint(open ? String(localized: "Hides what was recorded", comment: "VoiceOver hint of an open Details fold at a run's end") : String(localized: "Shows what was recorded", comment: "VoiceOver hint of a closed Details fold at a run's end"))
        .accessibilityIdentifier(runID.map { "end.details.\($0)" } ?? "end.details")
    }
}

/// The raw record, whole and selectable, on the quiet surface: text to read line by line, so it starts at the edge.
private struct RunEndRecord: View {
    let text: String
    let runID: String?

    var body: some View {
        Text(verbatim: text)
            .textRole(.footnote).foregroundStyle(Tone.secondary).textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
            .padding(Space.s)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Tone.nested, in: rounded(Radius.inner))
            .transition(.opacity)
            .accessibilityIdentifier(runID.map { "end.record.\($0)" } ?? "end.record")
    }
}

/// A text button on a row (item 1904): the footnote in the ink, medium weight, a 44 pt target, no fill.
struct PlainRowButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .textRole(.footnote).fontWeight(.medium).foregroundStyle(Tone.text)
            .opacity(configuration.isPressed ? 0.5 : 1)
            .frame(minWidth: Metric.hit, minHeight: Metric.hit)
            .contentShape(Rectangle())
    }
}
