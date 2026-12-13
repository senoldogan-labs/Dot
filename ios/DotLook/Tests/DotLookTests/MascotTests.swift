import AVFoundation
import Foundation
import Testing
@testable import DotLook

/// The mascot player: which clips loop, where the character lands in its square, and the shared players.
struct MascotTests {
    /// The four reactions play once and hand back; every other clip loops.
    @Test func onlyTheReactionsPlayOnce() {
        let reactions: Set<MascotClip> = [.memorySaving, .completed, .goalAchieved, .blocked]
        for clip in MascotClip.allCases {
            #expect(clip.loops == !reactions.contains(clip), "\(clip.rawValue)")
        }
    }

    /// The resting character lands centered in the mascot square at 80 % of it, and the clip frame around it is
    /// larger than the square, so jumps draw past it instead of being cut.
    @Test func theClipFrameCentersTheRestingCharacter() {
        let size: CGFloat = 80
        let frame = MascotFraming.clipFrame(size: size, safeInset: 0)
        let scale = frame.side / MascotFraming.clipSide
        let character = MascotFraming.restingCharacter
        let centerX = size / 2 + frame.offset.width + (character.midX - MascotFraming.clipSide / 2) * scale
        let centerY = size / 2 + frame.offset.height + (character.midY - MascotFraming.clipSide / 2) * scale

        #expect(abs(character.height * scale - size * MascotFraming.characterShare) < 0.001)
        #expect(abs(centerX - size / 2) < 0.001)
        #expect(abs(centerY - size / 2) < 0.001)
        #expect(frame.side > size)
    }

    /// A safe inset keeps the top of the square clear of the resting character, for the Mac window buttons: the
    /// character is 80 % of what is left under the inset and centered there.
    @Test func theSafeInsetKeepsTheTopClear() {
        let size: CGFloat = 100
        let inset: CGFloat = 20
        let frame = MascotFraming.clipFrame(size: size, safeInset: inset)
        let scale = frame.side / MascotFraming.clipSide
        let character = MascotFraming.restingCharacter
        let centerY = size / 2 + frame.offset.height + (character.midY - MascotFraming.clipSide / 2) * scale
        let height = character.height * scale

        #expect(abs(height - (size - inset) * MascotFraming.characterShare) < 0.001)
        #expect(abs(centerY - (inset + (size - inset) / 2)) < 0.001)
        #expect(centerY - height / 2 >= inset)
    }

    /// The layer asks for BGRA buffers so the clip's alpha survives, fits the whole frame and has no backdrop.
    @MainActor
    @Test func thePlayerLayerKeepsTheAlpha() {
        let layer = AVPlayerLayer()
        configureMascotPlayerLayer(layer, player: AVPlayer())
        #expect(layer.videoGravity == .resizeAspect)
        #expect(layer.isOpaque == false)
        #expect(layer.backgroundColor == nil)
        let format = layer.pixelBufferAttributes?[kCVPixelBufferPixelFormatTypeKey as String] as? NSNumber
        #expect(format?.uint32Value == kCVPixelFormatType_32BGRA)
    }

    /// Two surfaces showing one loop share its player; the last one to leave pauses it. A reaction is never
    /// shared: each surface gets its own, with the item whose end marks it finished.
    @MainActor
    @Test func loopsAreSharedAndReactionsAreNot() throws {
        let players = MascotClipPlayers()
        let first = try #require(players.acquire(.idle))
        let second = try #require(players.acquire(.idle))
        #expect(first === second)
        #expect(first.oneShotItem == nil)
        players.release(first, state: .idle)
        players.release(second, state: .idle)
        #expect(first.player.rate == 0)

        let reaction = try #require(players.acquire(.completed))
        let again = try #require(players.acquire(.completed))
        #expect(reaction !== again)
        #expect(reaction.oneShotItem != nil)
        players.release(reaction, state: .completed)
        players.release(again, state: .completed)
        #expect(reaction.player.rate == 0)
        #expect(again.player.rate == 0)
    }
}
