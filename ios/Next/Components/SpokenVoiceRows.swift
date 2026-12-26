import AVFoundation
import Combine
import SwiftUI

/// The sentence a voice says before it is chosen: Turkish whatever the app's language, as the voice is.
private let voiceSample: String = "Merhaba, yanıtları bu sesle okuyacağım."

/// The language answers are read aloud in and, with Turkish, the voice (item 4134): Settings › Voice and the call
/// screen's settings. One kept choice, which a call and Read aloud both use. Dot's own Turkish voices stand first (item
/// 4311): a tap on one that is not on this iPhone yet brings it, then chooses it.
struct SpokenVoiceRows: View {
    static var title: String { String(localized: "Reading aloud", comment: "Voice settings: the group that picks the language and voice answers are read in") }

    /// Says a sentence in a voice, by its identifier.
    let hear: (String, String) -> Void
    @AppStorage(PrefKey.spokenLanguage) private var languageRaw: String?
    @AppStorage(PrefKey.spokenVoice) private var voiceRaw: String?
    /// `nil` until read; read again when the app comes back from the iPhone's Settings with a new voice.
    @State private var voices: [PhoneVoice]?
    private let store: OwnVoiceStore = .shared
    @Environment(\.scenePhase) private var scenePhase: ScenePhase

    private var choice: SpokenLanguage { SpeechVoices.choice(kept: languageRaw) }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(SpokenLanguage.allCases, id: \.self) { language in
                RadioRow(title: title(language), description: nil, isSelected: choice == language) { languageRaw = language.rawValue }
                    .accessibilityIdentifier("voice.spoken.\(language.rawValue)")
            }
            if choice == .turkish, let voices { turkish(voices) }
        }
        .onAppear { voices = SpeechVoices.installed() }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { voices = SpeechVoices.installed() }
        }
        .onReceive(NotificationCenter.default.publisher(for: AVSpeechSynthesizer.availableVoicesDidChangeNotification).receive(on: DispatchQueue.main)) { _ in
            voices = SpeechVoices.installed()
        }
    }

    @ViewBuilder private func turkish(_ voices: [PhoneVoice]) -> some View {
        let own: [PhoneVoice] = phoneVoices(voices, language: "tr")
        // The one that reads: a chosen voice that is gone shows the best installed one.
        let dots: OwnVoice? = OwnVoice(id: voiceRaw).flatMap { store.here.contains($0) ? $0 : nil }
        let used: String? = dots?.id ?? spokenVoice(voices, language: "tr", chosen: voiceRaw)?.id
        ForEach(OwnVoice.allCases) { voice in
            let here: Bool = store.here.contains(voice)
            HStack(spacing: 0) {
                RadioRow(title: voice.name, description: described(voice, here: here), isSelected: voice.id == used) {
                    if here { voiceRaw = voice.id } else { bring(voice) }
                }
                .accessibilityIdentifier("voice.own.\(voice.rawValue)")
                if here {
                    hearButton(voice.id)
                } else {
                    bringButton(voice)
                }
            }
        }
        if store.bytesHere > 0 { removeRow }
        if let failure = store.failure ?? ReadAloud.shared.failure {
            Text(failure).textRole(.footnote).foregroundStyle(Tone.failure)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, Space.groupedGutter).padding(.vertical, Space.xs)
        }
        ForEach(own, id: \.id) { voice in
            HStack(spacing: 0) {
                RadioRow(title: AVSpeechSynthesisVoice(identifier: voice.id)?.name ?? voice.id, description: quality(voice.quality), isSelected: voice.id == used) {
                    voiceRaw = voice.id
                }
                .accessibilityIdentifier("voice.spoken.voice")
                hearButton(voice.id)
            }
        }
        if store.here.isEmpty, (own.first?.quality ?? 0) < AVSpeechSynthesisVoiceQuality.enhanced.rawValue {
            Text(String(localized: "A better free Turkish voice can be downloaded in the iPhone's Settings › Accessibility › Read & Speak › Voices.", comment: "Voice settings: only the basic Turkish voice is installed; the path is the iPhone's own menu names"))
                .textRole(.footnote).foregroundStyle(Tone.secondary)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, Space.groupedGutter).padding(.vertical, Space.xs)
        }
    }

    /// Takes the downloaded voices off again; the iPhone's own voice reads from then on.
    private var removeRow: some View {
        Button {
            ReadAloud.shared.stop()
            store.remove()
            if OwnVoice(id: voiceRaw) != nil, store.here.isEmpty { voiceRaw = nil }
        } label: {
            Text(String(localized: "Delete the downloaded voices (\(Int64(store.bytesHere).formatted(.byteCount(style: .file))))", comment: "Voice settings: takes Dot's own voices off this iPhone; the argument is the room they take"))
                .textRole(.body).foregroundStyle(Tone.failure)
                .frame(maxWidth: .infinity, minHeight: Metric.hit, alignment: .leading)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .padding(.horizontal, Space.groupedGutter)
        .accessibilityIdentifier("voice.own.remove")
    }

    /// Chooses the voice once it is here, and says a sentence with it.
    private func bring(_ voice: OwnVoice) {
        store.bring(voice) {
            voiceRaw = voice.id
            hear(voiceSample, voice.id)
        }
    }

    private func described(_ voice: OwnVoice, here: Bool) -> String {
        guard !here else { return voice.character }
        if store.bringing == voice, let progress = store.progress {
            return String(localized: "Downloading, \(progress.formatted(.percent.precision(.fractionLength(0))))", comment: "Voice settings: under a voice's name while it is brought to this iPhone; the argument is a percentage")
        }
        let size: String = Int64(store.missing(voice)).formatted(.byteCount(style: .file))
        return String(localized: "\(voice.character) · \(size) to download", comment: "Voice settings: under a voice that is not on this iPhone yet; the arguments are how it sounds and its size")
    }

    private func hearButton(_ voice: String) -> some View {
        sign("play.circle") { hear(voiceSample, voice) }
            .accessibilityLabel(String(localized: "Hear this voice", comment: "Voice settings: VoiceOver's name of the button that plays one sentence in a voice"))
            .accessibilityIdentifier("voice.spoken.hear")
    }

    @ViewBuilder private func bringButton(_ voice: OwnVoice) -> some View {
        if store.bringing == voice {
            sign("stop.circle") { store.cancel() }
                .accessibilityLabel(String(localized: "Stop the download", comment: "Voice settings: VoiceOver's name of the button that ends a voice's download"))
        } else {
            sign("arrow.down.circle") { bring(voice) }
                .accessibilityLabel(String(localized: "Download this voice", comment: "Voice settings: VoiceOver's name of the button that brings a voice to this iPhone"))
        }
    }

    private func sign(_ name: String, _ act: @escaping () -> Void) -> some View {
        Button(action: act) {
            Image(systemName: name).font(.system(.title3, weight: .regular)).foregroundStyle(Tone.text)
                .frame(minWidth: Metric.hit, minHeight: Metric.hit)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .padding(.trailing, Space.s)
    }

    private func title(_ language: SpokenLanguage) -> String {
        switch language {
        case .automatic: String(localized: "Automatic", comment: "Voice settings: the language read aloud is guessed from each text")
        case .turkish: String(localized: "Turkish", comment: "A language's name")
        }
    }

    private func quality(_ quality: Int) -> String {
        switch AVSpeechSynthesisVoiceQuality(rawValue: quality) {
        case .premium: String(localized: "Premium quality", comment: "Voice settings: under a voice's name, the best kind the iPhone has")
        case .enhanced: String(localized: "Enhanced quality", comment: "Voice settings: under a voice's name, a better downloaded kind")
        default: String(localized: "Default quality", comment: "Voice settings: under a voice's name, the kind the iPhone comes with")
        }
    }
}
