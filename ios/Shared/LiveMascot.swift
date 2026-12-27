import SwiftUI
import UIKit

/// What Dot is seen doing on the Live Activity (item 4343). The raw value names its pictures in `Mascot.xcassets`, which
/// `Next/scripts/island_frames.swift` cuts from the mascot's clips.
enum LiveAct: String, CaseIterable {
    case think, search, write, mac, make, wait, done

    /// The act of a card's lead task, by the kind the Mac names (`LiveKind` in notify/live_now.py).
    init(_ card: LiveCard) {
        switch card.mood {
        case .waiting: self = .wait
        case .done: self = .done
        case .starting, .failed: self = .think
        case .working:
            switch card.lead?.kind {
            case "browsing", "searching", "reading", "mail", "calendar", "memory": self = .search
            case "answering", "writing": self = .write
            case "command", "mac": self = .mac
            case "helpers", "app": self = .make
            default: self = .think
            }
        }
    }
}

/// Which picture stands when. A Live Activity plays no video and runs no animation of its own, but iOS lets a timer's
/// digits run on in it. In the font `DotBlink` an even digit is a full square and an odd one is empty, so a timer is a
/// square that is there each other second. Two of them, set apart by all but a frame, cut a picture out for that frame.
enum LiveFrames {
    static let perSecond: Int = 8
    /// The loop's places: the nine pictures there and back, two seconds, which is a square's own round.
    static let places: Int = 16

    static func picture(at place: Int) -> Int { min(place, places - place) }

    /// When the two timers of `place` start, in seconds after the loop's start: the first is there from the place's
    /// beginning on, the second until its end.
    static func starts(of place: Int) -> (Double, Double) {
        let begins: Double = Double(place) / Double(perSecond)
        return (begins, begins + 1 / Double(perSecond) - 1)
    }
}

/// Dot itself, on no ground, moving as the task does: it thinks, looks through a glass, writes, waves for the owner. It
/// holds still while the phone's screen is dimmed, under Reduce Motion, once the Mac has not been heard for hours, and
/// where the font is not there.
struct LiveMascot: View {
    let card: LiveCard
    let stale: Bool
    let size: CGFloat
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.isLuminanceReduced) private var dimmed: Bool

    static let font: String = "DotBlink"
    /// The largest picture of the closed Island; a larger one is drawn from the other set.
    static let small: CGFloat = 32

    private var act: LiveAct { LiveAct(card) }
    private var moves: Bool {
        !stale && !reduceMotion && !dimmed && ![.starting, .failed].contains(card.mood) && UIFont(name: Self.font, size: size) != nil
    }

    var body: some View {
        ZStack {
            if moves {
                // Ten seconds back, so that no timer still counts down to its start.
                let start: Date = Date(timeIntervalSince1970: (card.lead?.startedAt ?? 0).rounded(.down) - 10)
                ForEach(0..<LiveFrames.places, id: \.self) { place in
                    let (from, until): (Double, Double) = LiveFrames.starts(of: place)
                    picture(LiveFrames.picture(at: place)).mask { blink(start + from) }.mask { blink(start + until) }
                }
            } else {
                picture(0)
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }

    private func picture(_ frame: Int) -> some View {
        Image("\(act.rawValue)-\(size > Self.small ? "large" : "small")-\(frame)").resizable().scaledToFit().frame(width: size, height: size)
    }

    /// The last digit of a timer that began at `start`, alone: the ones before it fall outside.
    private func blink(_ start: Date) -> some View {
        Text(start, style: .timer).font(.custom(Self.font, fixedSize: size)).lineLimit(1).multilineTextAlignment(.trailing)
            .frame(width: size * 9, alignment: .trailing).frame(width: size, height: size, alignment: .trailing).clipped()
    }
}

/// The icon of what a task does now, one of Dot's own where it has one, as in the chats.
struct LiveIcon: View {
    let row: DotFleetAttributes.Row
    let size: CGFloat

    enum Glyph: Equatable {
        /// An icon of `Icons.xcassets`.
        case own(String)
        case system(String)
    }

    static func glyph(_ row: DotFleetAttributes.Row) -> Glyph {
        switch row.status {
        case "waiting": return .own("message-square-warning")
        case "done": return .own("square-check")
        case "working": break
        default: return .own("circle-alert")
        }
        return switch row.kind {
        case "thinking": .own("lightbulb")
        case "answering": .own("message-circle")
        case "browsing": .own("globe")
        case "searching": .own("search")
        case "command": .system("terminal.fill")
        case "reading": .own("file-text")
        case "writing": .own("pencil")
        case "mac": .own("monitor")
        case "mail": .system("envelope.fill")
        case "calendar": .own("calendar")
        case "memory": .system("brain.fill")
        case "helpers": .own("users")
        case "app": .own("plug")
        default: .own("zap")
        }
    }

    var body: some View {
        Group {
            switch Self.glyph(row) {
            case .own(let name): Image(name).renderingMode(.template).resizable().scaledToFit()
            case .system(let name): Image(systemName: name).resizable().scaledToFit().padding(size * 0.08)
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}
