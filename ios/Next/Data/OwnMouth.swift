import AVFoundation
import DotVoice
import Synchronization

/// Speaks with Dot's own Turkish voices (`OwnVoice`, item 4311), one line after the other: the network makes the sound on
/// this iPhone and it is played while the rest is still being made. A line's sound is made while the one before it is
/// still heard, so that an answer said sentence by sentence has no gaps (item 4345). What iOS's synthesizer is to the
/// iPhone's voices.
@MainActor
final class OwnMouth {
    private let speaker: OwnSpeaker = OwnSpeaker()
    private let player: SoundPlayer = SoundPlayer()
    /// The line being said, and those behind it.
    private var last: Task<Void, Never>?
    /// The same for the sound being made: when the last word of the line will have been heard.
    private var lastMade: Task<ContinuousClock.Instant, any Error>?
    /// Goes up when what is said is cut short, so that the lines behind it are not said either.
    private var turn: Int = 0

    /// Says `words` after what is being said, `rate` times its usual speed. `began` as the line starts, `ended` once its
    /// last word was heard, with the reason when it could not be said; neither after a `stop`.
    func speak(_ words: String, voice: OwnVoice, rate: Float, began: @escaping @MainActor () -> Void, ended: @escaping @MainActor ((any Error)?) -> Void) {
        let (before, madeBefore, turn): (Task<Void, Never>?, Task<ContinuousClock.Instant, any Error>?, Int) = (last, lastMade, turn)
        let made: Task<ContinuousClock.Instant, any Error> = Task { [speaker, player] in
            _ = await madeBefore?.result
            guard self.turn == turn else { throw CancellationError() }
            try player.begin(rate: rate)
            try await speaker.say(TurkishWords.ready(words), as: voice) { player.play($0) }
            return player.end
        }
        lastMade = made
        last = Task { [player] in
            await withTaskCancellationHandler { await before?.value } onCancel: { before?.cancel() }
            guard self.turn == turn else { return }
            began()
            var failure: (any Error)?
            do {
                try await player.heard(until: made.value)
            } catch {
                failure = error
            }
            guard self.turn == turn else { return }
            ended(failure)
        }
    }

    /// Reads `voice`'s files into memory ahead of the first line, which then need not wait for them.
    func warm(_ voice: OwnVoice) {
        Task { [speaker] in try? await speaker.open(voice) }
    }

    /// Cuts the line short, and with it every line behind it: the next one waits for none of them.
    func stop() {
        turn += 1
        last?.cancel()
        lastMade?.cancel()
        player.hush()
    }

    /// Lets the loudspeaker and the network's memory go (up to 180 MB).
    func close() {
        stop()
        player.close()
        Task { [speaker] in await speaker.close() }
    }

    /// How loud what is heard now is, 0 to 1.
    var level: Double { player.level }
}

/// The network that makes the sound (`voice/`), one voice in memory at a time.
actor OwnSpeaker {
    struct Failure: Error, LocalizedError {
        let words: String
        var errorDescription: String? { words }
    }

    /// Samples in a second, the same for every voice.
    static let rate: Double = 48_000

    // The work blocks its thread, so it gets one of its own.
    private let queue: DispatchSerialQueue = DispatchSerialQueue(label: "dev.dotagent.voice", qos: .userInitiated)
    nonisolated var unownedExecutor: UnownedSerialExecutor { queue.asUnownedSerialExecutor() }
    private var network: OpaquePointer?
    private var voice: OwnVoice?

    /// Has `voice` in memory; at once when it is there already.
    func open(_ voice: OwnVoice) throws {
        guard network == nil || voice != self.voice else { return }
        close()
        network = try Self.attempt { dot_voice_open(OwnVoiceStore.folder.path, voice.rawValue, 1, &$0) }
        self.voice = voice
    }

    /// Hands over the sound as soon as it is made, until `take` has enough.
    func say(_ text: String, as voice: OwnVoice, take: @escaping @Sendable (UnsafeBufferPointer<Float>) -> Bool) throws {
        try open(voice)
        let network: OpaquePointer? = network
        try withUnsafePointer(to: take) { take in
            _ = try Self.attempt { why in
                let said: Bool = dot_voice_say(network, text, { samples, count, context in
                    guard let take = context?.assumingMemoryBound(to: (@Sendable (UnsafeBufferPointer<Float>) -> Bool).self) else { return false }
                    return take.pointee(UnsafeBufferPointer(start: samples, count: count))
                }, UnsafeMutableRawPointer(mutating: take), &why)
                return said ? true : nil
            }
        }
    }

    func close() {
        dot_voice_close(network)
        (network, voice) = (nil, nil)
    }

    /// Runs a call into the library, which says why when it has nothing to give back.
    private static func attempt<Result>(_ call: (inout UnsafeMutablePointer<CChar>?) -> Result?) throws -> Result {
        var why: UnsafeMutablePointer<CChar>?
        defer { dot_voice_forget(why) }
        guard let result = call(&why) else { throw Failure(words: why.map { String(cString: $0) } ?? "no reason given") }
        return result
    }
}

