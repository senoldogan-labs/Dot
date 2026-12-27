import DotEngine

/// What VoiceOver says of an open chat (item 3903): an answer that finished, or a card that waits for the owner.
enum ChatNews: Equatable {
    case answer(start: String)
    case ask(Ask)
}

/// What an open chat has already said or seen, so that nothing is said twice.
enum ChatHeard: Equatable {
    /// Not yet seen current: what the chat holds then is no news.
    case opening
    /// `keys` name the answers and asks seen; an answer that ended no later than `since` is an older one coming in.
    case listening(keys: Set<String>, since: Double)

    /// A chat begun on this screen: all it will hold is news.
    static let newChat: ChatHeard = .listening(keys: [], since: -.infinity)
}

/// Who is there to hear the news.
enum ChatEar: Equatable {
    case here
    /// The app is not active: the news waits.
    case away
    /// Talk says the answers itself: the news counts as heard.
    case talking
}

/// A finished answer of the transcript: `key` is its run, so that the same answer under another row id is the same.
struct FinishedAnswer: Equatable {
    let key: String
    let markdown: String
    let ended: Double
}

/// What a chat holds now that could be news.
struct ChatPicture: Equatable {
    let current: Bool
    let answers: [FinishedAnswer]
    let asks: [Ask]
    /// No answer that ended before this is new to a chat first seen now.
    let newest: Double
    /// The answers that stand ready while their runs are still checked against the goal, by run (item 4337).
    let ready: [String: String]
    /// The runs at work: none that waits for the owner or for its turn.
    let atWork: Set<String>
    /// What the runs of messages said in a call have said so far, by run (item 4345).
    var replies: [String: [SpokenReply]] = [:]
}

/// The picture of a chat from its projection, the transcript's rows and the dock's entries. Words still being written
/// are no finished answer, and a card that takes no answer now asks nothing. Pure.
func chatPicture(chat: ChatProjection?, rows: [TranscriptItem], asks: [DockEntry]) -> ChatPicture {
    let answers: [FinishedAnswer] = rows.compactMap { row in
        guard case .answer(let id, let text, false, let ended?) = row else { return nil }
        let run: String? = chat.flatMap { reactionTarget(of: id, in: $0)?.run }
        return FinishedAnswer(key: run ?? id, markdown: text, ended: ended)
    }
    // A task's run is the chat's too (item 4046): its end moves the floor, so a page never brings its answer as news.
    let runs: [RunRecord] = (chat?.heldRuns ?? []) + (chat?.taskRuns ?? [])
    // The oldest run held is the floor where nothing has ended yet: the pages before it are older than it.
    let ends: [Double] = runs.compactMap(\.finishedAt) + answers.map(\.ended) + [runs.map(\.createdAt).min()].compactMap { $0 }
    return ChatPicture(
        current: chat?.freshness == .live, answers: answers, asks: asks.filter(\.phase.answerable).map(\.ask),
        newest: ends.max() ?? -.infinity,
        ready: Dictionary(
            runs.filter { $0.finishedAt == nil }.compactMap { run in readyAnswer(chat?.runs[run.id]?.events ?? []).map { (run.id, $0) } },
            uniquingKeysWith: { $1 }),
        atWork: Set(runs.filter { $0.status == "running" }.map(\.id)),
        replies: Dictionary(
            runs.filter { $0.finishedAt == nil && $0.source == "voice" }.map { run in
                (run.id, spokenReplies(chat?.runs[run.id]?.events ?? [], written: chat?.writing[run.id]))
            },
            uniquingKeysWith: { $1 }))
}

/// What to say of `picture` after `heard`, and what is heard then. Opening a chat says nothing, nor do older messages
/// loaded on the way back, nor anything said before. Pure.
func chatNews(_ heard: ChatHeard, picture: ChatPicture, ear: ChatEar) -> (heard: ChatHeard, news: [ChatNews]) {
    switch heard {
    case .opening:
        guard picture.current else { return (.opening, []) }
        let keys: [String] = picture.answers.map(\.key) + picture.asks.map(\.id)
        return (.listening(keys: Set(keys), since: picture.newest), [])
    case .listening(let keys, let since):
        guard ear != .away else { return (heard, []) }
        let fresh = unheard(keys: keys, since: since, picture: picture)
        guard ear == .here else { return (fresh.heard, []) }
        let said: [ChatNews] = fresh.answers.compactMap { spokenStart($0.markdown).map { .answer(start: $0) } }
        return (fresh.heard, said + fresh.asks.map { .ask($0) })
    }
}

