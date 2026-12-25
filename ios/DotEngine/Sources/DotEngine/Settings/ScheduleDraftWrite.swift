/// One open schedule sheet. Claim the write in the button action, before starting its task.
/// A successful sheet stays locked through dismissal; a refusal leaves its draft editable.
public enum ScheduleDraftWrite: Equatable, Sendable {
    case editing
    case saving
    case saved
    case failed(SettingsFailure)

    public var canChange: Bool {
        switch self {
        case .editing, .failed: true
        case .saving, .saved: false
        }
    }

    public mutating func begin() -> Bool {
        guard canChange else { return false }
        self = .saving
        return true
    }

    public mutating func finish(_ failure: SettingsFailure?) {
        guard self == .saving else { return }
        self = failure.map(Self.failed) ?? .saved
    }
}
