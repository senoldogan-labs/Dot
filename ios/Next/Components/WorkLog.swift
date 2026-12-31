import DotEngine
import SwiftUI
import UIKit

// The work log of a chat (wave N2, plan §4.1): one-line tool rows, the fold of a finished stretch, the plan as a
// checklist, the helpers as one group, the asks left in place, how a run ended, and Dot's notes.

extension EnvironmentValues {
    /// Set to false when the owner opens or closes a row of the work log (a step, a thought, a fold). The transcript stops
    /// following new words, so that the row they act on stays where it is. Left to follow, the end of the page chased the
    /// growing row with a scroll on every frame of its animation, and the animation stuttered.
    @Entry var transcriptPinned: Binding<Bool>? = nil
    /// What the owner opened to read (item 4375): the chat's own hold, the same object while the chat stands.
    @Entry var transcriptHold: TranscriptHold? = nil
    /// Tells the stretch around a step that the owner opened it, by its id, so that it stands alone from then on.
    @Entry var openedSteps: OpenedSteps? = nil
    /// The chat's run at work, whose `wait_until` row has the X that ends the wait (item 2754); `nil` with none at work.
    @Entry var waitingRun: String? = nil
    /// The helpers' runs that stand as rows under the chat: the step that asked for one is not drawn beside its row, and
    /// takes its place again once the helper ended (item 4407).
    @Entry var helpersUnderChat: Set<String> = []
}

/// What the transcript stacks: one item, or consecutive steps (tool calls and the model's thinking) drawn as one tight
/// block (no gap between the rows of a stretch of work; item 1769: a thought is a row of the stretch, not a block of its
/// own).
/// Holds the chat still while the owner reads a row they opened (item 4375). `run` is the run at work as they opened it,
/// whose steps then do not fold away under them as it ends. Both are let go as the chat follows its end again.
@MainActor @Observable final class TranscriptHold {
    /// How many rows the owner opened and did not close since.
    @ObservationIgnored private var opened: Int = 0
    var reading: Bool { opened > 0 }
    /// The chat's run at work, written by its screen.
    @ObservationIgnored var working: String?
    private(set) var run: String?

    /// The owner opened a row, or closed one.
    func tapped(opened: Bool) {
        self.opened = max(0, self.opened + (opened ? 1 : -1))
        if opened, let working, run != working { run = working }
    }

    func letGo() {
        opened = 0
        if run != nil { run = nil }
    }
}

/// The steps of a stretch the owner opened: each keeps its own row as more steps end beside it.
@MainActor @Observable final class OpenedSteps {
    private(set) var ids: Set<String> = []

    func open(_ id: String) { ids.insert(id) }
}

enum TranscriptBlock: Identifiable, Equatable {
    case item(TranscriptItem)
    case steps([TranscriptItem])

    var id: String {
        switch self {
        case .item(let item): item.id
        case .steps(let rows): "steps:" + (rows.first?.id ?? "")
        }
    }

    static func of(_ items: [TranscriptItem]) -> [TranscriptBlock] { of(items, sources: [:], seam: nil) }

    /// Whether nothing of the block is drawn: each of its steps asked for a helper that stands under the chat, among
    /// `helpers`. Pure.
    func standsUnderChat(_ helpers: Set<String>) -> Bool {
        guard case .steps(let rows) = self else { return false }
        return rows.allSatisfy { if case .tool(let entry) = $0 { entry.standsUnderChat(helpers) } else { false } }
    }

    /// A step's file chips inherit the block's chat. Never group steps across two runs, nor with those before the row
    /// `seam`, which came after it (item 4445): the block the owner reads would grow at its top.
    static func of(_ items: [TranscriptItem], sources: [String: TranscriptFileSource], seam: String?) -> [TranscriptBlock] {
        var blocks: [TranscriptBlock] = []
        // The stretch being read joins the blocks once it ends: from its first step on, each step copied it whole (item 4457).
        var stretch: [TranscriptItem] = []
        func endStretch() {
            if !stretch.isEmpty { blocks.append(.steps(stretch)) }
            stretch = []
        }
        for item in items {
            guard isStep(item) else {
                endStretch()
                blocks.append(.item(item))
                continue
            }
            if item.id == seam || stretch.first.map({ sources[$0.id] != sources[item.id] }) == true { endStretch() }
            stretch.append(item)
        }
        endStretch()
        return blocks
    }

    private static func isStep(_ item: TranscriptItem) -> Bool {
        switch item {
        case .tool, .thought: true
        default: false
        }
    }
}

extension ToolEntry {
    /// Whether the helper this call asked for stands as a row under the chat, among `helpers`. Pure.
    func standsUnderChat(_ helpers: Set<String>) -> Bool { handOver?.run.map(helpers.contains) ?? false }
}

/// One line of a stretch of steps: a step, or consecutive tool calls said as one "Ran 3 commands and read 2 files" (items
/// 1769 and 1909, after another coding agent's work log).
enum StepGroup: Identifiable, Equatable {
    case row(TranscriptItem)
    case tools([ToolEntry])

    var id: String {
        switch self {
        case .row(let item): item.id
        case .tools(let entries): "tools:" + (entries.first?.id ?? "")
        }
    }

    /// The lines of `rows`: two or more consecutive tool calls that all ended well become one line; a call at work, one
    /// that failed and a helper's (item 3999: its row says who did what in how long) stand alone, and so does one the owner
    /// opened (`alone`, by id). Pure.
    static func of(_ rows: [TranscriptItem], alone: Set<String>) -> [StepGroup] {
        var groups: [StepGroup] = []
        var run: [ToolEntry] = []
        func flush() {
            if run.count >= 2 { groups.append(.tools(run)) } else { groups.append(contentsOf: run.map { .row(.tool($0)) }) }
            run = []
        }
        for row in rows {
            if case .tool(let entry) = row, entry.state == .done, entry.kind != .helper, !alone.contains(entry.id) {
                run.append(entry)
            } else {
                flush()
                groups.append(.row(row))
            }
        }
        flush()
        return groups
    }
}

/// Developer mode's stretch of steps (item 4096), one line in the chat.
struct FlowStretch: Equatable {
    let steps: [TranscriptItem]

    var calls: [ToolEntry] { steps.compactMap { if case .tool(let entry) = $0 { entry } else { nil } } }