/// What a call of this iPhone's own (item 3952) has yet to say of `picture`, whole, and what is heard then. Pure.
func freshNews(_ heard: ChatHeard, picture: ChatPicture) -> (heard: ChatHeard, answers: [FinishedAnswer], asks: [Ask]) {
    guard case .listening(let keys, let since) = heard else {
        return (chatNews(heard, picture: picture, ear: .talking).heard, [], [])
    }
    return unheard(keys: keys, since: since, picture: picture)
}

/// What a call has said of one run.
struct CallSaid: Equatable {
    /// The words of its answer, once one stood ready.
    var answer: String?
    /// The part (`CallLine.part`) its newest words are read under.
    var part: String = "answer"
    /// The words said of its replies while they were written, by reply (item 4345).
    var replies: [Int: String] = [:]
}

/// What a call says next.
struct CallLine: Equatable {
    /// The words of one answer or reply count together against how much of it is read aloud.
    let part: String
    let markdown: String
    /// Whether these are the answer's words, and not what is said on the way to it.
    let answers: Bool
}

/// What a call says next of `picture`, whose `answers` are the finished ones not heard yet (`freshNews`), and what it has
/// `said` then, by run. An answer is said as soon as it stands ready, and at the run's end what the check changed: the
/// lines added under the same words alone, else the new answer. Before that a reply is said sentence by sentence as it is
/// written (item 4345): the run's first one, and a later one when the call was `quiet` for a while, so that a task of many
/// steps does not talk without a pause; an answer that such a reply began goes on where it stands. Nothing while the chat is
/// not `opened` yet: what it holds then counts as said. Pure.
func callAnswers(
    _ said: [String: CallSaid], picture: ChatPicture, answers: [FinishedAnswer], opened: Bool, quiet: Bool
) -> (said: [String: CallSaid], lines: [CallLine], answered: Bool) {
    let ready: [(String, String)] = opened ? picture.ready.sorted { $0.key < $1.key }.map { ($0.key, $0.value) } : []
    var now: [String: CallSaid] = said
    var lines: [CallLine] = []
    var answered: Bool = false
    for (run, words) in ready + answers.map({ ($0.key, $0.markdown) }) {
        var of: CallSaid = now[run] ?? CallSaid()
        guard of.answer.map(callLines) != callLines(words) else { continue }
        let before: [(part: Int?, words: String)] = [(nil, of.answer ?? "")] + of.replies.sorted { $0.key > $1.key }.map { ($0.key, $0.value) }
        let begun = before.first { !$0.words.isEmpty && wordsLeft(of: words, after: $0.words) != nil }
        // An answer goes on under the reply it began as. What the check changed later is read however long the first one was,
        // and though a tap cut it.
        if of.answer != nil { of.part += "'" } else if let step: Int = begun?.part { of.part = String(step) }
        of.answer = words
        now[run] = of
        answered = true
        let left: String = begun.flatMap { wordsLeft(of: words, after: $0.words) } ?? words
        if !left.isEmpty { lines.append(CallLine(part: "\(run)/\(of.part)", markdown: left, answers: true)) }
    }
    for (run, replies) in picture.replies.sorted(by: { $0.key < $1.key }) where now[run]?.answer == nil {
        var of: CallSaid = now[run] ?? CallSaid()
        for reply in replies {
            let before: String = of.replies[reply.step] ?? ""
            guard opened else {
                of.replies[reply.step] = reply.markdown
                continue
            }
            // One passed over is over: a later one of the same run may have been said since.
            let speaks: Bool = !before.isEmpty || of.replies.isEmpty || (quiet && reply == replies.last && lines.isEmpty)
            guard speaks, before != reply.markdown,
                let left: String = before.isEmpty ? reply.markdown : wordsLeft(of: reply.markdown, after: before), !left.isEmpty
            else { continue }
            of.replies[reply.step] = reply.markdown
            lines.append(CallLine(part: "\(run)/\(reply.step)", markdown: left, answers: false))
        }
        now[run] = of
    }
    return (now, lines, answered)
}

