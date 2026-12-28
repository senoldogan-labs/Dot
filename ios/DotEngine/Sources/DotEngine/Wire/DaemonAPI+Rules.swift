import Foundation

public enum RuleAnswer: String, Decodable, Sendable {
    case allow, preapproved, ask, handoff
}

public enum PhoneRuleAnswer: String, CaseIterable, Encodable, Sendable {
    case ask, handoff

    public var answer: RuleAnswer {
        switch self {
        case .ask: .ask
        case .handoff: .handoff
        }
    }
}

/// What a rule's pattern fits, as data for the phone to word in the owner's language (item 4047): every use of its
/// tool, its commands run alone, the words it mentions whole, the letters it contains anywhere, or a pattern that
/// cannot be put in words, which the phone shows whole. `words` are the commands or words in the pattern's order,
/// empty for `every` and `pattern`.
public struct RuleReading: Decodable, Equatable, Sendable {
    public enum Fits: String, Sendable {
        case every, runs, mentions, contains, pattern
    }

    public let fits: Fits
    public let words: [String]
}

extension RuleReading.Fits: Decodable {
    /// A `fits` this phone does not know yet reads as `pattern`, so that it is shown whole, never worded as less.
    public init(from decoder: any Decoder) throws {
        let raw: String = try decoder.singleValueContainer().decode(String.self)
        self = RuleReading.Fits(rawValue: raw) ?? .pattern
    }
}

public struct SavedRule: Decodable, Identifiable, Sendable {
    public let id: String
    public let enabled: Bool
    public let behavior: RuleAnswer
    public let toolGlob: String
    public let matchRegex: String
    public let description: String
    /// What the pattern fits, read by the daemon from the tool and the pattern alone (item 4047); nil from an
    /// older Mac, where the stored description stands in, as before.
    public let reads: RuleReading?
    /// The owner's note: the stored description when somebody wrote it, empty when the drafter wrote it itself;
    /// nil from an older Mac, where the description stands in.
    public let note: String?
    public let neverDecidedBy: String?

    private enum CodingKeys: String, CodingKey {
        case id
        case enabled
        case behavior
        case toolGlob = "tool_glob"
        case matchRegex = "match_regex"
        case description
        case reads
        case note
        case neverDecidedBy = "never_decided_by"
    }
}

/// What a phone's key may change of a saved rule: only what makes Dot ask more (item 678, `routes_data.py`).
public enum RuleReach: Equatable, Sendable {
    /// The rule asks: the phone may switch it on, never off or delete it.
    case asks
    /// The rule lets steps through: the phone may switch it off or delete it, never on.
    case lets
    /// It lets steps through but holds back a later preapproved rule (item 981): the phone may not change it.
    case shields
}

/// The reach of `rule` among `rules`, which stand in the order the policy reads them (pure).
public func ruleReach(_ rule: SavedRule, among rules: [SavedRule]) -> RuleReach {
    switch rule.behavior {
    case .ask, .handoff: .asks
    case .preapproved: .lets
    case .allow:
        rules.drop { $0.id != rule.id }.dropFirst().contains { $0.enabled && $0.behavior == .preapproved } ? .shields : .lets
    }
}

public struct DraftRule: Decodable, Sendable {
    public let behavior: RuleAnswer
    public let toolGlob: String
    public let matchRegex: String
    public let description: String
    /// What the pattern fits (item 4047), so that Add rule's preview reads as the list does; nil from an older Mac,
    /// where the drafted description stands in.
    public let reads: RuleReading?

    private enum CodingKeys: String, CodingKey {
        case behavior
        case toolGlob = "tool_glob"
        case matchRegex = "match_regex"
        case description
        case reads
    }
}

public struct RuleTryout: Decodable, Sendable {
    public let scanned: Int
    public let fits: Int
    public let wouldDecide: Int
    public let partial: Bool
    public let problem: String?

    private enum CodingKeys: String, CodingKey {
        case scanned
        case fits
        case wouldDecide = "would_decide"
        case partial
        case problem
    }
}

public struct RuleActivity: Decodable, Sendable {
    public let rules: [Entry]
    public let partial: Bool
    public let problem: String?

    public struct Entry: Decodable, Sendable {
        public let ruleId: String
        public let decides: Int

        private enum CodingKeys: String, CodingKey {
            case ruleId = "rule_id"
            case decides
        }
    }
}

