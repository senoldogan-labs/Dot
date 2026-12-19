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
