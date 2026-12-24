import DotEngine
import SwiftUI
import UIKit

// A bot's face (PLAN §27, item 1881): the character the web draws for an agent (`character/skins.js`, items 101-102),
// still: its shape as the web's radial profile, its colour among the twelve, and two rounded eyes. An agent
// without a look wears the shape and colour of its id's hue (`hues.js`), so it has the same face on the web and here.

/// The eight shapes of the web's customiser, as radial profiles of `samples` radii (angle 0 to the right, y down).
enum BotShape: String, CaseIterable, Sendable {
    case circle, pebble, squircle, capsule, triangle, hexagon, cloud, droplet

    static let samples: Int = 64

    // Every shape is immutable, independent of the frame. Array storage is shared between faces.
    private static let profiles: [BotShape: [Double]] = Dictionary(
        uniqueKeysWithValues: BotShape.allCases.map { ($0, $0.makeRadii()) }
    )

    /// The profile's radii, the largest near 1 (the web's numbers).
    var radii: [Double] { Self.profiles[self]! } // Built from allCases above.

    private func makeRadii() -> [Double] {
        switch self {
        case .circle: return Array(repeating: 1, count: Self.samples)
        case .pebble: return normalized(angles.map { 1 + 0.075 * cos(2 * $0 + 0.5) + 0.035 * cos(3 * $0 + 2.1) }, peak: 1.02)
        case .squircle:
            return normalized(angles.map { angle in pow(pow(abs(cos(angle)), 4.2) + pow(abs(sin(angle)), 4.2), -1 / 4.2) }, peak: 1.15)
        case .capsule: return profile(of: hull(x1: -0.42, y1: 0, r1: 0.62, x2: 0.42, y2: 0, r2: 0.62))
        case .triangle: return polygonProfile(sides: 3, radius: 1.12, corner: 0.34, rotation: -90)
        case .hexagon: return polygonProfile(sides: 6, radius: 1.04, corner: 0.26, rotation: 0)
        case .cloud:
            let discs: [(Double, Double, Double)] = [(-0.44, 0.2, 0.54), (0.46, 0.2, 0.5), (0.02, 0.3, 0.6), (-0.24, -0.3, 0.48), (0.3, -0.24, 0.44)]
            return normalized(
                angles.map { angle in
                    discs.reduce(0) { best, disc in
                        let along: Double = cos(angle) * disc.0 + sin(angle) * disc.1
                        let reach: Double = along * along - (disc.0 * disc.0 + disc.1 * disc.1 - disc.2 * disc.2)
                        return reach < 0 ? best : max(best, along + reach.squareRoot())
                    }
                }, peak: 1.02)
        case .droplet: return normalized(profile(of: hull(x1: 0, y1: 0.28, r1: 0.66, x2: 0, y2: -0.96, r2: 0.05)), peak: 1.04)
        }
    }

    /// How much larger or smaller the shape is drawn at the size of a symbol (item 3698), so that each has the weight
    /// of the circle there: a capsule and a triangle fill less of their square, a squircle more. None leaves its square.
    var markScale: Double {
        let circle: Double = Double(Self.samples)
        let area: Double = radii.reduce(0) { $0 + $1 * $1 }
        let room: Double = ProfileShape.reach / (radii.max() ?? 1)
        return min(room, (circle / area).squareRoot())
    }

    /// Where the eyes sit, as a share of the face's size below its centre: lower on the shapes whose top is a point.
    var eyeDrop: Double {
        switch self {
        case .triangle: 0.1
        case .droplet: 0.12
        case .cloud: 0.04
        default: -0.02
        }
    }

    private var angles: [Double] { (0..<Self.samples).map { Double($0) / Double(Self.samples) * 2 * .pi } }

    private func normalized(_ radii: [Double], peak: Double) -> [Double] {
        guard let top = radii.max(), top > 0 else { return radii }
        return radii.map { $0 * peak / top }
    }

    /// The convex hull of two discs (`hullOfCircles`).
    private func hull(x1: Double, y1: Double, r1: Double, x2: Double, y2: Double, r2: Double) -> [CGPoint] {
        let steps: Int = 96
        let dx: Double = x2 - x1
        let dy: Double = y2 - y1
        let distance: Double = max((dx * dx + dy * dy).squareRoot(), 1e-6)
        let base: Double = atan2(dy, dx)
        let spread: Double = acos(max(-1, min(1, (r1 - r2) / distance)))
        var points: [CGPoint] = []
        for index in 0...(steps / 2) {
            let angle: Double = base + spread + (2 * .pi - 2 * spread) * Double(index) / Double(steps / 2)
            points.append(CGPoint(x: x1 + cos(angle) * r1, y: y1 + sin(angle) * r1))
        }
        for index in 0...(steps / 2) {
            let angle: Double = base - spread + 2 * spread * Double(index) / Double(steps / 2)
            points.append(CGPoint(x: x2 + cos(angle) * r2, y: y2 + sin(angle) * r2))
        }
        return points
    }