    /// The steps that are over: a call at work was not done yet, and one that waits for the owner's yes may never be.
    var ended: [TranscriptItem] { steps.filter { if case .tool(let entry) = $0 { entry.state != .running } else { true } } }

    /// The call at work the live line says: the newest, a file read or a search giving way to another tool.
    var atWork: ToolEntry? {
        let running: [ToolEntry] = calls.filter { $0.state == .running }
        return running.last { $0.kind != .read && $0.kind != .search && $0.tool != "web_search" } ?? running.last
    }
}

/// What a block of steps draws in developer mode (item 4096), in the order it came. A call keeps its own row, and ends
/// the stretch before it, when it hands work to a helper, or when it is at work and no live line says it.
enum FlowPart: Identifiable, Equatable {
    case stretch(FlowStretch)
    case row(ToolEntry)

    var id: String {
        switch self {
        case .stretch(let stretch): "stretch:\(stretch.steps.first?.id ?? "")"
        case .row(let entry): entry.id
        }
    }

    /// Whether the part is a line that can say a call at work.
    var saysACallAtWork: Bool { if case .stretch(let stretch) = self { stretch.atWork != nil } else { false } }

    /// `live`: a stretch of the block says its call at work. Pure.
    static func of(_ rows: [TranscriptItem], live: Bool) -> [FlowPart] {
        var parts: [FlowPart] = []
        var steps: [TranscriptItem] = []
        func endStretch() {
            if !steps.isEmpty { parts.append(.stretch(FlowStretch(steps: steps))) }
            steps = []
        }
        for row in rows {
            if case .tool(let entry) = row, entry.kind == .helper || (entry.state == .running && !live) {
                endStretch()
                parts.append(.row(entry))
            } else {
                steps.append(row)
            }
        }
        endStretch()
        return parts
    }
}

/// A stretch of steps, no gap between them. A group of steps that went through starts folded, while the run works and
/// after (item 4075); the owner's own tap on it stays while steps go on coming in.
struct StepRun: View {
    let rows: [TranscriptItem]
    @State private var opened: OpenedSteps = OpenedSteps()

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(StepGroup.of(rows, alone: opened.ids)) { group in
                switch group {
                case .tools(let entries): ToolGroupRow(entries: entries).id(group.id)
                case .row(.tool(let entry)): WorkToolRow(entry: entry).id(entry.id)
                case .row(.thought(let id, let text, let live)): ThoughtRow(text: text, live: live).id(id)
                case .row: EmptyView()
                }
            }
        }
        .environment(\.openedSteps, opened)
    }
}

/// Consecutive tool calls that ended well as one quiet line in plain words, "Ran 3 commands and read 2 files", with the
/// symbol of what they all did and a hammer when they did several things; a tap opens each of them as its own row (item 1909).
struct ToolGroupRow: View {
    let entries: [ToolEntry]
    @State private var open: Bool = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.locale) private var locale: Locale
    @Environment(\.transcriptPinned) private var transcriptPinned
    @Environment(\.transcriptHold) private var transcriptHold: TranscriptHold?

    var body: some View {
        let words: String = toolGroupWords(entries, locale: locale)
        VStack(alignment: .leading, spacing: 0) {
            Button {
                transcriptPinned?.wrappedValue = false
                transcriptHold?.tapped(opened: !open)
                open.toggle()
            } label: {
                HStack(spacing: Space.xs) {
                    Symbol(name: groupSymbol(entries), context: .tool)
                        .foregroundStyle(Tone.secondary).iconSlot()
                    Text(words).textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(1)
                    Spacer(minLength: Space.xs)
                    Symbol(name: "chevron.down", context: .status).foregroundStyle(Tone.glyph).rotationEffect(.degrees(open ? 180 : 0))
                }
                .padding(.vertical, Space.xxs)
                .frame(minHeight: Metric.stepRow)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .haptic(.selection, trigger: open)
            .accessibilityLabel(words)
            .accessibilityIdentifier("tools.group")
            .accessibilityValue(open ? String(localized: "Expanded", comment: "VoiceOver value of an open disclosure") : String(localized: "Collapsed", comment: "VoiceOver value of a closed disclosure"))
            .accessibilityHint(open ? String(localized: "Hides the steps", comment: "VoiceOver hint of an open work-log group") : String(localized: "Shows the steps", comment: "VoiceOver hint of a closed work-log group"))
            if open {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(entries, id: \.id) { entry in WorkToolRow(entry: entry) }
                }
                // Its rows are the group's already: one opened here takes nothing apart.
                .environment(\.openedSteps, nil)
                .transition(.opacity)
            } else {
                // A folded group never hides a picture (item 3999).
                let pictures: [String] = stepPictures(entries, leavesMade: false)
                if !pictures.isEmpty { PictureStrip(names: pictures).padding(.vertical, Space.xxs) }
            }
        }
        .animation(motionAnimation(.disclosure, reduceMotion: reduceMotion), value: open)
    }
}

/// The symbol of a folded group: that of what every call of it did, a hammer when they did several things. Pure.
func groupSymbol(_ entries: [ToolEntry]) -> String {
    guard let first: ToolKind = entries.first?.kind, entries.allSatisfy({ $0.kind == first }) else { return "hammer" }
    return toolSymbol(first)
}

/// A tool call as one quiet line (item 4036): a shimmer while it runs, a red ✕ when it failed; a tap opens what it was
/// asked and what it said in one card (`StepCard`), its pictures under the row open or closed; a long press copies both.
struct WorkToolRow: View {
    let entry: ToolEntry
    @AppStorage(PrefKey.terminalFontSize) private var terminalSize: Double = 0
    @State private var open: Bool
    @Environment(\.openedSteps) private var openedSteps: OpenedSteps?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @Environment(\.transcriptPinned) private var transcriptPinned
    @Environment(\.transcriptHold) private var transcriptHold: TranscriptHold?
    @Environment(\.waitingRun) private var waitingRun: String?
    @Environment(\.helpersUnderChat) private var helpersUnderChat: Set<String>

    init(entry: ToolEntry) { self.init(entry: entry, startsOpen: false) }

    /// `startsOpen`: the owner had opened this step before its row stood here (item 4375).
    init(entry: ToolEntry, startsOpen: Bool) {
        self.entry = entry
        _open = State(initialValue: startsOpen)
    }

    private var detail: String {
        [entry.args, stepOutput(entry)].filter { !$0.isEmpty }.joined(separator: "\n\n")
    }

