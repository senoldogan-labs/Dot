import Foundation

// The phone's trackpad for the Mac: from the fingers on it to what a Mac's trackpad would do. One finger moves the
// pointer, a tap clicks, two fingers scroll, a tap with two is a right click; a finger held still, or one that comes back
// at once after a tap, drags. Pure: the view hands over touches and the time.

public struct PadPoint: Sendable, Equatable {
    public let x: Double
    public let y: Double

    public init(x: Double, y: Double) {
        self.x = x
        self.y = y
    }
}

public enum PadAction: Sendable, Equatable {
    case move(dx: Double, dy: Double, seconds: Double)
    case click(count: Int)
    case rightClick
    /// The finger was held still: moving now drags, lifting is a right click.
    case armed
    case dragBegan
    case dragEnded
    case scroll(dx: Double, dy: Double)
    /// The fingers left a scroll at this speed, points a second.
    case scrollEnded(vx: Double, vy: Double)
}

public struct TrackpadTouch: Sendable, Equatable {
    /// How long a finger rests before it drags, and how far it may shake and still be at rest.
    public static let holdSeconds: Double = 0.32
    static let restPoints: Double = 4
    static let nextTapSeconds: Double = 0.32
    static let twoFingerTapSeconds: Double = 0.35

    enum Phase: Sendable, Equatable {
        case idle
        /// Down, and nothing said yet.
        case resting
        case moving
        case armed
        case dragging
        case scrolling
        /// What was to be done is done; the fingers still down say nothing more.
        case spent
    }

    fileprivate struct Speed: Sendable, Equatable {
        var vx: Double = 0
        var vy: Double = 0
        var at: Double = 0
    }

    private(set) var phase: Phase = .idle
    private var fingers: [Int: PadPoint] = [:]
    private var most: Int = 0
    private var beganAt: Double = 0
    private var movedAt: Double = 0
    /// How far the fingers went since they came down, not said yet.
    private var untold: PadPoint = PadPoint(x: 0, y: 0)
    private var speed: Speed = Speed()
    private var lastTap: (at: Double, count: Int)?
    private var followsTap: Bool = false

    public init() {}

    public static func == (left: TrackpadTouch, right: TrackpadTouch) -> Bool {
        left.phase == right.phase && left.fingers == right.fingers && left.beganAt == right.beganAt
    }

    /// Whether a finger rests on it now, so that `held` is to be asked `holdSeconds` after it came.
    public var rests: Bool { phase == .resting && most == 1 }

    public func began(_ finger: Int, at point: PadPoint, time: Double) -> TrackpadTouch {
        var next: TrackpadTouch = self
        next.fingers[finger] = point
        if fingers.isEmpty {
            next.phase = .resting
            next.most = 1
            next.beganAt = time
            next.movedAt = time
            next.untold = PadPoint(x: 0, y: 0)
            next.speed = Speed()
            next.followsTap = lastTap.map { time - $0.at < Self.nextTapSeconds } ?? false
        } else {
            next.most = max(most, next.fingers.count)
            // A second finger turns a move into a scroll, never a drag that is on.
            if phase == .resting || phase == .moving || phase == .armed {
                next.phase = .resting
                next.untold = PadPoint(x: 0, y: 0)
                if phase == .moving { next.beganAt = -.infinity }  // the hand was moving: no tap comes of it
            }
        }
        return next
    }

    /// The fingers are at `points` now (those that moved).
    public func moved(_ points: [Int: PadPoint], time: Double) -> (touch: TrackpadTouch, actions: [PadAction]) {
        var next: TrackpadTouch = self
        var (dx, dy): (Double, Double) = (0, 0)
        for (finger, point) in points {
            guard let before: PadPoint = fingers[finger] else { continue }
            dx += point.x - before.x
            dy += point.y - before.y
            next.fingers[finger] = point
        }
        guard !fingers.isEmpty else { return (next, []) }
        // Fingers side by side are one hand: their middle moves.
        (dx, dy) = (dx / Double(fingers.count), dy / Double(fingers.count))
        let seconds: Double = max(time - movedAt, 0.001)
        next.movedAt = time
        next.speed = speed.after(dx: dx, dy: dy, seconds: seconds, at: time)
        switch phase {
        case .idle, .spent:
            return (next, [])
        case .resting, .armed:
            let untold: PadPoint = PadPoint(x: untold.x + dx, y: untold.y + dy)
            next.untold = untold
            guard hypot(untold.x, untold.y) > Self.restPoints else { return (next, []) }
            next.untold = PadPoint(x: 0, y: 0)
            if most > 1 {
                next.phase = .scrolling
                return (next, [.scroll(dx: untold.x, dy: untold.y)])
            }
            let move: PadAction = .move(dx: untold.x, dy: untold.y, seconds: max(time - beganAt, seconds))
            next.phase = phase == .armed || followsTap ? .dragging : .moving
            return (next, next.phase == .dragging ? [.dragBegan, move] : [move])
        case .moving, .dragging:
            return (next, [.move(dx: dx, dy: dy, seconds: seconds)])
        case .scrolling:
            return (next, [.scroll(dx: dx, dy: dy)])
        }
    }

    /// The hold time is over: a finger still at rest is ready to drag.
    public func held() -> (touch: TrackpadTouch, actions: [PadAction]) {
        guard rests else { return (self, []) }
        var next: TrackpadTouch = self
        next.phase = .armed
        return (next, [.armed])
    }

    public func ended(_ finger: Int, time: Double) -> (touch: TrackpadTouch, actions: [PadAction]) {
        guard fingers[finger] != nil else { return (self, []) }
        var next: TrackpadTouch = self
        next.fingers[finger] = nil
        let isLast: Bool = next.fingers.isEmpty
        if phase == .scrolling {
            // The first finger that leaves ends the scroll; the other says nothing more.
            next.phase = isLast ? .idle : .spent
            let left: Speed = time - speed.at < 0.06 ? speed : Speed()
            return (next, [.scrollEnded(vx: left.vx, vy: left.vy)])
        }
        guard isLast else { return (next, []) }
        next.phase = .idle
        switch phase {
        case .dragging:
            return (next, [.dragEnded])
        case .armed:
            return (next, [.rightClick])
        case .resting where most == 1:
            let count: Int = followsTap ? min((lastTap?.count ?? 0) + 1, 3) : 1
            next.lastTap = (time, count)
            return (next, [.click(count: count)])
        case .resting where time - beganAt < Self.twoFingerTapSeconds:
            return (next, [.rightClick])
        default:
            return (next, [])
        }
    }

    /// The system took the fingers away: what was held is let go, and nothing is clicked.
    public func cancelled() -> (touch: TrackpadTouch, actions: [PadAction]) {
        (TrackpadTouch(), phase == .dragging ? [.dragEnded] : [])
    }
}

extension TrackpadTouch.Speed {
    /// The speed with one more movement in it, the last few hundredths of a second counting most.
    fileprivate func after(dx: Double, dy: Double, seconds: Double, at time: Double) -> TrackpadTouch.Speed {
        let weight: Double = min(1, seconds / 0.04)
        return TrackpadTouch.Speed(vx: vx + (dx / seconds - vx) * weight, vy: vy + (dy / seconds - vy) * weight, at: time)
    }
}
