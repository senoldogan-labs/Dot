import DotEngine
import SwiftUI

// The rows of a chat, each drawn again for a change of what it shows and for nothing else (item 4457). The chat screen
// is drawn for every change of the chat, some hundred view bodies for one word before, and it hands its rows closures,
// which are never equal, so SwiftUI drew every row in sight with it.

/// What a row shows of its chat beside its own item.
struct RowFacts: Equatable {
    /// The answer is a task's: its reactions are on its own screen (item 4046).
    var ofTask: Bool = false
    /// The reactions that stand on the answer.
    var reactions: Set<String> = []
    /// The pictures the chat shows already, where the words may name one.
    var pictures: [String] = []
    /// The task's run works, and the owner stopped it from here.
    var taskWorks: Bool = false
    var taskStops: Bool = false
    /// The question's card as the dock knows it.
    var choice: DockEntry?
    /// The steps shown from the live line, and whether that line says the work.
    var stepsShown: Bool = false
    var linesTheWork: Bool = false
}

/// All that one block of the chat shows.
struct RowShows: Equatable {
    let block: TranscriptBlock
    /// The open chat, which the outbox's key of a new one is until the Mac names it.
    let thread: String
    /// The chat and the run the block's files belong to; `nil` for a row of no run, which belongs to the open chat.
    var source: TranscriptFileSource?
    var filesAsOf: String?
    var stamp: MessageStamp?
    var tail: Bool = true
    var quoteAuthor: QuoteAuthor?
    /// Developer mode's flow, and whether the block is the stretch that says the call at work.
    var flows: Bool = false
    var saysWork: Bool = false
    let facts: RowFacts
}

/// One row: its content is made only when `shows` is another. The content must read the chat's picture nowhere, or a
/// change of anything in the chat draws the row again.
struct TranscriptRow<Content: View>: View, Equatable {
    let shows: RowShows
    @ViewBuilder let content: () -> Content

    nonisolated static func == (one: Self, other: Self) -> Bool { one.shows == other.shows }

    var body: some View {
        let _ = RowMeter.drew(shows.block.id)
        content()
    }
}

/// A block with the words or the thinking being written in it as they stand now: this view alone reads them, so a word
/// draws their row and not the screen. Any other block is given as it is.
struct WrittenOn<Content: View>: View {
    let block: TranscriptBlock
    let thread: String
    @ViewBuilder let content: (TranscriptBlock) -> Content
    @Environment(AppModel.self) private var model: AppModel

    var body: some View {
        let writes: Bool = block.isBeingWritten
        let _ = writes ? RowMeter.drew(block.id) : ()
        // One view for both, so that a step the owner opened stays open as the thought beside it is stored (item 4375).
        content(writes ? block.writtenOn(model.written(in: thread)) : block)
    }
}

extension TranscriptBlock {
    /// Whether words or thinking are being written in the block.
    var isBeingWritten: Bool {
        switch self {
        case .item(let item): item.isBeingWritten
        case .steps(let rows): rows.contains(where: \.isBeingWritten)
        }
    }

    /// The block with what is being written in it as `written` has it. Pure.
    func writtenOn(_ written: ChatWritten?) -> TranscriptBlock {
        guard let written else { return self }
        return switch self {
        case .item(let item): .item(item.writtenOn(written))
        case .steps(let rows): .steps(rows.map { $0.writtenOn(written) })
        }
    }
}

extension TranscriptItem {
    fileprivate var isBeingWritten: Bool {
        switch self {
        case .answer(_, _, let writing, _): writing
        case .thought(_, _, let live): live
        default: false
        }
    }

    fileprivate func writtenOn(_ written: ChatWritten) -> TranscriptItem {
        guard isBeingWritten, let text: String = written.text(of: id) else { return self }
        return switch self {
        case .answer(_, _, _, let endedAt): .answer(id: id, text: text, writing: true, endedAt: endedAt)
        default: .thought(id: id, text: text, live: true)
        }
    }
}

/// Which rows of an open chat have come, so that a new last message rises and one that stood there already does not (items
/// 4127, 4176 and 4457). Kept by reference, as `ReadingPlace` is: the rows write it as they appear, and in the screen's
/// state each of them drew the screen again.
@MainActor
final class RowArrivals {
    private var came: Set<String> = []
    private var opened: Bool = false
    /// The words of the messages drawn while they waited: the row one turns into once the Mac takes it.
    private var waited: Set<String> = []
    /// What Dot's replies that stood here say, by run: the run's end, and its going on after an answer, give one another row.
    private var said: [String: Set<String>] = [:]

    /// The rows a chat opens with, which stand still; an empty chat opens at once, so that its first message can rise.
    func open(with ids: [String]) {
        guard !opened else { return }
        came.formUnion(ids)
        opened = true
    }

    func wait(for words: [String]) { waited.formUnion(words) }

    /// Whether `block`, a block of `run`'s, rises as it comes: the last of the chat, and none whose words stood there.
    func rises(_ block: TranscriptBlock, run: String?, last: String?) -> Bool {
        messageRises(id: block.id, lastId: last, arrived: came, seeded: opened) && !stood(block, run: run)
    }

    private func stood(_ block: TranscriptBlock, run: String?) -> Bool {
        guard case .item(let item) = block, !came.contains(block.id) else { return false }
        guard case .answer(_, let text, false, _) = item, let run else { return standsForWaiting(item, waited: waited) }
        return came.contains(writtenRow(of: run)) || said[run]?.contains { sameWords($0, text) } == true
    }

    /// `block` stands on the screen.
    func appeared(_ block: TranscriptBlock, run: String?) {
        let first: Bool = came.insert(block.id).inserted
        guard case .item(let item) = block else { return }
        switch item {
        // What a new row stood for is let go: the same words later, never waiting here, rise as any message, and so does the
        // next reply of the run when none of it was seen being written.
        case .owner(_, let text, _, _) where first && standsForWaiting(item, waited: waited): waited.remove(text)
        case .answer(_, let text, false, _):
            guard let run else { return }
            if first { came.remove(writtenRow(of: run)) }
            said[run, default: []].insert(text)
        default: break
        }
    }
}

/// The id of the row that shows the words being written of `run`.
private func writtenRow(of run: String) -> String { "w:\(run)" }

/// Counts how often each row, and "screen", is drawn, for the test that holds what a change draws; off in the app.
@MainActor
enum RowMeter {
    static var drawn: [String: Int]?

    static func drew(_ id: String) {
        if drawn != nil { drawn?[id, default: 0] += 1 }
    }
}
