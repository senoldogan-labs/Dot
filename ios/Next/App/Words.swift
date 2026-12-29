import DotEngine
import Foundation

// The words of the chat (wave N2), in one place so the phone says each thing one way. Where the web has a word file
// (`dockwords.js`, `linewords.js`, `approvals.js`), these are its words.

/// The app's strings in the language of `locale` (its `.lproj`); the main bundle for a language the app has none of,
/// which is the device's own choice of language.
func wordsBundle(_ locale: Locale) -> Bundle {
    guard let code: String = locale.language.languageCode?.identifier,
        let path: String = Bundle.main.path(forResource: code, ofType: "lproj"), let bundle: Bundle = Bundle(path: path)
    else { return .main }
    return bundle
}

/// The app's one duration shape (§19): "41 dk 15 sn", "1 sa 47 dk 23 sn", "14 sn"; English "41m 15s".
func durationWords(_ seconds: Int, locale: Locale) -> String {
    let parts: DurationParts = DurationParts.of(seconds)
    let bundle: Bundle = wordsBundle(locale)
    if parts.hours > 0 {
        if parts.showsSeconds {
            return String(
                localized: "\(parts.hours)h \(parts.minutes)m \(parts.seconds)s", bundle: bundle, locale: locale,
                comment: "A duration of hours, minutes and seconds, e.g. 1h 47m 23s")
        }
        return String(localized: "\(parts.hours)h \(parts.minutes)m", bundle: bundle, locale: locale, comment: "A duration of hours and minutes, e.g. 12h 5m")
    }
    if parts.minutes > 0 {
        return String(localized: "\(parts.minutes)m \(parts.seconds)s", bundle: bundle, locale: locale, comment: "A duration of minutes and seconds, e.g. 41m 15s")
    }
    return String(localized: "\(parts.seconds)s", bundle: bundle, locale: locale, comment: "A duration of seconds, e.g. 14s")
}

/// The fold's line: "Worked for 2m 14s", no counts (item 1904: the owner reads how long, the steps are a tap away); of the
/// answers before the last, how many (item 4416).
func foldWords(_ fold: WorkFold, locale: Locale) -> String {
    if fold.versions == 1 {
        return String(localized: "Previous version", bundle: wordsBundle(locale), locale: locale, comment: "Chat: a line over an answer; a tap opens the answer Dot wrote before it")
    }
    if fold.versions > 1 {
        return String(localized: "\(fold.versions) previous versions", bundle: wordsBundle(locale), locale: locale, comment: "Chat: a line over an answer; a tap opens the answers Dot wrote before it; the argument is how many, two or more")
    }
    let took: String = durationWords(fold.seconds, locale: locale)
    return String(localized: "Worked for \(took)", bundle: wordsBundle(locale), locale: locale, comment: "Work fold: how long a stretch of work took; the argument is a duration")
}

/// Developer mode's line of a run's work (item 4096), at `now`.
func runLineWords(_ span: RunSpan, now: Date, locale: Locale) -> String {
    let bundle: Bundle = wordsBundle(locale)
    switch span {
    case .working(let since):
        let took: String = durationWords(max(0, Int(now.timeIntervalSince1970 - since)), locale: locale)
        return String(localized: "Working for \(took)", bundle: bundle, locale: locale, comment: "Developer mode, the line of a run at work: how long it has run; the argument is a duration")
    case .worked(let seconds):
        return String(localized: "Worked for \(durationWords(seconds, locale: locale))", bundle: bundle, locale: locale, comment: "Work fold: how long a stretch of work took; the argument is a duration")
    case .stopped(let seconds):
        return String(localized: "You stopped after \(durationWords(seconds, locale: locale))", bundle: bundle, locale: locale, comment: "Developer mode, the line of a run the owner stopped; the argument is a duration")
    case .continued(let seconds):
        return String(localized: "Continued for \(durationWords(seconds, locale: locale))", bundle: bundle, locale: locale, comment: "Developer mode, the line of the work after a message sent into the run; the argument is a duration")
    }
}

