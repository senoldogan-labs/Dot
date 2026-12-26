import AVFoundation
import Foundation

/// This iPhone's voices for `PhoneCallRules`' choice (item 4134): a call and Read aloud speak with the same one.
enum SpeechVoices {
    static func installed() -> [PhoneVoice] {
        AVSpeechSynthesisVoice.speechVoices().map {
            PhoneVoice(
                id: $0.identifier, language: $0.language, quality: $0.quality.rawValue,
                novelty: $0.voiceTraits.contains(.isNoveltyVoice) || $0.voiceTraits.contains(.isPersonalVoice))
        }
    }

    /// The voice that reads `language`, the owner's pick among them; the system's for the language when none is listed.
    static func voice(_ language: String) -> AVSpeechSynthesisVoice? {
        let picked: PhoneVoice? = spokenVoice(installed(), language: language, chosen: UserDefaults.standard.string(forKey: PrefKey.spokenVoice))
        return picked.flatMap { AVSpeechSynthesisVoice(identifier: $0.id) } ?? AVSpeechSynthesisVoice(language: language)
    }

    /// Dot's own voice when the owner chose one, it is on this iPhone and `language` is Turkish (item 4311).
    static func own(_ language: String) -> OwnVoice? {
        guard languageCode(language) == "tr", let voice = OwnVoice(id: UserDefaults.standard.string(forKey: PrefKey.spokenVoice)),
            OwnVoiceStore.found().contains(voice)
        else { return nil }
        return voice
    }

    static func choice(_ defaults: UserDefaults) -> SpokenLanguage {
        choice(kept: defaults.string(forKey: PrefKey.spokenLanguage))
    }

    /// The choice that holds with `kept`, on this iPhone and in this app.
    static func choice(kept: String?) -> SpokenLanguage {
        // The iPhone's own list: `Locale.preferredLanguages` answers with the app's language once one is set for it.
        let global: [String]? = UserDefaults.standard.persistentDomain(forName: UserDefaults.globalDomain)?["AppleLanguages"] as? [String]
        return spokenLanguage(
            kept: kept, dictation: DictationLanguage.current(.standard), phone: (global ?? Locale.preferredLanguages).first ?? "",
            app: Bundle.main.preferredLocalizations.first ?? "")
    }
}
