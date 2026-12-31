import Foundation

/// The words and the thinking being written in a chat, by run (item 4457). They come many times a second, and only their own
/// rows show them grow.
public struct ChatWritten: Sendable, Equatable {
    public let words: [String: String]
    public let thoughts: [String: LiveThought]

    /// The text of the transcript's row `id` as it stands now (`liveRows`: `w:<run>` or `th:<run>:<step>`); `nil` for a row of
    /// which nothing is written any more. Pure.
    public func text(of id: String) -> String? {
        if id.hasPrefix("w:") { return words[String(id.dropFirst(2))] }
        return thoughts.first { id == liveThoughtId(run: $0.key, step: $0.value.step) }?.value.text
    }
}

/// The id of the row that shows the thinking of `run`'s open `step`.
func liveThoughtId(run: String, step: Int) -> String { "th:\(run):\(step)" }

/// What the text being written of a run says beside itself: that the run writes or thinks, that the answer is past the
/// mascot's few characters, and that a wait for the model told before it is over.
private struct WrittenSigns: Equatable {
    let writes: Bool
    let isLong: Bool
    let thinks: Int?
    let work: WorkNow?
    let step: Int?
    let isNewest: Bool
}

extension ChatProjection {
    public var written: ChatWritten { ChatWritten(words: writing, thoughts: thinking) }

    /// The chat with `written` as its words and thinking.
    public func with(_ written: ChatWritten) -> ChatProjection {
        var next: ChatProjection = self
        next.writing = written.words
        next.thinking = written.thoughts
        return next
    }

    /// Whether nothing but how far its words and its thinking have gone on parts this chat from `next`: their rows alone
    /// show something new then. The first of them is more than that, and so is the first after any stored event. Pure.
    public func isOnlyWrittenOn(in next: ChatProjection) -> Bool {
        let runs: Set<String> = Set(writing.keys).union(thinking.keys)
        guard !runs.isEmpty, runs == Set(next.writing.keys).union(next.thinking.keys),
            runs.allSatisfy({ signs(of: $0) == next.signs(of: $0) })
        else { return false }
        var same: ChatProjection = next.with(written)
        same.streamActivity = streamActivity
        return same == self
    }

    private func signs(of run: String) -> WrittenSigns {
        let words: String = writing[run] ?? ""
        let activity: StreamActivity? = streamActivity[run]
        return WrittenSigns(
            writes: words.contains { !$0.isWhitespace }, isLong: !words.dropFirst(mascotWritesPast).isEmpty,
            thinks: thinking[run].flatMap { $0.text.isEmpty ? nil : $0.step }, work: activity?.work, step: activity?.step,
            isNewest: (activity?.ts ?? 0) > (runs[run]?.events.last?.ts ?? 0))
    }
}
