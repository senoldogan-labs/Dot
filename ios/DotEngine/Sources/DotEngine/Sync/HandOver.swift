import Foundation

/// How the work a call handed to a helper stands, for the call's row (item 4407): who was asked, the job, and the state
/// and time of the helper's own run where the phone has it. A call that does not wait comes back within a second, so its
/// own end says nothing of the work.
public struct HandOver: Sendable, Equatable, Hashable {
    /// The bot asked, by its name; `nil` for a plain helper.
    public let name: String?
    /// The job in a few words (`shortTitle`).
    public let job: String
    /// The helper's run, once the call's result or the chat's helpers name it.
    public let run: String?
    /// How the helper stands; `nil` when all the phone knows is that the work was handed over.
    public let phase: HelperPhase?
    /// The helper's clock; `nil` where the phone knows no time of its work.
    public let startedAt: Double?
    public let endedAt: Double?
    /// What came back in the helper's own words, never the note to the model Dot wraps them in; empty when nothing did.
    public let report: String
}

/// Whom a call asked and for what, as its arguments say it.
struct HandOverAsk {
    let agent: String
    let job: String

    init(args: JSONValue?, target: String) {
        agent = args?["agent"]?.string?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let message: String = args?["message"]?.string ?? ""
        job = DotEngine.shortTitle(target.isEmpty ? message : target)
    }

    /// Whether `helper` may be the one a call of `start` asked: begun after it, by the bot it names or by none.
    func fits(_ helper: HelperView, since start: Double) -> Bool {
        guard helper.startedAt >= start else { return false }
        guard !agent.isEmpty else { return helperWorkerName(helper) == nil }
        return helper.agentId == agent || helper.agentName?.lowercased() == agent.lowercased()
    }
}

/// The head Dot writes over what a call that handed work over brought back (`render_outcome` and `render_detached` of
/// `tools/delegate.py`, `render_reply` and `render_released` of `tools/team.py`): the run, the bot's name, and how the
/// run ended, `nil` while it works on.
struct HandOverHead: Equatable {
    let run: String
    let name: String?
    let ended: String?

    /// Read by hand, not with a `Regex`: one took up to 1.6 ms a call, and a chat with 55 helpers opened a fifth slower.
    init?(_ text: String) {
        // A note on the plan's step may stand on the line before the head.
        for line in text.split(separator: "\n", maxSplits: 2).prefix(2) {
            guard let head = HandOverHead(line: line.prefix(HandOverHead.longest)) else { continue }
            self = head
            return
        }
        return nil
    }

    /// No head is longer: a name, a run's id and a few words of how it ended.
    private static let longest: Int = 600

    private init(run: Substring, name: Substring?, ended: Substring?) {
        (self.run, self.name, self.ended) = (String(run), name.map(String.init), ended.map(String.init))
    }

    private init?(line: Substring) {
        let plain: String = "Delegated run "
        if line.hasPrefix(plain) {
            // "Delegated run <id> on <model> ended as done after 41 steps."
            let words: [Substring] = line.dropFirst(plain.count).split(separator: " ", maxSplits: 3, omittingEmptySubsequences: false)
            guard words.count == 4, words[1] == "on" else { return nil }
            if words[3] == "keeps working in the background." {
                self.init(run: words[0], name: nil, ended: nil)
            } else if let ended = HandOverHead.ended(words[3]) {
                self.init(run: words[0], name: nil, ended: ended)
            } else {
                return nil
            }
            return
        }
        // "Research Desk (run <id>) ended as done after 12 steps."
        guard let open = line.range(of: " (run "), open.lowerBound > line.startIndex,
            let close = line[open.upperBound...].firstIndex(of: ")")
        else { return nil }
        let run: Substring = line[open.upperBound..<close]
        let said: Substring = line[close...].dropFirst(2)
        guard !run.isEmpty, !run.contains(" ") else { return nil }
        if said.hasPrefix("started on its part") || said.hasPrefix("is still working on its part") {
            self.init(run: run, name: line[..<open.lowerBound], ended: nil)
        } else if let ended = HandOverHead.ended(said) {
            self.init(run: run, name: line[..<open.lowerBound], ended: ended)
        } else {
            return nil
        }
    }

