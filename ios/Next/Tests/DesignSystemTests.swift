import DotEngine
import DotLook
import SwiftUI
import UIKit
import XCTest

@testable import DotNext

/// The design system's contracts: contrast of every rendered ink, the palette the system resolves, the type rhythm,
/// the reading column, and the small pure rules the components lean on.
final class PaletteContrastTests: XCTestCase {
    func testEveryInkMeetsItsMinimumOnEverySurfaceInAllFourPalettesOfEveryTheme() {
        let failures: [ContrastPair] = ContrastAudit.failures()
        XCTAssertEqual(
            failures, [],
            failures.map { "\($0.theme) \($0.variant) \($0.ink) on \($0.surface): \(String(format: "%.2f", $0.ratio)) < \($0.minimum)" }
                .joined(separator: "\n"))
        // The audit measures every theme: four palettes, the same pairs in each.
        let perPalette: Int = ContrastAudit.pairs(of: .graphite, .dark).count
        for theme in AppTheme.allCases {
            for variant in PaletteVariant.allCases {
                XCTAssertEqual(ContrastAudit.pairs(of: theme, variant).count, perPalette, "\(theme) \(variant)")
            }
        }
        XCTAssertEqual(AppTheme.allCases.count, 16)
    }

    func testTheAuditCoversEveryTextInkAndSurface() {
        let pairs: [ContrastPair] = ContrastAudit.pairs(of: .graphite, .dark)
        let inks: Set<String> = Set(pairs.map(\.ink))
        let surfaces: Set<String> = Set(pairs.map(\.surface))
        // Every colour a small mascot may wear is measured too (item 3698).
        XCTAssertEqual(
            inks,
            Set([
                "text", "secondary", "tertiary", "warn", "failure", "live", "glyph", "action", "onAction", "ground",
                "clay", "clay at rest", "blue", "blue at rest", "quiet mark", "quiet mark at rest",
            ]).union(BotColour.allCases.map { "small \($0.rawValue)" }))
        XCTAssertEqual(
            surfaces, ["ground", "card", "nested", "sheet", "glassFallback", "action", "warnFill", "attentionFill", "warn"])
    }

    func testACardIsNeverDarkerThanItsGroundInTheLightLooks() {
        for theme in AppTheme.allCases {
            for variant in [PaletteVariant.light, .lightIncreased] {
                let palette: Palette = Palette.of(theme, variant)
                XCTAssertGreaterThan(Contrast.luminance(palette.card), Contrast.luminance(palette.ground), "\(theme) \(variant)")
                // The owner's bubble (nested) stands off the page it sits on.
                XCTAssertLessThan(Contrast.luminance(palette.nested), Contrast.luminance(palette.ground), "\(theme) \(variant)")
            }
        }
    }

