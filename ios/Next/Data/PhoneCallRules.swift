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

/// Whether a voice or pace pick reaches the Mac as a new talk: only in a live call through the Mac, one change at a
/// time, and only when the pick differs from what the open socket speaks with. A call on this iPhone never opens a talk
/// on the Mac when its pace changes (item 3990). Pure.
func talkChangeReachesMac(isPhoneCall: Bool, live: Bool, switching: Bool, spoken: String, chosen: String) -> Bool {
    !isPhoneCall && live && !switching && spoken != chosen
}

/// How long the owner is quiet before their turn is over: a breath within a sentence is shorter.
let phoneTurnPause: Double = 1.1
/// The same after words that end a sentence, as the recognizer writes them down: nothing is left open, so the turn is over
/// sooner. What is said after it goes to the work at hand, so a turn taken early loses no word.
let phoneSentencePause: Double = 0.7
/// How long the recognizer's words must stand still at least before the microphone's own silence may end a turn: it writes
/// them down a moment after they were said, so its silence begins later than the owner's.
let phoneWordsSettle: Double = 0.35
/// How long before the last words came the microphone may have been loud last, for its silence to be the owner's: further
/// back, they speak too softly for it to tell.
let phoneWordsLag: Double = 1
/// How long nothing was said in a call before a task's later words on the way to its answer are said too (item 4345).
let phoneQuietBetween: Double = 6
/// How loud the microphone must be, on `micLevel`'s 0 to 1 scale, to count as the owner beginning to speak before the
/// recognizer has written any word: 0.2 is -40 dB, 10 dB above that scale's -50 dB silence floor and well under speech
/// close to the phone. Loud is not the owner, though — a cough, a television or another person counts too — and quiet
/// speech under it counts as silence until a word arrives; nothing here can tell those apart, so the value wants tuning
/// on a phone, in a real room, against both cut-ins and answers held for noise.
let phoneSpeechLevel: Float = 0.2
/// How long after the last loud moment an answer still waits for the words that moment may have begun: the same pause
/// that ends a turn, so words the recognizer is still writing down get as long as a breath within a sentence.
let phoneSpeechQuiet: Double = phoneTurnPause
/// How long a line is held at most for a sound that brings no words: a room with a television on is never quiet, and
/// the answer is said there all the same.
let phoneSpeechMost: Double = 4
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

/// Whether the owner's turn is over: words were heard, and none came for `phoneTurnPause`, or for `phoneSentencePause` when
/// they end a sentence. The pause counts from the owner's last sound (`loudAt`, as for `phoneAnswerWaits`) where the
/// microphone tells it, as the words are written down later than they are said (item 4345); in a loud room, or for a soft
/// voice, from the last word. Pure.
func phoneTurnEnded(words: String, changedAt: Double, loudAt: Double, now: Double) -> Bool {
    guard let last: Character = words.last(where: { !$0.isWhitespace }) else { return false }
    let pause: Double = ".!?".contains(last) ? phoneSentencePause : phoneTurnPause
    let told: Bool = changedAt - loudAt < phoneWordsLag
    return now - changedAt >= pause || (told && now - loudAt >= pause && now - changedAt >= phoneWordsSettle)
}

/// Whether nobody spoke for so long that the call ends: never while an answer is `awaited`, or was said but its run is still
/// at work and may change it (item 4337). Pure.
func phoneForgotten(awaited: Bool, movedAt: Double, now: Double) -> Bool {
    !awaited && now - movedAt >= phoneQuietEnd
}

/// Whether a line to say waits: the owner has words in flight, or the microphone was loud a moment ago and the words it
/// may have begun are not written down yet (`loudAt` is when it last was that loud, `-infinity` when never; `heldAt`
/// when the line began to wait, `nil` for one that has not). Pure.
func phoneAnswerWaits(words: String, loudAt: Double, heldAt: Double?, now: Double) -> Bool {
    !words.isEmpty || (now - loudAt < phoneSpeechQuiet && now - (heldAt ?? now) < phoneSpeechMost)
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

    /// The wait goes on, and nothing more need be said of it.
    func told() -> PhoneCallWait { PhoneCallWait(sentAt: sentAt, began: true, overSince: overSince, fillerSaid: true) }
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

/// The voices for `language` ("tr"), the best first: the highest quality, and among equals by id, so that a call always
/// speaks with the same one. Pure.
func phoneVoices(_ voices: [PhoneVoice], language: String) -> [PhoneVoice] {
    voices
        .filter { !$0.novelty && languageCode($0.language) == languageCode(language) }
        .sorted { ($1.quality, $0.id) < ($0.quality, $1.id) }
}

/// The best voice for `language`; `nil` when the phone has none for it. Pure.
func phoneVoice(_ voices: [PhoneVoice], language: String) -> PhoneVoice? {
    phoneVoices(voices, language: language).first
}

/// The voice that reads `language`: the one the owner `chosen` while it is installed and is of that language, else the
/// best of the language. Pure.
func spokenVoice(_ voices: [PhoneVoice], language: String, chosen: String?) -> PhoneVoice? {
    let own: [PhoneVoice] = phoneVoices(voices, language: language)
    return own.first { $0.id == chosen } ?? own.first
}

/// "tr" of "tr-TR" or "tr_TR".
func languageCode(_ tag: String) -> Substring {
    tag.prefix { $0 != "-" && $0 != "_" }
}

/// The language answers are read aloud in (item 4134).
enum SpokenLanguage: String, CaseIterable, Sendable {
    /// Guessed from each text.
    case automatic
    /// Every answer by the Turkish voice, its English words too.
    case turkish
}

/// The choice that holds: the `kept` one, and when nothing was ever chosen, Turkish if the owner speaks Turkish to the
/// microphone (`dictation`), or the iPhone's first language (`phone`) or the app's (`app`) is Turkish. Pure.
func spokenLanguage(kept: String?, dictation: DictationLanguage, phone: String, app: String) -> SpokenLanguage {
    if let choice = kept.flatMap(SpokenLanguage.init(rawValue:)) { return choice }
    let turkish: Bool = dictation == .turkish || [phone, app].contains { languageCode($0) == "tr" }
    return turkish ? .turkish : .automatic
}

/// The language a text is read in: Turkish when chosen, else `guessed` from the text. Pure.
func readingLanguage(_ choice: SpokenLanguage, guessed: String) -> String {
    switch choice {
    case .automatic: guessed
    case .turkish: "tr-TR"
    }
}

/// The exact tag Read aloud asks the system's voice for (item 4147): the one `guessed` of a text whose tag names more
/// than a language (`zh-Hant`), while the language is on Automatic, as the choice among the installed voices, by the
/// language alone, would lose the script. `nil` when that choice decides. Pure.
func scriptTag(_ choice: SpokenLanguage, guessed: String) -> String? {
    choice == .automatic && guessed != languageCode(guessed) ? guessed : nil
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