    /// A regular polygon with round corners, as radii (`regularPolygonProfile`).
    private func polygonProfile(sides: Int, radius: Double, corner: Double, rotation: Double) -> [Double] {
        let turn: Double = rotation * .pi / 180
        let vertices: [CGPoint] = (0..<sides).map { index in
            let angle: Double = turn + Double(index) / Double(sides) * 2 * .pi
            return CGPoint(x: cos(angle) * (radius - corner), y: sin(angle) * (radius - corner))
        }
        var outline: [CGPoint] = []
        func normal(_ from: CGPoint, _ to: CGPoint) -> Double {
            let dx: Double = to.x - from.x
            let dy: Double = to.y - from.y
            let length: Double = max((dx * dx + dy * dy).squareRoot(), 1)
            return atan2(-dx / length, dy / length)
        }
        for index in 0..<sides {
            let previous: CGPoint = vertices[(index - 1 + sides) % sides]
            let current: CGPoint = vertices[index]
            let next: CGPoint = vertices[(index + 1) % sides]
            let start: Double = normal(previous, current)
            var delta: Double = normal(current, next) - start
            while delta > .pi { delta -= 2 * .pi }
            while delta < -.pi { delta += 2 * .pi }
            for step in 0...10 {
                let angle: Double = start + delta * Double(step) / 10
                outline.append(CGPoint(x: current.x + cos(angle) * corner, y: current.y + sin(angle) * corner))
            }
        }
        return profile(of: outline)
    }

    /// Any closed polygon as radii seen from the centre (`profileFromPolygon`).
    private func profile(of polygon: [CGPoint]) -> [Double] {
        angles.map { angle in
            let dx: Double = cos(angle)
            let dy: Double = sin(angle)
            var best: Double = 0
            for index in polygon.indices {
                let a: CGPoint = polygon[index]
                let b: CGPoint = polygon[(index + 1) % polygon.count]
                let ex: Double = b.x - a.x
                let ey: Double = b.y - a.y
                let den: Double = dx * ey - dy * ex
                if abs(den) < 1e-9 { continue }
                let t: Double = (a.x * ey - a.y * ex) / den
                let u: Double = (a.x * dy - a.y * dx) / den
                if t > best, u >= 0, u <= 1 { best = t }
            }
            return best
        }
    }
}

/// A radial profile drawn as a smooth closed path in its rect (radius 1 fills half the rect's shorter side, less a
/// margin so the largest radius stays inside).
struct ProfileShape: Shape {
    /// The largest radius that stays inside the rect.
    static let reach: Double = 1.15
    let radii: [Double]

    func path(in rect: CGRect) -> Path {
        let scale: Double = min(rect.width, rect.height) / 2 / Self.reach
        let centre: CGPoint = CGPoint(x: rect.midX, y: rect.midY)
        let points: [CGPoint] = radii.enumerated().map { index, radius in
            let angle: Double = Double(index) / Double(radii.count) * 2 * .pi
            return CGPoint(x: centre.x + cos(angle) * radius * scale, y: centre.y + sin(angle) * radius * scale)
        }
        var path: Path = Path()
        guard let first = points.first else { return path }
        path.move(to: first)
        // Catmull-Rom through the samples, as the web's `closedPath`.
        let tension: Double = 1.0 / 6
        for index in points.indices {
            let p0: CGPoint = points[(index - 1 + points.count) % points.count]
            let p1: CGPoint = points[index]
            let p2: CGPoint = points[(index + 1) % points.count]
            let p3: CGPoint = points[(index + 2) % points.count]
            path.addCurve(
                to: p2, control1: CGPoint(x: p1.x + (p2.x - p0.x) * tension, y: p1.y + (p2.y - p0.y) * tension),
                control2: CGPoint(x: p2.x - (p3.x - p1.x) * tension, y: p2.y - (p3.y - p1.y) * tension))
        }
        path.closeSubpath()
        return path
    }
}

extension BotColour {
    var color: Color { Color(uiColor: UIColor { traits in UIColor(rgb: rgb(isDark: traits.userInterfaceStyle == .dark)) }) }

    /// The body's colour at the size of a symbol (`Palette.smallBody`).
    var smallColor: Color { Color(uiColor: .dynamic { $0.smallBody(self) }) }

    /// In light appearance the ink body itself is almost black. Let its eyes show the actual surface behind it.
    func needsCutoutEyes(in scheme: ColorScheme) -> Bool { self == .ink && scheme == .light }
}

