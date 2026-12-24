import DotEngine
import SwiftUI

/// How a helper run stands (plan §18), from the engine's `HelperPhase`: every helper row says it with these words and
/// inks.
typealias HelperState = HelperPhase

extension HelperPhase {
    var word: String {
        switch self {
        case .working: String(localized: "Working", comment: "Status word: a run is at work")
        case .waitingOnYou:
            String(localized: "Waiting on you", comment: "Status word: a chat waits for the owner's approval or answer")
        case .stopping: String(localized: "Stopping…", comment: "Helper state: the owner pressed Stop, the helper has not ended yet")
        case .done: String(localized: "Done", comment: "Status word: the run finished")
        case .failed: String(localized: "Failed", comment: "Status word: the run failed")
        case .stopped: String(localized: "Stopped", comment: "Helper state: the helper ended because the owner stopped it")
        }
    }

    var tone: StatusTone {
        switch self {
        case .working, .stopping: .neutral
        case .waitingOnYou: .warn
        case .failed: .failure
        case .done, .stopped: .quiet
        }
    }
}

/// One helper as every helper row draws it (owner 2026-11-28: the in-chat group, This chat › Helpers and the Agents
/// sheet are one row): its facts, the face it wears (`look`, its bot's, `nil` for the face of its id's hue) and, where
/// the row shows it, what it does now as a quiet third line.
struct HelperRowLine: Identifiable, Equatable, Sendable {
    let facts: HelperRowFacts
    let look: AgentLook?
    /// What it does now in plain words ("Browser snapshot", "Waiting for a helper"); `nil` where the row shows no step.
    let doing: String?

    var id: String { facts.id }
}

/// Who works on a helper as its row names it (item 2760): the bot's name the daemon sent, else the role word of a plain
/// helper. Never its provider or model.
func helperName(_ facts: HelperRowFacts) -> String {
    facts.name ?? String(localized: "helper.role", defaultValue: "Helper", comment: "Helper row: who works on a helper that is no bot of the owner's")
}

/// The look of the bot `id` among `agents`; `nil` for one that is no bot (a plain helper's run) or has none.
func lookOf(_ id: String, in agents: [AgentSummary]) -> AgentLook? {
    agents.first { $0.record.id == id }?.record.look
}

/// The row of `facts` with no step line (the in-chat group and This chat, the owner's reference). Pure.
func helperRowLine(_ facts: HelperRowFacts, agents: [AgentSummary]) -> HelperRowLine {
    HelperRowLine(facts: facts, look: lookOf(facts.actorId, in: agents), doing: nil)
}

/// The row of `facts` with what it does now as its third line (the Agents sheet): its step, "Starting…" before its
/// first, none once it ended. Pure.
func helperRowLineWithStep(_ facts: HelperRowFacts, agents: [AgentSummary]) -> HelperRowLine {
    let doing: String? = facts.step.map { stepWords(tool: $0.tool, target: $0.target) } ?? (facts.phase.isLive ? ChatStatus.starting.word : nil)
    return HelperRowLine(facts: facts, look: lookOf(facts.actorId, in: agents), doing: doing)
}

/// The line over the Agents sheet of a group chat (item 2896): how many of its members work at once, so that the rows
/// under it read as side by side. `nil` while fewer than two work: one member at work needs no such line. Pure.
func membersTogetherWords(_ helpers: [HelperView], stopsAsked: Set<String> = []) -> String? {
    let working: Int = helpers.filter { helperRowFacts($0, stopsAsked: stopsAsked).phase.isLive }.count
    guard working >= 2 else { return nil }
    return String(localized: "\(working) members are working at the same time", comment: "Agents sheet of a group chat: over the rows, how many of the team's members work at once; the argument is how many")
}

/// The elapsed time of a run in the app's one duration shape ("41 dk 15 sn", §19).
func elapsedWords(from start: Date, to end: Date) -> String {
    durationWords(Int(end.timeIntervalSince(start)), locale: .current)
}

/// The one helper row (the owner's reference of 2026-11-28, the in-chat group; item 2760, who works on it): the face of
/// the bot at work with a dot in its state's ink at its corner, its name on one line, "· Working" in that ink, a live
/// tabular clock and a chevron that opens its chat; under them, in grey, the job; where given, what it does now in the
/// same grey. No provider, model or level. A row that can stop its helper (`stop`, the Agents sheet) ends in a Stop
/// glyph of the row's scale in the secondary ink, a 44 pt target, as the app's other stops are drawn (no filled red
/// square). At the accessibility sizes the name takes three lines and the clock its own.
struct HelperRowView: View {
    let line: HelperRowLine
    let open: () -> Void
    /// `nil`: the row cannot stop its helper.
    let stop: (() -> Void)?
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @ScaledMetric(relativeTo: .footnote) private var face: CGFloat = 24

