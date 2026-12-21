import DotEngine
import SwiftUI

/// How a run ended, when not done, with what the owner can do about it on the web's own routes (`views/run.js`):
/// - cut off by a restart of Dot (or the end of its Terminal command): what cut it, and Continue (`/runs/{id}/resume`);
/// - failed: the cause, Continue where the daemon says it can go on, and Retry (rewind to before the message and send
///   it again, item 1185), which asks first whether the files the run changed go back too;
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
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize

    private var view: ThreadView? { model.chat(thread)?.view }
    private var runID: String? { runOfEndCard(item) }
    private var run: RunRecord? { runID.flatMap { id in view?.runs.first { $0.id == id } } }
    private var recordedFailure: (id: String, line: String)? {
        guard case .ended("failed", _) = ending, let run, run.status == "failed", let line = run.failureReason else { return nil }
        return ("end.failureReason.\(run.id)", line)
    }

    /// The words of an ordinary failure or an unverified end (item 3594), chosen by the pure rule; nil for every
    /// other end, which keeps its own drawing.
    private func endWords(_ offer: EndOffer) -> FailedEndWords? {
        guard case .ended(let status, let detail) = ending else { return nil }
        return failedEndWords(
            status: status, endReason: run?.endReason, failureReason: run?.failureReason, detail: detail,
            cutOff: offer.cutOff != nil)
    }

    private var offer: EndOffer {
        guard let run else { return EndOffer(resume: false, retry: false, cutOff: nil) }
        let offer: EndOffer = endOffer(run: run, newest: view?.newest, chatWorking: view?.runs.contains { $0.isActive } ?? false)
        guard case .ended(let status, _) = ending else { return offer }
        return endOffer(offer, status: status)
    }

    var body: some View {
        let offer: EndOffer = offer
        Group {
            if centredNotice(offer) { waitingNotice(offer) } else if attention(offer) { attentionBlock(offer) } else { plainRow(offer) }
        }
        .accessibilityElement(children: .contain)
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

    /// A run that waits on the owner says so in the centred notice (item 3783); one ended partly done or not verified
    /// says so in the attention block (item 2777); every other end is the plain line.
    private func centredNotice(_ offer: EndOffer) -> Bool {
        guard case .ended(let status, _) = ending else { return false }
        return endStandsAsCentredNotice(status: status, cutOff: offer.cutOff != nil)
    }

    private func waitingNotice(_ offer: EndOffer) -> some View {
        CentredNotice(title: title(offer), words: line(offer), titleIdentifier: "end.line", titleTraits: .isHeader)
    }

    private func attention(_ offer: EndOffer) -> Bool {
        guard case .ended(let status, _) = ending else { return false }
        return endStandsAsAttention(status: status, partial: partial, unverified: unverified, cutOff: offer.cutOff != nil)
    }

    @ViewBuilder private func attentionBlock(_ offer: EndOffer) -> some View {
        if let words = endWords(offer) {
            unverifiedContents(offer, words)
        } else if let reason = recordedFailure {
            // The heading is the status in the phone's language; its id must not replace the reason child's id.
            attentionContents(offer, reason: reason)
        } else {
            attentionContents(offer, reason: nil).accessibilityIdentifier("end.line")
        }
    }

    /// A result nothing verified (item 3594): the title says so, the advice says what to check before trying again,
    /// and any recorded text stands behind one closed Details fold. No success mark is ever drawn.
    private func unverifiedContents(_ offer: EndOffer, _ words: FailedEndWords) -> some View {
        AttentionBlock(symbol: words.symbol, title: words.title, words: nil, titleIdentifier: "end.line") {
            if let advice = words.advice {
                Text(verbatim: advice)
                    .textRole(.body).foregroundStyle(Tone.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier(runID.map { "end.advice.\($0)" } ?? "end.advice")
            }
            if let record = words.record { RunEndRecord(text: record, runID: runID) }
            if let failure { Text(failure).textRole(.footnote).foregroundStyle(Tone.failure) }
            actions(offer)
        }
    }

    private func attentionContents(_ offer: EndOffer, reason: (id: String, line: String)?) -> some View {
        AttentionBlock(symbol: glyph(offer), title: title(offer), words: line(offer), titleIdentifier: reason == nil ? nil : "end.line") {
            if let reason { reasonText(reason) }
            if let failure { Text(failure).textRole(.footnote).foregroundStyle(Tone.failure) }
            actions(offer)
        }
    }

    private func reasonText(_ reason: (id: String, line: String)) -> some View {
        Text(verbatim: reason.line)
            .textRole(.footnote).foregroundStyle(Tone.secondary)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityIdentifier(reason.id)
    }

    private func plainRow(_ offer: EndOffer) -> some View {
        // Drawn as plainly as the work log's rows (item 1904, the owner): a small muted symbol, one line "The run failed ·
        // <reason>", the actions as plain text buttons on the row; no card, no red title. At the accessibility sizes
        // the actions stand under the line, one under the other.
        HStack(alignment: .firstTextBaseline, spacing: Space.xs) {
            Symbol(name: glyph(offer), context: .tool)
                .foregroundStyle(failed && offer.cutOff == nil ? Tone.failure.opacity(0.75) : Tone.glyph)
                .frame(width: Metric.iconSlot)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: Space.xxs) {
                // The whole reason stands, wrapped to the width the row has left: a cause cut at four lines hid what
                // the goal check refused (the owner's report of 2026-11-30). An ordinary failure shows its plain line
                // first and keeps the raw record behind one closed Details fold (item 3594).
                if let words = endWords(offer) {
                    Text(verbatim: words.title)
                        .textRole(.footnote).foregroundStyle(Tone.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("end.line")
                    if let plain = words.plain, let run {
                        reasonText((id: "end.failureReason.\(run.id)", line: plain))
                    }
                    if let record = words.record { RunEndRecord(text: record, runID: runID) }
                } else if let reason = recordedFailure {
                    Text(title(offer))
                        .textRole(.footnote).foregroundStyle(Tone.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("end.line")
                    reasonText(reason)
                    if offer.cutOff != nil, let hint = line(offer) {
                        Text(hint).textRole(.footnote).foregroundStyle(Tone.secondary)
                    }
                } else {
                    Text([title(offer), line(offer)].compactMap { $0 }.joined(separator: " · "))
                        .textRole(.footnote).foregroundStyle(Tone.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("end.line")
                }
                if let failure { Text(failure).textRole(.footnote).foregroundStyle(Tone.failure) }
                if dynamicTypeSize.isAccessibilitySize { actions(offer) }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if !dynamicTypeSize.isAccessibilitySize { actions(offer) }
        }
        .frame(minHeight: Metric.toolRow)
    }

    /// Continue and Retry as plain text buttons, 44 pt each way.
    @ViewBuilder private func actions(_ offer: EndOffer) -> some View {
        if offer.resume || offer.retry {
            buttonsLayout {
                if offer.resume {
                    Button(resumeTitle, action: resume).buttonStyle(PlainRowButtonStyle()).accessibilityIdentifier("end.resume")
                }
                if offer.retry {
                    Button(String(localized: "Retry", comment: "Run end card: takes the chat back to before the message and sends it again")) { confirmingRetry = true }
                        .buttonStyle(PlainRowButtonStyle()).accessibilityIdentifier("end.retry")
                }
                if busy { ProgressView().controlSize(.small) }
            }
            .disabled(busy)
        }
    }

    private var buttonsLayout: AnyLayout {
        dynamicTypeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 0)) : AnyLayout(HStackLayout(spacing: Space.xs))
    }

    private var failed: Bool {
        if case .ended(let status, _) = ending { return status == "failed" && !unverified && !partial }
        return false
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

    private func glyph(_ offer: EndOffer) -> String {
        if offer.cutOff != nil { return "arrow.uturn.backward" }
        switch ending {
        case .limit: return "info.circle"
        case .ended(let status, _):
            if status == waitingEnd { return "hand.raised" }
            if partial { return "circle.lefthalf.filled" }
            if unverified { return "questionmark.circle" }
            return status == "failed" ? "exclamationmark.triangle" : "info.circle"
        }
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

    private var macPlace: String { String(localized: "the chat on the web", comment: "Where on the Mac a chat's action is done") }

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
                failure = failureWords(box.failure, macPlace: macPlace)
            }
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
                        text: String(localized: "Your message waits in the box: \(failureWords(reason, macPlace: macPlace))", comment: "Toast: Retry rewound but could not send; the argument is why")
                            + leftOutWords(leftOut),
                        systemImage: "exclamationmark.triangle", actionTitle: nil))
            case .failure(let box):
                failure = failureWords(box.failure, macPlace: macPlace)
            }
        }
    }
}

