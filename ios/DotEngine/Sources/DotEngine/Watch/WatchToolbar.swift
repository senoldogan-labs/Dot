/// The watched picture's controls. A deadline belongs to one uninterrupted wait, not to the next time the bar shows.
public struct WatchToolbar: Sendable {
    public private(set) var shown: Bool = true
    public private(set) var deadline: Int?
    private var sequence: Int = 0
    private var live: Bool = false
    private var reading: Bool = false

    public init() {}

    public mutating func update(live: Bool, voiceOver: Bool) {
        self.live = live
        reading = voiceOver
        if reading { shown = true }
        schedule()
    }

    public mutating func tap() {
        guard !reading else { return }
        shown.toggle()
        schedule()
    }

    public mutating func elapsed(_ token: Int) {
        guard deadline == token, !reading else { return }
        deadline = nil
        shown = false
    }

    private mutating func schedule() {
        guard live, shown, !reading else {
            deadline = nil
            return
        }
        if deadline == nil {
            sequence += 1
            deadline = sequence
        }
    }
}
