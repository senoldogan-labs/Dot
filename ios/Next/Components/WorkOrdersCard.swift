import DotEngine
import DotLook
import SwiftUI

/// The work orders the chat's runs handed out (item 4095), one quiet card for a job: how many of them are done, then a
/// row for each, with the bot's face, the order's title and how it stands. A row that waits for the owner opens
/// Settings › Agents, where it is answered; another opens the chat of its newest try. A job that ended is one folded
/// line, which opens to the same rows.
struct WorkOrdersCard: View {
    let card: OrderCard
    /// Opens a try's chat.
    let open: (String) -> Void
    @Environment(\.transcriptPinned) private var transcriptPinned
    @Environment(\.transcriptHold) private var transcriptHold: TranscriptHold?
    @State private var unfolded: Bool = false
    @State private var answering: Bool = false

    var body: some View {
        Group {
            if card.open { standing } else { folded }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .sheet(isPresented: $answering) {
            NavigationStack {
                AgentsHome()
                    .toolbar {
                        ToolbarItem(placement: .cancellationAction) {
                            Button(role: .close, action: { answering = false }) {
                                AppLabel(String(localized: "Close", comment: "Sheet toolbar: closes an inspector sheet"), systemImage: "xmark", textStyle: .body)
                            }
                        }
                    }
            }
            .environment(\.clearNestedPushes, false)
            .presentationDragIndicator(.visible)
        }
    }

    private var standing: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(String(localized: "\(card.done) of \(card.total) done", comment: "Chat: the heading of the work orders' card; how many orders are done, of how many"))
                .textRole(.label).foregroundStyle(Tone.secondary)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier("workOrders.head")
            rows
        }
        .padding(.horizontal, Space.s)
        .padding(.vertical, Space.xs)
        .background(Tone.chatCard, in: rounded(Radius.section - 4))
    }

    private var folded: some View {
        let head: String = String(localized: "Work orders: \(card.done) of \(card.total) done", comment: "Chat: the folded line of work orders that all ended; how many are done, of how many")
        return VStack(alignment: .leading, spacing: 0) {
            Button {
                unfolded.toggle()
                transcriptPinned?.wrappedValue = false
                transcriptHold?.tapped(opened: unfolded)
            } label: {
                HStack(spacing: Space.xs) {
                    Text(head).textRole(.footnote).foregroundStyle(Tone.secondary).lineLimit(1)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    Symbol(name: unfolded ? "chevron.up" : "chevron.down", context: .chevron).foregroundStyle(Tone.glyph)
                }
                .frame(minHeight: Metric.hit)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(head)
            .accessibilityAddTraits(.isButton)
            .accessibilityValue(unfolded ? String(localized: "Open", comment: "VoiceOver: a folded row is open") : String(localized: "Folded", comment: "VoiceOver: a folded row is closed"))
            .accessibilityIdentifier("workOrders.fold")
            if unfolded { rows }
        }
    }

    private var rows: some View {
        ForEach(card.rows) { row in
            if row.state == .waiting {
                Button { answering = true } label: { WorkOrderCardRow(row: row, opens: true) }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("workOrders.waiting.\(row.id)")
            } else if let thread = row.tryThreadId {
                Button { open(thread) } label: { WorkOrderCardRow(row: row, opens: true) }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("workOrders.row.\(row.id)")
            } else {
                WorkOrderCardRow(row: row, opens: false)
                    .accessibilityIdentifier("workOrders.row.\(row.id)")
            }
        }
    }
}

/// One order: the bot's face, its title on one line and its state in plain words. At the accessibility text sizes the
/// state stands under the title.
private struct WorkOrderCardRow: View {
    let row: OrderCardRow
    let opens: Bool
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize

    var body: some View {
        let title: String = orderRowTitle(row)
        let state: String = orderStateWords(row.state)
        // A `String`, not a literal in the call, which the String Catalog would hold as a phrase of its own.
        let spoken: String = "\(title), \(state)"
        HStack(spacing: Space.xs) {
            BotFace(id: row.agentId, look: lookOf(row.agentId, in: model.agents), size: 18)
            if dynamicTypeSize.isAccessibilitySize {
                VStack(alignment: .leading, spacing: Space.xxs) {
                    titleText(title)
                    stateText(state)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            } else {
                titleText(title).frame(maxWidth: .infinity, alignment: .leading)
                stateText(state)
            }
            if opens { Symbol(name: "chevron.right", context: .chevron).foregroundStyle(Tone.glyph) }
        }
        .frame(minHeight: Metric.hit)
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken)
        .accessibilityAddTraits(opens ? .isButton : [])
    }

    private func titleText(_ title: String) -> some View {
        Text(title).textRole(.footnote).foregroundStyle(Tone.text).lineLimit(1).truncationMode(.tail)
    }

    private func stateText(_ state: String) -> some View {
        Text(state).textRole(.footnote).foregroundStyle(row.state == .waiting ? Tone.warn : Tone.secondary)
    }
}

/// An order's title, or for one that read outside content, whose words are not Dot's to say, whose work it is.
func orderRowTitle(_ row: OrderCardRow) -> String {
    if let title = row.title { return title }
    guard !row.agentName.isEmpty else {
        return String(localized: "A work order", comment: "Chat: a work order's row whose title is not shown and whose bot is gone")
    }
    return String(localized: "Work order for \(row.agentName)", comment: "Chat: a work order's row whose title is not shown; the argument is the bot's name")
}

/// How an order stands, in plain words.
func orderStateWords(_ state: OrderState) -> String {
    switch state {
    case .atWork: String(localized: "At work", comment: "Chat: a work order's row: the bot is working on it")
    case .checking: String(localized: "Being checked", comment: "Chat: a work order's row: Dot is checking the answer")
    case .sentBack: String(localized: "Sent back", comment: "Chat: a work order's row: sent back to the bot to fix")
    case .done: String(localized: "Done", comment: "Chat: a work order's row: accepted")
    case .waiting: String(localized: "Waiting for you", comment: "Chat: a work order's row: waits for the owner's answer")
    case .stopped: String(localized: "Stopped", comment: "Chat: a work order's row: cancelled")
    case .other: String(localized: "Unknown", comment: "Chat: a work order's row whose state this app does not know")
    }
}
