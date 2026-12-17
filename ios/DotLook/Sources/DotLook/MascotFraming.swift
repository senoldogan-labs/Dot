import CoreGraphics

/// Where the mascot draws its clip frame, relative to the mascot's own square.
///
/// The clips and the still are transparent 720 px squares with the character resting low in the middle and room
/// around it for jumps, rings and sparkles. The mascot keeps its layout square (`size`) and draws the clip frame
/// larger than it, shifted so the resting character fills the share of the square it asks for; everything outside
/// the square draws over the surroundings instead of being cut, so a jump is never clipped.
struct MascotClipFrame: Equatable, Sendable {
    /// The side of the square the clip and still are drawn in, in points.
    let side: CGFloat
    /// How far that square's center sits from the mascot square's center, in points.
    let offset: CGSize
}

/// The geometry of the clip frame.
enum MascotFraming {
    /// The side of every clip and of the still, in pixels.
    static let clipSide: CGFloat = 720

    /// The resting character's bounds in the clip frame (the first and last frame of every clip).
    static let restingCharacter = CGRect(x: 224, y: 259, width: 271, height: 298)

    /// The resting character's height as a share of the mascot square.
    static let characterShare: CGFloat = 0.8

    /// The clip frame that shows the resting character `characterShare` of the square tall, centered in it.
    ///
    /// `safeInset` keeps the top of the square clear of the resting character, for the Mac window buttons: the
    /// character is `characterShare` of what is left under the inset and centered there. A jump's overdraw may
    /// still cross the inset; only the resting character is kept below it.
    static func clipFrame(size: CGFloat, safeInset: CGFloat) -> MascotClipFrame {
        let usable = max(0, size - safeInset)
        let side = usable * characterShare * clipSide / restingCharacter.height
        let scale = side / clipSide
        let center = clipSide / 2
        return MascotClipFrame(
            side: side,
            offset: CGSize(
                width: (center - restingCharacter.midX) * scale,
                // Centered under the inset, not in the whole square: half the inset lower.
                height: (center - restingCharacter.midY) * scale + safeInset / 2
            )
        )
    }
}