    var body: some View {
        let facts: HelperRowFacts = line.facts
        let large: Bool = dynamicTypeSize.isAccessibilitySize
        let name: String = helperName(facts)
        HStack(spacing: Space.xs) {
            Button(action: open) {
                HStack(alignment: .top, spacing: Space.s) {
                    BotFace(id: facts.actorId, look: line.look, size: face)
                        .overlay(alignment: .bottomTrailing) {
                            Circle().fill(helperInk(facts.phase)).frame(width: 8, height: 8)
                                .overlay(Circle().stroke(Tone.ground, lineWidth: 1.5)).offset(x: 2, y: 2)
                        }
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: Space.xxs) {
                        // At the accessibility sizes the status takes its own line: beside the name it squeezed the
                        // name into broken wraps ("Yardı / mcı").
                        if large {
                            Text(name).textRole(.footnote).fontWeight(.medium).foregroundStyle(Tone.text)
                                .lineLimit(3).truncationMode(.tail)
                            Text(facts.phase.word).textRole(.footnote).foregroundStyle(helperInk(facts.phase))
                                .lineLimit(2)
                        } else {
                            HStack(alignment: .firstTextBaseline, spacing: Space.xxs) {
                                Text(name).textRole(.footnote).fontWeight(.medium).foregroundStyle(Tone.text)
                                    .lineLimit(1).truncationMode(.tail)
                                    .layoutPriority(0)
                                Text("· " + facts.phase.word).textRole(.footnote).foregroundStyle(helperInk(facts.phase))
                                    .lineLimit(1).fixedSize().layoutPriority(1)
                            }
                        }
                        if !facts.title.isEmpty {
                            // At the accessibility sizes the goal wraps whole: two lines still cut it on a small phone.
                            Text(facts.title).textRole(.label).foregroundStyle(Tone.tertiary)
                                .lineLimit(large ? nil : 1).truncationMode(.tail)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        if let doing = line.doing {
                            Text(doing).textRole(.label).foregroundStyle(Tone.tertiary)
                                .lineLimit(large ? nil : 1).truncationMode(.tail)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        if large { HelperClock(start: facts.startedAt, end: facts.endedAt) }
                    }
                    Spacer(minLength: Space.xs)
                    if !large { HelperClock(start: facts.startedAt, end: facts.endedAt) }
                    Symbol(name: "chevron.right", context: .chevron).foregroundStyle(Tone.glyph)
                        .frame(height: face)
                }
                .padding(.vertical, Space.s)
                .frame(minHeight: Metric.hit)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(helperSpokenWords(line))
            .accessibilityHint(String(localized: "Opens the helper's chat", comment: "VoiceOver hint of a helper row"))
            .accessibilityAddTraits(.isButton)
            .accessibilityIdentifier("helper.row")
            if let stop, facts.phase.isLive { RowStop(name: name, identifier: "helper.stop", stop: stop) }
        }
    }
}

/// What VoiceOver says of a helper's row: who, how it stands, its job, what it does now. Pure.
func helperSpokenWords(_ line: HelperRowLine) -> String {
    [helperName(line.facts), line.facts.phase.word, line.facts.title, line.doing].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: ", ")
}

/// The Stop of a row whose work goes on: a glyph of the row's scale in the secondary ink on a 44 pt target, never a
/// filled square.
struct RowStop: View {
    /// What it stops, for VoiceOver.
    let name: String
    let identifier: String
    let stop: () -> Void

    var body: some View {
        Button(action: stop) {
            Symbol(name: "stop.circle", context: .row).foregroundStyle(Tone.secondary)
                .frame(width: Metric.hit, height: Metric.hit)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(String(localized: "Stop \(name)", comment: "VoiceOver: the Stop button of a helper row; the argument is the helper's title"))
        .accessibilityIdentifier(identifier)
    }
}

/// A row of a sheet about who works (item 3967: Helpers and This chat's tasks), as Home's rows are: the face at 40 pt,
/// a name on the first line, its job under it, and under both how it stands in that state's ink and what it does now.
struct WorkRow<Trailing: View>: View {
    let faceId: String?
    let look: AgentLook?
    let title: String
    let detail: String?
    let state: String
    let stateInk: Color
    let doing: String?
    @ViewBuilder let trailing: () -> Trailing
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @ScaledMetric(relativeTo: .body) private var face: CGFloat = 40

