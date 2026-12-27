import SwiftUI

/// What the phone's Live Activity says at a glance (item 4336), read from the rows the Mac sends. Pure.
struct LiveCard: Equatable {
    enum Mood: Equatable { case starting, working, waiting, done, failed }

    /// The task the card is about: one that waits for the owner, else the newest at work, else the last that ended.
    let lead: DotFleetAttributes.Row?
    /// The other tasks at work that the card has the words of.
    let others: [DotFleetAttributes.Row]
    /// How many tasks are at work besides the lead.
    let more: Int

    init(_ state: DotFleetAttributes.ContentState) {
        func rank(_ row: DotFleetAttributes.Row) -> Int {
            switch row.status {
            case "waiting": 0
            case "working": 1
            default: 2
            }
        }
        // The Mac's own order holds within a kind: the newest at work first, then the last to end.
        let rows: [DotFleetAttributes.Row] = [0, 1, 2].flatMap { kind in state.rows.filter { rank($0) == kind } }
        lead = rows.first
        others = rows.dropFirst().filter { rank($0) < 2 }
        more = max(0, state.active - 1)
    }

    var mood: Mood {
        switch lead?.status {
        case nil: .starting
        case "waiting": .waiting
        case "working": .working
        case "done": .done
        default: .failed
        }
    }
}

/// What a task does now, or how it ended, in the phone's language. Pure.
func liveWords(_ row: DotFleetAttributes.Row) -> String {
    switch row.status {
    case "waiting": return String(localized: "Waiting for you", comment: "Live Activity: task needs the owner")
    case "done": return String(localized: "Done", comment: "Live Activity: the task ended well")
    case "working": break
    default:
        switch row.line {
        case "Stopped": return String(localized: "Stopped", comment: "Live Activity: the task was stopped")
        case "Ended": return String(localized: "Ended", comment: "Live Activity: the task is over, and the Mac does not say how")
        default: return String(localized: "Failed", comment: "Live Activity: the task failed")
        }
    }
    switch row.kind {
    case "thinking": return String(localized: "Thinking", comment: "Live Activity: the model thinks")
    case "answering": return String(localized: "Writing the answer", comment: "Live Activity: the task writes its answer")
    case "browsing": return String(localized: "Browsing the web", comment: "Live Activity: the task reads web pages")
    case "searching": return String(localized: "Searching the web", comment: "Live Activity: the task searches the web")
    case "command": return String(localized: "Running a command", comment: "Live Activity: the task runs a command on the Mac")
    case "reading": return String(localized: "Reading files", comment: "Live Activity: the task reads files")
    case "writing": return String(localized: "Writing", comment: "Live Activity: the task writes a file, a note or a draft")
    case "mac": return String(localized: "Using your Mac", comment: "Live Activity: the task uses the Mac's apps")
    case "mail": return String(localized: "Reading mail", comment: "Live Activity: the task reads mail")
    case "calendar": return String(localized: "Checking the calendar", comment: "Live Activity: the task reads the calendar")
    case "memory": return String(localized: "Using its memory", comment: "Live Activity: the task searches Dot's memory or writes to it")
    // One kind stands for these three, and the Mac's line tells them apart.
    case "helpers" where row.line == "Asking another model":
        return String(localized: "Asking another model", comment: "Live Activity: the task asks another AI model for its view")
    case "helpers" where row.line == "Making an agent": return String(localized: "Making an agent", comment: "Live Activity: the task sets up a new agent")
    case "helpers": return String(localized: "Working with helpers", comment: "Live Activity: the task gave parts to helpers")
    case "app" where row.line.hasPrefix("Using "):
        return String(localized: "Using \(String(row.line.dropFirst(6)))", comment: "Live Activity: the task uses a connected app; the argument is its name")
    default: return String(localized: "Working", comment: "Live Activity: task working")
    }
}

/// The card's two colours: what waits for the owner and what failed (`Tone.warn` and `Tone.failure` of Dot's own theme). The
/// Island is always dark; the lock screen's card is as the phone is.
struct LiveTone {
    let dark: Bool
    var warn: Color { dark ? Color(red: 0.949, green: 0.737, blue: 0.306) : Color(red: 0.478, green: 0.271, blue: 0) }
    var failure: Color { dark ? Color(red: 0.933, green: 0.518, blue: 0.502) : Color(red: 0.706, green: 0.137, blue: 0.094) }
}

/// The largest text of the card, as iOS gives it a fixed room, and of the closed Island, whose room holds the usual size.
let liveTextMost: DynamicTypeSize = .xxxLarge
let liveCompactMost: DynamicTypeSize = .large

/// How the lead task stands, in one small sign: its clock while it works, else a mark, whose words VoiceOver says where
/// the card shows none.
struct LiveSign: View {
    let card: LiveCard
    let stale: Bool
    let tone: LiveTone
    /// How wide the clock may be: iOS gives one that runs all the room it can get.
    let clock: CGFloat