    private var handedDetail: String { entry.handOver.map(handOverDetail) ?? "" }

    /// The run whose wait this row's X ends: a `wait_until` at work, in the chat's run at work (item 2754).
    private var endsWaitOf: String? {
        entry.tool == "wait_until" && entry.state == .running ? waitingRun : nil
    }

    var body: some View {
        if !entry.standsUnderChat(helpersUnderChat) { row }
    }

    private var row: some View {
        VStack(alignment: .leading, spacing: 0) {
            Button {
                transcriptPinned?.wrappedValue = false
                transcriptHold?.tapped(opened: !open)
                openedSteps?.open(entry.id)
                open.toggle()
            } label: {
                VStack(alignment: .leading, spacing: 0) {
                    HStack(spacing: Space.xs) {
                        if let handed = entry.handOver {
                            HandOverLine(handed: handed)
                        } else {
                            line
                            Spacer(minLength: Space.xs)
                        }
                        if entry.handOver.map({ $0.phase == .failed }) ?? (entry.state == .failed) {
                            // In ink, as every notice of a chat (items 3806 and 4312): a failed step is not the task's end.
                            Symbol(name: "xmark", context: .status).foregroundStyle(Tone.secondary)
                        } else if entry.state == .steered {
                            // Dot's rule sent the call another way (item 2452): no failure, so no red mark.
                            Symbol(name: "arrow.turn.up.right", context: .status).foregroundStyle(Tone.tertiary)
                        }
                        if !detail.isEmpty {
                            Symbol(name: "chevron.down", context: .status).foregroundStyle(Tone.glyph)
                                .rotationEffect(.degrees(open ? 180 : 0))
                        }
                    }
                    .padding(.vertical, Space.xxs)
                    .frame(minHeight: Metric.stepRow)
                    if !handedDetail.isEmpty {
                        // Under the line and not in it, so that the line's marks stand level with its title.
                        Text(handedDetail).textRole(.label).foregroundStyle(Tone.secondary)
                            .lineLimit(dynamicTypeSize.isAccessibilitySize ? 3 : 1)
                            .multilineTextAlignment(.leading)
                            .iconSlotIndent()
                            // Up to a title of one line; a title that wraps at the large sizes fills the row and needs the room.
                            .padding(.top, dynamicTypeSize.isAccessibilitySize ? 0 : -Space.xxs).padding(.bottom, Space.xxs)
                    }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .haptic(.selection, trigger: open)
            .contextMenu {
                Button {
                    UIPasteboard.general.string = [toolLine(entry), detail].filter { !$0.isEmpty }.joined(separator: "\n")
                } label: { AppMenuLabel(String(localized: "Copy", comment: "Context menu of a tool call: copies its line and detail"), systemImage: "doc.on.doc") }
            }
            .modifier(ToggleMeter(open: open, kind: OutputBox.isLong(detail) ? "long" : "short"))
            .accessibilityIdentifier("tools.row")
            .accessibilityLabel(accessibilityWords)
            .accessibilityValue(open ? String(localized: "Expanded", comment: "VoiceOver value of an open disclosure") : String(localized: "Collapsed", comment: "VoiceOver value of a closed disclosure"))
            .overlay(alignment: .trailing) {
                // Beside the row's own button, not in it: a tap ends the wait and does not open the row.
                if let run = endsWaitOf { EndWaitButton(run: run).padding(.trailing, Space.l) }
            }
            // The files the call wrote or says it made, read once per drawing of the row.
            let files: [String] = stepFiles(entry)
            if !files.isEmpty {
                StepFileChips(files: files).iconSlotIndent().padding(.bottom, Space.xxs)
            }
            if open, !detail.isEmpty {
                StepCard(entry: entry, points: terminalSize)
                    .padding(.bottom, Space.xs)
                    .transition(.opacity)
            }
            if !entry.images.isEmpty { PictureStrip(names: entry.images).padding(.vertical, Space.xxs) }
        }
        .animation(motionAnimation(.disclosure, reduceMotion: reduceMotion), value: open)
    }

    @ViewBuilder private var line: some View {
        let content: some View = HStack(spacing: Space.xs) {
            Group {
                if isDotTool(entry) { DotMark() } else { Symbol(name: toolSymbol(entry.kind), context: .tool) }
            }
            .iconSlot()
            Text(toolLine(entry)).textRole(.footnote)
                // At the accessibility sizes a command wraps in full: four lines still cut a long one (item 4151).
                .lineLimit(dynamicTypeSize.isAccessibilitySize ? nil : 1)
                .fixedSize(horizontal: false, vertical: dynamicTypeSize.isAccessibilitySize)
                // A path keeps its file name at the end; words keep their start.
                .truncationMode(entry.kind == .read || entry.kind == .edit || entry.kind == .web ? .middle : .tail)
            if isExperimentalTool(entry.tool) { ExperimentalBadge() }
        }
        if entry.state == .running { content.modifier(Shimmer()) } else { content.foregroundStyle(Tone.secondary) }
    }

    private var accessibilityWords: String {
        let line: String = toolLine(entry)
        // The line of work handed over says itself how the helper stands.
        if entry.handOver != nil { return line }
        let words: String = isExperimentalTool(entry.tool) ? "\(line), \(ExperimentalBadge.label)" : line
        switch entry.state {
        case .running: return String(localized: "\(words), running", comment: "VoiceOver: a tool call at work; the argument is its line")
        case .done: return words
        case .failed: return String(localized: "\(words), failed", comment: "VoiceOver: a tool call that failed; the argument is its line")
        case .steered: return String(localized: "\(words), redirected", comment: "VoiceOver: a tool call Dot's rule sent another way; the argument is its line")
        }
    }
}

/// A chip for each file a call named, which opens it in place: a note written, a recording, a download, a screenshot
/// or an export (the owner, 2026-12-07: every file a chat names opens).
struct StepFileChips: View {
    let files: [String]
    /// The file of a chip that was tapped: it shows in its preview sheet (item 2781).
    @State private var shownFile: OpenedFile?

    var body: some View {
        ScrollView(.horizontal) {
            HStack(spacing: Space.xs) {
                ForEach(files, id: \.self) { path in
                    let name: String = (path as NSString).lastPathComponent
                    Button { shownFile = OpenedFile(path: path) } label: {
                        AppLabel(name, systemImage: fileSymbol(answerFileKind(path)), textStyle: .footnote)
                            .textRole(.label).foregroundStyle(Tone.secondary)
                            .lineLimit(1).truncationMode(.middle)
                            .padding(.horizontal, Space.s)
                            .frame(minHeight: Metric.toolRow)
                            .background(Tone.nested, in: rounded(Radius.inner))
                            .frame(minWidth: Metric.hit, minHeight: Metric.hit)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(String(localized: "Show file \(name)", comment: "VoiceOver: opens a file a step wrote or made; the argument is its name"))
                    .accessibilityIdentifier("step.file")
                }
            }
        }
        .scrollIndicators(.hidden)
        .sheet(item: $shownFile) { file in FilePreviewSheet(path: file.path, close: { shownFile = nil }) }
    }
}

/// A call that handed work to a helper, as its row says it (items 3999 and 4407): the bot asked, or a plain helper's job,
/// how the helper stands and how long it has worked, with a ✓ once it is done. It says the state of the helper's own run,
/// not of the call, which comes back at once when it does not wait.
private struct HandOverLine: View {
    let handed: HandOver
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize

    var body: some View {
        let large: Bool = dynamicTypeSize.isAccessibilitySize
        // At work it wears its state's ink; an end is told in the quiet one, a failure too, as every step's is.
        let ink: Color? = handed.phase.flatMap { $0.isLive ? helperInk($0) : nil }
        let layout: AnyLayout = large
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 0)) : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: Space.xxs))
        HStack(spacing: Space.xs) {
            Symbol(name: "person.2", context: .tool).foregroundStyle(ink ?? Tone.secondary)
                .iconSlot()
            layout {
                Text(handOverName(handed)).textRole(.footnote).fontWeight(.medium).foregroundStyle(Tone.text)
                    .lineLimit(large ? 4 : 1)
                Text(large ? handOverState(handed) : "· " + handOverState(handed)).textRole(.footnote)
                    .foregroundStyle(ink ?? Tone.tertiary)
                    .lineLimit(1).fixedSize().layoutPriority(1)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if let start = handed.startedAt {
                HelperClock(start: Date(timeIntervalSince1970: start), end: handed.endedAt.map(Date.init(timeIntervalSince1970:)))
            }
            if handed.phase == .done { Symbol(name: "checkmark", context: .status).foregroundStyle(ChangeTone.addedSign) }
        }
        .multilineTextAlignment(.leading)
    }
}

