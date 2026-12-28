import Foundation

/// How a helper run stands, as every helper row of the phone says it (plan §18): it works, it waits on the owner, the
/// owner pressed Stop and it has not ended yet, or how it ended.
public enum HelperPhase: String, Sendable, Equatable, CaseIterable {
    case working
    case waitingOnYou
    case stopping
    case done
    case failed
    case stopped

    /// Whether the run still goes: its clock runs and it can be stopped.
    public var isLive: Bool { self == .working || self == .waitingOnYou }
}

/// The phase of a helper from the daemon's run status (`queued`, `running`, `ending`, `blocked`, `failed`,
/// `cancelled`, `done`). Pure.
public func helperPhase(_ status: String) -> HelperPhase {
    switch status {
    case "running", "queued", "ending": .working
    case "blocked": .waitingOnYou
    case "failed": .failed
    case "cancelled": .stopped
    default: .done
    }
}

/// What one helper row shows, in no language yet (the app puts the words on it): who works on it (item 2760, the owner's
/// shots of 2026-12-07: a row read "Work order · Anthropic · claude-sonnet-5-5 · High"), as `name`, the bot's name the
/// daemon sent (`nil` for a plain helper, headed by its job), and `actorId`, whose face it wears (the bot's,
/// or for a plain helper its run's own, as the web's rows); its job (`title`); how it stands, its clock's start and end
/// (`endedAt` `nil` while it works) and the step it is at while it works. Never its provider, model or level.
public struct HelperRowFacts: Sendable, Equatable, Identifiable {
    public let id: String
    public let thread: String
    public let name: String?
    public let actorId: String
    public let title: String
    public let phase: HelperPhase
    public let startedAt: Date
    public let endedAt: Date?
    public let step: HelperStep?

    /// What the row is headed by: the bot's name, else the job, which tells one plain helper from another (item 4407).
    public var headline: String { name ?? title }
    /// The job under the headline; `nil` where it is the headline.
    public var job: String? { name == nil || title.isEmpty ? nil : title }
}

/// The facts of `helper`'s row: the rows under the chat, This chat › Helpers and the Helpers sheet all draw these, so the
/// three say the same (owner 2026-11-28). A live helper whose Stop the owner pressed (`stopsAsked` holds its run) is
/// `.stopping` until its status says it ended; an ended one's clock stops at its end (its start when the daemon gave
/// none). Pure.
public func helperRowFacts(_ helper: HelperView, stopsAsked: Set<String>) -> HelperRowFacts {
    let read: HelperPhase = helperPhase(helper.status)
    let phase: HelperPhase = read.isLive && stopsAsked.contains(helper.runId) ? .stopping : read
    let started: Date = Date(timeIntervalSince1970: helper.startedAt)
    let ended: Date? = read.isLive ? nil : Date(timeIntervalSince1970: helper.finishedAt ?? helper.startedAt)
    return HelperRowFacts(
        id: helper.runId, thread: helper.threadId, name: helperWorkerName(helper), actorId: helper.agentId ?? helper.runId,
        title: helper.shortTitle, phase: phase, startedAt: started, endedAt: ended, step: read.isLive ? helper.step : nil)
}

/// The helpers of a chat at work, as they stand under it (item 4407): the rows drawn, and how many work in all, but
/// for those being stopped.
public struct HelpersAtWork: Sendable, Equatable {
    public let rows: [HelperView]
    public let count: Int
}

/// The most rows of helpers a chat draws: a group chat with a dozen members at work stays a chat, and the sheet has them
/// all.
public let mostHelperRows: Int = 3

/// The helpers among a chat's `helpers` that work, whichever run asked for them and whether or not one works now. The
/// first to begin stand, so that a row keeps its place until its own helper ends. One whose Stop the owner pressed
/// (`stopsAsked` holds its run) says so in its row, is counted no more, and gives its row up to one that works when there
/// are more than `mostHelperRows`. Pure.
public func helpersAtWork(_ helpers: [HelperView], stopsAsked: Set<String>) -> HelpersAtWork {
    let working: [HelperView] = helpers.filter { helperPhase($0.status).isLive }.sorted { ($0.startedAt, $0.runId) < ($1.startedAt, $1.runId) }
    let going: [HelperView] = working.filter { !stopsAsked.contains($0.runId) }
    let stopping: [HelperView] = working.filter { stopsAsked.contains($0.runId) }
    let standing: Set<String> = Set((going + stopping).prefix(mostHelperRows).map(\.runId))
    return HelpersAtWork(rows: working.filter { standing.contains($0.runId) }, count: going.count)
}

/// Who works on `helper` by name (item 2760): the bot's name the daemon sent with it (its `run_queued`'s `agent_name`,
/// a work order's attempt among them); `nil` for a plain helper, an agent's own run's helper among them (item 553). The
/// phone never makes a name up. Pure.
public func helperWorkerName(_ helper: HelperView) -> String? {
    helper.agentName.flatMap { $0.isEmpty ? nil : $0 }
}

/// What a run's cost says in one figure (the header of This chat › Cost), as the web's Cost card says it
/// (`usagewords.costWords`, item 1856): dollars, with "+ plan" when part ran on a subscription; "on a plan" when all of
/// it did; unknown when a model has no known price or before any prices were fetched; and, from a daemon that gives no
/// estimate, the tokens in and out, which is what Dot counted then.
public enum RunCostLine: Sendable, Equatable {
    case dollars(Double, plusPlan: Bool)
    case onPlan
    case unknown
    case noPricesYet
    case tokens(Int)
}

/// The one figure of `costs`. Pure.
public func runCostLine(_ costs: RunCosts) -> RunCostLine {
    guard let cost = costs.cost else { return .tokens(costs.stats.inputTokens + costs.stats.outputTokens) }
    guard let usd = cost.usd else { return cost.pricesAt == nil ? .noPricesYet : .unknown }
    let plan: Bool = !cost.planModels.isEmpty
    if plan && usd == 0 { return .onPlan }
    return .dollars(usd, plusPlan: plan)
}

/// Dollars as the web says them (`usagewords.dollars`): "$0" for none, "<$0.01" under a cent, else two decimals
/// ("$0.42", "$12.30"). Pure.
public func dollarWords(_ usd: Double) -> String {
    if usd == 0 { return "$0" }
    if usd < 0.01 { return "<$0.01" }
    return String(format: "$%.2f", locale: Locale(identifier: "en_US_POSIX"), usd)
}
