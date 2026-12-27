import DotEngine
import XCTest

@testable import DotNext

/// The call that needs no voice service (item 3952): when a turn is over, what the wait for an answer leads to, what of an
/// answer is read aloud, with which voice, and whether a voice or pace pick reaches the Mac.
final class PhoneCallTests: XCTestCase {
    func testATurnEndsWithAPauseAfterWords() {
        func ended(_ words: String, _ now: Double, loudAt: Double = -.infinity) -> Bool { phoneTurnEnded(words: words, changedAt: 10, loudAt: loudAt, now: now) }
        XCTAssertFalse(ended("", 60), "a silence is no turn")
        XCTAssertFalse(ended("Yarın", 10.9), "a breath within a sentence")
        XCTAssertTrue(ended("Yarın hava nasıl? ", 10.8), "the sentence is over (item 4337)")
        XCTAssertFalse(ended("Yarın hava nasıl?", 10.5))
        XCTAssertTrue(ended("Yarın hava nasıl", 11.4))
    }

    /// Item 4345: the words are written down later than they are said, and the pause waited for both.
    func testThePauseCountsFromTheOwnersLastSound() {
        func ended(_ now: Double, loudAt: Double) -> Bool { phoneTurnEnded(words: "Yarın hava nasıl?", changedAt: 10, loudAt: loudAt, now: now) }
        XCTAssertTrue(ended(10.4, loudAt: 9.6), "quiet for 0.8 s, though the words came 0.4 s ago")
        XCTAssertFalse(ended(10.2, loudAt: 9.4), "the words may still change")
        XCTAssertFalse(ended(10.4, loudAt: 10.3), "still speaking")
        XCTAssertFalse(ended(10.4, loudAt: 5), "a voice too soft for the microphone's measure")
        XCTAssertTrue(ended(10.8, loudAt: 10.8), "a room that is never quiet")
    }

    /// Item 4345: an answer is heard while it is still being written, and a tap silences the rest of it.
    @MainActor func testAnAnswerIsSaidAsItIsWritten() async throws {
        let call: Rig = try Rig(hears: "Yarın hava nasıl?", locale: .current)
        defer { call.end() }
        try await call.until("the turn is sent") { $0.sent.count == 1 }
        call.writes("Yarın güneşli olacak.")
        try await call.until("the first sentence is said") { $0.said == ["Yarın güneşli olacak."] }
        call.call.interrupt()
        call.writes("Yarın güneşli olacak. Akşam yağmur var.")
        try await Task.sleep(for: .milliseconds(600))
        XCTAssertEqual(call.said, ["Yarın güneşli olacak."])
    }

    func testACallWhoseAnswerIsStillCheckedIsNotForgotten() {
        XCTAssertFalse(phoneForgotten(awaited: true, movedAt: 0, now: 900))
        XCTAssertFalse(phoneForgotten(awaited: false, movedAt: 0, now: phoneQuietEnd - 1))
        XCTAssertTrue(phoneForgotten(awaited: false, movedAt: 0, now: phoneQuietEnd))
    }

    /// A pace pick in a call on this iPhone opens no talk on the Mac; in a live call through the Mac it does (item 3990).
    func testAPacePickInAPhoneCallNeverReachesTheMac() {
        XCTAssertFalse(talkChangeReachesMac(isPhoneCall: true, live: true, switching: false, spoken: "", chosen: "Kore:fast"), "the free call has no talk on the Mac to change")
        XCTAssertTrue(talkChangeReachesMac(isPhoneCall: false, live: true, switching: false, spoken: "Kore:normal", chosen: "Kore:fast"))
        XCTAssertFalse(talkChangeReachesMac(isPhoneCall: false, live: true, switching: false, spoken: "Kore:fast", chosen: "Kore:fast"), "already speaking with the pick")
        XCTAssertFalse(talkChangeReachesMac(isPhoneCall: false, live: true, switching: true, spoken: "Kore:normal", chosen: "Kore:fast"), "one change at a time")
        XCTAssertFalse(talkChangeReachesMac(isPhoneCall: false, live: false, switching: false, spoken: "Kore:normal", chosen: "Kore:fast"), "not live yet")
    }

