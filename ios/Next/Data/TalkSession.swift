import AVFoundation
import DotEngine
import Foundation
import Observation
import Speech
import os

/// Talk to Dot in a chat (item 2739; the web's `talk.js`, item 2652), one of two ways (`TalkService`): this iPhone hears and
/// speaks (`PhoneCall`, item 3952), or a spoken conversation through the Mac's voice
/// (Cadence's Gemini Live), over `/api/voice/live` with the phone's own key; the rest here tells of the second. Call in the chat's header or in Dot's
/// ⋯ menu (items 2744 and 3802) asks the Mac whether Talk can start and says why not in the web's words; then it asks for
/// the chat's ticket, opens the socket, sends the ticket and its hello, and while the session lasts the microphone
/// goes to the Mac as 16 kHz samples and the voice comes back as 24 kHz samples, played on the speaker. While it lasts a call screen covers the chat
/// (`CallScreen`): the moving mascot, or the bot's face, which swells with the sound, the voice's state, the call's clock,
/// Mute and End; its gear opens the screen's own settings (item 2767): the voice, how fast it
/// speaks and the background (`TalkSettings`, `CallSettingsSheet`). The voice and the speed go with the session's start,
/// in the socket's address (`?voice=Kore:fast`); a change during the call opens a second socket in the new voice, with a
/// ticket that may join the call, and the first one closes once the second's session stands.
///
/// The audio session is a voice chat's (`.playAndRecord`, `.voiceChat`: the system's echo cancellation keeps the voice
/// out of the microphone), on the speaker unless a headset is in. A call or Siri (an interruption), the app leaving the
/// screen, or the audio system's reset ends the session with a line that says so; a microphone plugged in or out is
/// taken up again, and a microphone that sent the Mac no frame in the session's first 3 s ends it, saying so. What the
/// phone saw of its own audio, with the microphone's format and the frames it sent, goes to the Mac at the start and at
/// the end (`POST /api/voice/report`), as the web page's does.
@MainActor
@Observable
final class TalkSession {
    enum Phase: Equatable {
        case idle
        case starting
        case live
    }

    private(set) var phase: Phase = .idle
    /// The voice's state, `listening`, `thinking` or `speaking`; empty before the first.
    private(set) var state: String = ""
    /// The newest line Dot says: a session the Mac ends says why in it. No line of a call is drawn (item 4345).
    private(set) var said: String = ""
    /// Why Talk could not start or why it ended, said over the composer until tapped.
    private(set) var notice: String?
    /// The call screen's Mute (item 2744): the microphone sends the Mac silence while it is on.
    private(set) var muted: Bool = false
    /// When the session went live, for the call screen's clock; `nil` while it starts.
    private(set) var liveSince: Date?
    /// The call screen's own settings (item 2767): what is chosen, kept for this viewer.
    let settings: TalkSettings
    /// Why the last change of the voice or its speed could not be made, shown in the settings sheet; `nil` otherwise.
    private(set) var voiceNotice: String?
    /// The call screen's camera button (item 2844): one photo shown to Dot, off whenever the call ends.
    let showDot: ShowDot = ShowDot()