    /// The chat look (item 2997): a chat is on the lightest tone in light (white in Graphite) and on the page's own tone
    /// in dark, Dot's bubble and the cards are the one step off it, the owner's bubble is the ink with the ground for words;
    /// and every ink reads on them in every theme. They are made of the palette's own colours, so the audit's pairs of the
    /// ground and the card measure them.
    func testTheChatLookIsWhiteInLightNearBlackInDarkAndReadsInEveryTheme() {
        for theme in AppTheme.allCases {
            for variant in PaletteVariant.allCases {
                let palette: Palette = Palette.of(theme, variant)
                let light: Bool = variant == .light || variant == .lightIncreased
                XCTAssertEqual(palette.isDark, !light, "\(theme) \(variant)")
                if light {
                    XCTAssertGreaterThan(Contrast.luminance(palette.chatGround), Contrast.luminance(palette.chatCard), "\(theme) \(variant)")
                } else {
                    XCTAssertLessThan(Contrast.luminance(palette.chatGround), Contrast.luminance(palette.chatCard), "\(theme) \(variant)")
                }
                XCTAssertEqual(palette.ownerBubble, palette.text, "\(theme) \(variant)")
                XCTAssertGreaterThanOrEqual(Contrast.ratio(palette.onOwnerBubble, palette.ownerBubble), 4.5, "\(theme) \(variant)")
                // The time and the ticks on the owner's bubble (item 3801), and on the nested fill of a theme without the look.
                XCTAssertGreaterThanOrEqual(Contrast.ratio(palette.ownerStamp, palette.ownerBubble), 4.5, "\(theme) \(variant)")
                XCTAssertGreaterThanOrEqual(Contrast.ratio(palette.ownerSeen, palette.ownerBubble), 4.5, "\(theme) \(variant)")
                XCTAssertGreaterThanOrEqual(Contrast.ratio(palette.live, palette.nested), 4.5, "\(theme) \(variant)")
                for ink in [palette.text, palette.secondary, palette.tertiary] {
                    XCTAssertGreaterThanOrEqual(Contrast.ratio(ink, palette.chatCard), 4.5, "\(theme) \(variant)")
                    XCTAssertGreaterThanOrEqual(Contrast.ratio(ink, palette.chatGround), 4.5, "\(theme) \(variant)")
                }
            }
        }
        XCTAssertEqual(AppTheme.allCases.filter(\.hasChatLook), [.neutral, .graphite])
        XCTAssertEqual(Palette.of(.graphite, .light).chatGround, RGB(hex: 0xFFFFFF))
        XCTAssertEqual(Palette.of(.graphite, .light).ownerBubble, RGB(hex: 0x0D0D0D))
        XCTAssertEqual(Palette.of(.graphite, .light).chatCard, RGB(hex: 0xF2F2F2))
        XCTAssertEqual(Palette.of(.graphite, .dark).chatGround, RGB(hex: 0x121212))
        XCTAssertEqual(Palette.of(.graphite, .dark).ownerBubble, RGB(hex: 0xF5F5F5))
        XCTAssertEqual(Palette.of(.graphite, .dark).chatCard, RGB(hex: 0x1F1F1F))
    }

    func testTheSurfacesStepUpwardInTheDarkLooks() {
        for theme in AppTheme.allCases {
            for variant in [PaletteVariant.dark, .darkIncreased] {
                let palette: Palette = Palette.of(theme, variant)
                XCTAssertLessThan(Contrast.luminance(palette.ground), Contrast.luminance(palette.card), "\(theme) \(variant)")
                XCTAssertLessThan(Contrast.luminance(palette.card), Contrast.luminance(palette.nested), "\(theme) \(variant)")
            }
        }
    }

    /// Increase Contrast never reads worse: the quiet tiers move toward the words on the page, in every theme.
    func testIncreaseContrastMovesTheQuietTiersTowardTheWords() {
        for theme in AppTheme.allCases {
            for (normal, increased) in [(PaletteVariant.light, PaletteVariant.lightIncreased), (.dark, .darkIncreased)] {
                let before: Palette = Palette.of(theme, normal)
                let after: Palette = Palette.of(theme, increased)
                for role in [\Palette.secondary, \.tertiary, \.glyph] {
                    XCTAssertGreaterThanOrEqual(
                        Contrast.ratio(after[keyPath: role], after.ground), Contrast.ratio(before[keyPath: role], before.ground) - 0.01,
                        "\(theme) \(increased) \(role)")
                }
                XCTAssertGreaterThan(after.separatorOpacity, before.separatorOpacity, "\(theme)")
            }
        }
    }

    func testDefaultFamilyUsesPorcelainAndObsidianWithoutOverridingSavedThemes() {
        XCTAssertEqual(AppTheme.standard, .obsidian)
        XCTAssertEqual(AppTheme.chosen("gone"), .obsidian)
        for theme in AppTheme.allCases {
            XCTAssertEqual(AppTheme.chosen(theme.rawValue), theme)
        }
        XCTAssertEqual(Palette.of(.obsidian, .dark).ground, RGB(hex: 0x050608))
        XCTAssertEqual(Palette.of(.obsidian, .dark).action, RGB(hex: 0xE7D5C0))
        XCTAssertEqual(Palette.of(.obsidian, .light).ground, RGB(hex: 0xF6F6F8))
        XCTAssertEqual(Palette.of(.obsidian, .light).action, RGB(hex: 0x6D4C36))
    }

