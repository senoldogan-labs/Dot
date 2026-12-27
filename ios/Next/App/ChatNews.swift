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
        atWork: Set(runs.filter { $0.status == "running" }.map(\.id)))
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

/// What a call says next of `picture`, whose `answers` are the finished ones not heard yet (`freshNews`), and what it has
/// `said` then, by run: an answer as soon as it stands ready, and at the run's end what the check changed: the lines added
/// under the same words alone, else the new answer. Nothing while the chat is not `opened` yet. Pure.
func callAnswers(_ said: [String: String], picture: ChatPicture, answers: [FinishedAnswer], opened: Bool) -> (said: [String: String], markdown: [String]) {
    let ready: [(String, String)] = opened ? picture.ready.sorted { $0.key < $1.key }.map { ($0.key, $0.value) } : []
    var now: [String: String] = said
    var markdown: [String] = []
    for (run, words) in ready + answers.map({ ($0.key, $0.markdown) }) {
        let (before, lines): ([String], [String]) = (now[run].map(callLines) ?? [], callLines(words))
        guard now[run] == nil || before != lines else { continue }
        now[run] = words
        markdown.append(!before.isEmpty && lines.starts(with: before) ? lines.dropFirst(before.count).joined(separator: "\n\n") : words)
    }
    return (now, markdown)
}

/// Whether a run whose answer the call has `said`, by run, is still at work in `picture`: its check may change the answer
/// or send the run on (item 4337). Not for other work of the chat, nor for a run that waits for the owner. Pure.
func answerChecked(_ said: [String: String], picture: ChatPicture) -> Bool {
    picture.atWork.contains { said[$0] != nil }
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
