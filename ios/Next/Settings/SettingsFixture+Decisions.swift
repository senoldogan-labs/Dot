#if DEBUG
    import DotEngine
    import Foundation
    import Synchronization

    /// The held notes and saved rules of item 3856's scenes, which a tap changes as the Mac would, and the default
    /// model, which every scene takes as picked.
    enum DecisionsFixture {
        private struct Note: Encodable {
            let run_id: String
            let goal: String
            let origin: String
            let index: Int
            let text: String
            let at: Double
            let tainted: Bool
        }

        private struct Rule: Encodable {
            let id: String
            var enabled: Bool
            let behavior: String
            let tool_glob: String
            let match_regex: String
            let description: String
            let reads: Reading
            let note: String
        }

        /// What the daemon reads of a rule's pattern (item 4047).
        private struct Reading: Encodable {
            let fits: String
            let words: [String]
        }

        private struct Held {
            var notes: [Note]?
            var rules: [Rule]?
        }

        private static let held: Mutex<Held> = Mutex(Held(notes: nil, rules: nil))

        static func seed(scene: SettingsFixture) {
            let notes: [Note]? = scene == .memoryWaiting || scene == .memoryYes ? waitingNotes(now: Date().timeIntervalSince1970) : nil
            let rules: [Rule]? = scene == .rulesSaved ? savedRules : nil
            held.withLock { $0 = Held(notes: notes, rules: rules) }
        }

        /// The answer of a request these scenes own; `nil` leaves it to the other fixtures.
        static func answer(method: String, path: String, body: () -> Data?) -> (Int, String)? {
            // Read only by a path of this fixture: a request's stream may give its bytes once.
            let reads: Bool = path == "/api/models/main" || (method == "PATCH" && path.hasPrefix("/api/rules/"))
            let sent: [String: JSONValue] = (reads ? body() : nil).flatMap { try? JSONDecoder().decode([String: JSONValue].self, from: $0) } ?? [:]
            if method == "POST", path == "/api/models/main" { return sent["model"]?.string.map { (200, json(["main": $0])) } }
            let parts: [String] = path.split(separator: "/").map(String.init)
            return held.withLock { held in
                if let notes: [Note] = held.notes, parts.starts(with: ["api", "memories", "waiting"]) {
                    if method == "POST", parts.count == 6 { held.notes = notes.filter { $0.run_id != parts[3] } }
                    return (200, json(held.notes ?? []))
                }
                guard var rules: [Rule] = held.rules, parts.starts(with: ["api", "rules"]) else { return nil }
                if method == "GET", path == "/api/rules/usage" {
                    let used: String = rules.map { #"{"rule_id":"\#($0.id)","decides":2}"# }.joined(separator: ",")
                    return (200, #"{"rules":[\#(used)],"partial":false,"problem":null}"#)
                }
                if method == "GET", parts.count == 2 { return (200, json(rules)) }
                guard parts.count == 3, let index: Int = rules.firstIndex(where: { $0.id == parts[2] }) else { return nil }
                let rule: Rule
                switch method {
                case "PATCH":
                    rules[index].enabled = sent["enabled"]?.bool ?? rules[index].enabled
                    rule = rules[index]
                case "DELETE": rule = rules.remove(at: index)
                default: return nil
                }
                held.rules = rules
                return (200, json(rule))
            }
        }

        private static func json(_ value: some Encodable) -> String {
            guard let bytes: Data = try? JSONEncoder().encode(value) else { return "{}" }
            return String(decoding: bytes, as: UTF8.self)
        }

        private static func waitingNotes(now: Double) -> [Note] {
            [
                Note(run_id: "run_brief", goal: "Morning brief", origin: "schedule", index: 0,
                     text: "The client invoices are due on the fifth of each month.", at: now - 3600, tainted: false),
                Note(run_id: "run_watch", goal: "Watch the supplier's price page", origin: "watcher", index: 0,
                     text: "The supplier raised the price of the standard plan to 29 euros.", at: now - 86400, tainted: true),
            ]
        }

        /// In the policy's order: an allow rule above a preapproved one is held back by it, one below it is not.
        private static let savedRules: [Rule] = [
            Rule(id: "rule_shield", enabled: true, behavior: "allow", tool_glob: "web_fetch", match_regex: "",
                 description: "Read web pages without asking.", reads: Reading(fits: "every", words: []), note: "Read web pages without asking."),
            Rule(id: "rule_preapproved", enabled: true, behavior: "preapproved", tool_glob: "web_fetch", match_regex: "example",
                 description: "Always read example.com pages.", reads: Reading(fits: "contains", words: ["example"]), note: "Always read example.com pages."),
            Rule(id: "rule_allow", enabled: true, behavior: "allow", tool_glob: "shell", match_regex: "^git status",
                 description: "Run git status without asking.", reads: Reading(fits: "pattern", words: []), note: "Run git status without asking."),
            Rule(id: "rule_ask", enabled: true, behavior: "ask", tool_glob: "shell", match_regex: #"(?:\brm\b|\bsudo\b)"#,
                 description: "For any shell command that mentions “rm” or “sudo”: Dot asks you first.", reads: Reading(fits: "mentions", words: ["rm", "sudo"]),
                 note: ""),
        ]
    }
#endif