    /// The stored Graphite choice keeps the phone's original colours.
    func testGraphiteIsThePhonesOwnFamily() {
        XCTAssertEqual(AppTheme.chosen("graphite"), .graphite)
        for variant in PaletteVariant.allCases {
            XCTAssertEqual(Palette.of(.graphite, variant), Palette.of(variant))
        }
        XCTAssertEqual(Palette.of(.graphite, .light).ground, RGB(hex: 0xF2F2F2))
        XCTAssertEqual(Palette.of(.graphite, .dark).ground, RGB(hex: 0x121212))
    }

    /// Graphite is neutral but for its signal colours (the other themes carry their own hues).
    func testTheFamilyIsNeutralExceptAmberAndRed() {
        for variant in PaletteVariant.allCases {
            let palette: Palette = Palette.of(.graphite, variant)
            let neutrals: [RGB] = [
                palette.ground, palette.card, palette.nested, palette.sheet, palette.glassFallback, palette.text,
                palette.secondary, palette.tertiary, palette.glyph, palette.action, palette.onAction,
            ]
            for color in neutrals {
                let spread: Double = max(color.red, color.green, color.blue) - min(color.red, color.green, color.blue)
                XCTAssertLessThanOrEqual(spread, 3.0 / 255, "\(variant) \(color)")
            }
        }
    }

    @MainActor
    func testTheResolvedColoursAreThePalettesForEveryTraitCombination() {
        let cases: [(UIUserInterfaceStyle, UIAccessibilityContrast, PaletteVariant)] = [
            (.light, .normal, .light), (.dark, .normal, .dark), (.light, .high, .lightIncreased),
            (.dark, .high, .darkIncreased),
        ]
        for theme in AppTheme.allCases {
            for (style, contrast, variant) in cases {
                let traits: UITraitCollection = UITraitCollection { mutable in
                    mutable.userInterfaceStyle = style
                    mutable.accessibilityContrast = contrast
                    mutable.appTheme = theme
                }
                let resolved: UIColor = UIColor.dynamic(\.tertiary).resolvedColor(with: traits)
                var red: CGFloat = 0
                var green: CGFloat = 0
                var blue: CGFloat = 0
                var alpha: CGFloat = 0
                XCTAssertTrue(resolved.getRed(&red, green: &green, blue: &blue, alpha: &alpha))
                let expected: RGB = Palette.of(theme, variant).tertiary
                XCTAssertEqual(Double(red), expected.red, accuracy: 0.002, "\(theme) \(variant)")
                XCTAssertEqual(Double(green), expected.green, accuracy: 0.002, "\(theme) \(variant)")
                XCTAssertEqual(Double(blue), expected.blue, accuracy: 0.002, "\(theme) \(variant)")
            }
        }
        // With no theme override, the phone uses Porcelain in light appearance.
        let plain: UITraitCollection = UITraitCollection(userInterfaceStyle: .light)
        XCTAssertEqual(UIColor.dynamic(\.ground).resolvedColor(with: plain), UIColor(rgb: Palette.of(.obsidian, .light).ground))
    }

    func testContrastMatchesKnownWCAGValues() {
        XCTAssertEqual(Contrast.ratio(RGB(hex: 0x000000), RGB(hex: 0xFFFFFF)), 21, accuracy: 0.001)
        XCTAssertEqual(Contrast.ratio(RGB(hex: 0x777777), RGB(hex: 0xFFFFFF)), 4.48, accuracy: 0.01)
        XCTAssertEqual(Contrast.ratio(RGB(hex: 0xFFFFFF), RGB(hex: 0xFCFCFC)), 1.03, accuracy: 0.01)
    }
}