    func testAnAnswerWaitsForSpeechTheRecognizerHasNotWrittenDownYet() {
        XCTAssertFalse(phoneAnswerWaits(words: "", loudAt: -.infinity, heldAt: nil, now: 60), "a silence, and script ears that report no level")
        XCTAssertTrue(phoneAnswerWaits(words: "", loudAt: 10, heldAt: nil, now: 10.2), "loud a moment ago: the words may still be coming")
        XCTAssertTrue(phoneAnswerWaits(words: "", loudAt: 0, heldAt: 0, now: phoneSpeechQuiet - 0.1), "still within the quiet that ends a turn")
        XCTAssertFalse(phoneAnswerWaits(words: "", loudAt: 0, heldAt: 0, now: phoneSpeechQuiet), "loud, then quiet, and no words: a cough holds nothing")
        XCTAssertFalse(phoneAnswerWaits(words: "", loudAt: 60, heldAt: 60 - phoneSpeechMost, now: 60), "a room that is never quiet hears the answer")
        XCTAssertTrue(phoneAnswerWaits(words: "Yarın", loudAt: -.infinity, heldAt: 0, now: 60), "words in flight wait however quiet")
    }

    func testAWaitSaysOnceThatDotIsAtItAndNoticesAnEndWithoutAnAnswer() {
        var wait: PhoneCallWait = .sent(at: 100)
        var steps: [PhoneCallStep] = []
        for (now, working) in [(101.0, false), (103, true), (106, true), (120, true), (121, false), (122, false), (123, false)] {
            let next = phoneCallStep(wait, working: working, ended: false, now: now)
            wait = next.wait
            steps.append(next.step)
        }
        XCTAssertEqual(steps, [.nothing, .nothing, .filler, .nothing, .nothing, .nothing, .endedWithoutAnswer], "the answer has a moment to come")
    }

    func testARunThatFailedAtOnceIsNoticedThoughItWasNeverSeenAtWork() {
        let first = phoneCallStep(.sent(at: 100), working: false, ended: true, now: 101)
        XCTAssertEqual(first.step, .nothing)
        XCTAssertEqual(phoneCallStep(first.wait, working: false, ended: true, now: 103).step, .endedWithoutAnswer)
    }

    func testAMacThatNeverBeganEndsTheCallAndALongWorkDoesNot() {
        let unread: PhoneCallWait = PhoneCallWait(sentAt: 0, began: false, overSince: nil, fillerSaid: true)
        XCTAssertEqual(phoneCallStep(unread, working: false, ended: false, now: 46).step, .unreached)
        let atWork: PhoneCallWait = PhoneCallWait(sentAt: 0, began: true, overSince: nil, fillerSaid: true)
        XCTAssertEqual(phoneCallStep(atWork, working: true, ended: false, now: 900).step, .nothing)
    }

    func testALongAnswerIsReadToTheEndOfASentence() {
        XCTAssertEqual(phoneSpoken(["Kısa yanıt."], limit: 40).words, "Kısa yanıt.")
        let long = phoneSpoken(["İlk cümle burada. İkinci cümle ise sınırı aşıyor ve kesilir."], limit: 40)
        XCTAssertEqual(long.words, "İlk cümle burada.")
        XCTAssertTrue(long.cut)
        XCTAssertEqual(phoneSpoken(["bir iki üç dört beş"], limit: 10).words, "bir iki", "one long sentence is cut at a word")
    }

    func testCodeAndTablesAreNotReadAloud() {
        XCTAssertEqual(callLines("Hazır, **üç** dosya var.\n\n```sh\nls -la\n```\n\n- [Rapor](https://example.com/x)"), ["Hazır, üç dosya var.", "Rapor"])
        XCTAssertEqual(callLines("```\nx = 1\n```"), [])
    }

    func testTheBestVoiceOfTheLanguageSpeaks() {
        let voices: [PhoneVoice] = [
            PhoneVoice(id: "b", language: "tr-TR", quality: 1, novelty: false), PhoneVoice(id: "a", language: "tr-TR", quality: 1, novelty: false),
            PhoneVoice(id: "e", language: "en-US", quality: 3, novelty: false), PhoneVoice(id: "z", language: "tr-TR", quality: 3, novelty: true),
        ]
        XCTAssertEqual(phoneVoice(voices, language: "tr")?.id, "a")
        XCTAssertEqual(phoneVoice(voices + [PhoneVoice(id: "y", language: "tr-TR", quality: 2, novelty: false)], language: "tr")?.id, "y")
        XCTAssertNil(phoneVoice(voices, language: "fi"))
    }

    /// The owner's iPhone speaks Turkish in Finland: no recognizer is for "tr-FI".
    func testTheRecognizerIsTheLanguagesOwn() {
        let supported: [String] = ["en_AU", "en_US", "fi_FI", "tr-TR"]
        XCTAssertEqual(recognizerTag("tr-FI", supported: supported), "tr-TR")
        XCTAssertEqual(recognizerTag("en-AU", supported: supported), "en_AU")
        XCTAssertEqual(recognizerTag("en-FI", supported: supported), "en_US")
        XCTAssertNil(recognizerTag("ku-TR", supported: supported))
    }

