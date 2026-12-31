import DotEngine
import SwiftUI
import UIKit

// Developer mode's work in a chat (item 4096): a stretch of steps as one line, the run's own line, the live line under
// the transcript and the line of a summary. What they group and say is pure (`FlowPart`, `Words.swift`,
// `DotEngine.flow`); these only draw it.

/// The steps of a block, each stretch one line and each call that stands alone its row. `live`: the newest stretch with a
/// call at work says that call.
struct FlowStepRun: View {
    let rows: [TranscriptItem]
    let live: Bool

    var body: some View {
        let parts: [FlowPart] = FlowPart.of(rows, live: live)
        let saying: String? = live ? parts.last(where: \.saysACallAtWork)?.id : nil
        VStack(alignment: .leading, spacing: 0) {
            ForEach(parts) { part in
                switch part {
                case .stretch(let stretch): StretchRow(stretch: stretch, live: part.id == saying)
                case .row(let entry): WorkToolRow(entry: entry)
                }
            }
        }
    }
}

/// A stretch of steps as one line, what was done or, while it is the live line, what the call at work does; a tap opens
/// each step, or the detail of its only step.
private struct StretchRow: View {
    let stretch: FlowStretch
    let live: Bool
    @State private var open: Bool = false
    /// The step the owner opened while it was the stretch's only one: it stays open as others come beside it (item 4375).
    @State private var openedAlone: String?
    @AppStorage(PrefKey.terminalFontSize) private var terminalSize: Double = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @Environment(\.locale) private var locale: Locale
    @Environment(\.transcriptPinned) private var transcriptPinned
    @Environment(\.transcriptHold) private var transcriptHold: TranscriptHold?

    private var only: TranscriptItem? { stretch.steps.count == 1 ? stretch.steps.first : nil }
    private var onlyCall: ToolEntry? { only == nil ? nil : stretch.calls.first }

    private var detail: String {
        onlyCall.map { [$0.args, $0.output].filter { !$0.isEmpty }.joined(separator: "\n\n") } ?? ""
    }

    private var opens: Bool { onlyCall == nil || !detail.isEmpty }

    /// The call the line says; none once the stretch is open over several steps, whose own row at work says it.
    private var said: ToolEntry? { live && (!open || only != nil) ? stretch.atWork : nil }

    private var words: String {
        if let call = said ?? (stretch.ended.isEmpty ? stretch.atWork : nil) { return runningWords(call) }
        return stretchWords(stretch.ended, locale: locale)
    }

    private var symbol: String {
        if let said { return toolSymbol(said.kind) }
        return stretch.calls.isEmpty ? "brain" : groupSymbol(stretch.calls)
    }

    var body: some View {
        let words: String = words
        let failed: Bool = stretch.calls.contains { $0.state == .failed }
        VStack(alignment: .leading, spacing: 0) {
            Button {
                guard opens else { return }
                transcriptPinned?.wrappedValue = false
                transcriptHold?.tapped(opened: !open)
                openedAlone = open ? nil : only?.id
                open.toggle()
            } label: {
                line(words, failed: failed)
            }
            .buttonStyle(.plain)
            .haptic(.selection, trigger: open)
            .contextMenu {
                if let entry = onlyCall {
                    Button {
                        UIPasteboard.general.string = [toolLine(entry), detail].filter { !$0.isEmpty }.joined(separator: "\n")
                    } label: { AppMenuLabel(String(localized: "Copy", comment: "Context menu of a tool call: copies its line and detail"), systemImage: "doc.on.doc") }
                }
            }
            .accessibilityIdentifier("tools.stretch")
            .accessibilityLabel(spoken(words, failed: failed))
            .accessibilityValue(open ? String(localized: "Expanded", comment: "VoiceOver value of an open disclosure") : String(localized: "Collapsed", comment: "VoiceOver value of a closed disclosure"))
            .modifier(AnnouncesChange(words: said == nil ? nil : words))
            if let entry = onlyCall {
                let files: [String] = stepFiles(entry)
                if !files.isEmpty { StepFileChips(files: files).iconSlotIndent().padding(.bottom, Space.xxs) }
            }
            if open { opened }
            // Folded, the line never hides a picture (item 3999); a call's own stand under it, open or not.
            let pictures: [String] = onlyCall?.images ?? (open ? [] : stepPictures(stretch.calls, leavesMade: false))
            if !pictures.isEmpty { PictureStrip(names: pictures).padding(.vertical, Space.xxs) }
        }
        .animation(motionAnimation(.disclosure, reduceMotion: reduceMotion), value: open)
    }

