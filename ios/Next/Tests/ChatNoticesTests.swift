import DotEngine
import XCTest

@testable import DotNext

/// The chat's notices (items 3783 and 3806), and the warning surface the inline `Notice` still has (item 2777).
final class ChatNoticesTests: XCTestCase {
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

    /// Item 3783: only a refused anchor is a notice; allowed, answered and pending ones are events (item 3806).
    func testOnlyARefusedAnchorIsANotice() {
        XCTAssertTrue(anchorStandsAsNotice(status: "denied", severity: "secret"))
        XCTAssertTrue(anchorStandsAsNotice(status: "denied", severity: "high"))
        XCTAssertFalse(anchorStandsAsNotice(status: "denied", severity: "question"))
        XCTAssertFalse(anchorStandsAsNotice(status: "denied", severity: "handoff"))
        XCTAssertFalse(anchorStandsAsNotice(status: "denied", severity: humanCheckSeverity), "a skipped check is no refusal")
        XCTAssertFalse(anchorStandsAsNotice(status: "approved", severity: "secret"))
        XCTAssertFalse(anchorStandsAsNotice(status: "pending", severity: "secret"))
        XCTAssertFalse(anchorStandsAsNotice(status: "left", severity: "question"))
        XCTAssertFalse(anchorStandsAsNotice(status: "expired", severity: "question"))
    }

    /// Item 3806: a changed model is named as the pickers name it; two services with one name keep their references.
    func testAChangedModelIsNamedByItsLabelUnlessTwoShareIt() {
        let labels: [String: String] = ["a:one": "Sonnet", "a:two": "Haiku", "b:one": "Sonnet"]
        let label: (String) -> String = { labels[$0] ?? $0 }
        let named: String = modelSwitchWords(from: "a:one", to: "a:two", reason: "", label: label)
        XCTAssertTrue(named.contains("Sonnet") && named.contains("Haiku"), named)
        XCTAssertFalse(named.contains("a:one"), named)
        let shared: String = modelSwitchWords(from: "a:one", to: "b:one", reason: "", label: label)
        XCTAssertTrue(shared.contains("a:one") && shared.contains("b:one"), shared)
    }

    /// Item 3807: the scope notice always says its hosts, and what Remove came to under them.
    func testTheScopeNoticeSaysItsHostsAndWhatRemoveCameTo() {
        let hosts: [String] = ["acme.example", "api.acme.example"]
        func lines(_ state: ScopeAddedRow.RemoveState) -> [String] { scopeNoticeLines(hosts: hosts, state: state).map(\.text) }
        XCTAssertEqual(lines(.idle), ["acme.example, api.acme.example"])
        XCTAssertEqual(lines(.removing), lines(.idle))
        XCTAssertEqual(lines(.failed("The Mac did not answer.")), ["acme.example, api.acme.example", "The Mac did not answer."])
        XCTAssertEqual(lines(.removed(any: true)).count, 2)
        XCTAssertNotEqual(lines(.removed(any: true)), lines(.removed(any: false)))
    }
}
