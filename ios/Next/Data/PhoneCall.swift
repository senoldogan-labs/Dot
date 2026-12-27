import AVFoundation
import DotEngine
import Foundation
import Speech
import os

/// The call that needs no voice service (item 3952): this iPhone's own recognizer writes down what the owner says, a quiet
/// moment ends their turn, the turn goes to the chat as a message of theirs, and this iPhone's own voice reads the answer
/// aloud. Nothing of it is sent to a voice service: no key, no credit, and no sound leaves the phone.
///
/// It listens or it speaks, never both: the microphone's sound reaches no recognizer while the voice speaks, so the voice
/// is never taken for the owner's words; a tap on the call (`interrupt`) cuts the voice short. While an answer is awaited
/// it listens on, and what is said then goes to the work at hand. `TalkSession` owns it, with the audio session, the
/// interruptions and the call screen's words; the rules are in `PhoneCallRules`.
@MainActor
final class PhoneCall: NSObject, AVSpeechSynthesizerDelegate {
    enum Event {
        /// `listening`, `thinking` or `speaking`, in the words of the other call's states.
        case state(String)
        case heard(String)
        case said(String)
        /// The call cannot go on; the words say why.
        case ended(String)
    }

    /// Keeps the owner's words, and a photo they showed, as a message of the chat; whether it was kept.
    typealias Send = @MainActor (String, [OutgoingAttachment]) async -> Bool

    /// What hears the owner: this iPhone's recognizer, or the lines a debug build was told to hear, one a turn, so that a
    /// simulator with no microphone and no recognizer can hold a call.
    enum Ears {
        case recognizer(SFSpeechRecognizer)
        case script([String])
    }