    private func line(_ words: String, failed: Bool) -> some View {
        HStack(spacing: Space.xs) {
            Group {
                if let entry = onlyCall, isDotTool(entry) {
                    DotMark()
                } else {
                    Symbol(name: symbol, context: .tool).foregroundStyle(Tone.secondary)
                }
            }
            .iconSlot()
            Group {
                let text: some View = Text(words).textRole(.footnote).multilineTextAlignment(.leading)
                    .lineLimit(dynamicTypeSize.isAccessibilitySize ? 6 : 2)
                    // A path keeps its file name at the end; words keep their start.
                    .truncationMode(onlyCall.map { [.read, .edit, .web].contains($0.kind) } ?? false ? .middle : .tail)
                if said != nil { text.modifier(Shimmer()) } else { text.foregroundStyle(Tone.secondary) }
            }
            if let entry = onlyCall, isExperimentalTool(entry.tool) { ExperimentalBadge() }
            Spacer(minLength: Space.xs)
            // Beside a call at work a ✕ would read as that call's: the line wears it once the call is done.
            if failed, said == nil { Symbol(name: "xmark", context: .status).foregroundStyle(Tone.secondary) }
            if opens {
                Symbol(name: "chevron.down", context: .status).foregroundStyle(Tone.glyph).rotationEffect(.degrees(open ? 180 : 0))
            }
        }
        .padding(.vertical, Space.xxs)
        .frame(minHeight: Metric.stepRow)
        .contentShape(Rectangle())
    }

    @ViewBuilder private var opened: some View {
        Group {
            if let entry = onlyCall {
                StepCard(entry: entry, points: terminalSize).padding(.bottom, Space.xs)
            } else if case .thought(_, let text, let writing)? = only {
                ThoughtBox(text: text, live: writing)
            } else {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(stretch.steps) { step in
                        switch step {
                        case .tool(let entry): WorkToolRow(entry: entry, startsOpen: step.id == openedAlone)
                        case .thought(_, let text, let writing): ThoughtRow(text: text, live: writing, startsOpen: step.id == openedAlone)
                        default: EmptyView()
                        }
                    }
                }
            }
        }
        .transition(.opacity)
    }

    private func spoken(_ words: String, failed: Bool) -> String {
        if said != nil { return String(localized: "\(words), running", comment: "VoiceOver: a tool call at work; the argument is its line") }
        return failed ? String(localized: "\(words), failed", comment: "VoiceOver: a tool call that failed; the argument is its line") : words
    }
}

/// Says a change of the live line's words to VoiceOver, politely; `nil` says nothing.
private struct AnnouncesChange: ViewModifier {
    let words: String?

    func body(content: Content) -> some View {
        content.onChange(of: words) { _, words in
            guard let words else { return }
            var said: AttributedString = AttributedString(words)
            said.accessibilitySpeechAnnouncementPriority = .low
            AccessibilityNotification.Announcement(said).post()
        }
    }
}

/// The line of a run's work: its clock while it works, then how long it took over everything before the answer, folded.
struct RunLineView: View {
    let line: RunLine
    let stepsShown: Bool
    /// Opens and folds the steps of the run at work that Hide all or Show steps off hides; `nil` where they show anyway.
    let toggle: (() -> Void)?
    let row: (TranscriptItem) -> AnyView
    /// The owner's own tap, which stays over how the line starts.
    @State private var chosen: Bool?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.locale) private var locale: Locale
    @Environment(\.transcriptPinned) private var transcriptPinned
    @Environment(\.transcriptHold) private var transcriptHold: TranscriptHold?

    private var open: Bool { chosen ?? line.startsOpen }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if case .working(let since) = line.span {
                if let toggle { button(open: stepsShown, action: toggle) { clock(since) } } else { clock(since).frame(minHeight: Metric.stepRow) }
            } else if line.parts.isEmpty {
                words(at: Date()).frame(minHeight: Metric.stepRow)
            } else {
                fold
            }
        }
        .animation(motionAnimation(.disclosure, reduceMotion: reduceMotion), value: open)
    }

    private func words(at now: Date) -> some View {
        Text(runLineWords(line.span, now: now, locale: locale)).textRole(.footnote).foregroundStyle(Tone.secondary)
            .monospacedDigit().multilineTextAlignment(.leading)
    }

    /// Only these words change each second, in digits of one width: the list is not laid out again.
    private func clock(_ since: Double) -> some View {
        TimelineView(.periodic(from: Date(timeIntervalSince1970: since), by: 1)) { context in words(at: context.date) }
    }

    private func button(open: Bool, action: @escaping () -> Void, @ViewBuilder words: () -> some View) -> some View {
        Button(action: action) {
            HStack(spacing: Space.xs) {
                words()
                Symbol(name: "chevron.right", context: .status).foregroundStyle(Tone.glyph).rotationEffect(.degrees(open ? 90 : 0))
                Spacer(minLength: 0)
            }
            .padding(.vertical, Space.xxs)
            .frame(minHeight: Metric.stepRow)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .haptic(.selection, trigger: open)
        .accessibilityIdentifier("work.run")
        .accessibilityValue(open ? String(localized: "Expanded", comment: "VoiceOver value of an open disclosure") : String(localized: "Collapsed", comment: "VoiceOver value of a closed disclosure"))
        .accessibilityHint(open ? String(localized: "Hides the steps", comment: "VoiceOver hint of an open work-log group") : String(localized: "Shows the steps", comment: "VoiceOver hint of a closed work-log group"))
    }

    @ViewBuilder private var fold: some View {
        button(open: open) {
            transcriptPinned?.wrappedValue = false
            transcriptHold?.tapped(opened: !open)
            chosen = !open
        } words: {
            words(at: Date())
        }
        if open {
            VStack(alignment: .leading, spacing: Space.xs) {
                ForEach(line.parts.flatMap(TranscriptBlock.of)) { block in
                    switch block {
                    case .item(let item): row(item)
                    case .steps(let rows): FlowStepRun(rows: rows, live: false)
                    }
                }
            }
            .transition(.opacity)
        } else {
            // The fold hides steps, never their pictures (item 3999).
            let pictures: [String] = stepPictures(
                line.items.compactMap { if case .tool(let entry) = $0 { entry } else { nil } }, leavesMade: true)
            if !pictures.isEmpty { PictureStrip(names: pictures).padding(.vertical, Space.xxs) }
        }
    }
}

