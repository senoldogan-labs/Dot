import DotEngine
import Observation

/// How a chat is told: its steps in a tool mode, or the conversation alone (Show steps off, item 1915).
enum Telling: Equatable {
    case steps(DotEngine.ToolCallMode)
    /// Developer mode's steps (`DotEngine.flow`, item 4096).
    case flow(DotEngine.ToolCallMode)
    case conversation
}

/// What a chat's transcript is built from beside the picture's version: while it is the same, so is the transcript.
struct ShownKey: Equatable {
    let version: Int
    let pending: [PendingMessage]
    let telling: Telling
    let streaming: Bool
    let context: TranscriptContext
    let lines: TranscriptLines
}

/// A chat's transcript as the screen draws it: its rows and the blocks of the stream (`TranscriptBlock`).
struct ChatDrawn {
    let items: [TranscriptItem]
    let blocks: [TranscriptBlock]
    /// Where each bubble stands among its side's (item 3801), by its block's id.
    let places: [String: BubblePlace]
    /// Who said what each sent quote holds, by its message's id (item 3863).
    let quotes: [String: QuoteSide]

    /// The file origin of a transcript block's rows, independent of which chat is open.
    let fileSources: [String: TranscriptFileSource]
    /// The last ended run in each chat, to refresh its named-file cache.
    let filesAsOf: [String: String]

    static let empty: ChatDrawn = ChatDrawn(items: [], blocks: [], places: [:], quotes: [:], fileSources: [:], filesAsOf: [:])
}

/// What the chat screen built of one chat (item 2633: the Engineering team's chat froze while the owner typed, each key
/// building its 20 runs' 5,000 events again). The transcript is built once per change of what it is made of, each run's
/// rows kept while its own inputs are the same (`TranscriptMemo`), and the asks' ends read once per picture. Held by
/// `AppModel.shown(_:)` across opens of the chat; used on the main actor.
@MainActor
final class ChatShown {
    /// How many chats keep what was built of them.
    static let kept: Int = 8

    private let memo: TranscriptMemo = TranscriptMemo()
    private var key: ShownKey?
    private var drawn: ChatDrawn = .empty
    private var decided: (version: Int, asks: [String: String])?
    /// The first row of the newest steps the chat was opened with while older ones were still to come (item 4445).
    private var seam: String?
    private let decisions: RunFacts<(ask: String, status: String)> = RunFacts { event in
        guard event.kind == "approval_decided", let ask: String = event.data["approval_id"]?.string else { return nil }
        return (ask, event.data["status"]?.string ?? "")
    }
    private let memory: RunFacts<MascotFeed.MemoryCall> = RunFacts { event in
        guard event.kind == "tool_call", let tool: String = event.data["tool"]?.string, tool == "memory" || tool.hasSuffix("__memory") else { return nil }
        return MascotFeed.MemoryCall(eventId: event.id, runId: event.runId, action: event.data["args"]?["action"]?.string)
    }

    /// The chat's transcript and blocks for `key`, built only when `key` changed.
    func drawn(of chat: ChatProjection, key next: ShownKey) -> ChatDrawn {
        if key == next { return drawn }
        let items: [TranscriptItem] = placingOrders(transcript(of: chat, key: next), in: chat)
        let blocks: [TranscriptBlock] = joined(streamItems(items), run: chat.runOpenedAtItsEnd)
        var ended: [String: String] = [:]
        for run in (chat.view.map(DotEngine.ownRuns(of:)) ?? []) + chat.taskRuns where !run.isActive {
            ended[run.threadId] = run.id
        }
        drawn = ChatDrawn(items: items, blocks: blocks, places: bubblePlaces(blocks), quotes: quoteSides(items),
                          fileSources: memo.fileSources, filesAsOf: ended)
        key = next
        return drawn
    }

    /// The blocks of `items`, the newest steps of `run`, whose older ones are still to come, in blocks of their own.
    private func joined(_ items: [TranscriptItem], run: String?) -> [TranscriptBlock] {
        if let run, let message = items.firstIndex(where: { $0.id == "u:\(run)" }), message + 1 < items.count { seam = items[message + 1].id }
        return TranscriptBlock.of(items, sources: memo.fileSources, seam: seam)
    }

    /// The chat's transcript told as `key` says, its runs' rows taken from the memo while they are the same.
    func transcript(of held: ChatProjection, key: ShownKey) -> [TranscriptItem] {
        let chat: ChatProjection = held.readable
        return switch key.telling {
        case .steps(let mode):
            DotEngine.transcript(
                of: chat, pending: key.pending, mode: mode, streaming: key.streaming, context: key.context, lines: key.lines, memo: memo)
        case .flow(let mode):
            DotEngine.flow(
                of: chat, pending: key.pending, mode: mode, streaming: key.streaming, context: key.context, lines: key.lines, memo: memo)
        case .conversation:
            DotEngine.conversation(of: chat, pending: key.pending, streaming: key.streaming, context: key.context, lines: key.lines, memo: memo)
        }
    }

    /// The memory calls of `runs`, a run after the other.
    func memoryCalls(of chat: ChatProjection?, runs: [String]) -> [MascotFeed.MemoryCall] {
        runs.flatMap { run in chat?.runs[run].map { memory.facts(of: run, in: $0) } ?? [] }
    }

    /// How each ask of the chat ended, by approval id (its `approval_decided` events). A picture made by a piece of a
    /// streamed reply reads no stored event again (item 3644).
    func decidedAsks(of chat: ChatProjection?, version: Int) -> [String: String] {
        if let decided, decided.version == version { return decided.asks }
        var asks: [String: String] = [:]
        for decision in decisions.facts(in: chat?.runs ?? [:]) { asks[decision.ask] = decision.status }
        decided = (version, asks)
        return asks
    }
}

/// The composer's words and the queued message being edited in it (§20), apart from the chat screen's state: a key the
/// owner types draws the composer, not the transcript (item 2633). The screen writes them from its actions and never
/// reads them while it draws.
@MainActor
@Observable
final class ComposerDraft {
    var text: String = ""
    var edit: QueueEdit?
    /// Whether the owner is in the middle of a message (`stillWriting`): a question that comes then leaves the box.
    var isWriting: Bool = false
}

/// Whether the owner is writing a message: the box has the cursor or dictates, or it had it in this visit and what they
/// wrote still stands there. Words kept from an earlier visit alone are no writing.
func stillWriting(before: Bool, focused: Bool, dictating: Bool, hasContent: Bool) -> Bool {
    focused || dictating || (before && hasContent)
}