final class TypographyTests: XCTestCase {
    func testLineSpacingTurnsTheNaturalLineIntoTheRolesLineAndScalesWithIt() {
        XCTAssertEqual(lineSpacing(roleSize: 16, roleLineHeight: 23, scaledSize: 16, naturalLineHeight: 19.1), 3.9, accuracy: 0.001)
        XCTAssertEqual(lineSpacing(roleSize: 16, roleLineHeight: 23, scaledSize: 32, naturalLineHeight: 38.2), 7.8, accuracy: 0.001)
        XCTAssertEqual(lineSpacing(roleSize: 13, roleLineHeight: 14, scaledSize: 13, naturalLineHeight: 16), 0)
    }

    func testTheBodyRoleIs16On23() {
        XCTAssertEqual(TypeRole.body.points.size, 16)
        XCTAssertEqual(TypeRole.body.points.lineHeight, 23)
        XCTAssertEqual(TypeRole.code.design, .monospaced)
    }

    /// Item 3067: DotType's scale on the phone keeps today's sizes (body 16/23, headline 18/23), and every
    /// `TypeRole` that matches a DotType role takes its size and line height from that role, so body text is drawn
    /// at the same size as before the swap.
    func testTypeRoleSizesComeFromTheDotTypeScaleAtTodaysPoints() {
        XCTAssertEqual(DotType.body.points.size, 16)
        XCTAssertEqual(DotType.body.points.lineHeight, 23)
        XCTAssertEqual(DotType.rowTitle.points.size, 18)
        XCTAssertEqual(DotType.sheetTitle.points.size, 18)
        let today: [TypeRole: (CGFloat, CGFloat)] = [
            .micro: (11, 14), .caption: (12, 16), .label: (13, 17), .footnote: (14, 19), .body: (16, 23),
            .headline: (18, 23), .title: (21, 28), .largeTitle: (26, 32), .code: (13, 19),
        ]
        for role in TypeRole.allCases {
            XCTAssertEqual(role.points.size, today[role]?.0, "\(role)")
            XCTAssertEqual(role.points.lineHeight, today[role]?.1, "\(role)")
            if let dotType: DotType = role.dotType {
                XCTAssertEqual(role.points.size, dotType.points.size, "\(role)")
                XCTAssertEqual(role.points.lineHeight, dotType.points.lineHeight, "\(role)")
            }
        }
    }

    /// Item 3067: the owner's per-area face (item 2779) wins over DotType's default design on both kinds of site —
    /// a semantic role and a `TypeRole` site — and `code` and `cardMeta` stay monospaced whatever the face.
    func testTheAreaFaceOverridesDotTypesDesignOnBothKindsOfSite() {
        XCTAssertEqual(dotRoleDesign(.screenTitle, face: .serif), .serif)
        XCTAssertEqual(dotRoleDesign(.sectionHeader, face: .rounded), .rounded)
        XCTAssertEqual(dotRoleDesign(.code, face: .serif), .monospaced)
        XCTAssertEqual(dotRoleDesign(.cardMeta, face: .serif), .monospaced)
        XCTAssertEqual(typeRoleDesign(.body, face: .serif), .serif)
        XCTAssertEqual(typeRoleDesign(.headline, face: .rounded), .rounded)
        XCTAssertEqual(typeRoleDesign(.code, face: .serif), .monospaced)
    }

    /// The reading column holds 60 to 75 characters per line of real prose, counted by TextKit's own line breaking.
    func testTheProseColumnHolds60To75CharactersPerLine() {
        for size in [DynamicTypeSize.large, .xxxLarge, .xSmall] {
            let font: UIFont = ProseColumn.bodyFont(size)
            let width: CGFloat = ProseColumn.width(charactersPerLine: ProseColumn.target, font: font)
            let perLine: Double = averageCharactersPerLine(text: longProse, font: font, width: width)
            XCTAssertGreaterThanOrEqual(perLine, 60, "\(size)")
            XCTAssertLessThanOrEqual(perLine, 75, "\(size)")
        }
    }

    private var longProse: String {
        String(
            repeating: "Dot opened the booking page, compared three free slots and kept the one on Thursday afternoon, "
                + "then stopped before paying the deposit because a payment always waits for your word. ", count: 12)
    }

