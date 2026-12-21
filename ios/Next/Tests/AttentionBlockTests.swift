import DotEngine
import XCTest

@testable import DotNext

/// The attention block (item 2777): one surface made of every theme's own colours, and the run ends that stand as it.
final class AttentionBlockTests: XCTestCase {
    /// The surface is the card with 6 % of the warning tone: each channel lies between the card's and the warning's, a
    /// trace from the card, in every palette of every theme (no value of its own to go stale in a theme).
    func testTheSurfaceIsTheCardWithATraceOfTheWarningToneInEveryPalette() {
        for theme in AppTheme.allCases {
            for variant in PaletteVariant.allCases {
                let palette: Palette = Palette.of(theme, variant)
                let fill: RGB = palette.attentionFill
                for (card, warn, mixed) in [
                    (palette.card.red, palette.warn.red, fill.red), (palette.card.green, palette.warn.green, fill.green),
                    (palette.card.blue, palette.warn.blue, fill.blue),
                ] {
                    XCTAssertGreaterThanOrEqual(mixed, min(card, warn) - 1e-9, "\(theme) \(variant)")
                    XCTAssertLessThanOrEqual(mixed, max(card, warn) + 1e-9, "\(theme) \(variant)")
                    XCTAssertEqual(mixed, card + (warn - card) * 0.06, accuracy: 1e-9, "\(theme) \(variant)")
                }
                XCTAssertNotEqual(fill, palette.warnFill, "\(theme) \(variant): not the old amber fill")
            }
        }
    }

    /// The words, the title and the icon read on the surface at 4.5:1 in every palette; `ContrastAudit` holds the pairs.
    func testTheWordsTheTitleAndTheIconReadOnTheSurfaceInEveryPalette() {
        for theme in AppTheme.allCases {
            for variant in PaletteVariant.allCases {
                let pairs: [ContrastPair] = ContrastAudit.pairs(of: theme, variant).filter { $0.surface == "attentionFill" }
                XCTAssertEqual(Set(pairs.map(\.ink)), ["text", "secondary", "warn"], "\(theme) \(variant)")
                for pair in pairs {
                    XCTAssertGreaterThanOrEqual(pair.ratio, 4.5, "\(theme) \(variant) \(pair.ink)")
                }
            }
        }
    }

    func testMixingTwoColoursTakesTheShareOfTheSecond() {
        let black: RGB = RGB(hex: 0x000000)
        let white: RGB = RGB(hex: 0xFFFFFF)
        XCTAssertEqual(black.mixed(with: white, share: 0), black)
        XCTAssertEqual(black.mixed(with: white, share: 1), white)
        XCTAssertEqual(black.mixed(with: white, share: 0.25).red, 0.25, accuracy: 1e-9)
    }

    /// A run ended partly done or not verified stands as the block; a wait on the owner is the centred notice
    /// (item 3783), and a failure, a stop and a run a restart cut off stay the one plain line.
    func testOnlyAPartialAndANotVerifiedEndStandAsTheBlock() {
        XCTAssertFalse(endStandsAsAttention(status: waitingEnd, partial: false, unverified: false, cutOff: false))
        XCTAssertTrue(endStandsAsAttention(status: "failed", partial: true, unverified: false, cutOff: false))
        XCTAssertTrue(endStandsAsAttention(status: "failed", partial: false, unverified: true, cutOff: false))
        XCTAssertFalse(endStandsAsAttention(status: "failed", partial: false, unverified: false, cutOff: false))
        XCTAssertFalse(endStandsAsAttention(status: "cancelled", partial: false, unverified: false, cutOff: false))
        XCTAssertFalse(endStandsAsAttention(status: waitingEnd, partial: false, unverified: false, cutOff: true))
    }

    /// Item 3783: only a wait on the owner is the centred notice at a run's end, and only a refused anchor is one
    /// in the transcript; a cut-off wait keeps its plain line, and allowed or pending anchors keep their row.
    func testOnlyAWaitingEndAndARefusedAnchorStandAsTheCentredNotice() {
        XCTAssertTrue(endStandsAsCentredNotice(status: waitingEnd, cutOff: false))
        XCTAssertFalse(endStandsAsCentredNotice(status: waitingEnd, cutOff: true))
        XCTAssertFalse(endStandsAsCentredNotice(status: "failed", cutOff: false))
        XCTAssertFalse(endStandsAsCentredNotice(status: "cancelled", cutOff: false))
        XCTAssertTrue(anchorStandsAsCentredNotice(status: "denied", severity: "secret"))
        XCTAssertTrue(anchorStandsAsCentredNotice(status: "denied", severity: "high"))
        XCTAssertFalse(anchorStandsAsCentredNotice(status: "denied", severity: "question"))
        XCTAssertFalse(anchorStandsAsCentredNotice(status: "denied", severity: "handoff"))
        XCTAssertFalse(anchorStandsAsCentredNotice(status: "approved", severity: "secret"))
        XCTAssertFalse(anchorStandsAsCentredNotice(status: "pending", severity: "secret"))
        XCTAssertFalse(anchorStandsAsCentredNotice(status: "left", severity: "question"))
        XCTAssertFalse(anchorStandsAsCentredNotice(status: "expired", severity: "question"))
    }
}
