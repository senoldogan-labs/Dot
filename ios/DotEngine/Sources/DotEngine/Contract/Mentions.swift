import Foundation

/// Whether a mention names a bot or a team.
public enum MentionKind: Equatable, Sendable {
    case bot
    case team
}

/// A bot or a team the words mention (item 3778): the `@name` token the `@` panel puts in the box (`mentionToken`),
/// whose face and tag colour it wears. An `@word` that names no bot and no team is plain words and makes no tag.
public struct MentionTag: Equatable, Sendable, Identifiable {
    public let token: String
    public let name: String
    public let id: String
    public let look: AgentLook?
    public let kind: MentionKind
}

/// The token the `@` panel puts in the box for a bot or a team: its name after `@`, spaces as hyphens.
public func mentionToken(_ name: String) -> String {
    "@" + name.replacingOccurrences(of: " ", with: "-")
}

/// The bots and teams `words` mention, in the order they first stand, each once. Pure.
///
/// A token counts only where it stands as its own word: at the start, after a space or an opening bracket or quote
/// (not inside an address, a link or a longer word), and ending the word there — a letter, a digit, `-` or `_` after
/// it makes a longer word, while punctuation and the apostrophe of a Turkish suffix (`@Scout'a`) end it. Where one
/// name begins another the longest that ends a word wins; a bot comes before a team of the same name.
///
/// It runs on each keystroke in the composer and for each owner's bubble drawn, so words without an `@` cost one scan
/// and nothing is built for them.
public func mentionTags(in words: String, agents: [AgentSummary], teams: [TeamSummary]) -> [MentionTag] {
    var known: [MentionTag]? = nil
    var tags: [MentionTag] = []
    var from: String.Index = words.startIndex
    while let at: String.Index = words[from...].firstIndex(of: "@") {
        from = words.index(after: at)
        if at != words.startIndex, !mentionMayFollow(words[words.index(before: at)]) { continue }
        let candidates: [MentionTag] = known ?? knownMentions(agents: agents, teams: teams)
        known = candidates
        let rest: Substring = words[at...]
        var best: MentionTag? = nil
        for candidate in candidates where candidate.token.count > (best?.token.count ?? 0) && rest.hasPrefix(candidate.token) {
            let end: String.Index = rest.index(at, offsetBy: candidate.token.count)
            if end == words.endIndex || !mentionGoesOn(words[end]) { best = candidate }
        }
        if let best, !tags.contains(where: { $0.token == best.token }) { tags.append(best) }
    }
    return tags
}

/// Every named bot's and team's tag, bots first; a record with no name names nothing (its token would be a bare `@`).
private func knownMentions(agents: [AgentSummary], teams: [TeamSummary]) -> [MentionTag] {
    let bots: [MentionTag] = agents.filter { !$0.record.name.isEmpty }.map {
        MentionTag(token: mentionToken($0.record.name), name: $0.record.name, id: $0.record.id, look: $0.record.look, kind: .bot)
    }
    let groups: [MentionTag] = teams.filter { !$0.record.name.isEmpty }.map {
        MentionTag(token: mentionToken($0.record.name), name: $0.record.name, id: $0.record.id, look: nil, kind: .team)
    }
    return bots + groups
}

/// The marks a mention may follow besides a space: an opening bracket or quote.
private let mentionOpeners: Set<Character> = ["(", "[", "{", "\"", "'", "“", "‘", "«"]

/// Whether a mention's `@` may stand right after `mark`.
private func mentionMayFollow(_ mark: Character) -> Bool {
    mark.isWhitespace || mentionOpeners.contains(mark)
}

/// Whether `mark` right after a token makes it a longer word rather than ending it.
private func mentionGoesOn(_ mark: Character) -> Bool {
    mark.isLetter || mark.isNumber || mark == "-" || mark == "_"
}