/// The look a bot wears: its own, else its id's hue (`hues.js`: FNV-1a over the id's UTF-16 units, eight hues), Dot's
/// the ink circle of this app's mark.
func botLook(id: String, look: AgentLook?) -> (BotShape, BotColour) {
    if let look { return (BotShape(rawValue: look.shape) ?? .circle, BotColour(rawValue: look.colour) ?? .ink) }
    if id == dotAgentId { return (.circle, .ink) }
    let hue: Int = Int(hueHash(id) % 8)
    let colours: [BotColour] = [.red, .orange, .green, .teal, .blue, .violet, .pink, .brown]
    return (BotShape.allCases[hue], colours[hue])
}

/// FNV-1a over the UTF-16 code units of `id` (`hues.js` `hashId`).
func hueHash(_ id: String) -> UInt32 {
    var hash: UInt32 = 0x811c_9dc5
    for unit in id.utf16 {
        hash ^= UInt32(unit)
        hash = hash &* 0x0100_0193
    }
    return hash
}

/// A bot's face at rest, in its saved shape and colour; Dot's is `DotFace` (item 4108), whatever look the caller holds.
struct BotFace: View {
    let id: String
    let look: AgentLook?
    let size: CGFloat

    var body: some View {
        if id == dotAgentId {
            DotFace(size: size)
        } else {
            BotFaceDrawing(id: id, look: look, size: size, pose: .rest)
        }
    }
}

/// The same pair of eyes at every size. Only a glance, a blink and the shape's optical centre can move them.
struct FaceEyes {
    let width: CGFloat
    let height: CGFloat
    let spacing: CGFloat
    let offset: CGSize

    init(size: CGFloat, shape: BotShape, pose: FacePose) {
        width = size * 0.11
        height = size * 0.22 * pose.open
        spacing = size * 0.15
        offset = CGSize(width: size * pose.glance, height: size * shape.eyeDrop)
    }
}

/// A bot's face in a pose: the eyes where the pose looks, as open as it says (the whole face's bob and turn are its
/// wearer's, `LivingFace`).
struct BotFaceDrawing: View {
    let id: String
    let look: AgentLook?
    let size: CGFloat
    let pose: FacePose
    /// A mark beside symbols and words (item 3970): the small treatment below, at every size. Without it the
    /// treatment is the size's alone, as a face drawn as a picture of its own has always had it.
    var mark: Bool = false
    /// Under this size a face stands beside symbols and words, not as a picture of its own.
    static let markSize: CGFloat = 20
    @Environment(\.colorScheme) private var scheme: ColorScheme

    /// Whether the face takes the small treatment: each shape at the circle's weight (`BotShape.markScale`) and
    /// the body colour told from every surface at 3:1 (`Palette.smallBody`). A mark keeps it past `markSize`
    /// (item 3970): its size grows with the text, and crossing the threshold on the way up dropped both, so the
    /// shapes jumped and a pale body lost the small colour's guarantee at the larger text sizes.
    static func isSmall(size: CGFloat, mark: Bool) -> Bool { mark || size < markSize }

    /// The radii the face draws with: the small treatment's, or the shape's own.
    static func radii(of shape: BotShape, size: CGFloat, mark: Bool) -> [Double] {
        isSmall(size: size, mark: mark) ? shape.radii.map { $0 * shape.markScale } : shape.radii
    }

    /// The body colour the face draws with: the small treatment's, or the colour's own. The one rule beside
    /// `radii`, so shape and colour can never part over `isSmall`.
    static func bodyColour(of colour: BotColour, size: CGFloat, mark: Bool) -> Color {
        isSmall(size: size, mark: mark) ? colour.smallColor : colour.color
    }

