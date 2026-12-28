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

    init?(_ text: String) {
        // A note on the plan's step may stand on the line before the head.
        for line in text.split(separator: "\n", maxSplits: 2).prefix(2) {
            if let head = line.wholeMatch(of: /Delegated run (\S+) on \S+ (?:ended as (.+) after \d+ steps\.|keeps working in the background\.)/) {
                (run, name, ended) = (String(head.1), nil, head.2.map(String.init))
                return
            }
            if let head = line.prefixMatch(of: /(.+?) \(run (\S+)\) (?:ended as (.+) after \d+ steps\.|started on its part|is still working on its part)/) {
                (run, name, ended) = (String(head.2), String(head.1), head.3.map(String.init))
                return
            }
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

/// How the work `entry` handed over stands. `helper` is its run in the chat's view, where that has it; `runOver`, whether
/// the run that asked has ended, which then waits for nothing. Pure.
func handOver(_ entry: ToolEntry, ask: HandOverAsk, helper: HelperView?, runOver: Bool) -> HandOver {
    let head: HandOverHead? = HandOverHead(entry.output)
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
    let calls: [(at: Int, entry: ToolEntry, ask: HandOverAsk)] = rows.indices.compactMap { at in
        guard case .tool(let entry) = rows[at].item, entry.state != .steered, let ask = asks[entry.id] else { return nil }
        return (at, entry, ask)
    }
    let named: Set<String> = Set(calls.compactMap { HandOverHead($0.entry.output)?.run })
    var free: [HelperView] = helpers.filter { !named.contains($0.runId) }.sorted { $0.startedAt < $1.startedAt }
    var told: [Built] = rows
    for (at, entry, ask) in calls {
        let helper: HelperView?
        if let run: String = HandOverHead(entry.output)?.run {
            helper = helpers.first { $0.runId == run }
        } else if entry.state == .running {
            let fitting: [HelperView] = free.filter { ask.fits($0, since: entry.startedAt) }
            helper = fitting.first { $0.shortTitle == ask.job } ?? (fitting.count == 1 ? fitting[0] : nil)
            free.removeAll { $0.runId == helper?.runId }
        } else {
            helper = nil
        }
        told[at].item = .tool(entry.handing(handOver(entry, ask: ask, helper: helper, runOver: runOver)))
    }
    return told
}
