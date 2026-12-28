import Foundation

// Developer mode's telling of a run's work (item 4096): one line for the whole run, above its first step, which holds the
// work once the run ended. A stretch of steps stays whole until a row that ends it.

/// What the line of a run's work says: the moment it has run since, or how long it took.
public enum RunSpan: Sendable, Equatable {
    case working(since: Double)
    case worked(seconds: Int)
    case stopped(seconds: Int)
    case continued(seconds: Int)
}

/// The line of a run's work, or of the work after a message the owner sent into the run. `parts` is what it holds once
/// the run ended, one part for each stretch another row ended; empty while the run works.
public struct RunLine: Sendable, Equatable {
    public let id: String
    public let span: RunSpan
    public let parts: [[TranscriptItem]]
    public let startsOpen: Bool

    public init(id: String, span: RunSpan, parts: [[TranscriptItem]], startsOpen: Bool) {
        self.id = id
        self.span = span
        self.parts = parts
        self.startsOpen = startsOpen
    }

    public var items: [TranscriptItem] { parts.flatMap { $0 } }
}

/// When a run began, when it ended (`nil` while it works) and whether the owner stopped it.
struct RunTimes: Equatable {
    let start: Double
    let end: Double?
    let stopped: Bool
}

/// The rows of one run in developer mode, filtered by `mode`, which is not Zen; `newest`: the chat holds no later run. A
/// message the owner sent into the run splits it once the run read it. Without `folds` the steps of a run that ended stay
/// where they stood while it worked (item 4375). Pure.
func flowed(
    _ built: [Built], run: String, times: RunTimes, mode: ToolCallMode, foldSteps: Bool, newest: Bool, folds: Bool
) -> [TranscriptItem] {
    let cuts: Set<String> = readMessages(built, ended: times.end != nil)
    // The thought being written is the live line's and a wait at work is the waiting line's: no steps yet.
    let steps: [Built] = times.end == nil ? built.filter { !saidByTheLine($0) } : built
    // Once the run ended its line holds the steps in Hide all too, folded: no live line is left to open them from.
    let held: ToolCallMode = times.end != nil && folds && mode == .hideAll ? .showAll : mode
    let shown: [Built] = speakingOnce(keepingPictures(steps) { $0.category == .compaction || shows($0.category, mode: held) })
    let segments: [[Built]] = split(shown, before: cuts)
    // A hidden step is still work the line times.
    let lined: [Int] = split(built, before: cuts).enumerated().filter { $1.contains(where: isStep) }.map(\.offset)
    let newestSummary: String? = shown.last { $0.category == .compaction }?.item.id
    var out: [TranscriptItem] = []
    for (index, segment) in segments.enumerated() {
        guard lined.contains(index) else {
            out += segment.map(\.item)
            continue
        }
        let opens: Bool = segment.first.map { cuts.contains($0.item.id) || $0.item.id == "u:\(run)" } ?? false
        let body: [Built] = Array(segment.dropFirst(opens ? 1 : 0))
        // The work goes over to a message when the run read it, which a long step can put off: the end of its row.
        let start: Double = index == 0 ? times.start : segment.first?.end ?? times.start
        let end: Double? = index + 1 < segments.count ? segments[index + 1].first?.end : times.end
        let seconds: Int = max(0, Int(((end ?? start) - start).rounded()))
        let span: RunSpan =
            end == nil
            ? .working(since: start)
            : times.stopped && index == segments.count - 1
                ? .stopped(seconds: seconds) : index == lined.first ? .worked(seconds: seconds) : .continued(seconds: seconds)
        if opens { out.append(segment[0].item) }
        let told: (parts: [[TranscriptItem]], rest: [TranscriptItem]) =
            times.end == nil || !folds ? ([], body.map(\.item)) : folded(body, keeping: newestSummary)
        let stopped: Bool = if case .stopped = span { true } else { false }
        // Hide successful is picked for the steps that failed, the only ones the line holds then.
        let failed: Bool = mode == .hideSuccessful && told.parts.joined().contains(where: isFailure)
        let startsOpen: Bool = mode != .hideAll && (!foldSteps || failed || (stopped && newest))
        out.append(.runLine(RunLine(id: "rl:\(run):\(index)", span: span, parts: told.parts, startsOpen: startsOpen)))
        out += stopped ? told.rest.map(underItsStop) : told.rest
    }
    return stretchesKeptWhole(out, cuts: cuts)
}

/// The end of a stopped run under the line that says the stop.
private func underItsStop(_ item: TranscriptItem) -> TranscriptItem {
    guard case .ended(let id, "cancelled", let detail) = item else { return item }
    return .stopped(id: id, detail: detail)
}

/// The messages the owner sent into the run that it read; all of them once it ended.
private func readMessages(_ rows: [Built], ended: Bool) -> Set<String> {
    Set(
        rows.compactMap { row in
            guard case .owner(let id, _, let delivery, _) = row.item, id.hasPrefix("s:"), ended || delivery == .seen else { return nil }
            return id
        })
}

private func saidByTheLine(_ row: Built) -> Bool {
    switch row.item {
    case .thought(_, _, let live): live
    case .tool(let entry): entry.state == .running && entry.kind == .wait
    default: false
    }
}

private func isFailure(_ item: TranscriptItem) -> Bool {
    if case .tool(let entry) = item { entry.state == .failed } else { false }
}

private func isStep(_ row: Built) -> Bool {
    switch row.category {
    case .tool, .thought: true
    default: false
    }
}

/// `rows` in runs, a new one before each row whose id is in `cuts`.
private func split(_ rows: [Built], before cuts: Set<String>) -> [[Built]] {
    var out: [[Built]] = [[]]
    for row in rows {
        if cuts.contains(row.item.id) { out.append([]) }
        out[out.count - 1].append(row)
    }
    return out
}

/// What the line of an ended run holds of `rows` (its steps, its words on the way and every summary but `newest`), in a
/// part for each stretch another row ended, and the rows that stand under the line.
private func folded(_ rows: [Built], keeping newest: String?) -> (parts: [[TranscriptItem]], rest: [TranscriptItem]) {
    var parts: [[TranscriptItem]] = [[]]
    var rest: [TranscriptItem] = []
    for row in rows {
        let held: Bool =
            switch row.category {
            case .tool, .thought, .answer(final: false), .firstWords: true
            case .compaction: row.item.id != newest
            default: false
            }
        if held {
            parts[parts.count - 1].append(row.item)
        } else {
            rest.append(row.item)
            // A picture and the plan are no row that ends a stretch.
            if row.category != .images, row.category != .plan { parts.append([]) }
        }
    }
    return (parts.filter { !$0.isEmpty }, rest)
}

/// A message the run has not read and the pictures of a hidden step never cut a stretch: they stand after it.
private func stretchesKeptWhole(_ items: [TranscriptItem], cuts: Set<String>) -> [TranscriptItem] {
    var out: [TranscriptItem] = []
    var after: [TranscriptItem] = []
    var inStretch: Bool = false
    for item in items {
        switch item {
        case .tool, .thought:
            inStretch = true
            out.append(item)
        case .seen where inStretch:
            after.append(item)
        case .owner(let id, _, _, _) where inStretch && id.hasPrefix("s:") && !cuts.contains(id):
            after.append(item)
        case .plan:
            out.append(item)
        default:
            inStretch = false
            out += after + [item]
            after = []
        }
    }
    return out + after
}
