import DotEngine
import SwiftUI

enum ActivityPart: String, CaseIterable {
    case activity, away, drafts, brief, checkin, initiative, watchers, proposals, servers

    var title: String {
        switch self {
        case .activity: String(localized: "Today", comment: "Activity: name of the section whose read failed")
        case .away: String(localized: "While you were away", comment: "Activity: name of the section whose read failed")
        case .drafts: String(localized: "Ready", comment: "Activity: name of the section whose read failed")
        case .brief: String(localized: "Morning brief", comment: "Activity: name of the section whose read failed")
        case .checkin: String(localized: "Evening check-in", comment: "Activity: name of the section whose read failed")
        case .initiative: String(localized: "On its own", comment: "Activity: name of the section whose read failed")
        case .watchers: String(localized: "Watchers", comment: "Activity: name of the section whose read failed")
        case .proposals: String(localized: "Plugins", comment: "Activity: name of the section whose read failed")
        case .servers: String(localized: "Waiting for your approval", comment: "Activity: name of the section whose read failed")
        }
    }
}

/// The failure that is about the Mac or the phone's key and not about one section: the page says it once, over the
/// sections, in place of the same words under each.
func activityConnectionFailure(_ failures: [ActivityPart: SettingsFailure]) -> SettingsFailure? {
    ActivityPart.allCases.lazy.compactMap { failures[$0] }.first { failure in
        switch failure {
        case .unreachable, .notDotsAnswer, .keyRefused, .notYourDot: true
        case .notForAPhone, .daemonTooOld, .unreadable, .faceNotTrusted, .other: false
        }
    }
}

/// A section that could not be read, as a row of its card. Retry reads this section only; it never repeats an action
/// taken on the Mac, and is not offered where reading again cannot help.
struct ActivityReadIssue: View {
    let part: ActivityPart
    let failure: SettingsFailure
    let retry: () -> Void
    @Environment(\.dynamicTypeSize) private var textSize: DynamicTypeSize

    private var canRetry: Bool {
        switch failure {
        case .daemonTooOld, .notForAPhone, .keyRefused, .notYourDot, .faceNotTrusted: false
        case .unreachable, .notDotsAnswer, .unreadable, .other: true
        }
    }

    var body: some View {
        let layout: AnyLayout = textSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: Space.s)) : AnyLayout(HStackLayout(spacing: Space.s))
        layout {
            VStack(alignment: .leading, spacing: Space.xxs) {
                Text(part.title).textRole(.body).foregroundStyle(Tone.text)
                Text(failureWords(failure)).textRole(.footnote).foregroundStyle(Tone.secondary)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
            if canRetry {
                Button(String(localized: "Retry", comment: "Activity: retry this section only"), action: retry)
                    .buttonStyle(SecondaryButtonStyle())
                    .fixedSize()
                    .accessibilityLabel(String(localized: "Retry: \(part.title)", comment: "Activity: names the section this button retries"))
                    .accessibilityIdentifier("activity.retry.\(part.rawValue)")
            }
        }
        .padding(.horizontal, Space.groupedGutter)
        .padding(.vertical, Space.s)
    }
}

/// The same row standing alone, for a section that has no card on screen while it could not be read.
struct ActivityReadIssueCard: View {
    let part: ActivityPart
    let failure: SettingsFailure
    let retry: () -> Void

    var body: some View {
        GroupedSection(header: nil, footer: nil) { ActivityReadIssue(part: part, failure: failure, retry: retry) }
    }
}