    private func averageCharactersPerLine(text: String, font: UIFont, width: CGFloat) -> Double {
        let storage: NSTextStorage = NSTextStorage(string: text, attributes: [.font: font])
        let layout: NSLayoutManager = NSLayoutManager()
        let container: NSTextContainer = NSTextContainer(size: CGSize(width: width, height: .greatestFiniteMagnitude))
        container.lineFragmentPadding = 0
        layout.addTextContainer(container)
        storage.addLayoutManager(layout)
        var lines: Int = 0
        var index: Int = 0
        let glyphs: Int = layout.numberOfGlyphs
        while index < glyphs {
            var range: NSRange = NSRange()
            layout.lineFragmentRect(forGlyphAt: index, effectiveRange: &range)
            index = NSMaxRange(range)
            lines += 1
        }
        return Double(text.count) / Double(max(lines, 1))
    }
}

final class ComponentRuleTests: XCTestCase {
    func testTheShownStatusFollowsThePlansPriority() {
        XCTAssertEqual(ChatStatus.shown(of: [.done, .working, .waitingOnYou]), .waitingOnYou)
        XCTAssertEqual(ChatStatus.shown(of: [.failed, .starting]), .starting)
        XCTAssertEqual(ChatStatus.shown(of: [.done, .failed]), .failed)
        XCTAssertEqual(ChatStatus.shown(of: [.question, .working]), .question)
        XCTAssertNil(ChatStatus.shown(of: []))
    }

    func testOnlyWhatWaitsOnTheOwnersLookIsAmberAndOnlyFailureIsRed() {
        // A run that ended not verified (item 2096) or partly done (item 2581) waits on the owner's look as a question
        // does.
        XCTAssertEqual(ChatStatus.allCases.filter { $0.tone == .warn }, [.waitingOnYou, .question, .partlyDone, .notVerified])
        XCTAssertEqual(ChatStatus.allCases.filter { $0.tone == .failure }, [.failed])
    }

    func testTheComposerIsOneRowAtRestAndSplitsWhenWritingMoreThanALine() {
        XCTAssertEqual(ComposerLayout.of(text: ""), .compact)
        XCTAssertEqual(ComposerLayout.of(text: "Short"), .compact)
        XCTAssertEqual(ComposerLayout.of(text: "two\nlines"), .expanded)
        XCTAssertEqual(ComposerLayout.of(text: String(repeating: "a", count: 33)), .expanded)
    }

    func testAModelsProviderIsTheReferencesPrefixWhenTheListDoesNotHoldIt() {
        XCTAssertEqual(providerOfModel("claude_code:opus", in: []), "claude_code")
        XCTAssertEqual(providerOfModel("default", in: []), "")
    }

    func testAStreamTickFiresOnlyForFollowedVisibleLiveOutputAndAtMostEvery320ms() {
        let start: Date = Date(timeIntervalSinceReferenceDate: 1000)
        func moment(_ offset: TimeInterval, replay: Bool) -> StreamTickGate.Moment {
            StreamTickGate.Moment(
                now: start.addingTimeInterval(offset), ticksEnabled: true, visible: true, following: true, isReplay: replay)
        }
        let first: (fires: Bool, next: StreamTickGate) = StreamTickGate(lastTick: nil).tick(moment(0, replay: false))
        XCTAssertTrue(first.fires)
        XCTAssertFalse(first.next.tick(moment(0.2, replay: false)).fires)
        XCTAssertTrue(first.next.tick(moment(0.33, replay: false)).fires)
        XCTAssertFalse(first.next.tick(moment(1, replay: true)).fires)
        let hidden: StreamTickGate.Moment = StreamTickGate.Moment(
            now: start.addingTimeInterval(2), ticksEnabled: true, visible: false, following: true, isReplay: false)
        XCTAssertFalse(first.next.tick(hidden).fires)
        let off: StreamTickGate.Moment = StreamTickGate.Moment(
            now: start.addingTimeInterval(2), ticksEnabled: false, visible: true, following: true, isReplay: false)
        XCTAssertFalse(first.next.tick(off).fires)
    }