    /// The call that needs no voice service, while one is on; the socket and the audio below stand empty then.
    @ObservationIgnored private var phoneCall: PhoneCall?
    /// Whether the call on now is this iPhone's own, whose voice a tap cuts short.
    private(set) var isPhoneCall: Bool = false
    @ObservationIgnored private var api: DaemonAPI?
    @ObservationIgnored private var thread: String = ""
    /// The voice and speed (`Kore:fast`) the open socket was set up with, and whether a change is being made.
    @ObservationIgnored private var spoken: String = ""
    @ObservationIgnored private var switching: Bool = false
    /// Counts the call's sockets: the loop that reads an older one lets go when a newer one takes its place.
    @ObservationIgnored private var socketTurn: Int = 0
    @ObservationIgnored private var socket: URLSessionWebSocketTask?
    /// The second socket of a change of voice until its session stands; the end of the call closes it.
    @ObservationIgnored private var joining: URLSessionWebSocketTask?
    @ObservationIgnored private var audio: TalkAudio?
    @ObservationIgnored private var receiving: Task<Void, Never>?
    @ObservationIgnored private var reporting: Task<Void, Never>?
    @ObservationIgnored private var holding: Task<Void, Never>?
    @ObservationIgnored private var hearing: Task<Void, Never>?
    @ObservationIgnored private var awaitingProvider: Task<Void, Never>?
    @ObservationIgnored private var observers: [NSObjectProtocol] = []
    /// Counts starts and ends: an await that comes back to an older go lets go of what it got.
    @ObservationIgnored private var go: Int = 0
    @ObservationIgnored private var speechId: Int = 0
    /// Whether the Mac decides when the owner takes the floor (it says `resume`), else Google does.
    @ObservationIgnored private var ownTurns: Bool = false
    @ObservationIgnored private var held: Bool = false
    /// Whether this session made the audio session active: `end` lets go of it then, also when the engine failed.
    @ObservationIgnored private var sessionOpen: Bool = false
    @ObservationIgnored private var endedByMac: Bool = false
    @ObservationIgnored private let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "talk")

    var isOn: Bool { phase != .idle }

    init(settings: TalkSettings = TalkSettings()) {
        self.settings = settings
        showDot.deliver = { [weak self] photo in await self?.show(photo: photo) ?? false }
    }

    /// Call (items 2744 and 3802) in `thread`, the way the owner picked; `send` keeps what they say as a message of the
    /// chat, where this iPhone does the hearing. A session already on is left as it is.
    func call(thread: String, api: DaemonAPI?, send: @escaping PhoneCall.Send) {
        guard !isOn else { return }
        settings.reread()
        switch settings.choices.service {
        case .phone: startPhoneCall(send)
        case .google: start(thread: thread, api: api)
        }
    }

    /// The chat changed under a call of this iPhone's own: it reads aloud what is new.
    func chatChanged(_ picture: ChatPicture, working: Bool) { phoneCall?.chatChanged(picture, working: working) }

    /// A tap on the call: the voice stops, and the owner has the floor.
    func interrupt() { phoneCall?.interrupt() }

    private func startPhoneCall(_ send: @escaping PhoneCall.Send) {
        guard !isOn else { return }
        notice = nil
        go += 1
        let mine: Int = go
        phase = .starting
        isPhoneCall = true
        // No line of the Mac's is this call's: whatever a call before it left standing is let go of here too (item 3990).
        api = nil
        thread = ""
        spoken = ""
        Task {
            let (ears, gate): (PhoneCall.Ears?, DictationGate) = await Self.phoneEars()
            guard go == mine else { return }
            guard let ears else {
                fail(gate.callWords ?? "", mine: mine)
                return
            }
            let call: PhoneCall = PhoneCall(
                ears: ears, locale: Self.lineLocale(), pace: { [settings] in settings.choices.pace }, send: send,
                tell: { [weak self] event in
                    guard let self, self.go == mine else { return }
                    self.take(event)
                })
            do {
                try Self.openSession(mode: .default)
                sessionOpen = true
                try call.start()
            } catch {
                call.close()
                logger.error("the call could not open the audio error=\(String(describing: error), privacy: .public)")
                fail(DictationGate.microphoneMissingWords, mine: mine)
                return
            }
            phoneCall = call
            call.setMuted(muted)
            observe()
            phase = .live
            liveSince = .now
        }
    }

    /// What hears the owner in a call of this iPhone's own, or why nothing can. A debug build hears the lines of
    /// `-callHears "one|two"` instead.
    private static func phoneEars() async -> (PhoneCall.Ears?, DictationGate) {
        #if DEBUG
            if let script: String = UserDefaults.standard.string(forKey: "callHears") {
                return (.script(script.split(separator: "|").map(String.init)), .ready)
            }
        #endif
        let locale: Locale = DictationLanguage.current(.standard).locale(app: Locale.current)
        let recognizer: SFSpeechRecognizer? = VoiceInput.recognizer(for: locale)
        let gate: DictationGate = await VoiceInput.askedGate(recognizer, onDevice: true)
        guard gate == .ready, let recognizer else { return (nil, gate) }
        return (.recognizer(recognizer), gate)
    }

    /// The language a call says its own lines in: the one the owner picked for what is read aloud, else the one they speak.
    private static func lineLocale() -> Locale {
        let hears: Locale = DictationLanguage.current(.standard).locale(app: Locale.current)
        return Locale(identifier: readingLanguage(SpeechVoices.choice(.standard), guessed: languageTag(hears)))
    }

    private func take(_ event: PhoneCall.Event) {
        switch event {
        case .state(let name): state = name
        // The answer before stands no longer after the owner's new words.
        case .heard: said = ""
        case .said(let words): said = words
        case .ended(let why): end(why: .ended, notice: why)
        }
    }

    /// A session through the Mac's voice.
    private func start(thread: String, api: DaemonAPI?) {
        guard !isOn else { return }
        notice = nil
        guard let api else {
            notice = String(localized: "Dot is not paired with a Mac.", comment: "Talk: the button was pressed with no paired Mac")
            return
        }
        go += 1
        let mine: Int = go
        self.api = api
        self.thread = thread
        spoken = settings.choices.socketVoice
        phase = .starting
        Task { await begin(thread: thread, api: api, mine: mine) }
    }

    /// The call screen's Mute and its undoing.
    func setMuted(_ on: Bool) {
        muted = on
        audio?.mute(on)
        phoneCall?.setMuted(on)
    }

    /// One sentence in a voice of this iPhone, for the owner to hear before choosing it: through the call when this
    /// iPhone holds one (item 4134).
    func hear(_ words: String, voice: String) {
        if isOn, isPhoneCall {
            phoneCall?.sample(words, voice: voice)
        } else {
            ReadAloud.shared.sample(words, voice: voice)
        }
    }

    /// Who hears and speaks from the next call on.
    func choose(service: TalkService) { settings.choose(service: service) }

    /// The call screen's picks (item 2767): kept for this viewer; the background changes at once, the voice and the speed
    /// in the middle of a call are a new session in the new voice.
    func choose(voice: TalkVoice) {
        settings.choose(voice: voice)
        applyVoice()
    }

    func choose(pace: TalkPace) {
        settings.choose(pace: pace)
        applyVoice()
    }

    func choose(background: TalkBackground) {
        settings.choose(background: background)
    }

    /// The ring's loudness now, 0 to 1 on the ring's scale: the microphone's while the owner talks, the voice's while
    /// it speaks (paused by the speech gate, it is still).
    func ringLevel() -> Double {
        if let phoneCall { return phoneCall.ringLevel() }
        guard let audio else { return 0 }
        let now: (mic: Float, voice: Float) = audio.levelsNow()
        return talkRingLevel(max(now.mic, held ? 0 : now.voice))
    }

    /// End.
    func stop() {
        end(why: .stopped, notice: nil)
    }

    /// The app left the screen: the session ends, a task it started goes on.
    func leftTheScreen() {
        guard isOn else { return }
        end(why: .stopped, notice: String(localized: "Talk ended when Dot left the screen. A task at work goes on; its answer will be in the chat.", comment: "Talk: the session ended as the app went to the background"))
    }

    func clearNotice() { notice = nil }

    #if DEBUG
        /// A call that stands in `state`, for pictures of its screen (`-DotNextCall speaking`).
        func standForFixture(_ state: String) {
            (phase, isPhoneCall, liveSince) = (.live, true, Date())
            self.state = state
        }

        /// The refusal as the Mac words it (`talk_words.py`, `no_credit`), for the fixture `n2-talk-refused`.
        func refuseForFixture() {
            notice = String(
                localized: "Talk could not start: the voice service's credit is used up. Choose “This iPhone, free” in Settings › Voice › Calls with Dot to call without a voice service, or add credit in Google AI Studio and try again. Writing to Dot goes on as before.",
                comment: "Debug fixture: the Mac's words when the voice service has no credit left")
        }
    #endif

    /// Show Dot's photo (item 2844), sent as a photo of a message is, through the one upload route of attachments, then
    /// named to the voice's session on the socket: the Mac puts it in the chat as the owner's own tapped photo and tells
    /// the voice, which waits for the owner's spoken question about it. The photo never rides on the socket, whose frame
    /// limits are the Mac's and stay. Answers whether both steps worked.
    func show(photo jpeg: Data) async -> Bool {
        if phase == .live, let phoneCall {
            phoneCall.show(photo: jpeg)
            return true
        }
        guard phase == .live, let api else { return false }
        let mine: Int = go
        do {
            let id: String = try await api.uploadAttachment(name: "Show Dot.jpg", jpeg: jpeg)
            // The socket now open: a change of voice may have replaced the one that was open at the tap.
            guard go == mine, let socket else { return false }
            try await socket.send(.string(talkShowMessage(attachment: id)))
            return true
        } catch {
            logger.error("talk could not show the photo error=\(String(describing: error), privacy: .public)")
            return false
        }
    }

    // MARK: Starting

    private func begin(thread: String, api: DaemonAPI, mine: Int) async {
        let ready: TalkReadiness
        do {
            ready = try await api.talkReadiness()
        } catch {
            refused(error, mine: mine)
            return
        }
        guard go == mine else { return }
        if let refusal = ready.refusal {
            fail(Self.words(refusal), mine: mine)
            return
        }
        if AVAudioApplication.shared.recordPermission == .undetermined {
            _ = await AVAudioApplication.requestRecordPermission()
        }
        guard go == mine else { return }
        guard AVAudioApplication.shared.recordPermission == .granted else {
            fail(DictationGate.microphoneDenied.failureWords ?? "", mine: mine)
            return
        }
        let audio: TalkAudio
        do {
            try Self.openSession(mode: .voiceChat)
            sessionOpen = true
            audio = try TalkAudio(changed: { [weak self] in self?.microphoneChanged() })
        } catch {
            logger.error("talk could not open the audio error=\(String(describing: error), privacy: .public)")
            fail(Self.failed(Self.problem(error)), mine: mine)
            return
        }
        guard go == mine else {
            audio.close()
            if sessionOpen {
                sessionOpen = false
                Self.closeSession(logger: logger)
            }
            return
        }
        self.audio = audio
        let ticket: TalkTicket
        do {
            ticket = try await api.openTalk(thread: thread, switching: false)
        } catch {
            refused(error, mine: mine)
            return
        }
        guard go == mine else { return }
        let opened: URLSessionWebSocketTask?
        do {
            opened = try await api.talkSocket(voice: spoken)
        } catch {
            // The proof before the key (item 2957) failed: its own words, never "no address".
            refused(error, mine: mine)
            return
        }
        guard go == mine else {
            opened?.cancel(with: .normalClosure, reason: nil)
            return
        }
        guard let socket = opened else {
            fail(Self.failed("no address for the voice"), mine: mine)
            return
        }
        self.socket = socket
        socket.resume()
        do {
            try await socket.send(.string(ticket.ticket))
            try await socket.send(.string(talkHello))
        } catch {
            logger.error("talk socket did not open error=\(String(describing: error), privacy: .public)")
            fail(Self.failed(String(localized: "the voice on your Mac did not answer", comment: "Talk: the argument of 'could not start' when the socket failed")), mine: mine)
            return
        }
        guard go == mine else { return }
        socketTurn += 1
        let turn: Int = socketTurn
        receiving = Task { await receive(socket, mine: mine, turn: turn) }
        observe()
        awaitingProvider = Task {
            try? await Task.sleep(for: Self.confirmationWait)
            guard !Task.isCancelled, go == mine, phase == .starting else { return }
            fail(Self.unconfirmedWords, mine: mine)
        }
    }

    /// How long a socket's session may take to stand: a cold Mac may first fetch its turn detector (60 s) and then
    /// await provider setup.
    private static let confirmationWait: Duration = .seconds(90)

    /// Whether the Mac's state says that the session stands.
    private static func stands(_ state: String) -> Bool { state == "listening" || state == "thinking" || state == "speaking" }

    /// The socket's hello comes *before* provider setup. Only a confirmed provider state opens the mic sender,
    /// the clock and the audio watchdog. This first confirmation is consumed once, not on every change of turn.
    private func providerAccepted() {
        guard phase == .starting, let socket, let audio else { return }
        awaitingProvider?.cancel()
        awaitingProvider = nil
        let mine = go
        audio.mute(muted)
        audio.capture { @Sendable data in socket.send(.data(data)) { _ in } }
        reporting = Task { await reportPlayback(mine: mine) }
        hearing = Task { await checkHearing(mine: mine) }
        phase = .live
        liveSince = .now
        report(.started, why: .none)
        // The viewer changed the voice or the speed while the call was starting: the session says it in the new one.
        applyVoice()
        let seen: TalkPlayback = audio.playback()
        logger.info(
            "talk started running=\(seen.running, privacy: .public) input_rate=\(seen.inputRate, privacy: .public) input_channels=\(seen.inputChannels, privacy: .public)")
    }

    /// The microphone must have sent the Mac frames within its first seconds; a session whose microphone sends nothing
    /// ends, saying so, with the input's format in the log, instead of listening to nothing (item 2743).
    private func checkHearing(mine: Int) async {
        try? await Task.sleep(for: .seconds(3))
        guard go == mine, !Task.isCancelled, let audio else { return }
        let seen: TalkPlayback = audio.playback()
        guard seen.framesSent == 0 else { return }
        logger.error(
            "talk microphone sent nothing running=\(seen.running, privacy: .public) input_rate=\(seen.inputRate, privacy: .public) input_channels=\(seen.inputChannels, privacy: .public) buffers=\(seen.micBuffers, privacy: .public)")
        end(why: .failed, notice: String(localized: "Talk ended: the microphone sent no sound to your Mac. Try Talk again; if it happens again, restart Dot.", comment: "Talk: the phone's microphone gave no frames in the session's first seconds"))
    }

    /// The session: on the speaker unless a headset is in, Bluetooth headsets allowed. A voice chat's has the system's echo
    /// cancellation; a call of this iPhone's own, which never hears while it speaks, keeps the voice's full sound.
    private static func openSession(mode: AVAudioSession.Mode) throws {
        let session: AVAudioSession = AVAudioSession.sharedInstance()
        try session.setCategory(.playAndRecord, mode: mode, options: [.defaultToSpeaker, .allowBluetoothHFP])
        try session.setActive(true, options: .notifyOthersOnDeactivation)
    }

    /// The session let go of, after the engine stopped; a failure is logged (it leaves other apps' audio ducked).
    private static func closeSession(logger: Logger) {
        do {
            try AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        } catch {
            logger.error("talk could not let go of the audio session error=\(String(describing: error), privacy: .public)")
        }
    }

    // MARK: The Mac's frames

    private func receive(_ socket: URLSessionWebSocketTask, mine: Int, turn: Int) async {
        while go == mine, socketTurn == turn {
            let message: URLSessionWebSocketTask.Message
            do {
                message = try await socket.receive()
            } catch {
                // A socket a change of voice replaced is closed on purpose: that is no end of the call.
                guard go == mine, socketTurn == turn else { return }
                logger.info("talk socket closed code=\(socket.closeCode.rawValue, privacy: .public)")
                closedByMac()
                return
            }
            guard go == mine, socketTurn == turn else { return }
            switch message {
            case .data(let pcm): if phase == .live { audio?.play(pcm) }
            case .string(let text): if let read = readTalkMessage(text) { take(read) }
            @unknown default: break
            }
        }
    }

    private func take(_ message: TalkMessage) {
        switch message {
        case .state("ended"):
            // The Mac ended the session and said why in its last caption (a refusal of Google's, a long silence).
            endedByMac = true
            if phase == .starting { closedByMac() }
        case .state(let name):
            state = name
            // A greeting can start with Dot thinking or speaking before the owner has a turn.
            if Self.stands(name) { providerAccepted() }
        case .caption(.user, _, _): break
        case .caption(.agent, let text, _): said = text
        case .speech(true, let id): speechId = id
        case .stop:
            holding?.cancel()
            held = false
            audio?.flush()
        case .resume: resumeVoice()
        case .gate(let open): gate(open: open)
        case .turns(let own): ownTurns = own
        case .hello, .speech, .other: break
        }
    }

    // MARK: Changing the voice during the call

    /// Says the voice and the speed now chosen to the live session: one change at a time, and when it is done the choice
    /// is looked at again, so that only the last of several quick picks is left standing.
    private func applyVoice() {
        guard talkChangeReachesMac(isPhoneCall: isPhoneCall, live: phase == .live, switching: switching, spoken: spoken, chosen: settings.choices.socketVoice) else { return }
        switching = true
        let mine: Int = go
        Task { await changeVoice(mine: mine) }
    }

    private func changeVoice(mine: Int) async {
        while go == mine, phase == .live, let api, spoken != settings.choices.socketVoice {
            let next: String = settings.choices.socketVoice
            do {
                let ticket: TalkTicket = try await api.openTalk(thread: thread, switching: true)
                guard go == mine, let second = try await api.talkSocket(voice: next) else { throw TalkChangeError.noSocket }
                // The call may have ended while the socket was made.
                guard go == mine else { return }
                second.resume()
                joining = second
                // The call goes on over the first socket until the second's session stands (item 4331).
                let told: [TalkMessage]
                do {
                    try await second.send(.string(ticket.ticket))
                    try await second.send(.string(talkHello))
                    told = try await confirmation(of: second)
                } catch {
                    second.cancel(with: .normalClosure, reason: nil)
                    throw error
                }
                guard go == mine else {
                    second.cancel(with: .normalClosure, reason: nil)
                    return
                }
                joining = nil
                replaceSocket(with: second)
                for message in told { take(message) }
                spoken = next
                voiceNotice = nil
            } catch {
                guard go == mine else { return }
                logger.error("talk could not change the voice error=\(String(describing: error), privacy: .public)")
                voiceNotice = String(localized: "The voice could not be changed: \(Self.problem(error))", comment: "Call settings: the voice or its speed could not be changed during the call; the argument is why")
                switching = false
                return
            }
        }
        if go == mine { switching = false }
    }

    private enum TalkChangeError: Error, CustomStringConvertible {
        case noSocket
        case unconfirmed(String)

        var description: String {
            switch self {
            case .noSocket: "noSocket"
            case .unconfirmed(let why): why
            }
        }
    }

    /// Reads `second` until its session stands, waiting as long as for the first one (`confirmationWait`), and returns
    /// what it said until then, to be taken once the call goes on over it. Throws why when the Mac ends it (in its last
    /// caption's words), closes it, or confirms nothing in time.
    private func confirmation(of second: URLSessionWebSocketTask) async throws -> [TalkMessage] {
        let late: Task<Void, Never> = Task {
            do { try await Task.sleep(for: Self.confirmationWait) } catch { return }
            second.cancel(with: .normalClosure, reason: nil)
        }
        defer { late.cancel() }
        var told: [TalkMessage] = []
        var why: String = Self.unconfirmedWords
        while true {
            let message: URLSessionWebSocketTask.Message
            do {
                message = try await second.receive()
            } catch {
                logger.info("talk second socket closed error=\(String(describing: error), privacy: .public)")
                throw TalkChangeError.unconfirmed(why)
            }
            guard case .string(let text) = message, let read: TalkMessage = readTalkMessage(text) else { continue }
            told.append(read)
            switch read {
            case .state("ended"): throw TalkChangeError.unconfirmed(why)
            case .state(let name) where Self.stands(name): return told
            case .caption(.agent, let words, _) where !words.isEmpty: why = words
            default: break
            }
        }
    }

    /// The call goes on over `second`: what the first one had queued is dropped (the voice was cut, as the web's `setVoice`
    /// does), the microphone sends to the new socket, and the first closes; its reader lets go without ending the call.
    private func replaceSocket(with second: URLSessionWebSocketTask) {
        let first: URLSessionWebSocketTask? = socket
        socketTurn += 1
        let turn: Int = socketTurn
        let mine: Int = go
        socket = second
        receiving?.cancel()
        receiving = Task { await receive(second, mine: mine, turn: turn) }
        holding?.cancel()
        held = false
        audio?.flush()
        audio?.capture { @Sendable data in second.send(.data(data)) { _ in } }
        first?.cancel(with: .normalClosure, reason: nil)
    }

    /// The Mac's speech gate heard the owner start talking over the voice: the voice pauses (nothing dropped) until the
    /// Mac says `stop` or `resume`, or after a quiet while (0.7 s when Google decides, 2.5 s when the Mac does).
    private func gate(open: Bool) {
        guard open, let audio, audio.isBusy else { return }
        if !held {
            held = true
            audio.pause()
        }
        holding?.cancel()
        let wait: Duration = ownTurns ? .milliseconds(2500) : .milliseconds(700)
        holding = Task { [weak self] in
            try? await Task.sleep(for: wait)
            guard !Task.isCancelled else { return }
            self?.resumeVoice()
        }
    }

    private func resumeVoice() {
        holding?.cancel()
        guard held else { return }
        held = false
        audio?.resume()
    }

    /// How much of the voice played, every 100 ms, as the web page tells it.
    private func reportPlayback(mine: Int) async {
        while go == mine, !Task.isCancelled {
            try? await Task.sleep(for: .milliseconds(100))
            guard go == mine, let audio, let socket else { return }
            let now: TalkPlayback = audio.playback()
            let played: TalkPlayed = TalkPlayed(id: speechId, ms: now.playedMs, queuedMs: now.queuedMs, busy: now.queuedMs > 0 && !held)
            socket.send(.string(talkPlayedMessage(played))) { _ in }
        }
    }

    private func closedByMac() {
        let why: String = said
        if endedByMac {
            end(why: .ended, notice: why.isEmpty ? Self.closedWords : why)
        } else if phase == .starting {
            end(why: .failed, notice: Self.unconfirmedWords)
        } else {
            end(why: .closed, notice: Self.closedWords)
        }
    }

    // MARK: Interruptions

    private func observe() {
        let center: NotificationCenter = NotificationCenter.default
        observers = [
            center.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { [weak self] note in
                let began: Bool = (note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt).flatMap(AVAudioSession.InterruptionType.init(rawValue:)) == .began
                guard began else { return }
                Task { @MainActor in
                    self?.end(why: .stopped, notice: String(localized: "Talk ended: something else took the microphone (a call, Siri). A task at work goes on; its answer will be in the chat.", comment: "Talk: an interruption ended the session"))
                }
            },
            center.addObserver(forName: AVAudioSession.mediaServicesWereResetNotification, object: nil, queue: .main) { [weak self] _ in
                Task { @MainActor in self?.end(why: .failed, notice: Self.closedWords) }
            },
        ]
    }

    /// The engine's configuration or the route changed (a headset plugged in or out, the system's voice processing
    /// taking the input), and the engine stopped itself: it starts again with the tap on the new input, or the session
    /// ends saying why.
    private func microphoneChanged() {
        guard phase != .idle, let audio else { return }
        do {
            try audio.restart()
            let seen: TalkPlayback = audio.playback()
            logger.info(
                "talk restarted the audio input_rate=\(seen.inputRate, privacy: .public) input_channels=\(seen.inputChannels, privacy: .public)")
        } catch {
            logger.error("talk lost the audio route error=\(String(describing: error), privacy: .public)")
            end(why: .failed, notice: Self.lostWords(Self.problem(error)))
        }
    }

    // MARK: Ending

    private func refused(_ error: DaemonRequestError, mine: Int) {
        guard go == mine else { return }
        logger.error("talk refused error=\(error.description, privacy: .public)")
        if let refusal = error.talkRefusal {
            fail(Self.words(refusal), mine: mine)
        } else if let words: String = proofWords(error) {
            fail(Self.failed(words), mine: mine)
        } else {
            fail(Self.failed(error.detail.isEmpty ? error.description : error.detail), mine: mine)
        }
    }

    private func fail(_ words: String, mine: Int) {
        guard go == mine else { return }
        end(why: .failed, notice: words)
    }

    /// Ends the session at any time, also while it starts; `notice` is said over the composer.
    private func end(why: TalkAudioReport.End, notice: String?) {
        // The camera first: Show Dot's capture stops with the call, however it ends.
        showDot.stop(.callEnded)
        let wasLive: Bool = phase == .live
        if wasLive { report(.ended, why: why) }
        // A call on this iPhone has no line of the Mac's: one left from a Gemini call before it answered a change of the
        // pace with an error, and was told of a call it did not carry (item 3961).
        api = nil
        go += 1
        phoneCall?.close()
        phoneCall = nil
        isPhoneCall = false
        awaitingProvider?.cancel()
        awaitingProvider = nil
        receiving?.cancel()
        reporting?.cancel()
        holding?.cancel()
        hearing?.cancel()
        receiving = nil
        reporting = nil
        holding = nil
        hearing = nil
        for observer in observers { NotificationCenter.default.removeObserver(observer) }
        observers = []
        socket?.cancel(with: .normalClosure, reason: nil)
        socket = nil
        joining?.cancel(with: .normalClosure, reason: nil)
        joining = nil
        audio?.close()
        audio = nil
        if sessionOpen {
            sessionOpen = false
            Self.closeSession(logger: logger)
        }
        phase = .idle
        liveSince = nil
        muted = false
        state = ""
        said = ""
        speechId = 0
        ownTurns = false
        held = false
        endedByMac = false
        switching = false
        voiceNotice = nil
        spoken = ""
        thread = ""
        socketTurn += 1
        self.notice = notice
    }

    /// What the phone saw of its own audio, told to the Mac, which logs it; a failure to tell is of no matter.
    private func report(_ phase: TalkAudioReport.Phase, why: TalkAudioReport.End) {
        // A call on this iPhone is never reported to the Mac, which did not carry it (item 3990); `end` reports a Mac
        // call before it clears `isPhoneCall`, so its own end still goes.
        guard !isPhoneCall, let api else { return }
        let seen: TalkPlayback = audio?.playback() ?? .none
        let report: TalkAudioReport = TalkAudioReport(
            phase: phase, audioContext: audio == nil ? .none : seen.running ? .running : .suspended, sampleRate: Int(seen.sampleRate),
            microphone: seen.heardMicrophone ? .live : .none, played: seen.loudest > 0.001, level: Double(seen.loudest), why: why,
            inputRate: Int(seen.inputRate), inputChannels: seen.inputChannels, framesSent: seen.framesSent, micLevel: Double(seen.micLoudest))
        let logger: Logger = logger
        Task {
            do {
                try await api.reportTalk(report)
            } catch {
                logger.info("talk report not taken error=\(String(describing: error), privacy: .public)")
            }
        }
    }

    // MARK: Words

    /// Why Talk cannot start, in the web's words (`talk.*` of `en-app.js`).
    static func words(_ refusal: TalkRefusal) -> String {
        switch refusal {
        case .off: String(localized: "Talk to Dot is off. Switch it on in Dot Pair on your Mac, under Set up on this Mac: while it is on, what the microphone hears goes to Google.", comment: "Talk: the owner's switch is off")
        case .unavailable: String(localized: "Talk to Dot needs a Mac with Apple silicon: its voice does not run on this Mac.", comment: "Talk: the Mac cannot run the voice")
        case .missingKey: String(localized: "Talk to Dot needs your Google AI Studio key. Add it in Settings › AI services.", comment: "Talk: no Google key on the Mac")
        case .unsafeEnvironment: String(localized: "Dot's daemon is started with CADENCE_SMART_TURN set, a voice model Dot cannot check. Remove it and restart Dot.", comment: "Talk: the daemon's environment names an unchecked voice model")
        case .talking: String(localized: "You are already talking to Dot in another chat. End that first.", comment: "Talk: a session is open in another chat")
        }
    }

    static func failed(_ problem: String) -> String {
        String(localized: "Talk to Dot could not start: \(problem)", comment: "Talk: the session could not start; the argument is why")
    }

    /// An audio failure in the owner's words: the engine's own, or the system's error as it describes itself.
    static func problem(_ error: any Error) -> String {
        if let failure = error as? TalkAudio.TalkAudioError { return failure.words }
        return String(describing: error)
    }

    static func lostWords(_ problem: String) -> String {
        String(localized: "Talk ended: \(problem). A task at work goes on; its answer will be in the chat.", comment: "Talk: the audio could not start again after a headset or route change; the argument is why")
    }

    private static var unconfirmedWords: String {
        String(localized: "The voice service did not confirm the call. Check Talk to Dot in Dot Pair on your Mac and try again.", comment: "Talk: provider setup timed out")
    }

    static var closedWords: String {
        String(localized: "The voice connection closed. A task at work goes on; its answer will be in the chat.", comment: "Talk: the session's connection closed")
    }
}