/// A picture a tool returned (a screenshot, or one the run made), loaded over the phone's key once it shows; a tap shows
/// it whole. Nothing stands behind it: its edge is a hair's line round the picture itself, and while it loads there is a
/// spinner alone (item 4316). `label` is what VoiceOver and the whole picture's sheet call it.
struct DaemonImageThumb: View {
    let name: String
    let label: String
    let size: ThumbSize
    @Environment(AppModel.self) private var model: AppModel
    @State private var image: UIImage?
    @State private var whole: Bool = false

    var body: some View {
        Button {
            whole = image != nil
        } label: {
            drawn.contentShape(rounded(Radius.inner))
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
        .task(id: name) { image = await model.image(named: name) }
        .sheet(isPresented: $whole) {
            if let image {
                ZoomableImage(image: image, label: label, pulledDown: nil)
                    .ignoresSafeArea(edges: .bottom)
                    .inspectorSheet(title: label, close: { whole = false })
            }
        }
    }

    @ViewBuilder private var drawn: some View {
        if let image {
            picture(image)
                .clipShape(rounded(Radius.inner))
                .overlay { rounded(Radius.inner).strokeBorder(Tone.separator, lineWidth: Metric.hair) }
        } else {
            ProgressView().controlSize(.small).frame(width: size.height * 4 / 3, height: size.height)
        }
    }

    @ViewBuilder private func picture(_ image: UIImage) -> some View {
        let width: CGFloat = size.width(of: image.size)
        switch size {
        case .made:
            Image(uiImage: image).resizable().scaledToFill().frame(width: width, height: size.height, alignment: .top)
        case .alone:
            // The frame is the picture's own shape: a wider one showed as a box behind it.
            Image(uiImage: image).resizable().aspectRatio(max(0.1, image.size.width / max(1, image.size.height)), contentMode: .fit)
                .frame(maxWidth: min(width, image.size.width), maxHeight: min(size.height, image.size.height))
        }
    }
}

/// A finished stretch of work as one line (plan §4.1): "Worked for 2 dk 14 sn · read 3 files, ran 2 commands";
/// a stretch with a failed step is drawn open.
struct WorkFoldView: View {
    let fold: WorkFold
    let row: (TranscriptItem) -> AnyView
    @State private var open: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.locale) private var locale: Locale
    @Environment(\.transcriptPinned) private var transcriptPinned
    @Environment(\.transcriptHold) private var transcriptHold: TranscriptHold?

    init(fold: WorkFold, row: @escaping (TranscriptItem) -> AnyView) {
        self.fold = fold
        self.row = row
        _open = State(initialValue: fold.startsOpen)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            Button {
                transcriptPinned?.wrappedValue = false
                transcriptHold?.tapped(opened: !open)
                open.toggle()
            } label: {
                HStack(spacing: Space.xs) {
                    Text(foldWords(fold, locale: locale)).textRole(.footnote).foregroundStyle(Tone.secondary).tabularNumbers()
                        .multilineTextAlignment(.leading)
                    Symbol(name: "chevron.right", context: .status).foregroundStyle(Tone.glyph).rotationEffect(.degrees(open ? 90 : 0))
                    Spacer(minLength: 0)
                }
                .padding(.vertical, Space.xxs)
                .frame(minHeight: Metric.stepRow)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .haptic(.selection, trigger: open)
            .accessibilityLabel(foldWords(fold, locale: locale))
            .accessibilityValue(open ? String(localized: "Expanded", comment: "VoiceOver value of an open disclosure") : String(localized: "Collapsed", comment: "VoiceOver value of a closed disclosure"))
            .accessibilityHint(
                fold.versions > 0 ? ""
                    : open ? String(localized: "Hides the steps", comment: "VoiceOver hint of an open work-log group")
                    : String(localized: "Shows the steps", comment: "VoiceOver hint of a closed work-log group"))
            .accessibilityIdentifier(fold.versions > 0 ? "answer.versions" : "work.fold")
            if open {
                VStack(alignment: .leading, spacing: Space.xs) {
                    ForEach(TranscriptBlock.of(fold.items)) { block in
                        switch block {
                        case .item(let item): row(item)
                        case .steps(let rows): StepRun(rows: rows)
                        }
                    }
                }
                .transition(.opacity)
            } else {
                // The fold hides steps, never their pictures (item 3999).
                let pictures: [String] = stepPictures(
                    fold.items.compactMap { if case .tool(let entry) = $0 { entry } else { nil } }, leavesMade: true)
                if !pictures.isEmpty { PictureStrip(names: pictures).padding(.vertical, Space.xxs) }
            }
        }
        .animation(motionAnimation(.disclosure, reduceMotion: reduceMotion), value: open)
    }
}

