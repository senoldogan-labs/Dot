import Foundation

/// Only one external navigation intent owns the phone, even before the paired host is known.
enum RunNavigation: Equatable {
    case awaitingHost(URL)
    case requested(RunRequest)
    case anotherMac(UUID)
    case place(PlaceRequest)
}

/// The page a notification that is about no chat opens (item 3930): the Mac names it as the route of its own pages.
struct PlaceRequest: Equatable {
    enum Place: Equatable {
        case chats
        case settings([SettingsPage])
    }

    let place: Place
    let id: UUID = UUID()

    init(_ place: Place) { self.place = place }

    /// `nil` for a route this app has no page for: the tap then only brings the app to the front.
    static func place(inRoute route: String) -> Place? {
        switch route {
        case "#/", "#/runs": .chats
        case "#/activity": .settings([.activity])
        case "#/agents": .settings([.agents])
        case "#/memory", "#/settings/memory": .settings(settingsTrail(.memory))
        case "#/settings": .settings([])
        case "#/settings/schedules": .settings([.schedules])
        case "#/settings/keys": .settings([.keys])
        case "#/settings/phone": .settings([.mac])
        case "#/settings/diagnostics": .settings([.maintenance])
        case "#/settings/repair": .settings([.problems])
        case "#/settings/plugins", "#/settings/connectors": .settings(settingsTrail(.plugins))
        default: nil
        }
    }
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
    /// A sheet of the home stands: a new bot, a new group chat or the choice of whom to write to.
    let sheet: Bool

    /// Whether the owner went somewhere else meanwhile: another root, another chat, or a sheet they may be writing in. A
    /// late answer must not take them away from it (item 3743). Going back to the list is no such choice: they wait
    /// there for what they tapped.
    func ownerMoved(from before: HomePlace) -> Bool {
        tab != before.tab || (chat != nil && chat != before.chat) || (sheet && !before.sheet)
    }
}