    var body: some View {
        let large: Bool = dynamicTypeSize.isAccessibilitySize
        HStack(alignment: .top, spacing: Space.s) {
            if let faceId { BotFace(id: faceId, look: look, size: face).accessibilityHidden(true) }
            VStack(alignment: .leading, spacing: 2) {
                HStack(alignment: .firstTextBaseline, spacing: Space.xs) {
                    Text(title).textRole(.body).fontWeight(.medium).foregroundStyle(Tone.text)
                        .lineLimit(large ? 3 : 1)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    trailing()
                }
                if let detail, !detail.isEmpty {
                    Text(detail).textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(large ? 4 : 2)
                }
                (Text(state).foregroundStyle(stateInk) + Text(verbatim: doing.map { " · " + $0 } ?? "").foregroundStyle(Tone.tertiary))
                    .textRole(.footnote).lineLimit(large ? 3 : 1)
            }
            .multilineTextAlignment(.leading)
        }
        .padding(.vertical, Space.s)
        .frame(maxWidth: .infinity, minHeight: Metric.hit, alignment: .leading)
        .contentShape(Rectangle())
    }
}

/// One helper in the Helpers sheet: a tap opens its chat, Stop stands beside one at work.
struct HelperSheetRow: View {
    let line: HelperRowLine
    let open: () -> Void
    let stop: () -> Void

    var body: some View {
        let facts: HelperRowFacts = line.facts
        HStack(alignment: .top, spacing: 0) {
            Button(action: open) {
                WorkRow(
                    faceId: facts.actorId, look: line.look, title: helperName(facts), detail: facts.title,
                    state: facts.phase.word, stateInk: helperInk(facts.phase), doing: line.doing
                ) { HelperClock(start: facts.startedAt, end: facts.endedAt) }
            }
            .buttonStyle(.plain)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(helperSpokenWords(line))
            .accessibilityHint(String(localized: "Opens the helper's chat", comment: "VoiceOver hint of a helper row"))
            .accessibilityAddTraits(.isButton)
            .accessibilityIdentifier("helper.row")
            if facts.phase.isLive { RowStop(name: helperName(facts), identifier: "helper.stop", stop: stop) }
        }
        .padding(.leading, Space.m)
        .padding(.trailing, facts.phase.isLive ? 0 : Space.m)
    }
}

/// The page of a sheet that is one card of rows (item 3967).
struct SheetCard<Content: View>: View {
    let header: String?
    @ViewBuilder let content: () -> Content

    var body: some View {
        ScrollView {
            GroupedSection(header: header, footer: nil) { content() }
                .padding(.horizontal, Space.gutter)
                .padding(.vertical, Space.xs)
                .readableColumn()
        }
    }
}

/// What still works for a chat after its run ended (plan §18): helpers released by a wait, background commands, loops.
enum BackgroundKind: Equatable, Sendable {
    case subagent
    case command
    case loop

    var word: String {
        switch self {
        case .subagent: String(localized: "Helper", comment: "Background work kind: a helper agent")
        case .command: String(localized: "Command", comment: "Background work kind: a shell command still running")
        case .loop: String(localized: "Loop", comment: "Background work kind: a repeating task of the chat")
        }
    }

    var symbol: String {
        switch self {
        case .subagent: "person.2"
        case .command: "terminal"
        case .loop: "arrow.triangle.2.circlepath"
        }
    }
}

struct BackgroundWork: Identifiable, Equatable, Sendable {
    let id: String
    let title: String
    let kind: BackgroundKind
}

/// One item of the background work sheet: icon, title, kind, chevron.
struct BackgroundWorkRow: View {
    let work: BackgroundWork
    let open: () -> Void

    var body: some View {
        Button(action: open) {
            HStack(spacing: Space.s) {
                Symbol(name: work.kind.symbol, context: .row).foregroundStyle(Tone.secondary).iconSlot()
                VStack(alignment: .leading, spacing: 2) {
                    Text(work.title).textRole(.footnote).fontWeight(.medium).foregroundStyle(Tone.text)
                    Text(work.kind.word).textRole(.label).foregroundStyle(Tone.tertiary)
                }
                Spacer(minLength: Space.xs)
                Symbol(name: "chevron.right", context: .chevron).foregroundStyle(Tone.glyph)
            }
            .padding(.vertical, Space.s)
            .frame(minHeight: Metric.hit)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel([work.title, work.kind.word].joined(separator: ", "))
        .accessibilityAddTraits(.isButton)
    }
}

#if DEBUG
    /// The helpers sheet of the gallery: the sample helpers, each stoppable; a Stop shows "Stopping…" at once. Debug
    /// only: the shipped sheet is `LiveAgentsSheet`, on the store (item 3601).
    struct AgentsSheet: View {
        let helpers: [HelperView]
        let close: () -> Void
        @State private var stopsAsked: Set<String> = []

        var body: some View {
            SheetCard(header: nil) {
                ForEach(helpers, id: \.runId) { helper in
                    HelperSheetRow(
                        line: helperRowLineWithStep(helperRowFacts(helper, stopsAsked: stopsAsked), agents: []), open: {},
                        stop: { stopsAsked.insert(helper.runId) })
                }
            }
            .inspectorSheet(title: String(localized: "Helpers", comment: "Title of the sheet of a chat's helpers"), close: close)
        }
    }

#endif
