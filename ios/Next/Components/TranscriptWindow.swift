/// The stretch of a long chat the transcript draws (item 2633): its newest blocks, and older ones as the owner scrolls up
/// to them. The Engineering team's chat held 559 blocks, and its lazy stack still made a view of each at every open: a
/// second of the main thread. The phone holds the rest, so showing them takes no read of the Mac.
enum TranscriptWindow: Equatable {
    /// The newest `first` blocks of a chat of more than `whole`; every block of a smaller one.
    case newest
    /// From this block on; the newest `first` once no block has that id.
    case from(String)
    /// Every block: the owner read a page of older runs, or looks for words in the chat.
    case all

    /// How many blocks a chat may hold and still be drawn whole: a chat of a few dozen turns scrolls to its top with no
    /// window to grow on the way (`ChatScrollUITests`, `n2-long`'s 24 turns).
    static let whole: Int = 120
    /// How many of the newest blocks a bigger chat opens with: more than a screen at the smallest text.
    static let first: Int = 30
    /// How many older blocks each "Load earlier activity" adds.
    static let step: Int = 40
    /// How many of the last blocks drawn are never lazy (item 4038): about a screen or more of them, so that the chat's
    /// end has its rows laid out whatever height the lazy stack above them estimates.
    static let tail: Int = 20

    /// The blocks drawn. Pure.
    func drawn(_ blocks: [TranscriptBlock]) -> ArraySlice<TranscriptBlock> {
        switch self {
        case .all:
            return blocks[...]
        case .from(let start):
            if let at = blocks.firstIndex(where: { $0.id == start }) ?? blocks.firstIndex(where: { $0.wasStarted(by: start) }) {
                return blocks[at...]
            }
            return Self.newest(blocks)
        case .newest:
            return Self.newest(blocks)
        }
    }

    /// Where the rows that are never lazy start among the blocks drawn, `ids` their ids (item 4038): at the block
    /// `held`, so that a block that comes at the end moves no row from the one stack to the other, which the owner would
    /// see. The last `tail` once no block has that id, and while the chat follows its end with more than three times
    /// `tail` blocks from the held one on: the rows that move then are far above the screen. Pure.
    static func tailStart(_ ids: [String], held: String?, following: Bool) -> Int {
        let last: Int = max(0, ids.count - tail)
        guard let held, let at = ids.firstIndex(of: held) else { return last }
        return following && ids.count - at > 3 * tail ? last : at
    }

    /// The window a chat opens with: its newest blocks, and of a run whose older steps still come (`run`, item 4445) those
    /// after its message, so that the steps that come go before the window and move nothing in it. `nil` with no block to
    /// begin at. Pure.
    static func opening(_ blocks: [TranscriptBlock], run: String?) -> TranscriptWindow? {
        let newest: ArraySlice<TranscriptBlock> = Self.newest(blocks)
        guard let run, let message = blocks.firstIndex(where: { $0.id == "u:\(run)" }), message + 1 < blocks.count else {
            return newest.first.map { .from($0.id) }
        }
        return .from(blocks[max(message + 1, newest.startIndex)].id)
    }

    private static func newest(_ blocks: [TranscriptBlock]) -> ArraySlice<TranscriptBlock> {
        blocks.count <= whole ? blocks[...] : blocks.suffix(first)
    }

    /// The window with `step` more of the blocks before it. Pure.
    func earlier(_ blocks: [TranscriptBlock]) -> TranscriptWindow {
        let from: Int = blocks.count - drawn(blocks).count
        return from <= Self.step ? .all : .from(blocks[from - Self.step].id)
    }

    /// The window that draws the block holding `id` (a message, or a step among a block's rows) with a block above it;
    /// this one when it draws that block already or no block holds it (it may be in a page of older runs still to be
    /// read). Pure.
    func reaching(_ id: String, in blocks: [TranscriptBlock]) -> TranscriptWindow {
        let from: Int = blocks.count - drawn(blocks).count
        guard let at = blocks.firstIndex(where: { $0.holds(id) }) else { return self }
        if at >= from { return self }
        return at <= 1 ? .all : .from(blocks[at - 1].id)
    }
}

extension TranscriptBlock {
    /// Whether a block of steps, `id`, is part of this one: older steps that came joined it at its start.
    func wasStarted(by id: String) -> Bool {
        guard case .steps(let rows) = self else { return false }
        return rows.contains { "steps:" + $0.id == id }
    }

    /// Whether the block is the item `id` or holds it among its steps.
    func holds(_ id: String) -> Bool {
        switch self {
        case .item(let item): item.id == id
        case .steps(let rows): rows.contains { $0.id == id }
        }
    }
}