/// The stage the Plan disclosure can substantiate; it never replaces the run's stored state.
enum PlanRunState: String, Sendable {
    case running, done, failed, cancelled, blocked, ending, queued, partial, unverified, waiting, unknown

    init(status: String?, reason: String?, live: Bool, finished: EventRecord?, parentRunId: String?) {
        if endedWaitingOnOwner(status: status, endReason: reason, parentRunId: parentRunId, finished: finished) {
            self = .waiting
        } else if let status, ["done", "cancelled", "failed"].contains(status) {
            self = Self.outcome(status, reason: reason)
        } else if let finished {
            self = Self.outcome(finished.data["status"]?.string, reason: finished.data["end_reason"]?.string)
        } else if live, let status, ["running", "blocked", "ending", "queued"].contains(status) {
            self = Self(rawValue: status) ?? .unknown
        } else {
            self = .unknown
        }
    }

    private static func outcome(_ status: String?, reason: String?) -> Self {
        guard let status, ["done", "cancelled", "failed"].contains(status) else { return .unknown }
        if endedPartial(status: status, endReason: reason) { return .partial }
        if endedUnverified(status: status, endReason: reason) { return .unverified }
        return Self(rawValue: shownStatus(status, endReason: reason)) ?? .unknown
    }
}

/// Facts shared by the plan sheet and its compact menu line. A pending step is not evidence that it is at work;
/// a failed step from earlier is not the reason a run ended. Only one explicitly active step locates the run.
struct PlanProgress: Equatable, Sendable {
    let done: Int
    let total: Int
    let runState: PlanRunState
    let activeStep: Int?

    init(steps: [PlanStep], runState: PlanRunState) {
        done = steps.filter { $0.status == "done" }.count
        total = steps.count
        self.runState = steps.isEmpty ? .unknown : runState
        let indices = steps.indices.filter { steps[$0].status == "in_progress" }
        activeStep = indices.count == 1 ? indices[0] + 1 : nil
    }

    var stateWords: String? {
        switch runState {
        case .running:
            activeStep.map { String(localized: "Working on step \($0)", comment: "Plan sheet: the step the run works on; the argument is its number") }
        case .failed:
            activeStep.map { String(localized: "Failed at step \($0)", comment: "Plan sheet: the run failed at a step; the argument is its number") }
                ?? String(localized: "The task failed", comment: "Plan sheet: the run failed")
        case .cancelled:
            activeStep.map { String(localized: "Stopped at step \($0)", comment: "Plan sheet: the run was stopped at a step; the argument is its number") }
                ?? String(localized: "Stopped", comment: "Plan sheet: the run was stopped")
        case .done: String(localized: "The task is done", comment: "Plan sheet: the run ended done")
        case .blocked: String(localized: "Blocked", comment: "Plan: the run is blocked")
        case .ending: String(localized: "Finishing", comment: "Plan: the run is ending")
        case .queued: String(localized: "Waiting to start", comment: "Work line: a queued run has not started")
        case .partial: ChatStatus.partlyDone.word
        case .unverified: ChatStatus.notVerified.word
        case .waiting: ChatStatus.waitingOnYou.word
        case .unknown: nil
        }
    }

    /// A mark for display only. Do not mark an unconfirmed step done, failed, or still happening.
    func mark(for step: PlanStep, at number: Int) -> String? {
        guard step.status == "in_progress" else { return step.status }
        guard activeStep == number else { return nil }
        switch runState {
        case .running: return "in_progress"
        case .failed: return "failed"
        case .cancelled: return "stopped"
        default: return nil
        }
    }

    var countWords: String {
        String(localized: "\(done) of \(total) done", comment: "Plan sheet head; the arguments are the steps done and all steps")
    }

    /// The menu's narrow line: the count, and under it the stage, which would otherwise break in its middle.
    var detail: String {
        [countWords, stateWords].compactMap { $0 }.joined(separator: "\n")
    }
}

/// An ask that ended, where it was asked: what was decided and by whom. A refusal is a notice, anything else an event
/// (items 3783 and 3806); neither is tappable.
struct AskAnchorRow: View {
    let anchor: AskAnchor

    @ViewBuilder var body: some View {
        if anchorStandsAsNotice(status: anchor.status, severity: anchor.severity) {
            ChatNotice(title: anchorWords(anchor), lines: [], titleIdentifier: nil, titleTraits: []) { EmptyView() }
        } else {
            ChatEvent(text: anchorWords(anchor))
        }
    }
}

/// Dot's note (a helper's report among them): Dot's own row, its face and the words, not the owner's bubble.
struct DotNoteRow: View {
    let text: String

    var body: some View {
        HStack(alignment: .top, spacing: Space.xs) {
            DotFace(size: 18).padding(.top, 2)
            Text(text).textRole(.footnote).foregroundStyle(Tone.secondary).textSelection(.enabled)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(String(localized: "Dot's note: \(text)", comment: "VoiceOver: a note of Dot's in the chat; the argument is its words"))
    }
}

/// A short line in a task's history. A link to its chat keeps the result row's hit area and chevron;
/// a recorded hold or release is just text, never an action.
struct TaskHistoryRow: View {
    let text: String
    let open: (() -> Void)?

