import Foundation

/// The words a bot's profile uses for the existing Mac connection and chat states.
public enum BotProfileStatus: String, Sendable {
    case offline, waiting, working, connected

    public init(connected: Bool, state: RowState) {
        guard connected else { self = .offline; return }
        switch state {
        case .needsYou: self = .waiting
        case .working, .waitingOnHelpers: self = .working
        case .waiting, .rest: self = .connected
        }
    }
}