    var body: some View {
        switch card.mood {
        case .waiting: mark("exclamationmark.bubble.fill", tone.warn)
        case .done: mark("checkmark.circle.fill", .primary)
        case .failed: mark("xmark.circle.fill", tone.failure)
        case .starting: EmptyView()
        case .working:
            // A clock that runs on says that the task does, which nobody has heard for hours.
            if let lead = card.lead, !stale {
                Text(Date(timeIntervalSince1970: lead.startedAt), style: .timer)
                    .monospacedDigit().lineLimit(1).minimumScaleFactor(0.7)
                    .multilineTextAlignment(.trailing).frame(maxWidth: clock, alignment: .trailing)
            }
        }
    }

    private func mark(_ name: String, _ color: Color) -> some View {
        Image(systemName: name).foregroundStyle(color).accessibilityLabel(card.lead.map(liveWords) ?? "")
    }
}

private var liveStaleWords: String {
    String(localized: "Not up to date. Open Dot.", comment: "Live Activity: the Mac has sent no word for hours")
}

/// The right side of the closed Island: the icon of what the lead task does, coloured when it waits for the owner or
/// failed, and how many work when more than one does; nothing once the Mac has not been heard for hours.
struct LiveCompact: View {
    let card: LiveCard
    let stale: Bool

    var body: some View {
        let tone: LiveTone = LiveTone(dark: true)
        HStack(spacing: 4) {
            if let lead = card.lead, !stale {
                LiveIcon(row: lead, size: 20)
                    .foregroundStyle(card.mood == .waiting ? tone.warn : card.mood == .failed ? tone.failure : .white)
            }
            if card.mood == .working, card.more > 0, !stale {
                Text(card.more + 1, format: .number).fontWeight(.semibold).monospacedDigit().foregroundStyle(.white)
            }
        }
        .dynamicTypeSize(...liveCompactMost)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(words)
    }

    private var words: String {
        if stale { return liveStaleWords }
        guard card.mood == .working, card.more > 0 else { return card.lead.map(liveWords) ?? "" }
        return String(localized: "\(card.more + 1) tasks at work", comment: "Live Activity: VoiceOver, the number in the Dynamic Island")
    }
}

/// The lead task's title over what it does now, with that step's icon.
struct LiveLead: View {
    let card: LiveCard
    let stale: Bool
    let tone: LiveTone
    @ScaledMetric(relativeTo: .subheadline) private var icon: CGFloat = 17

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(verbatim: card.lead?.title ?? "Dot").font(.headline)
            HStack(spacing: 5) {
                if let lead = card.lead, !stale { LiveIcon(row: lead, size: icon) }
                Text(words)
            }
            .font(.subheadline).foregroundStyle(ink)
        }
        .lineLimit(1)
        .minimumScaleFactor(0.85)
        .dynamicTypeSize(...liveTextMost)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
    }

    private var words: String {
        if stale { return liveStaleWords }
        return card.lead.map(liveWords) ?? String(localized: "Starting…", comment: "Live Activity: waiting for the first task update")
    }

    private var ink: Color {
        switch card.mood {
        case .waiting where !stale: tone.warn
        case .failed where !stale: tone.failure
        default: .secondary
        }
    }
}

/// The other tasks at work, a line each, `limit` at most, and how many more there are.
struct LiveOthers: View {
    let card: LiveCard
    let limit: Int
    let tone: LiveTone

    /// A card that may not say what the tasks are about has the same words for each: their number says as much.
    private var named: [DotFleetAttributes.Row] { Array(card.others.filter { $0.title != "Dot" }.prefix(limit)) }

    var body: some View {
        if card.more > 0 {
            VStack(alignment: .leading, spacing: 4) {
                ForEach(named, id: \.runId) { row in
                    HStack(spacing: 8) {
                        Text(verbatim: row.title)
                        Spacer(minLength: 8)
                        Text(liveWords(row)).foregroundStyle(row.status == "waiting" ? tone.warn : .secondary).layoutPriority(1)
                    }
                    .accessibilityElement(children: .combine)
                }
                if card.more > named.count {
                    Text(String(localized: "\(card.more - named.count) more at work", comment: "Live Activity: tasks at work that have no line of their own"))
                        .foregroundStyle(.secondary)
                }
            }
            .font(.footnote)
            .dynamicTypeSize(...liveTextMost)
            .lineLimit(1)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// The card on the lock screen.
struct LiveLockCard: View {
    let card: LiveCard
    let stale: Bool
    @Environment(\.colorScheme) private var scheme: ColorScheme

    var body: some View {
        let tone: LiveTone = LiveTone(dark: scheme == .dark)
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 12) {
                LiveMascot(card: card, stale: stale, size: 48)
                LiveLead(card: card, stale: stale, tone: tone)
                LiveSign(card: card, stale: stale, tone: tone, clock: 64).font(.title3.weight(.medium)).foregroundStyle(.secondary)
                    .dynamicTypeSize(...liveTextMost)
                    .accessibilityHidden(card.mood != .working)
            }
            LiveOthers(card: card, limit: 2, tone: tone)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(16)
    }
}