    @ViewBuilder var body: some View {
        if let open {
            Button(action: open) {
                line.frame(minHeight: Metric.hit).contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(text)
            .accessibilityAddTraits(.isButton)
        } else {
            line.accessibilityElement(children: .ignore).accessibilityLabel(text).accessibilityAddTraits(.isStaticText)
        }
    }

    private var line: some View {
        HStack(alignment: .center, spacing: Space.xs) {
            DotFace(size: 18).accessibilityHidden(true)
            Text(verbatim: text).textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(1).truncationMode(.tail)
                .frame(maxWidth: .infinity, alignment: .leading)
            if open != nil {
                Symbol(name: "chevron.right", context: .chevron).foregroundStyle(Tone.glyph).accessibilityHidden(true)
            }
        }
    }
}

/// A helper's report (item 2329): one line, "A helper reported back" under Dot's face, or "Scout reported back" under
/// the bot's own when a bot's reply is the report (item 2899); a tap opens the report as the helper wrote it, drawn with
/// the chat's Markdown. Folded at first, as a step is: the report is for the run that asked, and the answer that follows
/// it says what came of it.
struct HelperReportRow: View {
    let report: HelperReport
    let look: AgentLook?
    @Environment(\.transcriptPinned) private var transcriptPinned
    @Environment(\.transcriptHold) private var transcriptHold: TranscriptHold?
    @State private var open: Bool = false