/// The words of `markdown` a call has yet to read after it read `said`, in plain lines; `nil` when they do not begin with
/// what was said. Letters and digits alone are compared: a mark that was still open as it was read is no other word. Pure.
func wordsLeft(of markdown: String, after said: String) -> String? {
    let whole: String = callLines(markdown).joined(separator: "\n\n")
    var begun: Substring = callLines(said).joined(separator: "\n\n").filter { $0.isLetter || $0.isNumber }[...]
    var at: String.Index = whole.startIndex
    while let next: Character = begun.first {
        guard let found: String.Index = whole[at...].firstIndex(where: { $0.isLetter || $0.isNumber }), whole[found] == next else { return nil }
        begun = begun.dropFirst()
        at = whole.index(after: found)
    }
    // The signs that closed what was said go with it; "No" is not the start of "Nothing".
    let rest: Substring = whole[at...]
    if at > whole.startIndex, let next: Character = rest.first, next.isLetter || next.isNumber { return nil }
    return String(rest.drop { !$0.isLetter && !$0.isNumber && !"([«“\"'-+".contains($0) || $0.isWhitespace })
}

/// Whether a run whose answer the call has `said`, by run, is still at work in `picture`: its check may change the answer
/// or send the run on (item 4337). Not for other work of the chat, nor for a run that waits for the owner. Pure.
func answerChecked(_ said: [String: CallSaid], picture: ChatPicture) -> Bool {
    picture.atWork.contains { said[$0]?.answer != nil }
}

/// The answers and cards of `picture` not among `keys`, an answer older than `since` left out. Pure.
private func unheard(keys: Set<String>, since: Double, picture: ChatPicture) -> (heard: ChatHeard, answers: [FinishedAnswer], asks: [Ask]) {
    let answers: [FinishedAnswer] = picture.answers.filter { !keys.contains($0.key) }
    let asks: [Ask] = picture.asks.filter { !keys.contains($0.id) }
    let next: ChatHeard = .listening(keys: keys.union(answers.map(\.key)).union(asks.map(\.id)), since: since)
    return (next, answers.filter { $0.ended > since }, asks)
}

/// The lines of an answer a call reads aloud: its words, without its code and its tables, which are read in the chat. Pure.
func callLines(_ markdown: String) -> [String] {
    drawnBlocks(markdown).flatMap { block in
        switch block {
        case .code, .table: [String]()
        default: spokenLines(block)
        }
    }
    .map { $0.split(whereSeparator: \.isWhitespace).joined(separator: " ") }
    .filter { !$0.isEmpty }
}

/// How much of an answer or a question is said.
let spokenLimit: Int = 200
/// How much of its markdown is read for that, so that a long answer is not parsed whole.
private let spokenRead: Int = 1000

/// The start of `markdown` as plain words, a line for each of its blocks, cut at a word; `nil` when it has none. Pure.
func spokenStart(_ markdown: String) -> String? {
    let lines: [String] = drawnBlocks(String(markdown.prefix(spokenRead))).flatMap(spokenLines)
        .map { $0.split(whereSeparator: \.isWhitespace).joined(separator: " ") }
        .filter { !$0.isEmpty }
    let words: String = lines.joined(separator: "\n")
    guard !words.isEmpty else { return nil }
    guard words.count > spokenLimit else { return words }
    let cut: Substring = words.prefix(spokenLimit)
    return String(cut[..<(cut.lastIndex(where: \.isWhitespace) ?? cut.endIndex)]) + "\u{2026}"
}

private func spokenLines(_ block: DrawnBlock) -> [String] {
    switch block {
    case .heading(_, let text), .paragraph(let text), .listItem(_, _, let text), .quote(let text): [String(text.characters)]
    case .code(_, let text): [text]
    case .table(let header, let rows, _): ([header] + rows).map { $0.map { String($0.characters) }.joined(separator: ", ") }
    case .rule: []
    }
}

/// The words VoiceOver says of `news` in a chat with `actor`: a card says its title and what it asks.
func spokenWords(_ news: ChatNews, actor: String) -> String {
    switch news {
    case .answer(let start):
        String(localized: "\(actor) answered: \(start)", comment: "VoiceOver announcement in a chat: who answered and the start of the answer")
    case .ask(let ask):
        [askTitle(ask), spokenStart(ask.text)].compactMap { $0 }.joined(separator: "\n")
    }
}