/// Developer mode's line of a summary of the older part of the chat (item 4096), with the prompt's size before and after.
func compactionWords(before: Int?, after: Int?, locale: Locale) -> String {
    let bundle: Bundle = wordsBundle(locale)
    guard let before, let after else {
        return String(localized: "Context compacted", bundle: bundle, locale: locale, comment: "Developer mode: the older part of the chat was summarised")
    }
    return String(
        localized: "Context compacted · \(tokenWords(before, locale: locale)) → \(tokenWords(after, locale: locale)) tokens", bundle: bundle,
        locale: locale, comment: "Developer mode: the older part of the chat was summarised; the arguments are the prompt's size before and after")
}

/// The line of a stretch of steps once they are done (item 4096): one call as its row says it, one thought by its own
/// words, else what was done.
func stretchWords(_ steps: [TranscriptItem], locale: Locale) -> String {
    let calls: [ToolEntry] = steps.compactMap { if case .tool(let entry) = $0 { entry } else { nil } }
    let thoughts: [String] = steps.compactMap { if case .thought(_, let text, _) = $0 { text } else { nil } }
    if calls.count == 1 { return toolLine(calls[0]) }
    if !calls.isEmpty { return doneWords(calls, locale: locale) }
    let thought: String = String(localized: "Thought", bundle: wordsBundle(locale), locale: locale, comment: "Work log: a step's thinking, folded")
    if thoughts.count == 1 { return thoughtHeadline(thoughts[0]) ?? thought }
    return String(
        localized: "Thought (×\(thoughts.count))", bundle: wordsBundle(locale), locale: locale,
        comment: "Developer mode: several thoughts in one folded line; the argument is how many")
}

