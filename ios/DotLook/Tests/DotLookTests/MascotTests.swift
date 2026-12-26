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

    /// Two surfaces showing one loop share its player; the last one to leave pauses it. A reaction is shared by
    /// its play, so a move mid-reaction resumes it, while a second reaction of the same state under a new play
    /// gets its own player, with the item whose end marks it finished.
    @MainActor
    @Test func loopsShareByStateAndReactionsByPlay() throws {
        let players = MascotClipPlayers()
        let first = try #require(players.acquire(.idle, playID: "idle-1"))
        let second = try #require(players.acquire(.idle, playID: "idle-2"))
        #expect(first === second)
        #expect(first.oneShotItem == nil)
        players.release(first, state: .idle, playID: "idle-1")
        players.release(second, state: .idle, playID: "idle-2")
        #expect(first.player.rate == 0)

        let reaction = try #require(players.acquire(.completed, playID: "done-1"))
        let moved = try #require(players.acquire(.completed, playID: "done-1"))
        #expect(reaction === moved)
        #expect(reaction.oneShotItem != nil)
        players.release(reaction, state: .completed, playID: "done-1")
        #expect(reaction.player.rate != 0)
        players.release(moved, state: .completed, playID: "done-1")
        #expect(reaction.player.rate == 0)

        // The mascot moves back to the same play: the kept player resumes instead of restarting.
        let resumed = try #require(players.acquire(.completed, playID: "done-1"))
        #expect(resumed === reaction)
        players.release(resumed, state: .completed, playID: "done-1")

        let next = try #require(players.acquire(.completed, playID: "done-2"))
        #expect(next !== reaction)
        players.release(next, state: .completed, playID: "done-2")
        #expect(next.player.rate == 0)
    }

    /// The header's loop rests at the end of a round, never under a second surface that shows it too (item 4305).
    @MainActor
    @Test func aLoopRestsAtItsSeamAndWithOneViewer() throws {
        #expect(MascotRound(length: 8, at: 3).untilRest == 5)
        #expect(MascotRound(length: 8, at: 7.5).untilRest == 8.5)
        #expect(MascotRound(length: .nan, at: .nan) == MascotRound(length: 8, at: 0))
        #expect(MascotRound(length: 8, at: 8.1).isAtSeam)
        #expect(!MascotRound(length: 8, at: 3).isAtSeam)

        let players = MascotClipPlayers()
        let head = try #require(players.acquire(.idle, playID: "idle-1"))
        #expect(players.hasOneViewer(head, state: .idle))
        _ = players.acquire(.idle, playID: "idle-2")
        #expect(!players.hasOneViewer(head, state: .idle))
        players.release(head, state: .idle, playID: "idle-2")
        #expect(players.hasOneViewer(head, state: .idle))
        players.release(head, state: .idle, playID: "idle-1")
    }

    /// One surface taking the same play twice counts one viewer, so it cannot leak a viewer and keep the loop
    /// playing after it goes; taking another play hands the held one back.
    @MainActor
    @Test func acquiringTwiceCountsOneViewer() throws {
        let players = MascotClipPlayers()
        var holding = MascotClipHolding()
        let acquired = holding.acquire(state: .idle, playID: "idle-1", players: players)
        let first = try #require(acquired)
        let reacquired = holding.acquire(state: .idle, playID: "idle-1", players: players)
        let again = try #require(reacquired)
        #expect(first === again)
        holding.release(players: players)
        #expect(first.player.rate == 0)
        holding.release(players: players)
        #expect(first.player.rate == 0)
        #expect(holding.clip == nil)

        _ = holding.acquire(state: .idle, playID: "idle-2", players: players)
        let switched = holding.acquire(state: .thinking, playID: "thinking-1", players: players)
        let thinking = try #require(switched)
        #expect(first.player.rate == 0)
        holding.release(players: players)
        #expect(thinking.player.rate == 0)
    }

    /// Two reactions of the same state in a row each finish once: the end is keyed by the play, not the state,
    /// and a superseded play cannot finish the play that replaced it.
    @Test func twoReactionsOfTheSameStateBothFinish() {
        var playback = MascotPlayback()
        let first = MascotPlay(state: .completed, playID: "done-1")
        let second = MascotPlay(state: .completed, playID: "done-2")

        let firstEnds = playback.finish(playID: first.playID, current: first)
        let firstEndsAgain = playback.finish(playID: first.playID, current: first)
        let secondEnds = playback.finish(playID: second.playID, current: second)
        let supersededEnds = playback.finish(playID: first.playID, current: second)
        #expect(firstEnds)
        #expect(!firstEndsAgain)
        #expect(secondEnds)
        #expect(!supersededEnds)
    }

    /// Readiness is per play: until the incoming clip's first frame is ready the outgoing clip stays on screen,
    /// and a late readiness report from the outgoing play changes nothing.
    @Test func readinessIsPerPlayAndTheOutgoingClipStaysUntilTheIncomingIsReady() {
        var playback = MascotPlayback()
        let idle = MascotPlay(state: .idle, playID: "idle-1")
        let thinking = MascotPlay(state: .thinking, playID: "thinking-1")

        #expect(playback.shown == nil)
        playback.markReady(thinking, current: idle)
        #expect(playback.shown == nil)
        playback.markReady(idle, current: idle)
        #expect(playback.shown == idle)
        #expect(playback.outgoing(current: idle) == nil)
        #expect(playback.outgoing(current: thinking) == idle)
        playback.markReady(idle, current: thinking)
        #expect(playback.shown == idle)
        playback.markFailed(idle, current: thinking)
        #expect(playback.failedPlayID == nil)
        playback.markReady(thinking, current: thinking)
        #expect(playback.shown == thinking)
        #expect(playback.outgoing(current: thinking) == nil)
        playback.resetShown()
        #expect(playback.shown == nil)
    }

    /// A play given up on (its first frame never came in time) counts as failed, so the still stands in for it;
    /// a frame that arrives after all takes the still's place again instead of playing over it.
    @Test func aLateFrameReplacesTheStillThatStoodIn() {
        var playback = MascotPlayback()
        let searching = MascotPlay(state: .searching, playID: "search-1")

        playback.markFailed(searching, current: searching)
        #expect(playback.failedPlayID == searching.playID)
        #expect(playback.shown == nil)
        playback.markReady(searching, current: searching)
        #expect(playback.shown == searching)
        #expect(playback.failedPlayID == nil)
    }
}