    /// How a run ended, of "ended as <how> after <n> steps."; `nil` for other words. How it ended may hold "after" itself.
    private static func ended(_ said: Substring) -> Substring? {
        let opens: String = "ended as "
        guard said.hasPrefix(opens) else { return nil }
        let rest: Substring = said.dropFirst(opens.count)
        var within: Range<Substring.Index> = rest.startIndex..<rest.endIndex
        while let after = rest.range(of: " after ", options: .backwards, range: within) {
            let count: Substring = rest[after.upperBound...].prefix { $0.isNumber }
            if !count.isEmpty, rest[count.endIndex...].hasPrefix(" steps."), after.lowerBound > rest.startIndex {
                return rest[..<after.lowerBound]
            }
            within = rest.startIndex..<after.lowerBound
        }
        return nil
    }

    /// `nil` while the run works on. A part handed back is not done, though its run ended done.
    var phase: HelperPhase? {
        switch ended {
        case nil: nil
        case "done": .done
        case "cancelled": .stopped
        default: .failed
        }
    }
}

/// What Dot says in a helper's place when it brought nothing back.
private let emptyReports: Set<String> = ["(the run reported nothing)", "(it replied nothing)"]

/// How the work `entry` handed over stands. `head` is the head of what it brought back, `helper` its run in the chat's
/// view, where that has it; `runOver`, whether the run that asked has ended, which then waits for nothing. Pure.
func handOver(_ entry: ToolEntry, head: HandOverHead?, ask: HandOverAsk, helper: HelperView?, runOver: Bool) -> HandOver {
    // A coding CLI's own helper has no run of Dot's: its call is its work, and its result its words.
    let foreign: Bool = !handoffTools.contains(entry.tool)
    let said: HelperPhase? =
        switch entry.state {
        case .running: runOver ? nil : .working
        case .failed: head?.phase ?? .failed
        case .done, .steered: foreign ? .done : head?.phase
        }
    // The helper's own run says how it stands, but for a part it handed back: the run that asked reads it as not done.
    let stands: HelperPhase? = helper.map { helperPhase($0.status) }
    let phase: HelperPhase? = stands == .done && entry.state == .failed ? .failed : stands ?? said
    let report: String = foreign ? entry.output : head?.ended == nil ? "" : helperReportWords(entry.output)
    return HandOver(
        name: helper.flatMap(helperWorkerName) ?? head?.name ?? (ask.agent.isEmpty ? nil : ask.agent), job: ask.job,
        run: helper?.runId ?? head?.run, phase: phase, startedAt: phase == nil ? nil : helper?.startedAt ?? entry.startedAt,
        endedAt: phase.map(\.isLive) ?? true ? nil : helper?.finishedAt ?? entry.endedAt, report: emptyReports.contains(report) ? "" : report)
}

/// `rows` with how each call that handed work over stands (`asks` by the row's id), among `helpers`, those its run
/// started. A call that came back names its run; one that still waits names none, and is matched by whom it asked and for
/// what. Pure.
func withHandOvers(_ rows: [Built], asks: [String: HandOverAsk], helpers: [HelperView], runOver: Bool) -> [Built] {
    guard !asks.isEmpty else { return rows }
    let calls: [(at: Int, entry: ToolEntry, ask: HandOverAsk, head: HandOverHead?)] = rows.indices.compactMap { at in
        guard case .tool(let entry) = rows[at].item, entry.state != .steered, let ask = asks[entry.id] else { return nil }
        return (at, entry, ask, HandOverHead(entry.output))
    }
    let named: Set<String> = Set(calls.compactMap { $0.head?.run })
    var free: [HelperView] = helpers.filter { !named.contains($0.runId) }.sorted { $0.startedAt < $1.startedAt }
    var told: [Built] = rows
    for (at, entry, ask, head) in calls {
        let helper: HelperView?
        if let run: String = head?.run {
            helper = helpers.first { $0.runId == run }
        } else if entry.state == .running {
            let fitting: [HelperView] = free.filter { ask.fits($0, since: entry.startedAt) }
            helper = fitting.first { $0.shortTitle == ask.job } ?? (fitting.count == 1 ? fitting[0] : nil)
            free.removeAll { $0.runId == helper?.runId }
        } else {
            helper = nil
        }
        told[at].item = .tool(entry.handing(handOver(entry, head: head, ask: ask, helper: helper, runOver: runOver)))
    }
    return told
}