    func testReduceMotionRemovesTheAnimationAndTheShimmerSweepsThenRests() {
        XCTAssertNil(motionAnimation(.enter, reduceMotion: true))
        XCTAssertNotNil(motionAnimation(.enter, reduceMotion: false))
        XCTAssertEqual(MotionToken.adjust.seconds, 0.12)
        XCTAssertEqual(MotionToken.exit.seconds, 0.15)
        XCTAssertEqual(shimmerPhase(at: 0, sweep: 1.35, pause: 1.45), 0)
        XCTAssertEqual(shimmerPhase(at: 0.675, sweep: 1.35, pause: 1.45), 0.5, accuracy: 0.0001)
        XCTAssertEqual(shimmerPhase(at: 2.0, sweep: 1.35, pause: 1.45), 1)
        XCTAssertEqual(shimmerPhase(at: 2.8 + 0.675, sweep: 1.35, pause: 1.45), 0.5, accuracy: 0.0001)
    }

    func testALinkInAnAnswerIsUnderlined() throws {
        let text: AttributedString = try answerText(markdown: "See [the page](https://example.invalid) now.")
        let linked: [AttributedString.Runs.Run] = text.runs.filter { $0.link != nil }
        XCTAssertEqual(linked.count, 1)
        XCTAssertEqual(linked.first?.underlineStyle, .single)
    }

    func testEverySymbolTheAppNamesExists() {
        for context in SymbolContext.allCases {
            for name in context.symbols {
                XCTAssertNotNil(UIImage(systemName: name), "\(context): \(name)")
            }
        }
    }
}

/// A page shown in the chat and a chart card take the app's own look (item 2681): the phone's palette, type scale,
/// spacing and corners as the page's CSS variables, and the chart card's legend.
final class ShownPageAndChartTests: XCTestCase {
    private func variables(
        _ scheme: ColorScheme = .light, _ theme: AppTheme = .graphite, _ contrast: ColorSchemeContrast = .standard,
        _ type: DynamicTypeSize = .large
    ) -> [String: String] {
        let rule: String = ShownPageStyle.rule(scheme: scheme, theme: theme, contrast: contrast, type: type)
        guard let open: String.Index = rule.firstIndex(of: "{"), let close: String.Index = rule.lastIndex(of: "}") else {
            return [:]
        }
        var found: [String: String] = [:]
        for part in rule[rule.index(after: open)..<close].split(separator: ";") {
            let pair: [Substring] = part.split(separator: ":", maxSplits: 1)
            guard pair.count == 2 else { continue }
            found[String(pair[0])] = String(pair[1])
        }
        return found
    }

    private func chart(_ card: [String: JSONValue]) throws -> ShownChart {
        let event: EventRecord = EventRecord(
            id: 31, runId: "run_b", ts: 0, kind: "cards_shown",
            data: ["version": .int(1), "cards": .array([.object(card)])])
        return try XCTUnwrap(ShownChart.charts(of: event).first)
    }

