/// What `read` finds in the stored events of each run, kept while they are the same (item 3644): a piece of a streamed
/// reply changes no stored event, so nothing is read again for it, and an event stored at a run's end is read alone.
/// Used on one actor.
public final class RunFacts<Fact> {
    private let read: (EventRecord) -> Fact?
    private var kept: [String: (mark: TimelineMark, facts: [Fact])] = [:]
    /// How many events were read so far, for the tests that hold the cost.
    private(set) var eventsRead: Int = 0

    public init(_ read: @escaping (EventRecord) -> Fact?) { self.read = read }

    /// The facts of the run `run`, in the order of its events.
    public func facts(of run: String, in timeline: RunTimeline) -> [Fact] {
        let mark: TimelineMark = TimelineMark(timeline)
        let old = kept[run]
        if let old, old.mark == mark { return old.facts }
        var facts: [Fact] = []
        var start: Int = 0
        // Only grown at its end: the event that was the last one still stands at its place.
        if let old, old.mark.count > 0, old.mark.count < mark.count, timeline.events[old.mark.count - 1].id == old.mark.last {
            facts = old.facts
            start = old.mark.count
        }
        eventsRead += timeline.events.count - start
        facts.append(contentsOf: timeline.events[start...].compactMap(read))
        kept[run] = (mark, facts)
        return facts
    }

    /// The facts of every run of a chat; what was kept of a run that left it goes.
    public func facts(in runs: [String: RunTimeline]) -> [Fact] {
        kept = kept.filter { runs[$0.key] != nil }
        return runs.flatMap { facts(of: $0.key, in: $0.value) }
    }
}
