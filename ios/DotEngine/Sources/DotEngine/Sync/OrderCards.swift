import Foundation

// The work orders a chat's runs handed out, as the chat shows them (item 4095): one card for the job that is open,
// at the chat's end, and one folded line for each job that ended, where it ended. Pure.

/// How an order stands, in the words the card says.
public enum OrderState: Sendable, Equatable {
    case atWork, checking, sentBack, done, waiting, stopped
    /// A status of a newer daemon.
    case other

    init(status: String) {
        switch status {
        case "assigned", "working": self = .atWork
        case "in_review": self = .checking
        case "returned": self = .sentBack
        case "accepted": self = .done
        case "escalated": self = .waiting
        case "cancelled": self = .stopped
        default: self = .other
        }
    }

    var ended: Bool { self == .done || self == .stopped }
}

/// One row of the card.
public struct OrderCardRow: Sendable, Equatable, Identifiable {
    public let id: String
    /// `nil` for an order that read outside content.
    public let title: String?
    public let agentId: String
    public let agentName: String
    public let state: OrderState
    /// The chat of the newest attempt, which a tap opens; `nil` while there is none.
    public let tryThreadId: String?
}

/// The card of one job: its rows, the one that waits for the owner first, and how many of them are done.
public struct OrderCard: Sendable, Equatable {
    public let rows: [OrderCardRow]
    public let done: Int
    /// Whether any order still runs or waits: the card then stands open at the chat's end.
    public let open: Bool
    /// When the last of them moved.
    public let changedAt: Double

    public var total: Int { rows.count }
}

/// The chat's orders cut into jobs, oldest first. A job ends once all its orders ended before the next was handed
/// out, by another run: the same run's orders are one job however they end.
public func orderCards(_ orders: [ChatOrder]) -> [OrderCard] {
    var jobs: [[ChatOrder]] = []
    for order in orders.sorted(by: { ($0.handedAt, $0.id) < ($1.handedAt, $1.id) }) {
        if let job = jobs.last, continues(job, with: order) {
            jobs[jobs.count - 1].append(order)
        } else {
            jobs.append([order])
        }
    }
    return jobs.map(card)
}

private func continues(_ job: [ChatOrder], with order: ChatOrder) -> Bool {
    if let run = order.runId, job.contains(where: { $0.runId == run }) { return true }
    return job.contains { !OrderState(status: $0.status).ended || $0.changedAt >= order.handedAt }
}

private func card(_ job: [ChatOrder]) -> OrderCard {
    let rows: [OrderCardRow] = job.map { order in
        OrderCardRow(
            id: order.id, title: order.title, agentId: order.agentId, agentName: order.agentName,
            state: OrderState(status: order.status), tryThreadId: order.tryThreadId)
    }
    return OrderCard(
        rows: rows.filter { $0.state == .waiting } + rows.filter { $0.state != .waiting },
        done: rows.filter { $0.state == .done }.count,
        open: rows.contains { !$0.state.ended },
        changedAt: job.map(\.changedAt).max() ?? 0)
}

/// `items` with the chat's order cards in them: an ended job's line before the first row written after it ended, the
/// open job's card at the very end. A job that ended before the oldest run the phone holds, while older runs are left
/// on the Mac, belongs to them and is left out.
public func placingOrders(_ items: [TranscriptItem], in chat: ChatProjection) -> [TranscriptItem] {
    let cards: [OrderCard] = orderCards(chat.view?.orders ?? [])
    guard !cards.isEmpty else { return items }
    var out: [TranscriptItem] = items
    for card in cards where !card.open {
        if chat.hasEarlier, let oldest = chat.oldestHeldRun?.createdAt, card.changedAt < oldest { continue }
        let later: Int? = out.firstIndex { item in messageTime(of: item.id, in: chat).map { $0 > card.changedAt } ?? false }
        // A message still on the phone is newer than any order the Mac told of.
        let at: Int = later ?? out.firstIndex { $0.id.hasPrefix("p:") } ?? out.count
        out.insert(orderItem(card), at: at)
    }
    return out + cards.filter(\.open).map(orderItem)
}

private func orderItem(_ card: OrderCard) -> TranscriptItem {
    // Named by its first order, so that the card keeps its place in the list as its rows move.
    .workOrders(id: "wos:\(card.rows.map(\.id).min() ?? "")", card: card)
}

/// The last row of the chat that is no order card: what the follow of new words watches, as the open card stands after
/// the words being written.
public func lastBesideOrders(_ items: [TranscriptItem]) -> TranscriptItem? {
    items.last { item in
        if case .workOrders = item { false } else { true }
    }
}