/// What the player and the microphone did so far.
struct TalkPlayback: Sendable {
    let playedMs: Int
    let queuedMs: Int
    let loudest: Float
    let running: Bool
    let sampleRate: Double
    let heardMicrophone: Bool
    /// The rate and channels the microphone's tap delivers (0 before it is on).
    let inputRate: Double
    let inputChannels: Int
    /// Buffers the tap gave (sent or not) and frames sent to the Mac, and the microphone's loudest buffer.
    let micBuffers: Int
    let framesSent: Int
    let micLoudest: Float

    static let none: TalkPlayback = TalkPlayback(
        playedMs: 0, queuedMs: 0, loudest: 0, running: false, sampleRate: 0, heardMicrophone: false, inputRate: 0, inputChannels: 0,
        micBuffers: 0, framesSent: 0, micLoudest: 0)
}

/// The session's audio (item 2743 for its order): one engine with the system's voice processing on its input (echo
/// cancellation), a player of the voice's 24 kHz samples, and a tap that turns the microphone into 16 kHz frames. The
/// whole graph is built before the engine starts (voice processing on, the player connected, the tap on the input), and
/// a start that leaves the engine stopped, a microphone with no format or not in float samples, throws with the formats
/// in its words: no session goes on with a microphone that sends nothing. A change of the engine's configuration (a
/// headset in or out, the system's voice processing taking the input) or of the route that stopped it calls `changed`,
/// on the main thread, which restarts the engine with the tap on the new input. `close` takes it all down: the tap, the
/// player, the engine and its voice processing, so the next session's engine starts from nothing. The tap and the
/// player's completions run on the audio threads; what they share is under a lock.
final class TalkAudio: @unchecked Sendable {
    /// The most bytes in a frame to the Mac: 100 ms at 16 kHz.
    private static let frameBytes: Int = 3200