/// The live line under the transcript while no stretch says the step at hand: the run thinks, is asked or waits.
struct FlowLiveLine: View {
    let now: WorkNow
    let thread: String
    let run: String
    /// Whether the thought being written is in sight.
    let showsThought: Bool
    /// Shows or hides the steps; `nil` where they all show, and a tap then opens the thought being written.
    let toggle: (() -> Void)?
    let stepsShown: Bool
    @State private var openThought: Bool = false
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize

    /// The thought being written, whole, read by this line alone as it grows (item 4457).
    private var thought: String? { showsThought ? model.written(in: thread)?.thoughts[run]?.text : nil }

    private var words: String {
        switch now {
        // Asked or thinking is one word to the owner.
        case .thinking, .typing: String(localized: "Thinking", comment: "Capsule: the run's model is thinking")
        default: workLineWords(now, wordsInSight: true) ?? ""
        }
    }

    private var symbol: String {
        switch now {
        case .thinking, .typing: "brain"
        case .tool(let step): toolSymbol(ToolKind.of(step.tool))
        case .handoff: "person.2"
        default: "hourglass"
        }
    }

    private var tap: (() -> Void)? {
        toggle ?? (thought == nil ? nil : { openThought.toggle() })
    }

    var body: some View {
        let detail: String? = now == .thinking ? thought.flatMap(liveThoughtHeadline) : nil
        let expanded: Bool = toggle == nil ? openThought : stepsShown
        VStack(alignment: .leading, spacing: 0) {
            if let tap {
                Button(action: tap) { line(detail) }
                    .buttonStyle(.plain)
                    .haptic(.selection, trigger: expanded)
                    .accessibilityValue(expanded ? String(localized: "Expanded", comment: "VoiceOver value of an open disclosure") : String(localized: "Collapsed", comment: "VoiceOver value of a closed disclosure"))
            } else {
                line(detail).accessibilityElement(children: .ignore)
            }
            if openThought, toggle == nil, let thought { ThoughtBox(text: thought, live: true) }
        }
        .accessibilityIdentifier("work.line")
        .accessibilityLabel([words, detail].compactMap { $0 }.joined(separator: ", "))
        .modifier(AnnouncesChange(words: words))
        .animation(motionAnimation(.disclosure, reduceMotion: reduceMotion), value: openThought)
    }

    private func line(_ detail: String?) -> some View {
        // At the large sizes the thought stands under the word, not squeezed beside it.
        let beside: AnyLayout = dynamicTypeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 0)) : AnyLayout(HStackLayout(spacing: Space.xs))
        return HStack(spacing: Space.xs) {
            Symbol(name: symbol, context: .tool).foregroundStyle(Tone.tertiary).iconSlot()
            beside {
                Group {
                    if workLineMoves(now) {
                        Text(words + "…").textRole(.footnote).modifier(Shimmer())
                    } else {
                        Text(words).textRole(.footnote).foregroundStyle(Tone.secondary)
                    }
                }
                .lineLimit(dynamicTypeSize.isAccessibilitySize ? 6 : 2)
                .layoutPriority(1)
                if let detail {
                    Text(detail).textRole(.footnote).foregroundStyle(Tone.tertiary)
                        .lineLimit(dynamicTypeSize.isAccessibilitySize ? 3 : 1)
                }
            }
            .multilineTextAlignment(.leading)
            Spacer(minLength: 0)
        }
        .padding(.vertical, Space.xxs)
        .frame(minHeight: Metric.stepRow)
        .contentShape(Rectangle())
    }
}

/// A summary of the older part of the chat: one quiet line, a hairline after it.
struct CompactionLine: View {
    let before: Int?
    let after: Int?
    /// Read by the line itself: its row is not drawn again for another one (`TranscriptRow`).
    @Environment(\.locale) private var locale: Locale

    var body: some View {
        let words: String = compactionWords(before: before, after: after, locale: locale)
        HStack(spacing: Space.s) {
            Text(verbatim: words).textRole(.footnote).foregroundStyle(Tone.secondary)
                .fixedSize(horizontal: false, vertical: true)
                .layoutPriority(1)
            hairline
        }
        .padding(.horizontal, Space.m)
        .padding(.vertical, Space.xxs)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(words)
    }

    private var hairline: some View {
        Rectangle().fill(Tone.separator).frame(minWidth: Space.l, maxWidth: .infinity).frame(height: Metric.hair)
    }
}
