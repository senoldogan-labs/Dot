import DotEngine
import SwiftUI

struct BotProfileStatusLabel: View {
    let status: BotProfileStatus

    var body: some View {
        Text(words).textRole(.footnote).foregroundStyle(Tone.secondary)
            .accessibilityIdentifier("profile.status")
    }

    private var words: String {
        switch status {
        case .offline: String(localized: "Offline", comment: "Bot profile: the Mac connection is down")
        case .waiting: String(localized: "Waiting for you", comment: "Bot profile: a chat needs your answer")
        case .working: String(localized: "Working", comment: "Bot profile: a chat is at work")
        case .connected: String(localized: "Connected", comment: "Bot profile: the Mac is reachable and the bot is idle")
        }
    }
}