/// Plays sound while the rest of it is still being made. The audio session is its caller's: a call has one open already.
/// Unchecked, as Xcode 26's AVFoundation does not call its engine and nodes safe to share: they are set up once, buffers
/// are scheduled from the voice's own thread, which a player node allows, and everything else is asked on the main actor.
private final class SoundPlayer: @unchecked Sendable {
    private struct State {
        var wanted: Bool = false
        /// When everything handed over so far will have been heard.
        var end: ContinuousClock.Instant = .now
        var rate: Double = 1
        /// How loud each piece is, and when it will have been heard.
        var loud: [(until: ContinuousClock.Instant, level: Double)] = []
    }

    private let engine: AVAudioEngine = AVAudioEngine()
    private let node: AVAudioPlayerNode = AVAudioPlayerNode()
    private let pace: AVAudioUnitTimePitch = AVAudioUnitTimePitch()
    private let leveler: AVAudioUnitEffect = SoundPlayer.makeLeveler()
    private let format: AVAudioFormat = AVAudioFormat(standardFormatWithSampleRate: OwnSpeaker.rate, channels: 1)!
    private let state: Mutex<State> = Mutex(State())

    init() {
        for part in [node, pace, leveler] { engine.attach(part) }
        engine.connect(node, to: pace, format: format)
        engine.connect(pace, to: leveler, format: format)
        engine.connect(leveler, to: engine.mainMixerNode, format: format)
    }

    /// Short answers come out of the network up to 17 dB softer than long ones; after this it is 3 dB.
    private static func makeLeveler() -> AVAudioUnitEffect {
        let unit: AVAudioUnitEffect = AVAudioUnitEffect(
            audioComponentDescription: AudioComponentDescription(
                componentType: kAudioUnitType_Effect, componentSubType: kAudioUnitSubType_DynamicsProcessor,
                componentManufacturer: kAudioUnitManufacturer_Apple, componentFlags: 0, componentFlagsMask: 0))
        let settings: [(AudioUnitParameterID, Float)] = [
            (kDynamicsProcessorParam_Threshold, -32), (kDynamicsProcessorParam_HeadRoom, 4), (kDynamicsProcessorParam_ExpansionRatio, 1),
            (kDynamicsProcessorParam_AttackTime, 0.004), (kDynamicsProcessorParam_ReleaseTime, 0.12), (kDynamicsProcessorParam_OverallGain, 17),
        ]
        for (parameter, value) in settings { AudioUnitSetParameter(unit.audioUnit, parameter, kAudioUnitScope_Global, 0, value, 0) }
        return unit
    }

    /// Something is about to be said, after what is still being played.
    func begin(rate: Float) throws {
        pace.rate = rate
        // It stops by itself when the microphone or headphones come or go.
        let stopped: Bool = !engine.isRunning
        if stopped { try engine.start() }
        state.withLock { state in
            if stopped || !state.wanted { state = State(wanted: true) }
            state.rate = Double(rate)
        }
        node.play()
    }

    /// Takes the next samples; false when nobody wants to hear them any more.
    func play(_ samples: UnsafeBufferPointer<Float>) -> Bool {
        guard let start = samples.baseAddress, state.withLock({ $0.wanted }),
            let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(samples.count)), let channel = buffer.floatChannelData?[0]
        else { return false }
        channel.update(from: start, count: samples.count)
        buffer.frameLength = AVAudioFrameCount(samples.count)
        node.scheduleBuffer(buffer, completionHandler: nil)
        let loud: Double = Double((samples.reduce(0) { $0 + $1 * $1 } / Float(max(1, samples.count))).squareRoot())
        state.withLock { state in
            state.end = max(state.end, .now) + .seconds(Double(samples.count) / OwnSpeaker.rate / state.rate)
            state.loud.append((state.end, min(1, loud * 6)))
        }
        return true
    }

    /// When everything handed over so far will have been heard.
    var end: ContinuousClock.Instant { state.withLock { $0.end } }

    /// Returns when what ends at `end` has been heard.
    func heard(until end: ContinuousClock.Instant) async throws {
        try await Task.sleep(until: end + .seconds(AVAudioSession.sharedInstance().outputLatency))
    }

    var level: Double {
        state.withLock { state in
            let now: ContinuousClock.Instant = .now
            state.loud.removeAll { $0.until < now }
            return state.loud.first?.level ?? 0
        }
    }

    func hush() {
        state.withLock { $0 = State() }
        node.stop()
    }

    func close() {
        hush()
        engine.stop()
    }
}
