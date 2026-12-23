import Foundation
import Observation

// The call screen's own settings (item 2767; the web's `talksettings.js`): the voice that speaks, how fast it speaks and
// the screen's background. The same eight Gemini Live voices (four female, four male), the same four speeds and the
// same seven backgrounds as the web, in the daemon's names (`talk_choice.py`), kept per viewer in `UserDefaults`.
//
// The voice and the speed reach the daemon in one value of the Talk socket's address, `Kore:fast` (`socketVoice`): the
// voice's name, a colon, the speed's name. The speed is told to the voice model in the session's instruction on the
// daemon: no audio is played faster and no pitch is changed.

/// One of Gemini Live's prebuilt voices, with the gender Google's voice list gives it; the raw value is its name.
enum TalkVoice: String, CaseIterable, Identifiable, Sendable {
    case kore = "Kore"
    case aoede = "Aoede"
    case leda = "Leda"
    case zephyr = "Zephyr"
    case charon = "Charon"
    case fenrir = "Fenrir"
    case puck = "Puck"
    case orus = "Orus"

    var id: String { rawValue }

    var isFemale: Bool {
        switch self {
        case .kore, .aoede, .leda, .zephyr: true
        case .charon, .fenrir, .puck, .orus: false
        }
    }
}

/// How fast the voice speaks, slowest first; the raw value is the daemon's name for it.
enum TalkPace: String, CaseIterable, Identifiable, Sendable {
    case slow
    case normal
    case fast
    case veryFast = "veryfast"

    var id: String { rawValue }
}

/// The call screen's backgrounds, in the order the grid shows them; the raw value is the name kept and shared with the web.
enum TalkBackground: String, CaseIterable, Identifiable, Sendable {
    case plain
    case aurora
    case polarNight
    case midnightSun
    case nebula
    case sea
    case dark

    var id: String { rawValue }

    /// Whether it moves (softly, slowly); Plain and Dark are still.
    var isLiving: Bool { look != nil }

    /// Whether the screen takes the dark colours over it: every background but the theme's plain surface is dark.
    var isDark: Bool { self != .plain }
}

/// What is chosen: who hears and speaks, the voice, its speed and the background.
struct TalkChoices: Equatable, Sendable {
    /// This iPhone's own voice until the owner picks another (item 3952): it needs no key and costs nothing.
    var service: TalkService = .phone
    var voice: TalkVoice = .kore
    var pace: TalkPace = .normal
    var background: TalkBackground = .plain

    /// The value the Talk socket's address carries: `Kore:fast`.
    var socketVoice: String { "\(voice.rawValue):\(pace.rawValue)" }
}

/// The choices kept for this viewer (UserDefaults) and handed to the call screen; a value that is not listed (another
/// version's, or one edited by hand) is the default, field by field.
@MainActor
@Observable
final class TalkSettings {
    static let serviceKey: String = "talk.service"
    static let voiceKey: String = "talk.voice"
    static let paceKey: String = "talk.pace"
    static let backgroundKey: String = "talk.background"

    private(set) var choices: TalkChoices
    @ObservationIgnored private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        choices = Self.kept(in: defaults)
    }

    /// The choices `defaults` holds.
    static func kept(in defaults: UserDefaults) -> TalkChoices {
        TalkChoices(
            service: defaults.string(forKey: serviceKey).flatMap(TalkService.init(rawValue:)) ?? .phone,
            voice: defaults.string(forKey: voiceKey).flatMap(TalkVoice.init(rawValue:)) ?? .kore,
            pace: defaults.string(forKey: paceKey).flatMap(TalkPace.init(rawValue:)) ?? .normal,
            background: defaults.string(forKey: backgroundKey).flatMap(TalkBackground.init(rawValue:)) ?? .plain)
    }

    /// The choices as they are kept now: Settings › Voice picks the service too, while a chat stands open.
    func reread() { choices = Self.kept(in: defaults) }

    func choose(service: TalkService) {
        choices.service = service
        defaults.set(service.rawValue, forKey: Self.serviceKey)
    }

    func choose(voice: TalkVoice) {
        choices.voice = voice
        defaults.set(voice.rawValue, forKey: Self.voiceKey)
    }

    func choose(pace: TalkPace) {
        choices.pace = pace
        defaults.set(pace.rawValue, forKey: Self.paceKey)
    }

    func choose(background: TalkBackground) {
        choices.background = background
        defaults.set(background.rawValue, forKey: Self.backgroundKey)
    }
}

// MARK: The living backgrounds' colours

/// The words' inks over a living or a black background, as hex: light, whatever the theme (a theme's dark secondary ink
/// can be a mid grey, which the brightest spot of Midnight sun takes down to 3.3 to 1). Each keeps 4.5 to 1 over the
/// brightest spot of every background (`TalkSettingsTests`).
enum CallInk {
    static let text: UInt32 = 0xF5F5F5
    static let secondary: UInt32 = 0xD4D4D8
    static let tertiary: UInt32 = 0xCFCFD4
}

/// A soft light over a background: a radial glow (a moon, a sun low on the horizon, light from the surface of the sea)
/// at `x`, `y` (0 to 1 of the screen), `radius` (of its longer side) and `alpha`, drifting `drift` of the width.
struct BackdropGlow: Sendable {
    let hex: UInt32
    let alpha: Double
    let x: Double
    let y: Double
    let radius: Double
    let drift: Double
    let rate: Double
    let phase: Double
}