/// A thought in the few words a line has: its newest bold heading, else its first sentence; no markdown marks. Pure.
func thoughtHeadline(_ text: String) -> String? {
    let lines: [String] = text.split(whereSeparator: \.isNewline).map { $0.trimmingCharacters(in: .whitespaces) }
    if let heading: String = lines.last(where: { $0.count > 4 && $0.hasPrefix("**") && $0.hasSuffix("**") }) { return plainWords(heading) }
    guard let line: String = thoughtPreview(text, live: false) else { return nil }
    let sentence: Substring = line.range(of: #"[.!?…](?=\s|$)"#, options: .regularExpression).map { line[..<$0.upperBound] } ?? line[...]
    return sentence.hasSuffix(".") ? String(sentence.dropLast()) : String(sentence)
}

/// The headline of a thought still being written, from what is whole of it: it changes with a line, not with a word. Pure.
func liveThoughtHeadline(_ text: String) -> String? {
    if let newline: String.Index = text.lastIndex(where: \.isNewline) { return thoughtHeadline(String(text[..<newline])) }
    return text.range(of: #"[.!?…](\s|$)"#, options: .regularExpression) == nil ? nil : thoughtHeadline(text)
}

/// What a call at work does, in the present tense (item 4096).
func runningWords(_ entry: ToolEntry) -> String {
    if entry.waitsAwayUpTo != nil || isDotTool(entry) { return toolLine(entry) }
    if !entry.title.isEmpty { return entry.title }
    return callPhrase(HelperStep(tool: entry.tool, target: entry.target, line: "", at: entry.startedAt))
}

/// The composer's placeholder in a bot's chat (item 3620): "Message Scout" in English, and in Turkish the name with
/// its dative suffix, "Scout'a yaz" / "Dot'a yaz" — a format string cannot carry the suffix, so Turkish is built
/// here and the catalog's Turkish for "Message %@" is only the fallback a mismatched bundle would read.
func messagePlaceholder(_ name: String, locale: Locale) -> String {
    if locale.language.languageCode?.identifier == "tr" {
        return "\(name)'\(turkishDativeSuffix(of: name)) yaz"
    }
    return String(
        localized: "Message \(name)", bundle: wordsBundle(locale), locale: locale,
        comment: "Placeholder of the composer in a bot's chat; the argument is the bot's name")
}

/// The Turkish dative suffix of a name (item 3620), by how the last word is said: a word with vowels by its last
/// vowel, `a` (back a/ı/o/u) or `e` (front e/i/ö/ü), with the buffer `y` after a vowel (`ya`/`ye`); a number by
/// its last spoken word ("T3" is "te üç": `e`; "Ece2" is "iki": `ye`); a word with no vowel by its letters' names
/// ("Brr" is "be re re": `ye`).
private func turkishDativeSuffix(of name: String) -> String {
    let word: String = name.split(whereSeparator: \.isWhitespace).last.map(String.init) ?? name
    let lowered: String = word.lowercased(with: Locale(identifier: "tr"))
    guard let last: Character = lowered.last else { return "a" }
    if last.isNumber {
        let digits: String = String(lowered.reversed().prefix(while: \.isNumber).reversed())
        return suffixBySound(turkishSpokenTail(digits))
    }
    if lowered.contains(where: { turkishVowels.contains($0) }) { return suffixBySound(lowered) }
    return last == "x" ? "e" : "ye"
}

private let turkishBackVowels: Set<Character> = ["a", "ı", "o", "u", "â", "û"]
private let turkishVowels: Set<Character> = turkishBackVowels.union(["e", "i", "ö", "ü", "î"])

/// The suffix of a word with a vowel: the last vowel picks a or e, a final vowel takes the buffer y.
private func suffixBySound(_ word: String) -> String {
    guard let vowel: Character = word.last(where: { turkishVowels.contains($0) }), let last: Character = word.last
    else { return "a" }
    let buffer: String = turkishVowels.contains(last) ? "y" : ""
    return buffer + (turkishBackVowels.contains(vowel) ? "a" : "e")
}

/// The last word said of a number written in digits: its last non-zero place ("12" "iki", "20" "yirmi",
/// "300" "yüz", "1000" "bin", "1000000" "milyon"), "sıfır" for zero.
private func turkishSpokenTail(_ digits: String) -> String {
    let ones: [String] = ["sıfır", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"]
    let tens: [String] = ["", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan"]
    let values: [Int] = digits.compactMap(\.wholeNumberValue)
    guard let last: Int = values.lastIndex(where: { $0 != 0 }) else { return ones[0] }
    switch values.count - 1 - last {
    case 0: return ones[values[last]]
    case 1: return tens[values[last]]
    case 2: return "yüz"
    case 3...5: return "bin"
    case 6...8: return "milyon"
    case 9...11: return "milyar"
    default: return "trilyon"
    }
}

/// A tool call's line: the plain verb of its kind and its target ("Read /src/app.py", "Ran git status"); one of Dot's
/// own tools by its phrase ("Search notes · deploy"), any other by its name in words, never the raw name (item 1769).
func toolLine(_ entry: ToolEntry) -> String {
    let target: String = entry.target
    // A desktop batch that waits for the owner to step away from the Mac says so, not a bare spinner (item 2659).
    if entry.state == .running, let upTo: Double = entry.waitsAwayUpTo {
        let minutes: Int = max(1, Int((upTo / 60).rounded()))
        return String(
            localized: "Waiting until you leave the Mac (up to \(minutes) min)",
            comment: "Tool row: a desktop step needs the Mac's own pointer or keyboard and waits until the owner leaves the Mac; the argument is the most minutes it waits")
    }
    if let handed = entry.handOver {
        return [handOverName(handed), handOverState(handed), handOverDetail(handed)].filter { !$0.isEmpty }.joined(separator: ", ")
    }
    // Work handed over with no job named goes by its phrase, as any other tool of Dot's.
    if entry.kind != .helper || target.isEmpty, entry.kind != .wait, let phrase = dotToolWords(entry.tool) {
        return target.isEmpty ? phrase : "\(phrase) · \(target)"
    }
    // A command its model named says that name, not its line (item 4000).
    if !entry.title.isEmpty { return entry.title }
    switch entry.kind {
    case .read where !target.isEmpty: return String(localized: "Read \(target)", comment: "Tool row: a file read; the argument is its path")
    case .edit where !target.isEmpty: return String(localized: "Edited \(target)", comment: "Tool row: a file edited; the argument is its path")
    case .command where !target.isEmpty:
        return entry.state == .running
            ? String(localized: "Running \(target)", comment: "Tool row: a command at work; the argument is the command")
            : String(localized: "Ran \(target)", comment: "Tool row: a command that ran; the argument is the command")
    case .search where !target.isEmpty: return String(localized: "Searched \(target)", comment: "Tool row: a search; the argument is what was searched")
    case .web where !target.isEmpty: return String(localized: "Browsed \(target)", comment: "Tool row: a browser or web step; the argument is its page")
    case .wait:
        return entry.state == .running
            ? String(localized: "Waiting for a condition", comment: "Tool row: a wait_until step at work")
            : String(localized: "Waited for a condition", comment: "Tool row: a wait_until step")
    case .helper where !target.isEmpty:
        let title: String = shortTitle(target)
        switch entry.state {
        // Plain words, the helper's work by its title: never "delegate", "child" or "subagent" (item 2002).
        case .running: return String(localized: "Handed to a helper: \(title)", comment: "Tool row: work handed to a helper, at work; the argument is its title")
        case .done: return String(localized: "A helper finished: \(title)", comment: "Tool row: work handed to a helper, ended; the argument is its title")
        case .failed: return String(localized: "A helper failed: \(title)", comment: "Tool row: work handed to a helper that failed; the argument is its title")
        // Dot's rule sent the work to the team's agents instead (item 2452, `delegate` with a team): nothing failed.
        case .steered: return String(localized: "Sent to the team instead: \(title)", comment: "Tool row: work Dot's rule sent to the team's agents instead of a helper; the argument is its title")
        }
    default: return target.isEmpty ? toolName(entry.tool) : "\(toolName(entry.tool)) · \(target)"
    }
}

/// What a step does now, in plain words, for the working capsule and a helper's row (item 1880): never a raw tool name.
/// A step that talks to helpers waits for them; a read, edit, command, search, page or wait says what it does; any
/// other tool is "Working".
func stepWords(tool: String, target: String) -> String {
    let kind: ToolKind = ToolKind.of(tool)
    if isHelperStep(tool) {
        return String(localized: "Waiting for a helper", comment: "Capsule and helper row: the run's step talks to or waits for a helper")
    }
    switch kind {
    case .command:
        // A command's own words are no line for a row (owner 2026-11-27: no raw paths in rows).
        return String(localized: "Running a command", comment: "Work line: a command")
    case .read, .edit, .search, .web, .wait:
        // A file by its name, never its whole path.
        let shown: String = kind == .read || kind == .edit ? fileName(of: target) : target
        let line: String = toolLine(
            ToolEntry(id: "", tool: tool, kind: kind, target: shown, args: "", output: "", state: .running, images: [], startedAt: 0, endedAt: nil, waitsAwayUpTo: nil))
        return line == tool || line.hasPrefix(tool + " · ") ? String(localized: "Working", comment: "Status word: a run is at work") : line
    default:
        return String(localized: "Working", comment: "Status word: a run is at work")
    }
}

/// The last part of a path ("…/memory-merge/C8.md" → "C8.md"); a text with no slash as it is.
func fileName(of path: String) -> String {
    let trimmed: String = path.trimmingCharacters(in: CharacterSet(charactersIn: "/ `\"'"))
    return trimmed.split(separator: "/").last.map(String.init) ?? trimmed
}

/// Whether a step starts or talks to a helper: Dot's `delegate` and `message_agent`, a CLI harness's `Task` or `Agent`.
/// Named exactly: a tool that only has "agent" in its name (`agent_status`, an MCP tool) is no wait on a helper.
func isHelperStep(_ tool: String) -> Bool {
    helperWaitTools.contains(tool.lowercased())
}

/// The glyph of a tool call by its kind.
func toolSymbol(_ kind: ToolKind) -> String {
    switch kind {
    case .command: "apple.terminal"
    case .read: "eye"
    case .edit: "pencil"
    case .search: "magnifyingglass"
    case .wait: "hourglass"
    case .web: "globe"
    case .screen: "cursorarrow.click"
    case .helper: "hammer"
    case .other: "hammer"
    }
}

/// What a reaction means (docs/runs.md), the words its menu and VoiceOver say.
enum ReactionKind: String, CaseIterable, Identifiable {
    case good
    case wrong
    case hold
    case remember
    case again
    case explain

    var id: String { rawValue }

    var emoji: String {
        switch self {
        case .good: "👍"
        case .wrong: "👎"
        case .hold: "✋"
        case .remember: "📌"
        case .again: "🔁"
        case .explain: "❓"
        }
    }

    var meaning: String {
        switch self {
        case .good: String(localized: "Good: Dot keeps doing it this way", comment: "Reaction menu: what 👍 does")
        case .wrong: String(localized: "Wrong: reaches the running task at its next step", comment: "Reaction menu: what 👎 does")
        case .hold: String(localized: "Hold: the task waits until you write", comment: "Reaction menu: what ✋ does")
        case .remember: String(localized: "Pin: Dot keeps a note of it", comment: "Reaction menu: what 📌 does")
        case .again: String(localized: "Again: Dot does it once more", comment: "Reaction menu: what 🔁 does")
        case .explain: String(localized: "Explain: Dot says why", comment: "Reaction menu: what ❓ does")
        }
    }
}

/// The ask's title, by its kind (`approvals.js` `titleOf`).
func askTitle(_ ask: Ask, _ locale: Locale = .current) -> String {
    let bundle: Bundle = wordsBundle(locale)
    if ask.checkHost != nil { return String(localized: "Human check", bundle: bundle, locale: locale, comment: "Ask dock title: a check of a site that asks whether one is human, which Dot could not pass") }
    if ask.kept { return String(localized: "Kept for you", bundle: bundle, locale: locale, comment: "Ask dock title: a step kept after nobody answered in time") }
    switch ask.kind {
    case .question: return String(localized: "Dot is asking you", bundle: bundle, locale: locale, comment: "Ask dock title: a question")
    case .secret: return String(localized: "Dot asks for a secret", bundle: bundle, locale: locale, comment: "Ask dock title: a key, token or password")
    case .handoff: return String(localized: "Dot needs you to take over this step", bundle: bundle, locale: locale, comment: "Ask dock title: a hand-off")
    case .approval: return String(localized: "Approval needed", bundle: bundle, locale: locale, comment: "Ask dock title: an approval")
    }
}

/// How an ask stands, in words; `nil` while it waits.
func askPhaseWords(_ phase: AskPhase) -> String? {
    switch phase {
    case .pending: nil
    case .submitting: String(localized: "Sending your answer…", comment: "Ask dock: the answer is on its way")
    case .queuedOffline: String(localized: "Your answer goes once the phone is online", comment: "Ask dock: the answer is kept while offline")
    case .answeredElsewhere: String(localized: "Answered on your Mac or another device", comment: "Ask dock: someone answered it elsewhere")
    case .expired: String(localized: "Nobody answered in time", comment: "Ask dock: the ask expired")
    case .refused(let detail):
        detail.isEmpty
            ? String(localized: "The Mac refused the answer", comment: "Ask dock: the answer was refused without a reason")
            : String(localized: "The Mac refused the answer: \(detail)", comment: "Ask dock: the answer was refused; the argument is the Mac's words")
    case .faceNotTrusted: faceNotTrustedWords()
    case .retry: String(localized: "The answer could not be sent", comment: "Ask dock: sending failed; Try again follows")
    }
}

/// Why a secret card refused a value (item 3782), in the owner's language; an older daemon's message is the fallback.
func secretRefusalWords(_ error: DaemonRequestError) -> String {
    switch error.contextReason {
    case "empty": String(localized: "The secret cannot be empty.", comment: "Secret card: a value with nothing in it was refused")
    case "too_short": String(localized: "The secret must be at least \(secretLeastCharacters) characters.", comment: "Secret card: a short secret was refused; the argument is the least length")
    case "too_long": String(localized: "The secret is too long for a card.", comment: "Secret card: a value over the card's limit was refused")
    case "not_pem": String(localized: "A key file must be a PEM key (.p8, .pem, .key).", comment: "Secret card: a file that is no PEM key was refused")
    default: error.detail
    }
}

/// An ask that ended, in the transcript: what was decided and who decided. One that waits has no line (item 4269).
func anchorWords(_ anchor: AskAnchor) -> String {
    // A question's line says how its card ended, from the state the card folds with (item 2689); any other ask keeps
    // the words it had.
    let end: QuestionCardState? = anchor.severity == "question" ? anchor.cardState : nil
    let what: String
    switch end {
    case .answered?:
        what =
            anchor.decidedBy == QuestionCardDeciders.chat
            ? String(localized: "Answered in the chat", comment: "Choice card: the owner answered Dot's question by writing in the chat, not by pressing the card")
            : String(localized: "Answered", comment: "Transcript anchor: a question answered")
    case .skipped?:
        what = String(localized: "Skipped", comment: "Transcript anchor: a question or hand-off skipped")
    case .replaced?:
        what = String(
            localized: "Replaced by the same question below",
            comment: "Choice card: the run asked the same question again, and the new card below is the one to answer")
    case .closed?:
        what = String(localized: "No longer needed", comment: "Choice card: the run closed the question it no longer needs answered, with no reason")
    case .expired?:
        what = String(localized: "No longer open", comment: "Choice card: a question that ended without an answer, its chat rewound or its time run out")
    case .open?, nil:
        what =
            switch (anchor.status, anchor.severity) {
            case ("expired", _): String(localized: "Nobody answered in time", comment: "Ask dock: the ask expired")
            case ("approved", "question"): String(localized: "Answered", comment: "Transcript anchor: a question answered")
            case ("approved", "handoff"): String(localized: "Done by you", comment: "Transcript anchor: a hand-off done")
            case ("approved", humanCheckSeverity): String(localized: "You said you were ready", comment: "Transcript anchor: the owner said that they are ready to pass a human check, whose page Dot then opens on the Mac")
            case ("approved", "secret"): String(localized: "Saved securely", comment: "Transcript anchor: a secret given (§20: stays one line)")
            case ("approved", _): String(localized: "Allowed", comment: "Transcript anchor: an approval allowed")
            case ("denied", "question"), ("denied", "handoff"), ("denied", humanCheckSeverity): String(localized: "Skipped", comment: "Transcript anchor: a question or hand-off skipped")
            case ("denied", "secret"): String(localized: "Declined", comment: "Transcript anchor: a secret declined")
            case ("denied", _): String(localized: "Denied", comment: "Transcript anchor: an approval denied")
            default: anchor.status
            }
    }
    // Who pressed it still reads on an answer or a skip; an end the owner did not press (a message, a run's own end)
    // says only how it ended.
    let who: String?
    if end == .replaced || end == .closed || end == .expired || anchor.decidedBy == QuestionCardDeciders.chat {
        who = nil
    } else {
        who =
            switch anchor.decider {
            case .thisPhone: String(localized: "by you on this phone", comment: "Transcript anchor: who answered")
            case .elsewhere: String(localized: "by you elsewhere", comment: "Transcript anchor: the owner answered, but not through this phone’s recorded answer")
            case .automatic(let name):
                name.isEmpty
                    ? String(localized: "without asking", comment: "Transcript anchor: answered by the review model or a rule")
                    : String(localized: "by \(name)", comment: "Transcript anchor: who answered; the argument is the review model's or rule's name")
            case .nobody, nil: nil
            }
    }
    let answer: String = anchor.severity == "question" && anchor.status == "approved" && !anchor.note.isEmpty ? " → " + anchor.note : ""
    let because: String = anchor.note.trimmingCharacters(in: .whitespacesAndNewlines)
    let reason: String = end == .closed && !because.isEmpty ? " — " + because : ""
    return [what, who].compactMap { $0 }.joined(separator: " ") + (anchor.summary.isEmpty ? "" : ": " + anchor.summary) + answer + reason
}

/// What a press of the composer's button says.
func composerActionWords(_ action: ComposerAction) -> String {
    switch action {
    case .send: String(localized: "Send", comment: "VoiceOver: the composer's send button")
    case .queue: String(localized: "Queue: starts after this task", comment: "Composer: queues the message after the run at work")
    case .steer: String(localized: "Send now into the running task", comment: "Composer long-press: steer instead of queue")
    case .stop: String(localized: "Stop", comment: "Composer and ask dock: stops the run at work")
    case .confirmEdit: String(localized: "Save the queued message", comment: "Composer: confirms the edit of a queued message")
    }
}

/// A picker section's header (PLAN §22).
func pickerHeader(_ kind: PickerKind) -> String {
    switch kind {
    case .command: String(localized: "Commands", comment: "Composer picker header: Dot's commands")
    case .prompt: String(localized: "Prompts from connected services", comment: "Composer picker header: starters from connected MCP servers")
    case .skill: String(localized: "Skills", comment: "Composer picker header: the skills a run can use")
    case .agent: String(localized: "Agents", comment: "Composer picker header: the owner's agents")
    case .team: String(localized: "Teams", comment: "Composer picker header: the owner's teams")
    case .chat: String(localized: "Chats", comment: "Title of the chat list")
    case .account: String(localized: "Accounts", comment: "Composer picker header: the accounts signed in")
    case .file: String(localized: "Files of this chat", comment: "Composer picker header: the files this chat's runs changed")
    }
}

func pickerSymbol(_ kind: PickerKind) -> String {
    switch kind {
    case .command: "apple.terminal"
    case .skill: "sparkles"
    case .prompt: "text.bubble"
    case .agent: "person"
    case .team: "person.3"
    case .chat: "bubble.left"
    case .account: "envelope"
    case .file: "doc.text"
    }
}

/// A starter uses the same name and section in a new chat and in an existing chat.
func mcpStarterItems(_ starters: [PalettePrompt]) -> [PickerItem] {
    starters.map { starter in
        PickerItem(
            kind: .prompt, token: "/\(starter.server)/\(starter.prompt.name)",
            name: "\(starter.server) · \(starter.prompt.name)", detail: starter.prompt.description ?? "", starter: starter)
    }
}

/// The daemon's skills (each plugin's among them) as the `/` panel offers them, in a new chat and in an existing chat
/// alike (item 2431).
func skillItems(_ skills: [PaletteSkill]) -> [PickerItem] {
    skills.map { PickerItem(kind: .skill, token: "/" + $0.name, name: $0.name, detail: $0.description) }
}

/// The accounts signed in as the `@` panel offers them, in a new chat and in an existing chat alike.
func accountItems(_ accounts: [PaletteAccount]) -> [PickerItem] {
    accounts.map {
        PickerItem(kind: .account, token: "@" + $0.address, name: $0.address, detail: [$0.providerName, $0.reads].filter { !$0.isEmpty }.joined(separator: " · "))
    }
}

/// Dot's own commands in the `/` panel. The engine's recognized words determine the rows and their order.
func composerCommands(_ words: [ComposerWord] = ComposerWord.allCases) -> [PickerItem] {
    words.map { word in
        let detail: String
        switch word {
        case .btw: detail = String(localized: "Ask a side question the task at work does not see", comment: "Composer command: what /btw does")
        case .side: detail = String(localized: "Same as /btw", comment: "Composer command: what /side does")
        case .loop: detail = String(localized: "Ask again every so often: /loop 30m <message>", comment: "Composer command: what /loop does")
        case .plan: detail = String(localized: "Make a plan first, then do it", comment: "Composer command: what /plan does")
        case .model: detail = String(localized: "Switch the model of this chat", comment: "Composer command: what /model does")
        case .stop: detail = String(localized: "Stop the task at work", comment: "Composer command: what /stop does")
        }
        return PickerItem(kind: .command, token: word.token, name: word.token, detail: detail)
    }
}

func botPickerItems(_ agents: [AgentSummary]) -> [PickerItem] {
    agents.map { bot in
        PickerItem(
            kind: .agent, token: mentionToken(bot.record.name), name: bot.record.name, detail: shownRole(bot.record),
            owner: .bot(id: bot.record.id))
    }
}

func groupPickerItems(_ teams: [TeamSummary]) -> [PickerItem] {
    teams.map { team in
        PickerItem(
            kind: .team, token: mentionToken(team.record.name), name: team.record.name, detail: team.record.purpose ?? "",
            owner: .group(id: team.record.id))
    }
}

/// A stretch of tool calls that ended well, said as one line in plain words (item 1909, after another coding agent's work
/// log): "Ran 3 commands and read 2 files", "Used 1 tool and searched the web 1 time". The kinds in the order they
/// first came, each with its count. Pure.
func toolGroupWords(_ entries: [ToolEntry], locale: Locale) -> String {
    var order: [String] = []
    var counts: [String: Int] = [:]
    for entry in entries {
        let kind: String = groupKind(entry)
        if counts[kind] == nil { order.append(kind) }
        counts[kind, default: 0] += 1
    }
    let bundle: Bundle = wordsBundle(locale)
    return sentence(order.map { kindPhrase($0, counts[$0] ?? 0, bundle: bundle, locale: locale) }, bundle: bundle, locale: locale)
}

/// "A, B and C" of `parts`, its first letter capital.
private func sentence(_ parts: [String], bundle: Bundle, locale: Locale) -> String {
    let sentence: String
    if parts.count <= 1 {
        sentence = parts.first ?? ""
    } else {
        let head: String = parts.dropLast().joined(separator: ", ")
        sentence = String(localized: "\(head) and \(parts[parts.count - 1])", bundle: bundle, locale: locale, comment: "Work log: the last part of a group of tool calls joined to the others; the arguments are the parts")
    }
    return sentence.prefix(1).uppercased(with: locale) + sentence.dropFirst()
}

/// What the calls of a stretch did (item 4096): at most two kinds, the ones that changed something first, told in the
/// order they first came, and the other calls counted. A file read or changed counts once.
private func doneWords(_ calls: [ToolEntry], locale: Locale) -> String {
    let kinds: [String] = calls.map(groupKind)
    var order: [String] = []
    for kind in kinds where !order.contains(kind) { order.append(kind) }
    let picked: [String] = order.enumerated().sorted { (kindRank($0.element), $0.offset) < (kindRank($1.element), $1.offset) }.prefix(2)
        .sorted { $0.offset < $1.offset }.map(\.element)
    let bundle: Bundle = wordsBundle(locale)
    var parts: [String] = picked.map { kind in
        let of: [ToolEntry] = zip(calls, kinds).filter { $0.1 == kind }.map(\.0)
        let files: Bool = kind == "read" || kind == "edit"
        let count: Int = files ? Set(of.map { $0.target.isEmpty ? $0.id : $0.target }).count : of.count
        return kindPhrase(kind, count, bundle: bundle, locale: locale)
    }
    let others: Int = kinds.filter { !picked.contains($0) }.count
    if others > 0 {
        parts.append(String(localized: "\(others) other steps", bundle: bundle, locale: locale, comment: "Developer mode: the calls of a folded line that are not named; the argument is how many"))
    }
    return sentence(parts, bundle: bundle, locale: locale)
}

private func kindRank(_ kind: String) -> Int {
    switch kind {
    case "command", "edit": 0
    case "read", "search", "web_search", "web": 1
    default: 2
    }
}

/// The kind a tool call counts under in a group's line.
private func groupKind(_ entry: ToolEntry) -> String {
    if entry.tool == "web_search" { return "web_search" }
    switch entry.kind {
    case .command: return "command"
    case .read: return "read"
    case .edit: return "edit"
    case .search: return "search"
    case .web: return "web"
    case .screen: return "screen"
    case .wait: return "wait"
    case .helper: return "helper"
    case .other: return "other"
    }
}

private func kindPhrase(_ kind: String, _ count: Int, bundle: Bundle, locale: Locale) -> String {
    switch kind {
    case "command": String(localized: "ran \(count) commands", bundle: bundle, locale: locale, comment: "Work log group: commands run; the argument is how many")
    case "read": String(localized: "read \(count) files", bundle: bundle, locale: locale, comment: "Work log group: files read; the argument is how many")
    case "edit": String(localized: "edited \(count) files", bundle: bundle, locale: locale, comment: "Work log group: files edited; the argument is how many")
    case "web_search": String(localized: "searched the web \(count) times", bundle: bundle, locale: locale, comment: "Work log group: web searches; the argument is how many")
    case "search": String(localized: "searched \(count) times", bundle: bundle, locale: locale, comment: "Work log group: searches; the argument is how many")
    case "web": String(localized: "opened \(count) pages", bundle: bundle, locale: locale, comment: "Work log group: pages opened; the argument is how many")
    case "screen": String(localized: "took \(count) steps on the Mac", bundle: bundle, locale: locale, comment: "Work log group: steps on the Mac's screen; the argument is how many")
    case "wait": String(localized: "waited \(count) times", bundle: bundle, locale: locale, comment: "Work log group: waits; the argument is how many")
    case "helper": String(localized: "started \(count) helpers", bundle: bundle, locale: locale, comment: "Work log group: helpers started; the argument is how many")
    default: String(localized: "used \(count) tools", bundle: bundle, locale: locale, comment: "Work log group: other tools; the argument is how many")
    }
}

/// Why a bot is overloaded (item 2067), one sentence per reason the phone knows, joined as the web joins them; "" when
/// it is not. The web's words are `views.agents.overload*`.
func overloadWords(_ load: BotLoad?) -> String {
    (load?.reasons ?? []).compactMap { reason -> String? in
        switch reason.kind {
        case "orders":
            String(localized: "\(reason.count) open work orders (more than \(reason.limit))", comment: "Bot profile: why a bot is overloaded; its open work orders and the most it should hold")
        case "done_share":
            String(
                localized: "It succeeded in \(reason.count)% of its attempts this week and \(reason.limit)% the previous week.",
                comment: "Bot profile: why a bot is overloaded; the share of its runs that ended done this week and the week before")
        default: nil
        }
    }
    .joined(separator: " · ")
}