    private var ears: Ears
    /// The language of the call's own lines ("I am on it."): the one its answers are read in, whatever the app's is, so that
    /// one voice speaks the whole call.
    private let locale: Locale
    private let bundle: Bundle
    private let pace: () -> TalkPace
    private let send: Send
    private let tell: (Event) -> Void
    private let synthesizer: AVSpeechSynthesizer = AVSpeechSynthesizer()
    /// Dot's own Turkish voices (item 4311), beside the iPhone's.
    private let mouth: OwnMouth = OwnMouth()
    private let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "talk")

    private var engine: AVAudioEngine?
    private var tap: VoiceTap?
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var clock: Task<Void, Never>?
    private var configuration: NSObjectProtocol?

    private var transcript: DictationTranscript = .empty
    /// When the words last changed, and when anything last happened in the call.
    private var changedAt: Double = 0
    private var movedAt: Double = 0
    private var wait: PhoneCallWait?
    private var working: Bool = false
    /// When the chat's newest run ended, and how that stood as the turn was sent.
    private var newestEnd: Double = -.infinity
    private var endBeforeTurn: Double = -.infinity
    private var chatHeard: ChatHeard = .opening
    /// What was said in this call, by run: an answer is said as it is written or stands ready, and again only when its run's
    /// end changed it.
    private var answersSaid: [String: CallSaid] = [:]
    /// How many characters of each answer or reply were read aloud (`CallLine.part`), and those cut at the limit.
    private var spokenOf: [String: Int] = [:]
    /// The answer or reply read aloud last, and the language each is read in: its later sentences follow its first.
    private var lastPart: String?
    private var languageOf: [String: String] = [:]
    /// Whether an answer that was said is still checked (`answerChecked`): the call does not end for its silence then.
    private var checking: Bool = false
    /// The utterances not yet spoken to their end.
    private var speaking: Set<ObjectIdentifier> = []
    /// The voice sample among them, so that another one takes its place.
    private var sampled: ObjectIdentifier?
    /// The sample asked for while an answer was being read: the last one only.
    private var nextSample: (words: String, voice: String)?
    /// What is to be said once the owner's turn is over: the voice never cuts into their words, nor drops them.
    private var held: [(words: String, language: String?)] = []
    /// When the first of `held` began to wait; `nil` while nothing waits.
    private var heldAt: Double?
    /// When the microphone was last loud while listening (`phoneSpeechLevel`), so an answer can wait for speech the
    /// recognizer has not written down yet; `-infinity` when never, as with script ears, which report no level.
    private var loudAt: Double = -.infinity
    /// The recognizer's failures in a row, with no word heard between.
    private var failures: Int = 0
    private var photo: OutgoingAttachment?
    private var muted: Bool = false
    private var closed: Bool = false
    private var level: Float = 0
    private var spokeAt: Double = 0
    private var state: String = ""

    init(ears: Ears, locale: Locale, pace: @escaping () -> TalkPace, send: @escaping Send, tell: @escaping (Event) -> Void) {
        self.ears = ears
        self.locale = locale
        bundle = wordsBundle(locale)
        self.pace = pace
        self.send = send
        self.tell = tell
        super.init()
        synthesizer.delegate = self
    }

    private var now: Double { ProcessInfo.processInfo.systemUptime }

    /// Opens the microphone and listens; throws when there is none.
    func start() throws {
        if case .recognizer = ears { try openEngine() }
        movedAt = now
        listen()
        if let own = SpeechVoices.own(languageTag(locale)) { mouth.warm(own) }
        configuration = NotificationCenter.default.addObserver(forName: .AVAudioEngineConfigurationChange, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.microphoneChanged() }
        }
        clock = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(100))
                self?.tick()
            }
        }
    }

    /// Ends it all; nothing is told after it.
    func close() {
        closed = true
        clock?.cancel()
        if let configuration { NotificationCenter.default.removeObserver(configuration) }
        configuration = nil
        speaking = []
        synthesizer.stopSpeaking(at: .immediate)
        mouth.close()
        stopListening()
        engine?.inputNode.removeTap(onBus: 0)
        engine?.stop()
        engine = nil
        tap = nil
    }

    func setMuted(_ on: Bool) {
        muted = on
        level = 0
        guard on else {
            listen()
            return
        }
        // What was said before the tap is said, and nothing waits for speech a muted microphone cannot hear.
        loudAt = -.infinity
        if !transcript.text.isEmpty { turn(transcript.text) }
        stopListening()
    }

    /// The photo the owner showed goes with what they say next.
    func show(photo jpeg: Data) {
        photo = OutgoingAttachment(name: "Show Dot.jpg", mediaType: "image/jpeg", data: jpeg)
    }

    /// Cuts the voice short, and listens.
    func interrupt() {
        guard !speaking.isEmpty else { return }
        speaking = []
        nextSample = nil
        // The rest of it, still being written, is not said either.
        if let lastPart { spokenOf[lastPart] = phoneSpokenLimit }
        hush()
        listen()
    }

    /// The ring's loudness, 0 to 1: the microphone's, or a swell with each word the voice speaks.
    func ringLevel() -> Double {
        speaking.isEmpty ? Double(level) : max(mouth.level, 0.6 - (now - spokeAt))
    }

    // MARK: The chat

    /// The chat changed: a finished answer is read aloud, a card that waits is said. What the chat held as the call began
    /// is no news (`ChatHeard`).
    func chatChanged(_ picture: ChatPicture, working: Bool) {
        guard !closed else { return }
        self.working = working
        newestEnd = picture.newest
        let opened: Bool = chatHeard != .opening
        let fresh = freshNews(chatHeard, picture: picture)
        chatHeard = fresh.heard
        let next = callAnswers(
            answersSaid, picture: picture, answers: fresh.answers, opened: opened,
            quiet: speaking.isEmpty && held.isEmpty && now - movedAt >= phoneQuietBetween)
        answersSaid = next.said
        // The quiet that ends a forgotten call counts from the end of the check.
        let checks: Bool = answerChecked(answersSaid, picture: picture)
        if checking, !checks { movedAt = now }
        checking = checks
        if next.answered { wait = nil }
        for line in next.lines { read(line) }
        for ask in fresh.asks {
            wait = nil
            say([askTitle(ask, locale), spokenStart(ask.text), answerThere].compactMap { $0 }.joined(separator: "\n"), language: nil)
        }
    }

    private func read(_ line: CallLine) {
        let before: Int = spokenOf[line.part] ?? 0
        guard before < phoneSpokenLimit else { return }
        let (words, cut): (String, Bool) = phoneSpoken(callLines(line.markdown), limit: phoneSpokenLimit - before)
        spokenOf[line.part] = cut ? phoneSpokenLimit : before + words.count
        guard !words.isEmpty else {
            if line.answers, before == 0 {
                say(String(localized: "The answer is in the chat.", bundle: bundle, locale: locale, comment: "Call without a voice service: spoken when the answer is only code, a table or a file"), language: nil)
            }
            return
        }
        // The work's own words say that Dot is at it.
        wait = wait?.told()
        let language: String = languageOf[line.part] ?? ReadAloud.language(toRead: words)
        languageOf[line.part] = language
        lastPart = line.part
        say(words, language: language)
        if cut { say(String(localized: "The rest is in the chat.", bundle: bundle, locale: locale, comment: "Call without a voice service: spoken after the start of a long answer"), language: nil) }
    }

    private var answerThere: String {
        String(localized: "End the call to answer it in the chat.", bundle: bundle, locale: locale, comment: "Call without a voice service: spoken after a question or an approval that waits in the chat")
    }

    // MARK: The clock

    private func tick() {
        guard !closed else { return }
        let now: Double = now
        if speaking.isEmpty, phoneTurnEnded(words: transcript.text, changedAt: changedAt, loudAt: loudAt, now: now) {
            turn(transcript.text)
            return
        }
        // A line held for a loud moment that brought no words is said once the quiet after it has lasted, or once it has
        // waited long enough: neither a cough nor a noisy room strands an answer. Words arriving meanwhile take the turn's
        // path above instead.
        if !held.isEmpty, speaking.isEmpty, !phoneAnswerWaits(words: transcript.text, loudAt: loudAt, heldAt: heldAt, now: now) { sayHeld() }
        if let held = wait, speaking.isEmpty, transcript.text.isEmpty {
            let (next, step): (PhoneCallWait, PhoneCallStep) = phoneCallStep(
                held, working: working, ended: newestEnd > endBeforeTurn, now: now)
            wait = next
            switch step {
            case .nothing: break
            case .filler: say(String(localized: "I am on it.", bundle: bundle, locale: locale, comment: "Call without a voice service: spoken once while an answer takes a while"), language: nil)
            case .endedWithoutAnswer:
                wait = nil
                say(String(localized: "It ended without an answer. The chat says why.", bundle: bundle, locale: locale, comment: "Call without a voice service: spoken when the work failed"), language: nil)
            case .unreached:
                tell(.ended(String(localized: "Talk ended: your Mac has not begun on what you said. It is in the chat and goes on when your Mac is reached.", comment: "Call without a voice service: the Mac did not take the message in time")))
                return
            }
        }
        if phoneForgotten(awaited: wait != nil || checking, movedAt: movedAt, now: now), held.isEmpty, speaking.isEmpty, transcript.text.isEmpty {
            tell(.ended(String(localized: "Talk ended: nobody spoke for three minutes.", comment: "Call without a voice service: a long silence ended it")))
            return
        }
        show()
    }

    /// The owner's turn is over: it goes to the chat, and a new one begins.
    private func turn(_ words: String) {
        movedAt = now
        wait = .sent(at: now)
        endBeforeTurn = newestEnd
        transcript = .empty
        listen()
        show()
        let files: [OutgoingAttachment] = photo.map { [$0] } ?? []
        photo = nil
        // The words are kept also when the call ends right after them.
        Task { [send, weak self] in
            let kept: Bool = await send(words, files)
            guard let self, !self.closed, !kept else { return }
            self.tell(.ended(messageStorageFailure()))
        }
        sayHeld()
    }

    /// Says the call's state when it changed.
    private func show() {
        let next: String = !speaking.isEmpty ? "speaking" : wait != nil && transcript.text.isEmpty ? "thinking" : "listening"
        guard next != state else { return }
        state = next
        tell(.state(next))
    }

    // MARK: Speaking

    /// Says what was held, in order; a line the owner has begun speaking over waits again, as `say` holds it anew.
    private func sayHeld() {
        let due: [(words: String, language: String?)] = held
        held = []
        for line in due { say(line.words, language: line.language) }
        if held.isEmpty { heldAt = nil }
    }

    /// Speaks `words` after what is being said, and after the owner's turn when they are in the middle of one — or have
    /// just begun one the recognizer has not written down yet (`phoneAnswerWaits`), and never before a line that waits
    /// already; `language` `nil` is the call's own (`locale`).
    private func say(_ words: String, language: String?) {
        guard held.isEmpty, !phoneAnswerWaits(words: transcript.text, loudAt: loudAt, heldAt: heldAt, now: now) else {
            heldAt = heldAt ?? now
            held.append((words, language))
            return
        }
        stopListening()
        let language: String = language ?? languageTag(locale)
        let utterance: AVSpeechUtterance = AVSpeechUtterance(string: words)
        utterance.voice = SpeechVoices.voice(language)
        utterance.rate = min(AVSpeechUtteranceMaximumSpeechRate, AVSpeechUtteranceDefaultSpeechRate * phonePaceShare(pace()))
        utter(utterance, own: SpeechVoices.own(language))
    }

    /// Speaks a line, with Dot's `own` voice or the iPhone's the utterance names. Either way the utterance is the line's
    /// name in `speaking` until its last word was heard.
    private func utter(_ utterance: AVSpeechUtterance, own: OwnVoice?) {
        speaking.insert(ObjectIdentifier(utterance))
        movedAt = now
        if let own {
            mouth.speak(
                utterance.speechString, voice: own, rate: phonePaceShare(pace()),
                began: { [weak self] in
                    guard let self, !self.closed, self.speaking.contains(ObjectIdentifier(utterance)) else { return }
                    self.tell(.said(utterance.speechString))
                },
                ended: { [weak self] failure in
                    guard let self, !self.closed else { return }
                    guard let failure else { return self.spoke(ObjectIdentifier(utterance)) }
                    self.logger.error("the call's own voice failed voice=\(own.rawValue, privacy: .public) error=\(String(describing: failure), privacy: .public)")
                    self.tell(.ended(String(localized: "Talk ended: the voice \(own.name) could not speak. Choose another one under Reading aloud.", comment: "Call without a voice service: one of Dot's own voices failed; the argument is its name")))
                })
        } else {
            synthesizer.speak(utterance)
        }
        show()
    }

    /// Cuts short whichever voice speaks.
    private func hush() {
        synthesizer.stopSpeaking(at: .immediate)
        mouth.stop()
    }

    /// Says one sentence in the voice the owner is choosing during the call, through the call, so that its microphone
    /// does not take it for their words; nothing while a line waits or they speak, also before a word of it is written
    /// down (`phoneAnswerWaits`). A sample that still plays is replaced; an answer being read is not cut, and the voice
    /// chosen last is heard after it.
    func sample(_ words: String, voice: String) {
        guard !closed, held.isEmpty, !phoneAnswerWaits(words: transcript.text, loudAt: loudAt, heldAt: heldAt, now: now) else { return }
        if let sampled, speaking == [sampled] {
            speaking = []
            hush()
        }
        guard speaking.isEmpty else {
            nextSample = (words, voice)
            return
        }
        stopListening()
        let utterance: AVSpeechUtterance = AVSpeechUtterance(string: words)
        utterance.voice = AVSpeechSynthesisVoice(identifier: voice)
        sampled = ObjectIdentifier(utterance)
        utter(utterance, own: OwnVoice(id: voice))
    }

    private func spoke(_ utterance: ObjectIdentifier) {
        guard speaking.remove(utterance) != nil, speaking.isEmpty, !closed else { return }
        if let next = nextSample {
            nextSample = nil
            sample(next.words, voice: next.voice)
            guard speaking.isEmpty else { return }
        }
        movedAt = now
        listen()
        show()
    }

    /// The caption is what is being spoken: a second line waits its turn behind the first (item 3961).
    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didStart utterance: AVSpeechUtterance) {
        let (id, words): (ObjectIdentifier, String) = (ObjectIdentifier(utterance), utterance.speechString)
        Task { @MainActor in
            guard !self.closed, self.speaking.contains(id) else { return }
            self.tell(.said(words))
        }
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        let id: ObjectIdentifier = ObjectIdentifier(utterance)
        Task { @MainActor in self.spoke(id) }
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance) {
        let id: ObjectIdentifier = ObjectIdentifier(utterance)
        Task { @MainActor in self.spoke(id) }
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, willSpeakRangeOfSpeechString characterRange: NSRange, utterance: AVSpeechUtterance) {
        Task { @MainActor in self.spokeAt = self.now }
    }

    // MARK: Listening

    private func openEngine() throws {
        let engine: AVAudioEngine = AVAudioEngine()
        let input: AVAudioInputNode = engine.inputNode
        let format: AVAudioFormat = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else { throw VoiceInput.VoiceError.noMicrophone }
        let tap: VoiceTap = VoiceTap(format: format, request: request, feed: nil) { @Sendable [weak self] level in
            Task { @MainActor in self?.took(level: level) }
        }
        VoiceInput.install(tap, on: input, format: format)
        engine.prepare()
        try engine.start()
        self.engine = engine
        self.tap = tap
    }

    /// A headset came or went, and the engine stopped itself: it starts again on the new microphone.
    private func microphoneChanged() {
        guard !closed, let old = engine, !old.isRunning else { return }
        old.inputNode.removeTap(onBus: 0)
        old.stop()
        engine = nil
        do {
            try openEngine()
            if speaking.isEmpty { listen() }
        } catch {
            logger.error("the call lost the microphone error=\(String(describing: error), privacy: .public)")
            tell(.ended(String(localized: "Talk ended: the microphone went away.", comment: "Call without a voice service: the microphone was disconnected")))
        }
    }

    private func took(level: Float) {
        self.level = muted ? 0 : level
        // Only while listening: the voice's own sound, and a muted microphone, begin no turn of the owner's.
        if !muted, speaking.isEmpty, level >= phoneSpeechLevel { loudAt = now }
    }

    /// A fresh recognition, after the words of this turn heard so far; none while the voice speaks or the microphone is
    /// muted.
    private func listen() {
        stopListening()
        guard !closed, !muted, speaking.isEmpty else { return }
        guard case .recognizer(let recognizer) = ears else {
            hearScript()
            return
        }
        let request: SFSpeechAudioBufferRecognitionRequest = SFSpeechAudioBufferRecognitionRequest()
        request.shouldReportPartialResults = true
        // On this phone only: no audio is sent anywhere.
        request.requiresOnDeviceRecognition = true
        request.addsPunctuation = true
        request.taskHint = .dictation
        self.request = request
        tap?.request = request
        let segment: ObjectIdentifier = ObjectIdentifier(request)
        task = VoiceInput.recognize(with: recognizer, request: request) { @Sendable [weak self] words, final, closes, error in
            Task { @MainActor in self?.took(words: words, final: final, closesUtterance: closes, error: error, segment: segment) }
        }
    }

    /// The script's next line, heard a moment after the call listens.
    private func hearScript() {
        guard case .script(let lines) = ears, let next = lines.first, wait == nil else { return }
        Task { [weak self] in
            try? await Task.sleep(for: .seconds(1))
            guard let self, !self.closed, self.speaking.isEmpty, self.transcript.text.isEmpty, case .script(let left) = self.ears, left == lines else { return }
            self.ears = .script(Array(left.dropFirst()))
            self.heardMore(self.transcript.taking(words: next, closesUtterance: true))
        }
    }

    private func stopListening() {
        tap?.request = nil
        request = nil
        task?.cancel()
        task = nil
        transcript = transcript.closingLive()
    }

    private func heardMore(_ next: DictationTranscript) {
        let changed: Bool = next.text != transcript.text
        transcript = next
        guard changed else { return }
        changedAt = now
        movedAt = now
        failures = 0
        tell(.heard(next.text))
        show()
    }

    private func took(words: String?, final: Bool, closesUtterance: Bool, error: RecognizerError?, segment: ObjectIdentifier) {
        // A late answer of a recognition already let go.
        guard !closed, let request, ObjectIdentifier(request) == segment else { return }
        heardMore(transcript.taking(words: words ?? "", closesUtterance: closesUtterance))
        guard final || error != nil else { return }
        self.request = nil
        tap?.request = nil
        if let error, !error.isSilence {
            logger.warning("the call's recognizer stopped domain=\(error.domain, privacy: .public) code=\(error.code) detail=\(error.detail, privacy: .public)")
            failures += 1
            guard failures < phoneEarFailures else {
                if !transcript.text.isEmpty { turn(transcript.text) }
                tell(.ended(String(localized: "Talk ended: this iPhone could not hear you. \(error.detail)", comment: "Call without a voice service: the phone's recognizer failed several times in a row; the argument is its own words")))
                return
            }
        }
        // This recognition is over: it listens on a moment later (never in a tight circle), after the words heard so far.
        Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(300))
            guard let self, self.request == nil else { return }
            self.listen()
        }
    }
}