    /// The page is drawn in the palette of the theme on screen, light and dark, its chart palette included; the app's
    /// type at the phone's default text size; and the app's spacing and corners.
    func testAPageIsPaintedInTheAppsOwnColoursTypeSpacingAndCorners() {
        let light: [String: String] = variables(.light)
        let dark: [String: String] = variables(.dark)
        XCTAssertEqual(light["--background"], "#F2F2F2")
        XCTAssertEqual(light["--foreground"], "#0D0D0D")
        XCTAssertEqual(light["--muted"], "#E9E9EB")
        XCTAssertEqual(light["--muted-foreground"], "#4A4A4A")
        XCTAssertEqual(light["--card"], "#FFFFFF")
        // A link is the ink, underlined, as a link in an answer is (the app has no accent hue).
        XCTAssertEqual(light["--accent"], "#0D0D0D")
        XCTAssertEqual(light["--border"], "rgba(13, 13, 13, 0.06)")
        XCTAssertEqual(dark["--background"], "#121212")
        XCTAssertEqual(dark["--foreground"], "#F5F5F5")
        XCTAssertEqual(light["--chart-1"], "#2A78D6")
        XCTAssertEqual(dark["--chart-1"], "#5195E5")
        // A page's success is the chart palette's gain in both schemes, as the daemon's page default is.
        XCTAssertEqual(light["--success"], "#1B7349")
        XCTAssertEqual(dark["--success"], "#62CF98")
        // Another theme, and the increase-contrast step, are read as the app reads them.
        XCTAssertEqual(variables(.light, .neutral)["--background"], "#F3F3F3")
        XCTAssertEqual(variables(.light, .graphite, .increased)["--background"], "#EBEBEB")
        XCTAssertEqual(variables(.light, .graphite, .increased)["--border"], "rgba(0, 0, 0, 0.14)")
        // The type is the app's: the body role at the default text size, a card's title a step over it, and the
        // smallest text for a chart's ticks.
        XCTAssertEqual(light["--text-md"], "16px")
        XCTAssertEqual(light["--leading-md"], "23px")
        XCTAssertEqual(light["--text-2xs"], "11px")
        XCTAssertEqual(light["--leading-2xs"], "14px")
        XCTAssertEqual(light["--text-lg"], "18px")
        XCTAssertEqual(light["--leading-lg"], "23px")
        XCTAssertEqual(light["--weight-title"], "600")
        // The spacing rhythm and corners of Space and Radius.
        XCTAssertEqual(light["--space-1"], "3.5px")
        XCTAssertEqual(light["--space-3"], "10.5px")
        XCTAssertEqual(light["--space-4"], "16px")
        XCTAssertEqual(light["--space-5"], "17.5px")
        XCTAssertEqual(light["--pad-card"], "14px")
        XCTAssertEqual(light["--radius"], "12px")
        XCTAssertEqual(light["--radius-sm"], "12px")
        XCTAssertEqual(light["--radius-section"], "24px")
        XCTAssertEqual(light["--font-sans"]?.contains("-apple-system"), true)
        XCTAssertEqual(light["--font-mono"]?.contains("SF Mono"), true)
    }

    /// The phone's text size reaches the page: a role's size and leading scale as `TypeRoleModifier` scales them.
    func testAPagesTypeFollowsThePhonesTextSize() throws {
        let base: [String: String] = variables(.light)
        let larger: [String: String] = variables(.light, .graphite, .standard, .accessibility1)
        XCTAssertEqual(base["--text-md"], "16px")
        let size: Double = try XCTUnwrap(Double((larger["--text-md"] ?? "").replacingOccurrences(of: "px", with: "")))
        let leading: Double = try XCTUnwrap(
            Double((larger["--leading-md"] ?? "").replacingOccurrences(of: "px", with: "")))
        XCTAssertGreaterThan(size, 16)
        XCTAssertGreaterThan(leading, size)
    }

    /// Every variable the web's frame sends to a page has a value from the phone, under the same name. The list is the
    /// daemon's `THEME_VARIABLES` and item 2672's `LAYOUT_VARIABLES` (`dotagent/agent/pages.py`) as written here by hand:
    /// a name added there must be added here too.
    func testAPageCarriesEveryVariableTheWebsFrameSends() {
        let expected: Set<String> = [
            "--background", "--foreground", "--muted", "--muted-foreground", "--card", "--border", "--accent",
            "--accent-foreground", "--destructive", "--warning", "--success",
            "--chart-1", "--chart-2", "--chart-3", "--chart-4", "--chart-5", "--chart-6", "--chart-7", "--chart-8",
            "--chart-seq-1", "--chart-seq-2", "--chart-seq-3", "--chart-seq-4", "--chart-seq-5",
            "--chart-div-neg", "--chart-div-mid", "--chart-div-pos", "--chart-pos", "--chart-neg",
            "--radius", "--font-sans", "--font-mono",
            "--text-3xs", "--leading-3xs", "--text-2xs", "--leading-2xs", "--text-xs", "--leading-xs",
            "--text-sm", "--leading-sm", "--text-ui", "--leading-ui", "--text-md", "--leading-md",
            "--text-lg", "--leading-lg", "--text-xl", "--leading-xl", "--text-2xl", "--leading-2xl",
            "--weight-text", "--weight-label", "--weight-title", "--tracking-title", "--tracking-caps",
            "--space-half", "--space-1", "--space-2", "--space-3", "--space-4", "--space-5", "--space-6",
            "--pad-card", "--radius-xs", "--radius-sm", "--radius-control", "--radius-lg", "--radius-section",
        ]
        let painted: Set<String> = Set(variables().keys.filter { $0.hasPrefix("--") })
        XCTAssertEqual(painted, expected)
    }