    var body: some View {
        let head: String = helperReportHead(report)
        VStack(alignment: .leading, spacing: Space.xs) {
            Button {
                open.toggle()
                transcriptPinned?.wrappedValue = false
                transcriptHold?.tapped(opened: open)
            } label: {
                HStack(spacing: Space.xs) {
                    if let agentId = report.agentId {
                        BotFace(id: agentId, look: look, size: 18)
                    } else {
                        DotFace(size: 18)
                    }
                    Text(head).textRole(.footnote).foregroundStyle(Tone.secondary)
                    Spacer(minLength: Space.xs)
                    Symbol(name: open ? "chevron.up" : "chevron.down", context: .chevron).foregroundStyle(Tone.glyph)
                }
                .padding(.vertical, Space.xxs)
                .frame(minHeight: Metric.stepRow)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityAddTraits(.isButton)
            .accessibilityValue(open ? String(localized: "Open", comment: "VoiceOver: a folded row is open") : String(localized: "Folded", comment: "VoiceOver: a folded row is closed"))
            .accessibilityIdentifier("helperReport.head")
            if open {
                AnswerBody(markdown: report.report, writing: false)
                    .padding(.leading, 18 + Space.xs)
                    .accessibilityIdentifier("helperReport.body")
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// A work order that came back to the run that gave it (item 2451): one folded line, who worked on it, its title and how
/// it ended ("Research Desk finished: …  · waits for review"); a tap opens the agent's own words. The line is laid out as
/// the chat's other cards (item 2760): the face of the bot that worked on it (`look` its own; Dot's face for a report
/// written before the bot's id was kept), the line on one line cut at its end, the chevron centred beside it. The words
/// are drawn with the chat's Markdown (`AnswerBody`), as the bot's answer is in its own chat.
struct WorkReportRow: View {
    let report: WorkReport
    let look: AgentLook?
    @Environment(\.transcriptPinned) private var transcriptPinned
    @Environment(\.transcriptHold) private var transcriptHold: TranscriptHold?
    @State private var open: Bool = false

    var body: some View {
        let head: String = workReportHead(report)
        VStack(alignment: .leading, spacing: Space.xs) {
            Button {
                open.toggle()
                transcriptPinned?.wrappedValue = false
                transcriptHold?.tapped(opened: open)
            } label: {
                HStack(alignment: .center, spacing: Space.xs) {
                    if let agentId = report.agentId {
                        BotFace(id: agentId, look: look, size: 18)
                    } else {
                        DotFace(size: 18)
                    }
                    Text(head).textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(1).truncationMode(.tail)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    Symbol(name: open ? "chevron.up" : "chevron.down", context: .chevron).foregroundStyle(Tone.glyph)
                }
                .padding(.vertical, Space.xxs)
                .frame(minHeight: Metric.stepRow)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(head)
            .accessibilityAddTraits(.isButton)
            .accessibilityValue(open ? String(localized: "Open", comment: "VoiceOver: a folded row is open") : String(localized: "Folded", comment: "VoiceOver: a folded row is closed"))
            .accessibilityIdentifier("workReport.head")
            if open {
                AnswerBody(markdown: report.report, writing: false)
                    .padding(.leading, 18 + Space.xs)
                    .accessibilityIdentifier("workReport.body")
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// A member's late reply in a group chat (item 2912) as its own message, where a grey folded line stood: the member's
/// face and name over its words, in the chat's bubble and Markdown (`AnswerBody`, which makes the files it names chips),
/// as a bot's answer in its own chat is drawn.
struct MemberMessageRow: View {
    let report: HelperReport
    let look: AgentLook?

    var body: some View {
        let name: String = report.agentName ?? ""
        VStack(alignment: .leading, spacing: Space.xxs) {
            HStack(spacing: Space.xs) {
                BotFace(id: report.agentId ?? "", look: look, size: 20)
                Text(name).textRole(.label).fontWeight(.semibold).foregroundStyle(Tone.secondary)
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(name)
            .accessibilityAddTraits(.isHeader)
            DotBubble(blank: report.report.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty) {
                AnswerBody(markdown: report.report, writing: false)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityIdentifier("memberMessage")
    }
}

/// The folded line of a helper's report (item 2899), the web's `reportNote` title: the bot's name when a bot's reply is
/// the report, else "A helper".
func helperReportHead(_ report: HelperReport) -> String {
    guard let name = report.agentName else {
        return String(localized: "A helper reported back", comment: "Chat: a helper that worked in the background brought its report; tap to read it")
    }
    return String(localized: "\(name) reported back", comment: "Chat: a bot's reply to a message came after the call returned; the argument is the bot's name; tap to read it")
}

/// The folded line of a work order that came back (item 2451), the web's `workReportHead`: the agent, the order's title and
/// how its attempt ended, then that it waits for the lead's review.
func workReportHead(_ report: WorkReport) -> String {
    let agent: String = report.agent
    let title: String = shortTitle(report.orderTitle)
    let ended: String =
        switch report.endedAs {
        case "done": String(localized: "\(agent) finished: \(title)", comment: "Chat: a work order came back done; the arguments are the agent and the order's title")
        case "failed": String(localized: "\(agent) failed: \(title)", comment: "Chat: a work order came back failed; the arguments are the agent and the order's title")
        case "cancelled": String(localized: "\(agent) was stopped: \(title)", comment: "Chat: a work order's attempt was stopped; the arguments are the agent and the order's title")
        case "handed_back": String(localized: "\(agent) handed back: \(title)", comment: "Chat: an agent handed a work order back unfinished; the arguments are the agent and the order's title")
        default: String(localized: "\(agent) is stuck: \(title)", comment: "Chat: a work order's run never started, was lost or ran past its time; the arguments are the agent and the order's title")
        }
    return String(localized: "\(ended) · waits for review", comment: "Chat: a work order that came back waits for the lead's review; the argument is how it ended")
}

/// The line of one of the owner's bots whose run ended other than done (item 2719, the web's `timeline.botFailed` and
/// `timeline.botStopped`): "Scout failed" or "Scout was stopped". `status` is `failed` or `cancelled`.
func agentEndedWords(name: String, status: String) -> String {
    status == "failed"
        ? String(localized: "\(name) failed", comment: "Chat: one of the owner's bots, run on a part the chat handed it, ended failed; the argument is the bot's name")
        : String(localized: "\(name) was stopped", comment: "Chat: one of the owner's bots, run on a part the chat handed it, was stopped; the argument is the bot's name")
}

/// The line of a summary of the older messages that may have lost some of them (item 3762).
func summaryFlawWords(_ flaw: SummaryFlaw) -> String {
    switch flaw {
    case .unwritten:
        String(localized: "Dot could not summarise the earlier messages and kept only the newest of them", comment: "Chat: the chat grew long and no model could write a summary of its older part")
    case .unsure:
        String(localized: "Earlier messages were summarised; something in the summary may be missing or wrong", comment: "Chat: the chat grew long and the check of the summary of its older part found a problem")
    }
}

/// The line of a run whose model could not answer (item 2317, the web's `timeline.modelSwitched`): the model chosen, why,
/// and the one Dot went on with, so that the chat never names the model chosen while another does the work.
func modelSwitchWords(from: String, to: String, reason: String, label: (String) -> String) -> String {
    // The names the pickers show (item 3806), never the raw references, unless two services offer the same name: then
    // only the references tell them apart.
    let names: (from: String, to: String) = label(from) == label(to) ? (from, to) : (label(from), label(to))
    let why: String = modelSwitchReason(reason)
    return why.isEmpty
        ? String(localized: "\(names.from) cannot answer; Dot goes on with \(names.to)", comment: "Chat: the run's model could not answer and Dot switched; the arguments are the two models")
        : String(
            localized: "\(names.from) cannot answer (\(why)); Dot goes on with \(names.to)",
            comment: "Chat: the run's model could not answer and Dot switched; the arguments are the model chosen, why, and the model now used")
}

/// Why the run's model was replaced, in the app's language: the reasons the daemon's loop moves a run to a standby model
/// for (`agent/loop.py` `_cannot_answer`); another reason as the daemon says it.
func modelSwitchReason(_ reason: String) -> String {
    switch reason {
    case "quota exhausted": String(localized: "its quota is used up", comment: "Why a model cannot answer: the provider's quota is spent (add credit there)")
    case "out of credits": String(localized: "its credits are spent", comment: "Why a model cannot answer: the account's credits are spent")
    case "usage window spent": String(localized: "the plan's usage window is spent", comment: "Why a model cannot answer: the plan's usage window is used up until it resets")
    case "rate limited": String(localized: "too many requests", comment: "Why a model cannot answer: the provider's rate limit")
    case "its replies stayed empty": String(localized: "its replies stayed empty", comment: "Why a model was replaced: it answered with nothing")
    case "its service's content filter stopped the reply":
        String(localized: "its service's content filter stopped the reply", comment: "Why a model was replaced: the provider's filter blocked the reply")
    case "it declined the task": String(localized: "it declined the task", comment: "Why a model was replaced: it refused the task")
    default: reason
    }
}

/// The notice a run's `scope_add` leaves in the chat (items 2215 and 3807): the program, the hosts it added under it, and
/// Remove, which takes them back out of the program's scope; Removed (or Already removed, when nothing was left) then
/// stands in the button's place. It has the chat's one shape for a notice (`ChatNotice`).
struct ScopeAddedRow: View {
    let scope: AddedScope
    @Environment(AppModel.self) private var model: AppModel
    @State private var state: RemoveState = .idle

    enum RemoveState: Equatable {
        case idle
        case removing
        case removed(any: Bool)
        case failed(String)
    }

    var body: some View {
        ChatNotice(
            title: String(localized: "Scope added: \(scope.program)", comment: "Chat: a task added hosts to a bug bounty program's scope; the argument is the program"),
            lines: scopeNoticeLines(hosts: scope.hosts, state: state), titleIdentifier: "chat.scopeAdded", titleTraits: [],
            actions: {
                switch state {
                case .removed: EmptyView()
                case .idle, .removing, .failed:
                    Button(String(localized: "Remove", comment: "Chat: takes the hosts a task added back out of the program's scope")) { Task { await remove() } }
                        .buttonStyle(NoticeButtonStyle())
                        .noticeActions()
                        .disabled(state == .removing)
                        .accessibilityHint(String(localized: "Takes these hosts out of the program's scope", comment: "VoiceOver: what Remove on a scope line does"))
                }
            })
    }

    private func remove() async {
        state = .removing
        switch await model.write({ api throws(DaemonRequestError) in try await api.removeScopeHosts(program: scope.program, hosts: scope.hosts) }) {
        case .success(let done): state = .removed(any: !done.removed.isEmpty)
        case .failure(let box): state = .failed(failureWords(box.failure))
        }
    }
}

/// What the scope notice says under its title (pure): the hosts, and once Remove was tapped, what came of it.
func scopeNoticeLines(hosts: [String], state: ScopeAddedRow.RemoveState) -> [NoticeLine] {
    let added: NoticeLine = NoticeLine(text: hosts.joined(separator: ", "), identifier: nil)
    switch state {
    case .idle, .removing: return [added]
    case .removed(any: true):
        return [added, NoticeLine(text: String(localized: "Removed", comment: "Chat: the scope line after Remove took its hosts out"), identifier: nil)]
    case .removed(any: false):
        return [added, NoticeLine(text: String(localized: "Already removed", comment: "Chat: the scope line after Remove found nothing left to take out"), identifier: nil)]
    case .failed(let words): return [added, NoticeLine(text: words, identifier: nil)]
    }
}

/// The reactions that stand on a run's final answer (plan §24, item 2571): one chip each, a tap taking it back; nothing
/// when none stands. No copy, no menu and no time under the answer: a long press opens its copy and its reactions
/// (`MessageFocus`, item 2449) and a drag of the chat to the left shows its time (item 2450).
struct StandingReactions: View {
    let on: Set<String>
    let toggle: (ReactionKind) -> Void

    var body: some View {
        let standing: [ReactionKind] = ReactionKind.allCases.filter { on.contains($0.rawValue) }
        if !standing.isEmpty {
            HStack(spacing: Space.xs) {
                ForEach(standing) { reaction in
                    Button { toggle(reaction) } label: {
                        Text(reaction.emoji).font(.footnote).padding(.horizontal, Space.xs).frame(minHeight: Metric.toolRow)
                            .background(Tone.nested, in: Capsule())
                            .frame(minWidth: Metric.hit, minHeight: Metric.hit)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(String(localized: "Remove reaction: \(reaction.meaning)", comment: "VoiceOver: takes a reaction off; the argument is its meaning"))
                }
                Spacer(minLength: 0)
            }
        }
    }
}

/// The model's thinking of a step, a row of the stretch of work (items 1769 and 1880): one folded line in every state,
/// "Thinking" with its shimmer while it is written, its first sentence in the quiet ink once the step is stored; a tap
/// opens the whole of it in a box that scrolls in itself past 210 pt, the transcript staying where it is.
struct ThoughtRow: View {
    let text: String
    let live: Bool
    @State private var open: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.transcriptPinned) private var transcriptPinned
    @Environment(\.transcriptHold) private var transcriptHold: TranscriptHold?

    init(text: String, live: Bool) { self.init(text: text, live: live, startsOpen: false) }

    init(text: String, live: Bool, startsOpen: Bool) {
        self.text = text
        self.live = live
        _open = State(initialValue: startsOpen)
    }

    var body: some View {
        // The preview the folded row shows, and VoiceOver says with its name (item 4009); nothing once opened,
        // where the whole thought stands under its name. Read once for both.
        let folded: String? = open ? nil : thoughtPreview(text, live: live)
        return VStack(alignment: .leading, spacing: 0) {
            Button {
                transcriptPinned?.wrappedValue = false
                transcriptHold?.tapped(opened: !open)
                open.toggle()
            } label: {
                HStack(spacing: Space.xs) {
                    Symbol(name: "brain", context: .tool).foregroundStyle(Tone.tertiary).iconSlot()
                    // Folded it shows a line of what was thought (item 3999, the owner's word of 2026-12-23), opened its name.
                    let words: String = folded ?? name
                    if live {
                        Text(words).textRole(.footnote).lineLimit(1).modifier(Shimmer())
                    } else {
                        Text(words).textRole(.footnote).lineLimit(1).foregroundStyle(Tone.secondary)
                    }
                    Spacer(minLength: Space.xs)
                    Symbol(name: "chevron.down", context: .status).foregroundStyle(Tone.glyph).rotationEffect(.degrees(open ? 180 : 0))
                }
                .padding(.vertical, Space.xxs)
                .frame(minHeight: Metric.stepRow)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .haptic(.selection, trigger: open)
            .accessibilityLabel(
                folded.map {
                    String(localized: "\(name): \($0)", comment: "VoiceOver: a folded thought; its name, then its first line")
                } ?? name
            )
            .accessibilityIdentifier("thought.row")
            .accessibilityValue(open ? String(localized: "Expanded", comment: "VoiceOver value of an open disclosure") : String(localized: "Collapsed", comment: "VoiceOver value of a closed disclosure"))
            .accessibilityHint(String(localized: "Shows the whole thinking", comment: "VoiceOver hint of a thinking row"))
            if open {
                ThoughtBox(text: text, live: live)
            }
        }
        .animation(motionAnimation(.disclosure, reduceMotion: reduceMotion), value: open)
    }

    private var name: String {
        live
            ? String(localized: "Thinking", comment: "Capsule: the run's model is thinking")
            : String(localized: "Thought", comment: "Work log: a step's thinking, folded")
    }
}

/// The whole of a thought under its opened row, in a box that scrolls in itself past 210 pt.
struct ThoughtBox: View {
    let text: String
    let live: Bool

    var body: some View {
        Group {
            if OutputBox.isLong(text) {
                OutputBox(text: text, role: .footnote, points: 0, ink: Tone.secondary, anchorsAtEnd: live)
            } else {
                Text(thoughtWords(text)).textRole(.footnote).foregroundStyle(Tone.text).textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .iconSlotIndent()
        .padding(.bottom, Space.s)
        .transition(.opacity)
    }
}

/// Dot's own tools carry its saved face, as large as the tool symbols on the rows around it (item 3811) and scaled with
/// the text as they are. It is a mark at every text size (item 3970): the size crosses `BotFaceDrawing.markSize` a
/// quarter of the way up the text sizes, and the small treatment must not fall away there.
struct DotMark: View {
    @ScaledMetric(relativeTo: .footnote) private var size: CGFloat = SymbolContext.tool.iconSize

    var body: some View {
        DotFace(size: size, mark: true)
            .accessibilityHidden(true)
    }
}

/// The ink of a helper's state on its row: blue while it works, amber while it waits on the owner, red once it failed,
/// grey once it ended (item 1957). Pure.
func helperInk(_ state: HelperState) -> Color {
    switch state {
    case .working, .stopping: Tone.live
    case .waitingOnYou: Tone.warn
    case .failed: Tone.failure
    case .done, .stopped: Tone.tertiary
    }
}

/// A clock of a helper's time, ticking from its start while it works (`end` nil), fixed once it ended.
/// Fixed, it has no timeline, which would draw the same words each second for as long as its row stands (item 4305).
struct HelperClock: View {
    let start: Date
    let end: Date?

    var body: some View {
        Group {
            if let end {
                words(to: end)
            } else {
                // Ticks counted from the start: a schedule from `.now` began again at every drawing.
                TimelineView(.periodic(from: start, by: 1)) { context in words(to: context.date) }
            }
        }
        .accessibilityHidden(true)
    }

    private func words(to date: Date) -> some View {
        Text(elapsedWords(from: start, to: date)).textRole(.label).foregroundStyle(Tone.tertiary)
            .tabularNumbers().lineLimit(1).fixedSize()
    }
}
