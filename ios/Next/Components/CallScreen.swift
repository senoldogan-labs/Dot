import DotEngine
import DotLook
import SwiftUI

extension EnvironmentValues {
    /// The chat's Talk session (items 2739 and 2744), owned by the chat screen: the composer says over its pill why Talk
    /// could not start or why it ended; `nil` where there is no chat to talk in (the gallery).
    @Entry var talkSession: TalkSession? = nil
}

/// Who the call is with: the chat's bot (Dot in a plain chat), or a group chat's team.
struct CallPeer {
    let name: String
    let botId: String
    let look: AgentLook?
    /// A group chat's bots, whose faces stand in the bot's place; empty for a bot's chat.
    let team: [TeamMember]
}

/// The call screen (item 2744; the web's `.call-screen`): while Talk is on it covers the chat, as a phone call covers
/// the app it was started from. The bot's face stands large in rings that swell with the sound (the microphone's while
/// the owner talks, the voice's while it speaks) and breathe while it listens, an arc runs round it while it thinks;
/// over it the name, the voice's state and the call's clock; under it what Dot heard and what it says; at the foot Mute
/// and End. Under Reduce Motion nothing moves: the rings stand still and the state is said in words.
///
/// The screen has its own settings (item 2767): a gear at the top right opens `CallSettingsSheet` (the voice, how fast it
/// speaks, the background). A living background moves softly and slowly behind everything, stands still under Reduce
/// Motion and is paused while the app is not on the screen; every background but Plain is dark, and the screen takes the
/// dark colours over it, so that the words and the state ring keep their contrast.
struct CallScreen: View {
    let talk: TalkSession
    let peer: CallPeer
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.scenePhase) private var scenePhase: ScenePhase
    @State private var settingsOpen: Bool = false
    @Environment(\.colorScheme) private var system: ColorScheme

    private var mood: TalkCallMood { talkCallMood(live: talk.phase == .live, state: talk.state) }
    private var background: TalkBackground { talk.settings.choices.background }
    /// The words' inks: Plain's are the theme's; over a living or a black background they are the call's own, light inks
    /// whose contrast over the brightest spot of each background a test holds (`CallInk`), whatever the theme.
    private var text: Color { background.isDark ? Color(hex: CallInk.text) : Tone.text }
    private var secondary: Color { background.isDark ? Color(hex: CallInk.secondary) : Tone.secondary }
    private var tertiary: Color { background.isDark ? Color(hex: CallInk.tertiary) : Tone.tertiary }

    var body: some View {
        // The sheet hangs on the outside, so that it keeps the system's colours when the call's are dark.
        ZStack {
            call
                .environment(\.colorScheme, background.isDark ? .dark : system)
        }
        .sheet(isPresented: $settingsOpen) {
            CallSettingsSheet(talk: talk)
        }
        // Show Dot's capture view (item 2844), over the call; the camera stops whenever the app leaves the screen. Only a
        // dismissal while the camera still runs stops it: the cover going away after the shutter must not cancel the upload.
        .fullScreenCover(
            isPresented: Binding(get: { talk.showDot.isCapturing }, set: { if !$0, talk.showDot.isCapturing { talk.showDot.stop(.closed) } })
        ) {
            ShowDotView(showDot: talk.showDot)
        }
        .onChange(of: scenePhase) { _, phase in
            if phase != .active { talk.showDot.stop(.leftScreen) }
        }
    }

    private var call: some View {
        VStack(spacing: Space.xl) {
            head
                .padding(.top, Space.xxl)
            Spacer(minLength: Space.m)
            CallStage(talk: talk, peer: peer, mood: mood, moving: !reduceMotion && scenePhase == .active, dark: background.isDark)
                .frame(width: 260, height: 260)
                .contentShape(Circle())
                .onTapGesture { talk.interrupt() }
                .accessibilityElement()
                .accessibilityAddTraits(.isButton)
                .accessibilityLabel(interruptWords)
                .accessibilityAction { talk.interrupt() }
                .accessibilityIdentifier("call.interrupt")
                .accessibilityHidden(!interruptible)
            Spacer(minLength: Space.m)
            captions
            controls
                .padding(.bottom, Space.xl)
        }
        .padding(.horizontal, Space.gutter)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background {
            CallBackdrop(background: background, moving: !reduceMotion && scenePhase == .active)
                .ignoresSafeArea()
        }
        .overlay(alignment: .topTrailing) { gear }
        .sensoryFeedback(.impact(weight: .medium), trigger: talk.phase == .live)
        // A call is held without touching the screen, and a locked phone would end it.
        .onAppear { UIApplication.shared.isIdleTimerDisabled = true }
        .onDisappear { UIApplication.shared.isIdleTimerDisabled = false }
        .accessibilityElement(children: .contain)
        .accessibilityAddTraits(.isModal)
        .accessibilityLabel(String(localized: "Call with \(peer.name)", comment: "VoiceOver: the call screen of a spoken conversation; the argument is the bot's name"))
        .accessibilityIdentifier("call.screen")
    }

    private var gear: some View {
        Button { settingsOpen = true } label: {
            AppGlyph(name: "gearshape", size: 22, font: .system(.title3, weight: .semibold))
                .foregroundStyle(Tone.text)
                .frame(width: 44, height: 44)
                .interactiveGlass(in: Circle())
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .padding(.top, Space.xs)
        .padding(.trailing, Space.m)
        .accessibilityLabel(String(localized: "Voice settings", comment: "Call settings: the title of the sheet the call screen's gear opens, and the gear's VoiceOver label"))
        .accessibilityIdentifier("call.settings")
    }

    private var head: some View {
        VStack(spacing: Space.xxs) {
            Text(peer.name).dotRole(.profileName).foregroundStyle(text).lineLimit(1)
                .accessibilityAddTraits(.isHeader)
            Text(moodWords).textRole(.body).foregroundStyle(secondary)
                .contentTransition(.opacity)
                .animation(motionAnimation(.message, reduceMotion: reduceMotion), value: mood)
                .accessibilityIdentifier("call.state")
            if let since = talk.liveSince {
                Text(since, style: .timer).textRole(.label).tabularNumbers().foregroundStyle(tertiary)
                    .accessibilityIdentifier("call.clock")
            }
        }
        .multilineTextAlignment(.center)
    }

    private var moodWords: String {
        switch mood {
        case .connecting: String(localized: "Connecting…", comment: "Settings: the link to the Mac is being opened")
        case .listening: String(localized: "Listening", comment: "Talk: the voice listens")
        case .thinking: String(localized: "Thinking", comment: "Capsule: the run's model is thinking")
        case .speaking: String(localized: "Speaking", comment: "Talk: the voice speaks")
        }
    }

    /// This iPhone's own voice is cut short by a tap on the face: it does not hear while it speaks (item 3952).
    private var interruptible: Bool { talk.isPhoneCall && mood == .speaking }
    private var interruptWords: String { String(localized: "Tap to interrupt", comment: "Call without a voice service: a tap on the face stops the voice and listens") }

    private var captions: some View {
        VStack(spacing: Space.xs) {
            if !talk.heard.isEmpty {
                Text(talk.heard).textRole(.body).foregroundStyle(secondary).lineLimit(2).truncationMode(.head)
                    .accessibilityIdentifier("call.heard")
            }
            if !talk.said.isEmpty {
                Text(talk.said).textRole(.headline).foregroundStyle(text).lineLimit(4).truncationMode(.head)
                    .accessibilityIdentifier("call.said")
            }
            if interruptible {
                Text(interruptWords).textRole(.label).foregroundStyle(tertiary).accessibilityHidden(true)
            }
            if let line = showLine {
                Text(line).textRole(.label).foregroundStyle(secondary).lineLimit(3)
                    .accessibilityIdentifier("call.showdot.line")
            }
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: 440, minHeight: 96, alignment: .bottom)
        .animation(motionAnimation(.message, reduceMotion: reduceMotion), value: talk.heard)
        .animation(motionAnimation(.message, reduceMotion: reduceMotion), value: talk.said)
    }

    /// What Show Dot says under the words: the photo on its way to the Mac, or why nothing was shown.
    private var showLine: String? {
        if talk.showDot.phase == .sending {
            return String(localized: "Sending the photo to your Mac…", comment: "Call screen: the photo for Show Dot is being sent to the Mac")
        }
        return talk.showDot.notice
    }

    private var controls: some View {
        GlassEffectContainer(spacing: Space.xxl + Space.m) { controlButtons }
    }

    private var controlButtons: some View {
        HStack(spacing: Space.xxl + Space.m) {
            CallButton(
                systemImage: talk.muted ? "mic.slash.fill" : "mic.fill",
                title: String(localized: "Mute", comment: "Call screen: the label under the button that mutes the microphone"),
                label: talk.muted
                    ? String(localized: "Turn the microphone on", comment: "VoiceOver: the call screen's Mute while the microphone is muted")
                    : String(localized: "Mute the microphone", comment: "VoiceOver: the call screen's Mute button"),
                fill: talk.muted ? Tone.text : nil, ink: talk.muted ? Tone.ground : Tone.text, caption: secondary
            ) { talk.setMuted(!talk.muted) }
            .accessibilityAddTraits(talk.muted ? .isSelected : [])
            .accessibilityIdentifier("call.mute")
            CallButton(
                systemImage: "camera.fill",
                title: String(localized: "Show Dot", comment: "Call screen: the label under the camera button that shows Dot a photo"),
                label: String(localized: "Show Dot a photo with the camera", comment: "VoiceOver: the call screen's camera button, which takes one photo and sends it to your Mac for the chat's run"),
                fill: nil, ink: Tone.text, caption: secondary
            ) { talk.showDot.tap() }
            .disabled(talk.phase != .live || talk.showDot.phase != .closed)
            .accessibilityIdentifier("call.showdot")
            CallButton(
                systemImage: "phone.down.fill",
                title: String(localized: "End", comment: "Talk: the button that ends the spoken conversation"),
                label: String(localized: "End the call", comment: "VoiceOver: the call screen's button that ends the spoken conversation"),
                fill: Tone.failure, ink: Tone.paper, caption: secondary
            ) { talk.stop() }
            .accessibilityIdentifier("call.end")
        }
        .sensoryFeedback(.selection, trigger: talk.muted)
    }
}