/// The raw record text at a failed or unverified end (item 3594), behind one Details fold: closed by default, its
/// button a 44 pt target with a chevron that turns, VoiceOver reading Expanded/Collapsed and the hint, the text
/// wrapped and selectable when open.
struct RunEndRecord: View {
    let text: String
    let runID: String?
    @State private var open: Bool = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            Button {
                open.toggle()
            } label: {
                HStack(spacing: Space.xs) {
                    Text(String(localized: "Details", comment: "Run end: shows what the run recorded"))
                        .textRole(.footnote).fontWeight(.medium).foregroundStyle(Tone.text)
                    Symbol(name: "chevron.right", context: .status).foregroundStyle(Tone.glyph)
                        .rotationEffect(.degrees(open ? 90 : 0))
                    Spacer(minLength: 0)
                }
                .frame(minHeight: Metric.hit)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .haptic(.selection, trigger: open)
            .accessibilityValue(open ? String(localized: "Expanded", comment: "VoiceOver value of an open disclosure") : String(localized: "Collapsed", comment: "VoiceOver value of a closed disclosure"))
            .accessibilityHint(open ? String(localized: "Hides what was recorded", comment: "VoiceOver hint of an open Details fold at a run's end") : String(localized: "Shows what was recorded", comment: "VoiceOver hint of a closed Details fold at a run's end"))
            .accessibilityIdentifier(runID.map { "end.details.\($0)" } ?? "end.details")
            if open {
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
        .animation(motionAnimation(.disclosure, reduceMotion: reduceMotion), value: open)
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
