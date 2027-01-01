import AVFoundation
import XCTest

@testable import DotNext

/// In which language and with which voice an answer is read aloud (item 4134).
final class SpokenVoiceTests: XCTestCase {
    private let voices: [PhoneVoice] = [
        PhoneVoice(id: "en.premium", language: "en-US", quality: 3, novelty: false),
        PhoneVoice(id: "tr.basic", language: "tr-TR", quality: 1, novelty: false),
        PhoneVoice(id: "tr.enhanced", language: "tr-TR", quality: 2, novelty: false),
        PhoneVoice(id: "tr.robot", language: "tr-TR", quality: 3, novelty: true),
    ]

    func testNeverChosenATurkishMicrophonePhoneOrAppReadsInTurkish() {
        XCTAssertEqual(spokenLanguage(kept: nil, dictation: .app, phone: "tr-FI", app: "en"), .turkish)
        XCTAssertEqual(spokenLanguage(kept: nil, dictation: .app, phone: "fi-FI", app: "tr"), .turkish)
        XCTAssertEqual(spokenLanguage(kept: nil, dictation: .turkish, phone: "en-FI", app: "en"), .turkish, "they speak Turkish to it")
        XCTAssertEqual(spokenLanguage(kept: nil, dictation: .app, phone: "fi-FI", app: "en"), .automatic, "a Finnish phone")
        XCTAssertEqual(spokenLanguage(kept: "automatic", dictation: .turkish, phone: "tr-TR", app: "tr"), .automatic, "a choice holds")
        XCTAssertEqual(spokenLanguage(kept: "turkish", dictation: .app, phone: "fi-FI", app: "en"), .turkish)
    }

    func testWithTurkishChosenNoSentenceGoesToAnotherVoice() {
        // What the guess says of "Pull request merge edildi, build green." and of "Ok."
        for guessed in ["en", "pl"] {
            let language: String = readingLanguage(.turkish, guessed: guessed)
            XCTAssertEqual(spokenVoice(voices, language: language, chosen: nil)?.id, "tr.enhanced")
        }
        XCTAssertEqual(readingLanguage(.automatic, guessed: "en"), "en")
    }

    func testOnAutomaticAnotherLanguageKeepsItsExactTag() {
        XCTAssertEqual(scriptTag(.automatic, guessed: "zh-Hant"), "zh-Hant")
        XCTAssertNil(scriptTag(.automatic, guessed: "en"), "a language alone is read by the best voice installed")
        XCTAssertNil(scriptTag(.turkish, guessed: "zh-Hant"))
    }

    func testWithoutADownloadedVoiceTheBasicOneReads() {
        let basic: [PhoneVoice] = voices.filter { $0.id != "tr.enhanced" }
        XCTAssertEqual(spokenVoice(basic, language: "tr-TR", chosen: nil)?.id, "tr.basic", "never the novelty one")
        XCTAssertNil(spokenVoice(basic, language: "fi-FI", chosen: nil))
    }

    func testTheChosenVoiceReadsWhileItIsInstalled() {
        XCTAssertEqual(spokenVoice(voices, language: "tr-TR", chosen: "tr.basic")?.id, "tr.basic")
        XCTAssertEqual(spokenVoice(voices, language: "tr-TR", chosen: "tr.gone")?.id, "tr.enhanced", "a missing voice: the best one")
        XCTAssertEqual(spokenVoice(voices, language: "en-US", chosen: "tr.basic")?.id, "en.premium", "a choice of another language")
        XCTAssertEqual(phoneVoices(voices, language: "tr").map(\.id), ["tr.enhanced", "tr.basic"])
    }

    /// Item 4477: a chat's first message made the whole loudspeaker, for a voice that nobody had asked for, and waited for it for up to 0.25 s.
    @MainActor
    func testTheLoudspeakerIsMadeWithTheFirstWordsOfAnOwnVoiceAndNotBefore() throws {
        guard (try? AVAudioSession.sharedInstance().setActive(true)) != nil else { throw XCTSkip("no sound on this machine") }
        let reader: ReadAloud = ReadAloud()
        reader.stop()
        XCTAssertNil(reader.mouth, "nobody has asked for a voice of Dot's yet")
        reader.sample("Bir, iki.", voice: OwnVoice.ela.id)
        let made: OwnMouth = try XCTUnwrap(reader.mouth)
        reader.stop()
        reader.sample("Üç.", voice: OwnVoice.ela.id)
        XCTAssertTrue(reader.mouth === made, "the next words come out of the same one")
        reader.stop()
    }
}
