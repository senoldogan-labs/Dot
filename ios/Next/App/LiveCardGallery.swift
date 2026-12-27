#if DEBUG
import SwiftUI

/// The Live Activity in its states, for pictures (item 4336): iOS draws the real one only outside the app. The parts are the
/// widget's own; the Island's black shapes around them are drawn here.
struct LiveCardGallery: View {
    var body: some View {
        ForEach(Self.states, id: \.0) { name, state in
            let card: LiveCard = LiveCard(state)
            VStack(alignment: .leading, spacing: Space.xs) {
                Text(verbatim: name).textRole(.footnote).foregroundStyle(Tone.secondary)
                HStack {
                    LivePortrait(size: 24)
                    Spacer()
                    LiveCompact(card: card, stale: false).font(.body)
                }
                .padding(.horizontal, 10).frame(width: 230, height: 37).background(.black, in: Capsule()).environment(\.colorScheme, .dark)
                VStack(spacing: 6) {
                    HStack(spacing: 12) {
                        LivePortrait(size: 40)
                        LiveLead(card: card, stale: false, tone: LiveTone(dark: true))
                        LiveSign(card: card, stale: false, tone: LiveTone(dark: true), clock: 58).font(.title3.weight(.medium)).foregroundStyle(.secondary)
                            .dynamicTypeSize(...liveTextMost)
                    }
                    LiveOthers(card: card, limit: 2, tone: LiveTone(dark: true))
                }
                .padding(20).background(.black, in: rounded(40)).environment(\.colorScheme, .dark)
                LiveLockCard(card: card, stale: false).background(Tone.card, in: rounded(24))
            }
        }
    }

    private static func row(_ id: String, _ title: String, _ status: String, _ kind: String, _ line: String, _ ago: Double) -> DotFleetAttributes.Row {
        DotFleetAttributes.Row(runId: id, title: title, agent: "", status: status, kind: kind, line: line, startedAt: Date().timeIntervalSince1970 - ago)
    }

    private static let states: [(String, DotFleetAttributes.ContentState)] = [
        ("1", .init(active: 1, rows: [row("a", "Haftalık satış raporu", "working", "browsing", "Browsing the web", 84)])),
        ("2", .init(active: 4, rows: [
            row("a", "Haftalık satış raporu", "working", "browsing", "Browsing the web", 84),
            row("b", "Uçak bileti karşılaştırması ve otel önerileri", "waiting", "waiting", "Waiting for you", 3_900),
            row("c", "Fatura klasörünü düzenle", "working", "command", "Running a command", 20),
        ])),
        ("3", .init(active: 0, rows: [row("a", "Haftalık satış raporu", "done", "done", "Done", 84)])),
        ("4", .init(active: 0, rows: [row("a", "Haftalık satış raporu", "failed", "failed", "Failed", 84)])),
        ("5", DotFleetAttributes.ContentState(active: 3, rows: [
            row("a", "x", "working", "browsing", "Browsing the web", 84), row("b", "y", "working", "command", "Running a command", 9),
            row("c", "z", "working", "command", "Running a command", 9),
        ]).generic),
    ]
}
#endif