/// A round button of the call screen with its word under it, as the phone's own call screen has.
private struct CallButton: View {
    let systemImage: String
    let title: String
    let label: String
    let fill: Color?
    @Environment(\.isEnabled) private var isEnabled: Bool
    let ink: Color
    let caption: Color
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            VStack(spacing: Space.xs) {
                AppGlyph(name: systemImage, size: 26, font: .system(.title2, weight: .semibold))
                    .foregroundStyle(isEnabled ? ink : Tone.tertiary)
                    .contentTransition(.opacity)
                    .frame(width: 72, height: 72)
                    .background { if let fill { Circle().fill(fill) } }
                    .interactiveGlass(in: Circle())
                Text(title).textRole(.label).foregroundStyle(caption)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }
}

/// The face in its rings, drawn each frame while it moves: the ring nearest the face follows the sound's level, eased as
/// a meter is; two rings breathe out from it while Dot listens or the call connects (slower); an arc runs round it
/// while Dot thinks.
private struct CallStage: View {
    let talk: TalkSession
    let peer: CallPeer
    let mood: TalkCallMood
    let moving: Bool
    /// Over a dark background the rings are drawn in the call's light ink, stronger, so that they keep their contrast there
    /// (3 to 1 at least over the brightest spot of every background: `TalkSettingsTests`).
    var dark: Bool = false
    @State private var meter: CallMeter = CallMeter()
    /// Dot's mascot session for the call (item 3067); a team's faces stand as before.
    @State private var mascot: MascotSession = MascotSession()
    @AppStorage(PrefKey.showMascot) private var showsMascot: Bool = true

