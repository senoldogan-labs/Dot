import AVFoundation
import Combine
import SwiftUI

/// The sentence a voice says before it is chosen: Turkish whatever the app's language, as the voice is.
private let voiceSample: String = "Merhaba, yanıtları bu sesle okuyacağım."

/// The language answers are read aloud in and, with Turkish, the voice (item 4134): Settings › Voice and the call
/// screen's settings. One kept choice, which a call and Read aloud both use.
struct SpokenVoiceRows: View {
    static var title: String { String(localized: "Reading aloud", comment: "Voice settings: the group that picks the language and voice answers are read in") }

    /// Says a sentence in a voice, by its identifier.
    let hear: (String, String) -> Void
    @AppStorage(PrefKey.spokenLanguage) private var languageRaw: String?
    @AppStorage(PrefKey.spokenVoice) private var voiceRaw: String?
    /// `nil` until read; read again when the app comes back from the iPhone's Settings with a new voice.
    @State private var voices: [PhoneVoice]?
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
        let used: String? = spokenVoice(voices, language: "tr", chosen: voiceRaw)?.id
        ForEach(own, id: \.id) { voice in
            HStack(spacing: 0) {
                RadioRow(title: AVSpeechSynthesisVoice(identifier: voice.id)?.name ?? voice.id, description: quality(voice.quality), isSelected: voice.id == used) {
                    voiceRaw = voice.id
                }
                .accessibilityIdentifier("voice.spoken.voice")
                Button { hear(voiceSample, voice.id) } label: {
                    Image(systemName: "play.circle").font(.system(.title3, weight: .regular)).foregroundStyle(Tone.text)
                        .frame(minWidth: Metric.hit, minHeight: Metric.hit)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .padding(.trailing, Space.s)
                .accessibilityLabel(String(localized: "Hear this voice", comment: "Voice settings: VoiceOver's name of the button that plays one sentence in a voice"))
                .accessibilityIdentifier("voice.spoken.hear")
            }
        }
        if (own.first?.quality ?? 0) < AVSpeechSynthesisVoiceQuality.enhanced.rawValue {
            Text(String(localized: "A better free Turkish voice can be downloaded in the iPhone's Settings › Accessibility › Read & Speak › Voices.", comment: "Voice settings: only the basic Turkish voice is installed; the path is the iPhone's own menu names"))
                .textRole(.footnote).foregroundStyle(Tone.secondary)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, Space.groupedGutter).padding(.vertical, Space.xs)
        }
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