/// A living background (the web's layered gradients): a base, nine colours of a three by three mesh that drift slowly,
/// glows, and what is drawn over them. Every colour is here, as numbers, so that a test holds the text and the state ring
/// to their contrast over the brightest spot of each (`TalkSettingsTests`).
struct BackdropLook: Sendable {
    let base: UInt32
    /// Row by row, from the top left.
    let mesh: [UInt32]
    let glows: [BackdropGlow]
    var stars: Bool = false
    var snow: Bool = false
    var curtains: Bool = false
    var patches: Bool = false

    /// The brightest a spot of it can be: its brightest mesh colour with every glow over it. Stars, snow, curtains and
    /// patches are points or faint (at most a tenth of their colour over the mesh) and are left out.
    var brightest: RGB {
        let lightest: UInt32 = mesh.max { Contrast.luminance(RGB(hex: $0)) < Contrast.luminance(RGB(hex: $1)) } ?? base
        return glows.reduce(RGB(hex: lightest)) { under, glow in RGB(hex: glow.hex).over(under, alpha: glow.alpha) }
    }

    /// The mesh's nine points at `time` (seconds): the corners stay, each edge point slides along its edge, the middle
    /// wanders, all at a few hundredths of a turn a second, so that nothing moves faster than a slow tide.
    func points(at time: Double) -> [SIMD2<Float>] {
        func wobble(_ phase: Double, _ amplitude: Double, _ rate: Double) -> Float { Float(sin(time * rate + phase) * amplitude) }
        return [
            SIMD2<Float>(0, 0), SIMD2<Float>(0.5 + wobble(0, 0.07, 0.061), 0), SIMD2<Float>(1, 0),
            SIMD2<Float>(0, 0.5 + wobble(1.3, 0.08, 0.047)), SIMD2<Float>(0.5 + wobble(2.1, 0.13, 0.055), 0.5 + wobble(3.4, 0.13, 0.043)),
            SIMD2<Float>(1, 0.5 + wobble(4.2, 0.08, 0.052)),
            SIMD2<Float>(0, 1), SIMD2<Float>(0.5 + wobble(5.5, 0.07, 0.058), 1), SIMD2<Float>(1, 1),
        ]
    }
}

extension TalkBackground {
    /// The living background's colours; `nil` for Plain (the theme's surface) and Dark (pure black).
    var look: BackdropLook? {
        switch self {
        case .plain, .dark: nil
        case .aurora:
            // Revontulet: green and teal bands drifting over a night sky, violet on the right, faint stars.
            BackdropLook(
                base: 0x050B1C,
                mesh: [0x050B1C, 0x0A1030, 0x120F32, 0x08323A, 0x0F4C4A, 0x1B2F5E, 0x050B1C, 0x06182A, 0x070E22],
                glows: [], stars: true, curtains: true)
        case .polarNight:
            // Deep blue, a moon's glow that drifts and breathes, snow-light falling slowly.
            BackdropLook(
                base: 0x040B20,
                mesh: [0x040B20, 0x08163A, 0x0B1D4A, 0x040B20, 0x0A1A40, 0x0F2552, 0x040B20, 0x0A1838, 0x0C1F46],
                glows: [BackdropGlow(hex: 0x9DB8FF, alpha: 0.22, x: 0.72, y: 0.2, radius: 0.42, drift: 0.05, rate: 0.05, phase: 0.4)],
                snow: true)
        case .midnightSun:
            // A warm gold and pink sky that shifts slowly, the sun low on the horizon.
            BackdropLook(
                base: 0x25143E,
                mesh: [0x1D1744, 0x251544, 0x2A1748, 0x4A2550, 0x522852, 0x4E2650, 0x5C3046, 0x6A3745, 0x5A3340],
                glows: [
                    BackdropGlow(hex: 0xFFB347, alpha: 0.10, x: 0.5, y: 1.04, radius: 0.62, drift: 0.16, rate: 0.045, phase: 0),
                    BackdropGlow(hex: 0xFF7A9A, alpha: 0.06, x: 0.5, y: 1.0, radius: 0.8, drift: 0.12, rate: 0.038, phase: 1.1),
                ])
        case .nebula:
            // Slow purple and blue clouds, a few stars.
            BackdropLook(
                base: 0x080518,
                mesh: [0x1A0F3C, 0x241352, 0x0C0C30, 0x0E0A2A, 0x2A1560, 0x13265E, 0x0A0820, 0x1C0F44, 0x0F1A4A],
                glows: [], stars: true)
        case .sea:
            // Dark ocean blues, a shaft of light from the surface, light that wanders under water.
            BackdropLook(
                base: 0x031624,
                mesh: [0x06304F, 0x0A4468, 0x07365A, 0x052640, 0x0A3D5E, 0x062B48, 0x031A2C, 0x04223A, 0x031A2C],
                glows: [BackdropGlow(hex: 0x38BDF8, alpha: 0.10, x: 0.5, y: -0.04, radius: 0.6, drift: 0.04, rate: 0.06, phase: 2)],
                patches: true)
        }
    }
}