    var body: some View {
        let own: Color = peer.team.isEmpty ? botLook(id: peer.botId, look: peer.look).1.color : Tone.secondary
        let tint: Color = dark ? Color(hex: CallInk.text) : own
        let strength: Double = dark ? 1.6 : 1
        TimelineView(.animation(paused: !moving)) { context in
            let time: Double = context.date.timeIntervalSinceReferenceDate
            let level: Double = moving ? meter.next(talk.ringLevel()) : 0
            ZStack {
                if mood == .listening || mood == .connecting {
                    let period: Double = mood == .connecting ? 2.4 : 1.8
                    ForEach(0..<2, id: \.self) { index in
                        let phase: Double = moving ? ((time / period) + Double(index) / 2).truncatingRemainder(dividingBy: 1) : 0.5
                        Circle()
                            .stroke(tint.opacity(min(1, 0.35 * strength) * (1 - phase)), lineWidth: 2)
                            .scaleEffect(0.62 + 0.38 * phase)
                    }
                }
                Circle()
                    .fill(tint.opacity(0.14 * strength + 0.22 * level))
                    .scaleEffect(0.6 + 0.22 * level)
                if mood == .thinking {
                    Circle()
                        .trim(from: 0, to: 0.22)
                        .stroke(tint.opacity(min(1, 0.7 * strength)), style: StrokeStyle(lineWidth: 3, lineCap: .round))
                        .scaleEffect(0.66)
                        .rotationEffect(.degrees(moving ? (time * 220).truncatingRemainder(dividingBy: 360) : 0))
                }
                face(alive: mood == .speaking)
            }
        }
        .accessibilityHidden(true)
    }

    @ViewBuilder private func face(alive: Bool) -> some View {
        if peer.team.isEmpty && peer.botId == dotAgentId && showsMascot {
            // The mascot is the stage face for Dot (item 3067): voice_live only while Talk is live and the
            // microphone is really open, thinking while the voice thinks, idle otherwise. An owner who only types
            // never sees the microphone as active: no Talk, no voice_live.
            DotMascot(
                session: mascot,
                feed: MascotFeed(
                    voiceActive: talk.phase == .live && !talk.muted,
                    work: mood == .thinking ? .thinking : nil),
                size: 132)
        } else if peer.team.isEmpty {
            LivingBotFace(id: peer.botId, look: peer.look, size: 132, alive: alive)
        } else {
            TeamFaces(members: peer.team, size: 96, most: 3)
        }
    }
}

/// The ring's shown level between frames: a reference, so a frame's easing does not draw the view again.
@MainActor
private final class CallMeter {
    private var shown: Double = 0

    func next(_ heard: Double) -> Double {
        shown = talkEasedLevel(shown: shown, heard: heard)
        return shown
    }
}