    /// The look goes into the page's own style element, as the web's frame paints it; the fonts' quotes are escaped, so
    /// the rule cannot end the script's string early.
    func testThePagesLookIsPaintedIntoItsOwnStyle() {
        let rule: String = ShownPageStyle.rule(scheme: .dark, theme: .graphite, contrast: .standard, type: .large)
        let script: String = ShownPageStyle.script(rule: rule)
        XCTAssertTrue(script.contains("document.getElementById(\"dot-theme\")"))
        XCTAssertTrue(script.contains("textContent"))
        XCTAssertTrue(script.contains("color-scheme:dark"))
        XCTAssertTrue(script.contains("\\\"SF Mono\\\""))
        XCTAssertFalse(script.contains("</script"))
    }

    /// A pie's legend names every slice with its value and share, so the numbers are readable without the arc.
    func testAPiesLegendNamesEverySliceWithItsValueAndShare() throws {
        let pie: ShownChart = try chart([
            "kind": .string("chart"), "title": .string("Where the time goes"), "chart_type": .string("pie"),
            "x": .array([.string("Build"), .string("Read"), .string("Write")]),
            "series": .array([
                .object(["name": .string("Hours"), "values": .array([.int(34), .int(18), .int(12)])])
            ]),
        ])
        let entries: [ChartLegendEntry] = ChartLegendEntry.of(pie)
        XCTAssertEqual(entries.map(\.name), ["Build", "Read", "Write"])
        // Built with the card's own format styles, so the test holds in any locale (a percent sign leads in Turkish).
        let values: [Double] = [34, 18, 12]
        let total: Double = values.reduce(0, +)
        let details: [String] = values.map { value in
            let count: String = value.formatted(.number.notation(.compactName).precision(.significantDigits(1...4)))
            let share: String = (value / total).formatted(.percent.precision(.fractionLength(0)))
            return "\(count) · \(share)"
        }
        XCTAssertEqual(entries.map { $0.detail ?? "" }, details)
    }

    /// A chart of series names every series, with no share to add.
    func testASeriesLegendNamesEverySeries() throws {
        let line: ShownChart = try chart([
            "kind": .string("chart"), "title": .string("Bookings"), "chart_type": .string("line"),
            "x": .array([.string("Jan"), .string("Feb")]),
            "series": .array([
                .object(["name": .string("2025"), "values": .array([.int(42), .int(38)])]),
                .object(["name": .string("2026"), "values": .array([.int(48), .int(45)])]),
            ]),
        ])
        let entries: [ChartLegendEntry] = ChartLegendEntry.of(line)
        XCTAssertEqual(entries.map(\.name), ["2025", "2026"])
        XCTAssertTrue(entries.allSatisfy { $0.detail == nil })
    }

    /// The phone's composer, ask card and product sheet keep their round 27 pt corner; the small corner is the desktop's (item 2855).
    func testThePhonesComposerStaysRound() {
        XCTAssertEqual(Radius.composer, 27)
    }
}


final class BotShapeProfileTests: XCTestCase {
    func testEveryShapeKeepsAnIntactRadialProfile() {
        XCTAssertEqual(BotShape.circle.radii, Array(repeating: 1.0, count: BotShape.samples))
        for shape in BotShape.allCases {
            let profile: [Double] = shape.radii
            XCTAssertEqual(profile.count, BotShape.samples)
            XCTAssertTrue(profile.allSatisfy { $0.isFinite && $0 > 0 })
            var copy: [Double] = profile
            copy[0] = 0
            XCTAssertEqual(shape.radii, profile)
        }
    }
}
