import Foundation

/// The switches of notifications as the owner chose them and as the Mac confirmed them (item 4200). One write is out at a
/// time and each carries all the owner wants by then, so two switches turned quickly cannot undo each other. Pure.
public struct PushChoices: Sendable, Equatable {
    /// What the Mac last said it keeps.
    public let confirmed: PushSettings
    /// What the page shows: the Mac's word, with the owner's choices it has not answered yet.
    public let wanted: PushSettings
    /// The write that is out.
    public let sent: PushSettings?

    public init(confirmed: PushSettings) {
        self.init(confirmed: confirmed, wanted: confirmed, sent: nil)
    }

    private init(confirmed: PushSettings, wanted: PushSettings, sent: PushSettings?) {
        self.confirmed = confirmed
        self.wanted = wanted
        self.sent = sent
    }

    /// What is to be written now; `nil` while a write is out, or when the Mac keeps what is wanted already.
    public var due: PushSettings? { sent == nil && wanted != confirmed ? wanted : nil }

    public func choosing(_ key: WritableKeyPath<PushSettings, Bool>, _ on: Bool) -> PushChoices {
        var next: PushSettings = wanted
        next[keyPath: key] = on
        return PushChoices(confirmed: confirmed, wanted: next, sent: sent)
    }

    public func sending(_ settings: PushSettings) -> PushChoices {
        PushChoices(confirmed: confirmed, wanted: wanted, sent: settings)
    }

    /// The Mac's answer to the write: its word stands for every switch not turned again since the write left.
    public func answered(_ saved: PushSettings) -> PushChoices {
        var next: PushSettings = wanted
        let switches: [WritableKeyPath<PushSettings, Bool>] = [\.needsYou, \.ready, \.done]
        for key: WritableKeyPath<PushSettings, Bool> in switches where wanted[keyPath: key] == sent?[keyPath: key] {
            next[keyPath: key] = saved[keyPath: key]
        }
        return PushChoices(confirmed: saved, wanted: next, sent: nil)
    }

    /// The write did not go through: the page shows what the Mac confirmed, and the owner chooses again.
    public func refused() -> PushChoices { PushChoices(confirmed: confirmed) }

    /// A fresh reading of the Mac's switches; while a write is out, its answer is the newer word.
    public func read(_ settings: PushSettings) -> PushChoices { sent == nil ? PushChoices(confirmed: settings) : self }
}