    var body: some View {
        let (shape, colour): (BotShape, BotColour) = botLook(id: id, look: look)
        let eyes = FaceEyes(size: size, shape: shape, pose: pose)
        ZStack {
            ProfileShape(radii: Self.radii(of: shape, size: size, mark: mark))
                .fill(Self.bodyColour(of: colour, size: size, mark: mark))
            HStack(spacing: eyes.spacing) {
                Capsule().frame(width: eyes.width, height: eyes.height)
                Capsule().frame(width: eyes.width, height: eyes.height)
            }
            .foregroundStyle(.black)
            .offset(eyes.offset)
            .blendMode(colour.needsCutoutEyes(in: scheme) ? .destinationOut : .normal)
        }
        .compositingGroup()
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

/// A bot's face that lives while a chat of it works (the owner's ask of 2026-11-27, after Grok's list): a short bob,
/// a glance to one side every few seconds, a blink, and now and then a flip; still at rest (done, waiting on the owner,
/// failed). Under Reduce Motion, or with Moving faces off (item 3548), it does not move: it breathes in brightness.
/// It draws only while on screen and while the app is in front, on the faces' shared clock (`FaceClock`), thirty
/// frames a second at most.
struct LivingBotFace: View {
    let id: String
    let look: AgentLook?
    let size: CGFloat
    let alive: Bool

    var body: some View {
        if id == dotAgentId {
            DotFace(size: size)
        } else {
            LivingFace(alive: alive, seed: hueHash(id), size: size) { pose in
                BotFaceDrawing(id: id, look: look, size: size, pose: pose)
            }
        }
    }
}

/// The one clock of every living face on screen (item 2129): a chat list with ten chats at work moves ten faces on one
/// display link, not one each. It ticks only while a face that moves has joined it (on screen, at work, the app in
/// front), thirty times a second at most, ten under Reduce Motion (the faces only breathe then); with no face it stops.
/// `ticks` counts its frames, for the debug meter.
@MainActor @Observable final class FaceClock {
    static let shared: FaceClock = FaceClock()
    /// Seconds on the display's steady clock, as of the last frame.
    private(set) var time: Double = CACurrentMediaTime()
    @ObservationIgnored private(set) var ticks: Int = 0
    @ObservationIgnored private(set) var faces: Int = 0
    @ObservationIgnored private var link: CADisplayLink?

    /// A face starts moving: the clock runs while at least one does.
    func join() {
        faces += 1
        guard link == nil else { return }
        let target: FaceClockTarget = FaceClockTarget { [weak self] stamp in self?.tick(stamp) }
        let made: CADisplayLink = CADisplayLink(target: target, selector: #selector(FaceClockTarget.fire(_:)))
        let rate: Float = UIAccessibility.isReduceMotionEnabled ? 10 : 30
        made.preferredFrameRateRange = CAFrameRateRange(minimum: 10, maximum: 30, preferred: rate)
        made.add(to: .main, forMode: .common)
        link = made
    }

    /// A face stops moving (it rests, left the screen, or the app went to the background).
    func leave() {
        faces = max(0, faces - 1)
        guard faces == 0 else { return }
        link?.invalidate()
        link = nil
    }

    private func tick(_ stamp: CFTimeInterval) {
        ticks += 1
        time = stamp
    }
}

/// The display link's target: a link holds its target strongly, so the clock is not its target and can stop it. The
/// link is added to the main run loop, so it fires on the main actor.
@MainActor private final class FaceClockTarget: NSObject {
    let fired: @MainActor (CFTimeInterval) -> Void

    init(fired: @escaping @MainActor (CFTimeInterval) -> Void) {
        self.fired = fired
    }

    @objc func fire(_ link: CADisplayLink) {
        fired(link.targetTimestamp)
    }
}

/// The motion of a living face around any face drawn in a pose: the bob and the flip move the whole face, the pose
/// goes to the drawing for its eyes. It moves on the shared `FaceClock` while at work, on screen and with the app in
/// front, and draws nothing more at rest. `face.living` while it moves, for the UI tests.
struct LivingFace<Face: View>: View {
    let alive: Bool
    let seed: UInt32
    let size: CGFloat
    @ViewBuilder let face: (FacePose) -> Face
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.scenePhase) private var scenePhase: ScenePhase
    /// Settings › Chat › Moving faces (item 3548): off holds every face still, as Reduce Motion does.
    @AppStorage(PrefKey.movingFaces) private var movingFaces: Bool = true
    @State private var onScreen: Bool = false
    @State private var joined: Bool = false

    private var moving: Bool { alive && onScreen && scenePhase == .active }

    var body: some View {
        // Only a face that moves reads the clock, so only it is drawn again at each tick.
        let time: Double = moving ? FaceClock.shared.time : 0
        let still: Bool = !facesMove(movingFaces: movingFaces, reduceMotion: reduceMotion)
        let pose: FacePose = moving && !still ? livingPose(at: time, seed: seed) : .rest
        face(pose)
            .rotation3DEffect(.degrees(pose.turn), axis: (x: 0, y: 1, z: 0), perspective: 0.4)
            .offset(y: size * pose.bob)
            .opacity(moving && still ? stillPulse(at: time) : 1)
            .frame(width: size, height: size)
            .onAppear { onScreen = true }
            .onDisappear {
                onScreen = false
                keep(false)
            }
            .onChange(of: moving, initial: true) { _, now in keep(now) }
            .accessibilityHidden(true)
            .accessibilityIdentifier(alive ? "face.living" : "face.rest")
    }

    /// Joins the clock while the face moves and leaves it once it stops, once each.
    private func keep(_ moves: Bool) {
        guard moves != joined else { return }
        joined = moves
        if moves { FaceClock.shared.join() } else { FaceClock.shared.leave() }
    }
}
