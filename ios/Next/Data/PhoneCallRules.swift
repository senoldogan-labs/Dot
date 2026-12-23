import Foundation

// The call that needs no voice service (item 3952), its pure rules: this iPhone writes down what the owner says, each turn
// goes to the chat as a message, and this iPhone reads the answer aloud. `PhoneCall` does the listening and the speaking.

/// Who hears and speaks in a call.
enum TalkService: String, CaseIterable, Identifiable, Sendable {
    /// This iPhone's own recognizer and voice, and the chat's own model: no key, no credit, no sound leaves the phone.
    case phone
    /// Gemini Live through the Mac: a Google key, and what the microphone hears goes to Google.
    case google

    var id: String { rawValue }
}

/// How long the owner is quiet before their turn is over: a breath within a sentence is shorter.
let phoneTurnPause: Double = 1.3
/// How long an answer may take before the call says that Dot is at it, and before it says the Mac has not begun.
let phoneFillerAfter: Double = 5
let phoneUnreachedAfter: Double = 45
/// How long a chat that stopped working may take to show the answer before there is taken to be none.
let phoneAnswerGrace: Double = 1.5
/// How many failures of the recognizer in a row, with no word between, end the call: never a silent circle.
let phoneEarFailures: Int = 3
/// A call in which nobody speaks and nothing is awaited ends after this long, so that a forgotten one stops listening.
let phoneQuietEnd: Double = 180
/// The most of an answer that is read aloud; the rest is read in the chat.
let phoneSpokenLimit: Int = 600

/// Whether the owner's turn is over: words were heard, and none came for `phoneTurnPause`. Pure.
func phoneTurnEnded(words: String, changedAt: Double, now: Double) -> Bool {
    !words.isEmpty && now - changedAt >= phoneTurnPause
}

/// What the call waits for after a turn was sent.
struct PhoneCallWait: Equatable, Sendable {
    let sentAt: Double
    /// The chat was seen at work since the turn was sent, or a run of it ended since.
    let began: Bool
    /// Since when the work that began is over, with no answer yet.
    let overSince: Double?
    let fillerSaid: Bool

    static func sent(at now: Double) -> PhoneCallWait { PhoneCallWait(sentAt: now, began: false, overSince: nil, fillerSaid: false) }
}

/// What the call does as it waits.
enum PhoneCallStep: Equatable, Sendable {
    case nothing
    /// Say once that Dot is at it.
    case filler
    /// The run ended and left no answer: say so and listen again.
    case endedWithoutAnswer
    /// The Mac never began: end the call and say why.
    case unreached
}

/// The wait after the chat was looked at at `now`, and what to do: `working` says that a run is at work in it, `ended` that
/// one ended since the turn was sent (a run that failed at once is never seen at work). An answer that came is taken before
/// this is asked, so a chat that stopped working and stays so has none. Pure.
func phoneCallStep(_ wait: PhoneCallWait, working: Bool, ended: Bool, now: Double) -> (wait: PhoneCallWait, step: PhoneCallStep) {
    let began: Bool = wait.began || working || ended
    let overSince: Double? = began && !working ? wait.overSince ?? now : nil
    if let overSince, now - overSince >= phoneAnswerGrace { return (wait, .endedWithoutAnswer) }
    let waited: Double = now - wait.sentAt
    if !began, waited >= phoneUnreachedAfter { return (wait, .unreached) }
    let filler: Bool = overSince == nil && !wait.fillerSaid && waited >= phoneFillerAfter
    let next: PhoneCallWait = PhoneCallWait(sentAt: wait.sentAt, began: began, overSince: overSince, fillerSaid: wait.fillerSaid || filler)
    return (next, filler ? .filler : .nothing)
}

/// What is read aloud of `lines`, an answer's plain lines, and whether some was left out: whole sentences up to `limit`,
/// or the first `limit` characters, cut at a word, of one long sentence. Pure.
func phoneSpoken(_ lines: [String], limit: Int) -> (words: String, cut: Bool) {
    let whole: String = lines.joined(separator: "\n")
    guard whole.count > limit else { return (whole, false) }
    let head: Substring = whole.prefix(limit)
    if let stop = head.lastIndex(where: { ".!?…\n".contains($0) }), stop > head.startIndex {
        return (String(head[...stop]).trimmingCharacters(in: .whitespacesAndNewlines), true)
    }
    return (String(head[..<(head.lastIndex(where: \.isWhitespace) ?? head.endIndex)]), true)
}

/// A voice of this iPhone, as the choice needs it.
struct PhoneVoice: Equatable, Sendable {
    let id: String
    /// "tr-TR"
    let language: String
    /// 1 as the phone has it, 2 enhanced, 3 premium: what the owner downloaded sounds better.
    let quality: Int
    /// A voice made for effect (a robot, a whisper) speaks no answer.
    let novelty: Bool
}

/// The best voice for `language` ("tr"): the highest quality, and among equals the first by id, so that a call always
/// speaks with the same one; `nil` when the phone has none for it. Pure.
func phoneVoice(_ voices: [PhoneVoice], language: String) -> PhoneVoice? {
    let code: Substring = language.prefix { $0 != "-" && $0 != "_" }
    return voices
        .filter { !$0.novelty && $0.language.prefix { $0 != "-" && $0 != "_" } == code }
        .min { ($1.quality, $0.id) < ($0.quality, $1.id) }
}

/// How fast this iPhone's voice speaks at `pace`, as a share of its usual speed. Pure.
func phonePaceShare(_ pace: TalkPace) -> Float {
    switch pace {
    case .slow: 0.86
    case .normal: 1
    case .fast: 1.1
    case .veryFast: 1.2
    }
}