    private let engine: AVAudioEngine = AVAudioEngine()
    private let player: AVAudioPlayerNode = AVAudioPlayerNode()
    private let voice: AVAudioFormat
    private let lock: NSLock = NSLock()
    private let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "talk")
    private var observers: [NSObjectProtocol] = []
    private var send: (@Sendable (Data) -> Void)?
    private var resampler: TalkResampler = TalkResampler(from: talkMicRate, to: talkMicRate)
    private var inputRate: Double = 0
    private var inputChannels: Int = 0
    private var micBuffers: Int = 0
    private var framesSent: Int = 0
    private var micLoudest: Float = 0
    private var queued: Int = 0
    private var played: Int = 0
    private var loudest: Float = 0
    /// The newest microphone buffer's and the newest voice buffer's loudness, for the call screen's ring (item 2744).
    private var micNow: Float = 0
    private var voiceNow: Float = 0
    /// The call screen's Mute: the microphone sends silence, so the Mac still hears a live microphone.
    private var muted: Bool = false
    /// Bumped by a flush: a completion of a buffer scheduled before it counts for nothing.
    private var generation: Int = 0

    /// Builds the graph and starts it; `changed` is called when the engine's configuration or the route changed.
    init(changed: @escaping @MainActor () -> Void) throws {
        guard let voice = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: talkSpeakerRate, channels: 1, interleaved: false) else {
            throw TalkAudioError.noFormat
        }
        self.voice = voice
        let center: NotificationCenter = NotificationCenter.default
        // Observed before anything starts: a change the start itself causes is not missed.
        observers = [
            center.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine, queue: .main) { _ in
                MainActor.assumeIsolated { changed() }
            },
            center.addObserver(forName: AVAudioSession.routeChangeNotification, object: nil, queue: .main) { [weak self] _ in
                guard let self, !self.engine.isRunning else { return }
                MainActor.assumeIsolated { changed() }
            },
        ]
        do {
            try engine.inputNode.setVoiceProcessingEnabled(true)
            engine.attach(player)
            engine.connect(player, to: engine.mainMixerNode, format: voice)
            try installTap()
            try run()
        } catch {
            close()
            throw error
        }
    }

    var isBusy: Bool { lock.withLock { queued > 0 } }

    /// Starts sending the microphone's 16 kHz frames through `send`; what the tap gave before is dropped.
    func capture(_ send: @escaping @Sendable (Data) -> Void) {
        lock.withLock { self.send = send }
    }

    /// The input's own format, as the tap must take it; throws when the microphone gives none or not float samples.
    private func installTap() throws {
        let input: AVAudioInputNode = engine.inputNode
        let format: AVAudioFormat = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else { throw TalkAudioError.noMicrophone(Self.describe(format)) }
        guard format.commonFormat == .pcmFormatFloat32 else { throw TalkAudioError.notFloat(Self.describe(format)) }
        lock.withLock {
            resampler = TalkResampler(from: format.sampleRate, to: talkMicRate)
            inputRate = format.sampleRate
            inputChannels = Int(format.channelCount)
        }
        let size: AVAudioFrameCount = AVAudioFrameCount(format.sampleRate / 10)
        Self.install(on: input, size: size, format: format) { [weak self] buffer in self?.take(buffer) }
        logger.info("talk tap on input=\(Self.describe(format), privacy: .public)")
    }

    /// The tap's block, built outside any actor: it runs on the audio thread.
    private static func install(on input: AVAudioInputNode, size: AVAudioFrameCount, format: AVAudioFormat, take: @escaping @Sendable (AVAudioPCMBuffer) -> Void) {
        input.installTap(onBus: 0, bufferSize: size, format: format) { buffer, _ in take(buffer) }
    }

    /// Prepares and starts the engine and the player; throws when the engine does not run after it.
    private func run() throws {
        engine.prepare()
        try engine.start()
        guard engine.isRunning else { throw TalkAudioError.notRunning(Self.describe(engine.inputNode.outputFormat(forBus: 0))) }
        player.play()
    }

    /// A buffer of the microphone (on the audio thread): its first channel, the one voice processing cleaned, at 16 kHz,
    /// in frames of at most 100 ms.
    private func take(_ buffer: AVAudioPCMBuffer) {
        guard let channel = buffer.floatChannelData?[0] else { return }
        let heard: [Float] = Array(UnsafeBufferPointer(start: channel, count: Int(buffer.frameLength)))
        let level: Float = talkLevel(heard)
        let pcm: Data? = lock.withLock {
            micBuffers += 1
            micLoudest = max(micLoudest, level)
            micNow = muted ? 0 : level
            let samples: [Float] = muted ? [Float](repeating: 0, count: heard.count) : heard
            let resampled: TalkResampled = talkResample(samples, with: resampler)
            resampler = resampled.resampler
            guard self.send != nil, !resampled.samples.isEmpty else { return nil }
            return talkPCM16(resampled.samples)
        }
        guard let pcm else { return }
        let frames: [Data] = talkFrames(pcm, most: Self.frameBytes)
        let send: (@Sendable (Data) -> Void)? = lock.withLock {
            framesSent += frames.count
            return self.send
        }
        for frame in frames { send?(frame) }
    }

    /// Queues a frame of the voice.
    func play(_ pcm: Data) {
        let samples: [Float] = talkSamples(pcm)
        guard !samples.isEmpty, let buffer = AVAudioPCMBuffer(pcmFormat: voice, frameCapacity: AVAudioFrameCount(samples.count)),
            let channel = buffer.floatChannelData?[0]
        else { return }
        buffer.frameLength = AVAudioFrameCount(samples.count)
        samples.withUnsafeBufferPointer { source in channel.update(from: source.baseAddress!, count: samples.count) }
        let count: Int = samples.count
        let level: Float = talkLevel(samples)
        let scheduled: Int = lock.withLock {
            queued += count
            loudest = max(loudest, level)
            voiceNow = level
            return generation
        }
        player.scheduleBuffer(buffer, completionCallbackType: .dataPlayedBack) { [weak self] _ in
            guard let self else { return }
            self.lock.withLock {
                guard self.generation == scheduled else { return }
                self.queued = max(0, self.queued - count)
                self.played += count
            }
        }
    }

    /// Drops everything queued: the owner spoke up.
    func flush() {
        lock.withLock {
            generation += 1
            queued = 0
        }
        player.stop()
        if engine.isRunning { player.play() }
    }

    func pause() { player.pause() }

    func mute(_ on: Bool) {
        lock.withLock {
            muted = on
            if on { micNow = 0 }
        }
    }

    /// The microphone's loudness now, and the voice's while some of it is still to play (0 once it has all played).
    func levelsNow() -> (mic: Float, voice: Float) {
        lock.withLock { (micNow, queued > 0 ? voiceNow : 0) }
    }

    func resume() { player.play() }

    func playback() -> TalkPlayback {
        let running: Bool = engine.isRunning
        let rate: Double = engine.outputNode.outputFormat(forBus: 0).sampleRate
        return lock.withLock {
            TalkPlayback(
                playedMs: talkMilliseconds(samples: played, rate: talkSpeakerRate), queuedMs: talkMilliseconds(samples: queued, rate: talkSpeakerRate),
                loudest: loudest, running: running, sampleRate: rate, heardMicrophone: micBuffers > 0, inputRate: inputRate,
                inputChannels: inputChannels, micBuffers: micBuffers, framesSent: framesSent, micLoudest: micLoudest)
        }
    }

    /// The engine's configuration or the route changed: the engine starts again with the tap on the new input, or
    /// throws, naming the input's format, when it cannot.
    func restart() throws {
        engine.stop()
        engine.inputNode.removeTap(onBus: 0)
        flush()
        try installTap()
        try run()
    }

    /// Takes everything down, voice processing too: the next session's engine starts from nothing.
    func close() {
        for observer in observers { NotificationCenter.default.removeObserver(observer) }
        observers = []
        lock.withLock {
            send = nil
            generation += 1
            queued = 0
        }
        player.stop()
        engine.stop()
        engine.inputNode.removeTap(onBus: 0)
        do {
            try engine.inputNode.setVoiceProcessingEnabled(false)
        } catch {
            logger.error("talk could not switch voice processing off error=\(String(describing: error), privacy: .public)")
        }
    }

    /// A format in the log's and the owner's words: its rate, channels, sample kind and layout.
    static func describe(_ format: AVAudioFormat) -> String {
        let kind: String = switch format.commonFormat {
        case .pcmFormatFloat32: "float32"
        case .pcmFormatFloat64: "float64"
        case .pcmFormatInt16: "int16"
        case .pcmFormatInt32: "int32"
        case .otherFormat: "other"
        @unknown default: "unknown"
        }
        return "\(Int(format.sampleRate)) Hz, \(format.channelCount) ch, \(kind)\(format.isInterleaved ? ", interleaved" : "")"
    }

    enum TalkAudioError: Error, CustomStringConvertible {
        case noFormat
        /// The microphone's input has no rate or no channels (no microphone, or the audio session is not active).
        case noMicrophone(String)
        case notFloat(String)
        /// The engine started without an error and is not running.
        case notRunning(String)

        var description: String {
            switch self {
            case .noFormat: "the voice's format could not be made"
            case .noMicrophone(let format): "the microphone gives no sound (its input is \(format))"
            case .notFloat(let format): "the microphone's input is not in float samples (\(format))"
            case .notRunning(let format): "the audio engine did not start (the microphone's input is \(format))"
            }
        }

        /// The same in the owner's language, the format left as it is.
        var words: String {
            switch self {
            case .noFormat: String(localized: "the voice's format could not be made", comment: "Talk: why the audio failed; the phone could not make the 24 kHz voice format")
            case .noMicrophone(let format): String(localized: "the microphone gives no sound (its input is \(format))", comment: "Talk: why the audio failed; the argument is the microphone's format, such as '0 Hz, 0 ch, float32'")
            case .notFloat(let format): String(localized: "the microphone's input is not in float samples (\(format))", comment: "Talk: why the audio failed; the argument is the microphone's format")
            case .notRunning(let format): String(localized: "the audio engine did not start (the microphone's input is \(format))", comment: "Talk: why the audio failed; the argument is the microphone's format")
            }
        }
    }
}
