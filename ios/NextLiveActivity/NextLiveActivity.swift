import ActivityKit
import DotEngine
import SwiftUI
import WidgetKit

@main
struct NextLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: DotFleetAttributes.self) { context in
            let state: DotFleetAttributes.ContentState = context.state.drawn(UserDefaults(suiteName: nextAppGroup))
            return LiveLockCard(card: LiveCard(state), stale: context.isStale).widgetURL(url(state))
        } dynamicIsland: { context in
            let state: DotFleetAttributes.ContentState = context.state.drawn(UserDefaults(suiteName: nextAppGroup))
            let card: LiveCard = LiveCard(state)
            let tone: LiveTone = LiveTone(dark: true)
            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) { LiveMascot(card: card, stale: context.isStale, size: 48) }
                DynamicIslandExpandedRegion(.center) { LiveLead(card: card, stale: context.isStale, tone: tone) }
                DynamicIslandExpandedRegion(.trailing) {
                    LiveSign(card: card, stale: context.isStale, tone: tone, clock: 58)
                        .font(.title3.weight(.medium)).foregroundStyle(.secondary).frame(maxHeight: .infinity).padding(.trailing, 4)
                        .dynamicTypeSize(...liveTextMost).accessibilityHidden(card.mood != .working)
                }
                DynamicIslandExpandedRegion(.bottom) { LiveOthers(card: card, limit: 2, tone: tone).padding(.horizontal, 4) }
            } compactLeading: {
                LiveMascot(card: card, stale: context.isStale, size: LiveMascot.small)
            } compactTrailing: {
                LiveCompact(card: card, stale: context.isStale)
            } minimal: {
                if card.mood == .waiting {
                    LiveSign(card: card, stale: context.isStale, tone: tone, clock: 0).dynamicTypeSize(...liveCompactMost)
                } else {
                    LiveMascot(card: card, stale: context.isStale, size: LiveMascot.small)
                }
            }
            .keylineTint(card.mood == .waiting ? tone.warn : nil)
            .widgetURL(url(state))
        }
    }

    private func url(_ state: DotFleetAttributes.ContentState) -> URL? {
        state.tapRunId.flatMap(PhoneRunLink.url(forRun:))
    }
}