    /// An answer that comes while the owner speaks waits for them to finish: neither is lost.
    @MainActor func testAnAnswerDoesNotCutIntoTheOwnersWords() async throws {
        let call: Rig = try Rig(hears: "Bir de postaya bak", locale: .current)
        defer { call.end() }
        try await call.until("the words are heard") { $0.heard == "Bir de postaya bak" }
        call.call.chatChanged(ChatPicture(current: true, answers: [FinishedAnswer(key: "a", markdown: "Hava açık.", ended: 5)], asks: [], newest: 5, ready: [:], atWork: []), working: false)
        XCTAssertEqual(call.said, [], "not over the owner's words")
        try await call.until("the turn is sent, then the answer is said") { $0.sent == ["Bir de postaya bak"] && $0.said == ["Hava açık."] }
    }

    /// The caption of a long answer stays while it is spoken: "The rest is in the chat." waits behind it (item 3961).
    @MainActor func testTheCaptionIsWhatIsBeingSpoken() async throws {
        let call: Rig = try Rig(hears: "Haberleri oku", locale: .current)
        defer { call.end() }
        try await call.until("the turn is sent") { $0.sent == ["Haberleri oku"] }
        let long: String = String(repeating: "Bugün hava açık ve ılık geçiyor. ", count: 40)
        call.call.chatChanged(ChatPicture(current: true, answers: [FinishedAnswer(key: "a", markdown: long, ended: 5)], asks: [], newest: 5, ready: [:], atWork: []), working: false)
        try await call.until("the answer is spoken") { !$0.said.isEmpty }
        try await Task.sleep(for: .milliseconds(500))
        XCTAssertEqual(call.said.count, 1)
        XCTAssertTrue(call.said[0].hasPrefix("Bugün hava açık"))
    }

    /// The app is in English and the owner speaks Turkish: the call's own lines are in the language of its answers, so that
    /// one voice says both (item 4358).
    @MainActor func testTheCallsOwnLinesAreInTheLanguageOfItsAnswers() async throws {
        for (language, line) in [("tr-TR", "Yanıt sohbette."), ("en-US", "The answer is in the chat.")] {
            let call: Rig = try Rig(hears: "Listele", locale: Locale(identifier: language))
            defer { call.end() }
            try await call.until("the turn is sent") { $0.sent == ["Listele"] }
            call.call.chatChanged(ChatPicture(current: true, answers: [FinishedAnswer(key: "a", markdown: "```\nls\n```", ended: 5)], asks: [], newest: 5, ready: [:], atWork: []), working: false)
            try await call.until("the line is said in \(language)") { $0.said == [line] }
        }
    }

    @MainActor func testWordsSaidBeforeMuteAreSent() async throws {
        let call: Rig = try Rig(hears: "Yarın hava nasıl", locale: .current)
        defer { call.end() }
        try await call.until("the words are heard") { $0.heard != "" }
        call.call.setMuted(true)
        try await call.until("they are sent") { $0.sent == ["Yarın hava nasıl"] }
    }
}

/// A call that hears one scripted line in a chat with nothing new.
@MainActor private final class Rig {
    private(set) var call: PhoneCall!
    var heard: String = ""
    var said: [String] = []
    var sent: [String] = []

    init(hears line: String, locale: Locale) throws {
        call = PhoneCall(
            ears: .script([line]), locale: locale, pace: { .normal },
            send: { [unowned self] words, _ in
                self.sent.append(words)
                return true
            },
            tell: { [unowned self] event in
                switch event {
                case .heard(let words): self.heard = words
                case .said(let words): self.said.append(words)
                case .state, .ended: break
                }
            })
        call.chatChanged(ChatPicture(current: true, answers: [], asks: [], newest: 0, ready: [:], atWork: []), working: false)
        try call.start()
    }

    func end() { call.close() }

    func writes(_ words: String) {
        call.chatChanged(
            ChatPicture(current: true, answers: [], asks: [], newest: 0, ready: [:], atWork: ["r"], replies: ["r": [SpokenReply(step: 0, markdown: words)]]),
            working: true)
    }

    func until(_ what: String, _ holds: (Rig) -> Bool) async throws {
        for _ in 0..<100 {
            if holds(self) { return }
            try await Task.sleep(for: .milliseconds(100))
        }
        XCTFail("\(what): heard \(heard), said \(said), sent \(sent)")
    }
}
