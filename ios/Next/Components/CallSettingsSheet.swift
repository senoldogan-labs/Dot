import SwiftUI

/// "Voice settings" (item 2767; the web's sheet of the same name): the gear at the call screen's top right opens it. The
/// voice (four female, four male, each labelled), how fast it speaks, and a grid of small live previews of the
/// backgrounds. A pick applies at once, and is kept: the background changes behind the sheet, and a voice or speed
/// change during the call is a new session in the new voice (`TalkSession.choose`). The sheet keeps the theme's own
/// colours, whatever the background behind it.
struct CallSettingsSheet: View {
    let talk: TalkSession
    @Environment(\.dismiss) private var dismiss: DismissAction
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.scenePhase) private var scenePhase: ScenePhase

    private var choices: TalkChoices { talk.settings.choices }
    private let columns: [GridItem] = Array(repeating: GridItem(.flexible(), spacing: Space.xs), count: 4)

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: Space.xl) {
                    group(TalkService.groupWords) { services }
                    // Not while a call through Google still listens: the sample would be heard as the owner's words.
                    if choices.service == .phone, !talk.isOn || talk.isPhoneCall {
                        group(SpokenVoiceRows.title) {
                            SpokenVoiceRows { words, voice in talk.hear(words, voice: voice) }
                                .background(Tone.nested, in: RoundedRectangle(cornerRadius: Radius.inner))
                        }
                    }
                    if choices.service == .google {
                        group(String(localized: "Voice", comment: "Call settings: the group of the voice's names")) { voices }
                    }
                    group(String(localized: "Speaking speed", comment: "Call settings: the group that sets how fast the voice speaks")) { paces }
                    group(String(localized: "Background", comment: "Call settings: the group of the call screen's backgrounds")) { backgrounds }
                    if let notice = talk.voiceNotice {
                        Text(notice).textRole(.label).foregroundStyle(Tone.failure)
                            .accessibilityIdentifier("call.settings.notice")
                    }
                }
                .padding(Space.gutter)
            }
            .background(Tone.sheet)
            .navigationTitle(String(localized: "Voice settings", comment: "Call settings: the title of the sheet the call screen's gear opens, and the gear's VoiceOver label"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button(String(localized: "Done", comment: "Call settings: closes the sheet")) { dismiss() }
                        .accessibilityIdentifier("call.settings.done")
                }
            }
        }
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
        .accessibilityIdentifier("call.settings")
    }

    private func group<Content: View>(_ title: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            Text(title).textRole(.label).foregroundStyle(Tone.secondary)
                .accessibilityAddTraits(.isHeader)
            content()
        }
    }

    // MARK: Who hears and speaks

    private var services: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            ForEach(TalkService.allCases) { service in
                let on: Bool = choices.service == service
                Button { talk.choose(service: service) } label: {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(service.title).textRole(.body).foregroundStyle(Tone.text)
                        Text(service.detail).textRole(.caption).foregroundStyle(Tone.secondary)
                    }
                    .frame(maxWidth: .infinity, minHeight: Metric.hit, alignment: .leading)
                    .padding(Space.s)
                    .background(on ? Tone.action.opacity(0.16) : Tone.nested, in: RoundedRectangle(cornerRadius: Radius.inner))
                    .overlay { RoundedRectangle(cornerRadius: Radius.inner).strokeBorder(on ? Tone.action : Color.clear, lineWidth: 1.5) }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(on ? .isSelected : [])
                .accessibilityIdentifier("call.service.\(service.rawValue)")
            }
            if talk.isOn, (choices.service == .phone) != talk.isPhoneCall {
                Text(String(localized: "From your next call on.", comment: "Call settings: another voice service was picked during a call"))
                    .textRole(.label).foregroundStyle(Tone.secondary)
            }
        }
        .sensoryFeedback(.selection, trigger: choices.service)
    }

    // MARK: The voice

    private var voices: some View {
        LazyVGrid(columns: columns, spacing: Space.xs) {
            ForEach(TalkVoice.allCases) { voice in
                let on: Bool = choices.voice == voice
                Button { talk.choose(voice: voice) } label: {
                    VStack(spacing: 2) {
                        Text(voice.rawValue).textRole(.body).foregroundStyle(Tone.text)
                        Text(voice.kindWords).textRole(.caption).foregroundStyle(Tone.secondary)
                    }
                    .frame(maxWidth: .infinity, minHeight: Metric.hit + 4)
                    .background(on ? Tone.action.opacity(0.16) : Tone.nested, in: RoundedRectangle(cornerRadius: Radius.inner))
                    .overlay { RoundedRectangle(cornerRadius: Radius.inner).strokeBorder(on ? Tone.action : Color.clear, lineWidth: 1.5) }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(on ? .isSelected : [])
                .accessibilityIdentifier("call.voice.\(voice.rawValue)")
            }
        }
        .sensoryFeedback(.selection, trigger: choices.voice)
    }

    // MARK: The speed

    private var paces: some View {
        HStack(spacing: Space.xs) {
            ForEach(TalkPace.allCases) { pace in
                let on: Bool = choices.pace == pace
                Button { talk.choose(pace: pace) } label: {
                    Text(pace.title).textRole(.label).foregroundStyle(Tone.text).lineLimit(1).minimumScaleFactor(0.8)
                        .frame(maxWidth: .infinity, minHeight: Metric.hit)
                        .background(on ? Tone.action.opacity(0.16) : Tone.nested, in: RoundedRectangle(cornerRadius: Radius.inner))
                        .overlay { RoundedRectangle(cornerRadius: Radius.inner).strokeBorder(on ? Tone.action : Color.clear, lineWidth: 1.5) }
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(on ? .isSelected : [])
                .accessibilityIdentifier("call.pace.\(pace.rawValue)")
            }
        }
        .sensoryFeedback(.selection, trigger: choices.pace)
    }

    // MARK: The background

    private var backgrounds: some View {
        LazyVGrid(columns: columns, spacing: Space.xs) {
            ForEach(TalkBackground.allCases) { background in
                let on: Bool = choices.background == background
                Button { talk.choose(background: background) } label: {
                    BackdropSwatch(background: background, chosen: on, moving: !reduceMotion && scenePhase == .active)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(background.title)
                .accessibilityAddTraits(on ? .isSelected : [])
                .accessibilityIdentifier("call.background.\(background.rawValue)")
            }
        }
        .sensoryFeedback(.selection, trigger: choices.background)
    }
}

// MARK: Words

extension TalkService {
    static var groupWords: String { String(localized: "Calls with Dot", comment: "Voice settings: the group that picks who hears and speaks in a call") }

    var title: String {
        switch self {
        case .phone: String(localized: "This iPhone, free", comment: "Voice settings: calls are heard and spoken by the phone itself")
        case .google: String(localized: "Google Gemini Live", comment: "Voice settings: calls go through Google's voice service")
        }
    }

    var detail: String {
        switch self {
        case .phone: String(localized: "Your iPhone writes down what you say and reads the answer aloud. For a more natural voice, download one in the iPhone's Settings › Accessibility.", comment: "Voice settings: what a call by the phone itself means")
        case .google: String(localized: "Needs your Google AI Studio key and credit. What the microphone hears goes to Google.", comment: "Voice settings: what a call through Google means")
        }
    }
}

extension TalkVoice {
    /// "Female" or "Male", under the voice's name.
    var kindWords: String {
        isFemale
            ? String(localized: "Female", comment: "Call settings: a voice is a woman's, under its name")
            : String(localized: "Male", comment: "Call settings: a voice is a man's, under its name")
    }
}

extension TalkPace {
    var title: String {
        switch self {
        case .slow: String(localized: "Slow", comment: "Call settings: the voice speaks slower than usual")
        case .normal: String(localized: "Normal", comment: "Call settings: the voice speaks at its usual speed")
        case .fast: String(localized: "Fast", comment: "Call settings: the voice speaks faster than usual")
        case .veryFast: String(localized: "Very fast", comment: "Call settings: the voice speaks much faster than usual")
        }
    }
}

extension TalkBackground {
    var title: String {
        switch self {
        case .plain: String(localized: "Plain", comment: "Call settings: the call screen's background is the theme's plain surface")
        case .aurora: String(localized: "Aurora", comment: "Call settings: a background of northern lights over a night sky (Revontulet)")
        case .polarNight: String(localized: "Polar night", comment: "Call settings: a background of deep blue, a moon's glow and snow-light")
        case .midnightSun: String(localized: "Midnight sun", comment: "Call settings: a background of a warm gold and pink summer-night sky")
        case .nebula: String(localized: "Nebula", comment: "Call settings: a background of slow purple and blue cosmic clouds")
        case .sea: String(localized: "Sea", comment: "Call settings: a background of dark ocean blues and light under water")
        case .dark: String(localized: "Dark", comment: "Call settings: the call screen's background is pure black")
        }
    }
}
