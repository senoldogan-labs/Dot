import Foundation

/// Only one external navigation intent owns the phone, even before the paired host is known.
enum RunNavigation: Equatable {
    case awaitingHost(URL)
    case requested(RunRequest)
    case anotherMac(UUID)
}

struct RunRequest: Equatable {
    enum Source: Equatable { case link, notification }

    let run: String
    let source: Source
    /// SwiftUI's task identity is the tap's, not the run's: the same run may be opened twice.
    let id: UUID = UUID()

    func selectionOnFailure(_ current: BotRoute?) -> BotRoute? {
        if case .link = source { return nil }
        return current
    }
}

/// Where the owner stands on the home while a tapped run is looked up on the Mac.
struct HomePlace: Equatable {
    let tab: HomeTab
    let chat: BotRoute?

    /// Whether the owner went somewhere else meanwhile: another root, or another chat. A late answer must not take them
    /// away from it (item 3743). Going back to the list is no such choice: they wait there for what they tapped.
    func ownerMoved(from before: HomePlace) -> Bool {
        tab != before.tab || (chat != nil && chat != before.chat)
    }
}
