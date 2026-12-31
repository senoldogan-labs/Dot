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

/// One helper as every helper row draws it (owner 2026-11-28: under the chat, This chat › Helpers and the Helpers
/// sheet are one row): its facts, the face it wears (`look`, its bot's, `nil` for the face of its id's hue) and, where
/// the row shows it, what it does now as a quiet third line.
struct HelperRowLine: Identifiable, Equatable, Sendable {
    let facts: HelperRowFacts
    let look: AgentLook?
    /// What it does now in plain words ("Browser snapshot", "Waiting for a helper"); `nil` where the row shows no step.
    let doing: String?

    var id: String { facts.id }
}

/// What heads a helper's row (items 2760 and 4407): the bot's name the daemon sent, else a plain helper's job, and its
/// role word when it has none. Never its provider or model.
func helperName(_ facts: HelperRowFacts) -> String {
    facts.headline.isEmpty ? String(localized: "helper.role", defaultValue: "Helper", comment: "Helper row: who works on a helper that is no bot of the owner's") : facts.headline
}

/// The look of the bot `id` among `agents`; `nil` for one that is no bot (a plain helper's run) or has none.
func lookOf(_ id: String, in agents: [AgentSummary]) -> AgentLook? {
    agents.first { $0.record.id == id }?.record.look
}

/// The row of `facts` with no step line (This chat, the owner's reference). Pure.
func helperRowLine(_ facts: HelperRowFacts, agents: [AgentSummary]) -> HelperRowLine {
    HelperRowLine(facts: facts, look: lookOf(facts.actorId, in: agents), doing: nil)
}

/// The row of `facts` with what it does now as its last line (under the chat and in the Helpers sheet): its step,
/// "Starting…" before its first, none once it ended. Pure.
func helperRowLineWithStep(_ facts: HelperRowFacts, agents: [AgentSummary]) -> HelperRowLine {
    let doing: String? = facts.step.map { stepWords(tool: $0.tool, target: $0.target) } ?? (facts.phase.isLive ? ChatStatus.starting.word : nil)
    return HelperRowLine(facts: facts, look: lookOf(facts.actorId, in: agents), doing: doing)
}

/// The line over the helpers of a chat, under the chat and in the sheet (items 2896 and 4407): how many work at once.
/// `nil` while fewer than two do: one needs no such line. Pure.
func helpersAtWorkWords(_ count: Int) -> String? {
    guard count >= 2 else { return nil }
    return String(localized: "\(count) helpers at work", comment: "Over the rows of a chat's helpers: how many work at once, two or more; the argument is how many")
}

/// The elapsed time of a run in the app's one duration shape ("41 dk 15 sn", §19).
func elapsedWords(from start: Date, to end: Date) -> String {
    durationWords(Int(end.timeIntervalSince(start)), locale: .current)
}

/// The one helper row (the owner's reference of 2026-11-28; item 2760, who works on it): the face of the bot at work with
/// a dot in its state's ink at its corner, its name on one line, "· Working" in that ink, a live tabular clock and a
/// chevron that opens its chat; under them, in grey, the job and, where given, what it does now. A plain helper's job
/// heads its row on two lines, its state under it (item 4407). No provider, model or level. A row that can stop its
/// helper (`stop`) ends in a Stop glyph of the row's scale in the secondary ink, a 44 pt target, as the app's other stops
/// are drawn (no filled red square). At the accessibility sizes the name takes three lines and the clock its own.
struct HelperRowView: View {
    let line: HelperRowLine
    /// Where the row stands, for the tests: `helper` in a sheet, `chat.helper` under a chat, which a sheet may cover.
    let place: String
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
                        // name into broken wraps ("Yardı / mcı"). So it does under a job, which is longer than a name.
                        if large || facts.job == nil {
                            Text(name).textRole(.footnote).fontWeight(.medium).foregroundStyle(Tone.text)
                                .lineLimit(large ? 3 : 2).truncationMode(.tail).multilineTextAlignment(.leading)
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
                        if let job = facts.job {
                            // At the accessibility sizes the goal wraps whole: two lines still cut it on a small phone.
                            Text(job).textRole(.label).foregroundStyle(Tone.tertiary)
                                .lineLimit(large ? nil : 1).truncationMode(.tail)
                                .fixedSize(horizontal: false, vertical: true)
                                .accessibilityIdentifier(large ? "helper.wrappedLine" : "helper.oneLine")
                        }
                        if let doing = line.doing {
                            Text(doing).textRole(.label).foregroundStyle(Tone.tertiary)
                                .lineLimit(large ? nil : 1).truncationMode(.tail)
                                .fixedSize(horizontal: false, vertical: true)
                                .accessibilityIdentifier(large ? "helper.wrappedLine" : "helper.oneLine")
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
            .accessibilityIdentifier(place + ".row")
            if let stop, facts.phase.isLive { RowStop(name: name, identifier: place + ".stop", stop: stop) }
        }
    }
}

/// What VoiceOver says of a helper's row: who, how it stands, its job, what it does now. Pure.
func helperSpokenWords(_ line: HelperRowLine) -> String {
    [helperName(line.facts), line.facts.phase.word, line.facts.job, line.doing].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: ", ")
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
                    faceId: facts.actorId, look: line.look, title: helperName(facts), detail: facts.job,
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

/// The helpers of a chat at work, under its live line and whether or not a run of the chat's own works (item 4407, the
/// owner's word of 2026-12-29): a row for each, a tap to its chat and its Stop. A group chat may have many members at work
/// and stays a chat: three rows stand (`mostHelperRows`), and the line over them says how many work and opens the sheet
/// that lists them all.
struct ChatHelpers: View {
    let atWork: HelpersAtWork
    let agents: [AgentSummary]
    /// The runs whose Stop the owner pressed here.
    let stopsAsked: Set<String>
    let open: (HelperView) -> Void
    let stop: (HelperView) -> Void
    let openAll: () -> Void
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let words = helpersAtWorkWords(atWork.count) {
                Button(action: openAll) {
                    HStack(spacing: Space.xs) {
                        Text(words).textRole(.footnote).foregroundStyle(Tone.secondary).tabularNumbers()
                        Symbol(name: "chevron.right", context: .chevron).foregroundStyle(Tone.glyph)
                        Spacer(minLength: 0)
                    }
                    .frame(minHeight: Metric.hit)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(words)
                .accessibilityHint(String(localized: "Opens the list of this chat's helpers", comment: "VoiceOver hint of the line over the helpers at work in a chat"))
                .accessibilityIdentifier("chat.helpersAtWork")
            }
            ForEach(atWork.rows, id: \.runId) { helper in
                HelperRowView(
                    line: helperRowLineWithStep(helperRowFacts(helper, stopsAsked: stopsAsked), agents: agents),
                    place: "chat.helper", open: { open(helper) }, stop: { stop(helper) })
                    .transition(.opacity)
            }
        }
        .animation(motionAnimation(.message, reduceMotion: reduceMotion), value: atWork.rows.map(\.runId))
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