private struct RuleDraftBody: Encodable { let sentence: String }
private struct RuleSwitchBody: Encodable { let enabled: Bool }
private struct RuleTryoutBody: Encodable {
    let behavior: PhoneRuleAnswer
    let toolGlob: String
    let matchRegex: String
    let days: Int

    private enum CodingKeys: String, CodingKey {
        case behavior
        case toolGlob = "tool_glob"
        case matchRegex = "match_regex"
        case days
    }
}
private struct AddRuleBody: Encodable {
    let behavior: PhoneRuleAnswer
    let toolGlob: String
    let matchRegex: String
    let description: String

    private enum CodingKeys: String, CodingKey {
        case behavior
        case toolGlob = "tool_glob"
        case matchRegex = "match_regex"
        case description
    }
}

/// A site the owner gave Dot a free hand on (`SiteView`, item 4371).
public struct OpenSite: Decodable, Sendable, Hashable, Identifiable {
    public let site: String
    public let since: Double
    public var id: String { site }
}

/// An "Always allow" of the owner's in one chat (`StandingYesView`, item 4385).
public struct StandingYes: Decodable, Sendable, Hashable, Identifiable {
    public let id: String
    public let chat: String
    public let summary: String
    public let site: String?
    public let since: Double
}

extension DaemonAPI {
    public func rules() async throws(DaemonRequestError) -> [SavedRule] {
        try await get("/api/rules", query: [])
    }

    /// The sites Dot has a free hand on (item 4371), the newest first; `nil` on a Mac from before it.
    public func openSites() async throws(DaemonRequestError) -> [OpenSite]? {
        let route: String = "/api/policy/sites"
        do throws(DaemonRequestError) {
            return try await get(route, query: [])
        } catch {
            if case .status(let asked, 404, _) = error, asked == route { return nil }
            throw error
        }
    }

    /// Has Dot ask again on `site`; answers what is left.
    public func closeSite(_ site: String) async throws(DaemonRequestError) -> [OpenSite] {
        try await send("DELETE", "/api/policy/sites/\(site)", body: nil)
    }

    /// The owner's "Always allow" yeses in their chats (item 4385), the newest first; `nil` on a Mac from before it.
    public func standingYeses() async throws(DaemonRequestError) -> [StandingYes]? {
        let route: String = "/api/policy/yeses"
        do throws(DaemonRequestError) {
            return try await get(route, query: [])
        } catch {
            if case .status(let asked, 404, _) = error, asked == route { return nil }
            throw error
        }
    }

    /// Has Dot ask again for the steps of the yes `id`; answers what is left.
    public func takeBackYes(_ id: String) async throws(DaemonRequestError) -> [StandingYes] {
        try await send("DELETE", "/api/policy/yeses/\(id)", body: nil)
    }

    public func setRule(_ id: String, enabled: Bool) async throws(DaemonRequestError) -> SavedRule {
        try await send("PATCH", "/api/rules/\(id)", body: Self.json(RuleSwitchBody(enabled: enabled)))
    }

    public func deleteRule(_ id: String) async throws(DaemonRequestError) -> SavedRule {
        try await send("DELETE", "/api/rules/\(id)", body: nil)
    }

    public func ruleActivity(days: Int) async throws(DaemonRequestError) -> RuleActivity {
        try await get("/api/rules/usage", query: [URLQueryItem(name: "days", value: String(days))])
    }

    public func draftRule(_ sentence: String) async throws(DaemonRequestError) -> DraftRule {
        try await send("POST", "/api/rules/draft", body: Self.json(RuleDraftBody(sentence: sentence)))
    }

    public func previewRule(_ draft: DraftRule, answer: PhoneRuleAnswer, days: Int) async throws(DaemonRequestError) -> RuleTryout {
        let body = RuleTryoutBody(behavior: answer, toolGlob: draft.toolGlob, matchRegex: draft.matchRegex, days: days)
        return try await send("POST", "/api/rules/preview", body: Self.json(body))
    }

    public func addRule(_ draft: DraftRule, answer: PhoneRuleAnswer) async throws(DaemonRequestError) -> SavedRule {
        let body = AddRuleBody(behavior: answer, toolGlob: draft.toolGlob, matchRegex: draft.matchRegex, description: draft.description)
        return try await send("POST", "/api/rules", body: Self.json(body))
    }
}
