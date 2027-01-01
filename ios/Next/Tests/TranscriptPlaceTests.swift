import SwiftUI
import UIKit
import XCTest

@testable import DotNext

/// Items 4468 and 4469: a long chat's rows are measured for seconds after it opened and as a scroll comes to them, and older
/// ones join above. What is on the screen stayed at the scroll view's offset then, and leapt by the whole change.
@MainActor
final class TranscriptPlaceTests: XCTestCase {
    @Observable
    final class Page {
        /// The rows' heights, by their ids in their order.
        var rows: [Row]
        var endIsHeld: Bool = false
        var position: ScrollPosition = ScrollPosition()
        let place: TranscriptPlace = TranscriptPlace()

        init(_ heights: [CGFloat]) { rows = heights.enumerated().map { Row(id: 100 + $0.offset, height: $0.element) } }
    }

    struct Row: Identifiable {
        let id: Int
        var height: CGFloat
    }

    private struct Transcript<Stack: View>: View {
        @Bindable var page: Page
        @ViewBuilder let stack: (AnyView) -> Stack

        var body: some View {
            ScrollView {
                stack(AnyView(ForEach(page.rows) { row in Color.gray.frame(height: row.height).stands(in: page.place, as: String(row.id)).id(row.id) }))
                    .background { HoldsTranscriptPlace(place: page.place, endIsHeld: { page.endIsHeld }, seek: { _ in }) }
                    .coordinateSpace(.named(TranscriptPlace.space))
                    .onChange(of: page.rows.first.map { String($0.id) }) { before, _ in page.place.first(was: before, of: page.rows.map { String($0.id) }) }
            }
            .scrollPosition($page.position)
        }
    }

    /// The chat screen's two stacks, the lower one never lazy, with rows whose heights no stack can tell before it makes them.
    private struct TwoStacks: View {
        let place: TranscriptPlace
        let neverLazy: Int
        let seen: Seen
        /// How often each of four rows in turn says its line.
        var lines: [Int] = [1, 9, 2, 24]
        @State private var position: ScrollPosition = ScrollPosition()

        /// Where the rows stand on the screen.
        @MainActor final class Seen { var rows: [Int: CGRect] = [:] }

        var body: some View {
            ScrollView {
                VStack(spacing: 0) {
                    LazyVStack(spacing: 0) { ForEach(0..<neverLazy, id: \.self) { row($0) } }
                    VStack(spacing: 0) { ForEach(neverLazy..<(neverLazy + 20), id: \.self) { row($0) } }
                }
                .background { HoldsTranscriptPlace(place: place, endIsHeld: { false }, seek: { position.scrollTo(id: Int($0), anchor: .top) }) }
                .coordinateSpace(.named(TranscriptPlace.space))
            }
            .scrollPosition($position)
        }

        private func row(_ id: Int) -> some View {
            Text(String(repeating: "Line \(id) of the list is paid. ", count: lines[id % 4])).frame(maxWidth: .infinity)
                .onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: { seen.rows[id] = $0 }
                .onDisappear { seen.rows[id] = nil }
                .stands(in: place, as: String(id))
                .id(id)
        }
    }

    /// As the first lazy row comes into sight, the stack measures its last ones, with none on the screen that it would keep in place:
    /// the page leapt by the whole correction there.
    func testAScrollUpIntoTheLazyRowsMovesByItselfAlone() throws {
        let seen: TwoStacks.Seen = TwoStacks.Seen()
        let (window, scroll) = try atItsEnd(TwoStacks(place: TranscriptPlace(), neverLazy: 200, seen: seen))
        defer { window.isHidden = true }
        for step in 1...80 {
            let before: [Int: CGFloat] = seen.rows.mapValues(\.minY).filter { $0.value > 0 && $0.value < scroll.bounds.height - 100 }
            scroll.contentOffset.y -= 60
            RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.03))
            let went: [CGFloat] = before.compactMap { id, top in seen.rows[id].map { $0.minY - top } }
            XCTAssertEqual(went.max() ?? 0, 60, accuracy: 2, "step \(step)")
            XCTAssertEqual(went.min() ?? 0, 60, accuracy: 2, "step \(step)")
        }
    }

    /// The phone is turned on its side and back while one reads above the end, among the lazy rows and among the last ones: each row is laid
    /// out anew, in half the height or twice it. What stood under the head stands there again (item 4476).
    func testWhatIsReadStaysAsThePhoneIsTurned() throws {
        for (lines, above): ([Int], Int) in [([1, 9, 2, 24], 9_000), ([1, 9, 2, 24], 900), ([1, 9, 2, 24], 300), ([1, 160, 2, 240], 30_000)] {
            let seen: TwoStacks.Seen = TwoStacks.Seen()
            let (window, scroll) = try atItsEnd(TwoStacks(place: TranscriptPlace(), neverLazy: 200, seen: seen, lines: lines))
            defer { window.isHidden = true }
            for _ in 0..<(above / 300) {
                scroll.contentOffset.y -= 300
                RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.02))
            }
            /// How far down a row the page stands under the head.
            func part(of row: CGRect) -> CGFloat { (scroll.adjustedContentInset.top - row.minY) / row.height }
            let (read, row) = try XCTUnwrap(seen.rows.filter { part(of: $0.value) >= 0 }.max { $0.key < $1.key })
            for size in [CGSize(width: 860, height: 400), CGSize(width: 400, height: 860)] {
                // A row that is let go tells no new place: only what is laid out after the turn counts.
                seen.rows = [:]
                window.frame.size = size
                RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.5))
                XCTAssertEqual(seen.rows[read].map(part) ?? -1, part(of: row), accuracy: 0.05, "row \(read), \(above) pt above the end, \(size.width) wide")
            }
        }
    }

    private func atItsEnd(_ view: TwoStacks) throws -> (UIWindow, UIScrollView) {
        let scene: UIWindowScene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window: UIWindow = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 400, height: 860)
        window.rootViewController = UIHostingController(rootView: view)
        window.makeKeyAndVisible()
        window.layoutIfNeeded()
        func scrolls(in view: UIView) -> [UIScrollView] { ((view as? UIScrollView).map { [$0] } ?? []) + view.subviews.flatMap(scrolls) }
        let scroll: UIScrollView = try XCTUnwrap(scrolls(in: window).first)
        RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.3))
        scroll.contentOffset.y = scroll.contentSize.height - scroll.bounds.height
        RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.3))
        return (window, scroll)
    }

    /// Rows above the screen measured far taller, then shorter, as the chat of the report's were: the row read stays.
    func testWhatIsReadStaysAsRowsAboveAreMeasured() throws {
        let page: Page = Page([3_000, 3_000] + Array(repeating: 200, count: 12))
        let (window, scroll) = try shown(page) { rows in VStack(spacing: 0) { rows } }
        defer { window.isHidden = true }
        scroll.contentOffset.y -= 150
        let read: CGFloat = scroll.contentSize.height - scroll.contentOffset.y
        for height in [10_300.0, 9_735, 3_200] {
            page.rows[1].height = height
            laidOut(page, scroll)
            XCTAssertEqual(scroll.contentSize.height - scroll.contentOffset.y, read, accuracy: 1, "measured at \(height)")
        }
    }

    /// The bar over the page gets another height as the rows above are measured, as where the keyboard goes from a phone on its side: the
    /// scroll view takes the page with the bar, and that is no scroll that was meant (item 4476).
    func testWhatIsReadStaysAsTheBarOverItChangesToo() throws {
        let page: Page = Page([3_000, 3_000] + Array(repeating: 200, count: 12))
        let (window, scroll) = try shown(page) { rows in VStack(spacing: 0) { rows } }
        defer { window.isHidden = true }
        // As much room under the rows as the message box takes: pulled back to the end, the page stays within it as the bar takes it along.
        window.rootViewController?.additionalSafeAreaInsets.bottom = 100
        laidOut(page, scroll)
        scroll.contentOffset.y = scroll.contentSize.height + scroll.adjustedContentInset.bottom - scroll.bounds.height - 150
        func read() -> CGFloat { scroll.contentSize.height - scroll.contentOffset.y - scroll.adjustedContentInset.top }
        let before: CGFloat = read()
        for (height, bar): (CGFloat, CGFloat) in [(2_250, 47), (3_400, 0)] {
            window.rootViewController?.additionalSafeAreaInsets.top = bar
            page.rows[1].height = height
            laidOut(page, scroll)
            XCTAssertEqual(read(), before, accuracy: 1, "measured at \(height), with \(bar) pt more bar")
        }
    }

    /// Words written on the screen or below it move nothing that stands above them (item 2110), a row opened on the screen opens
    /// downward (item 4375), and the scroll view that holds its end is left to it.
    func testARowThatGrowsOnTheScreenMovesOnlyWhatIsBelowIt() throws {
        let page: Page = Page([3_000, 3_000] + Array(repeating: 200, count: 12))
        let (window, scroll) = try shown(page) { rows in VStack(spacing: 0) { rows } }
        defer { window.isHidden = true }
        scroll.contentOffset.y -= 150
        func stays(_ why: String, _ change: () -> Void) {
            let offset: CGFloat = scroll.contentOffset.y
            change()
            laidOut(page, scroll)
            XCTAssertEqual(scroll.contentOffset.y, offset, accuracy: 1, why)
        }
        stays("words written in the last row") { page.rows[13].height += 300 }
        stays("a row opened in the middle of the screen") { page.rows[11].height += 250 }
        page.endIsHeld = true
        stays("the scroll view's to hold") { page.rows[0].height += 500 }
    }

    /// The scroll view holds its end itself, and misses a second change in one pass (this one has no anchor and misses each): the
    /// end is on the screen all the same.
    func testTheEndStaysOnTheScreenWhereItsAnchorMissesAChange() throws {
        let page: Page = Page([3_000, 3_000] + Array(repeating: 200, count: 12))
        let (window, scroll) = try shown(page) { rows in VStack(spacing: 0) { rows } }
        defer { window.isHidden = true }
        page.endIsHeld = true
        page.rows[1].height += 21_135
        laidOut(page, scroll)
        XCTAssertEqual(scroll.contentOffset.y, scroll.contentSize.height + scroll.adjustedContentInset.bottom - scroll.bounds.height, accuracy: 1)
    }

    /// Older rows join a lazy stack above the first one, which is on the screen: it stays where it stood.
    func testWhatIsReadStaysAsOlderRowsJoin() throws {
        let page: Page = Page(Array(repeating: 90, count: 30))
        let (window, scroll) = try shown(page) { rows in LazyVStack(spacing: 0) { rows } }
        defer { window.isHidden = true }
        scroll.contentOffset.y = 40
        laidOut(page, scroll)
        let read: CGFloat = scroll.contentSize.height - scroll.contentOffset.y
        page.rows.insert(contentsOf: (60..<100).map { Row(id: $0, height: 90) }, at: 0)
        laidOut(page, scroll)
        XCTAssertEqual(scroll.contentSize.height - scroll.contentOffset.y, read, accuracy: 1)
    }

    /// Find in chat draws every row and scrolls to a match in one go: the scroll is what the owner asked for.
    func testAScrollMadeAsRowsJoinIsNotTakenBack() throws {
        let page: Page = Page(Array(repeating: 90, count: 30))
        let (window, scroll) = try shown(page) { rows in LazyVStack(spacing: 0) { rows } }
        defer { window.isHidden = true }
        page.rows.insert(contentsOf: (0..<100).map { Row(id: $0, height: 90) }, at: 0)
        page.position.scrollTo(y: 2_000)
        laidOut(page, scroll)
        XCTAssertEqual(scroll.contentOffset.y, 2_000 - scroll.adjustedContentInset.top, accuracy: 1)
    }

    /// Find in chat draws every row, and closing it the newest alone: rows that left above a match the owner went to are no join,
    /// which would take the page to the top of those that are left. The scroll view pulls it back to their end, as it did.
    func testRowsThatLeaveTheTopAreNoJoin() throws {
        let page: Page = Page(Array(repeating: 90, count: 130))
        let (window, scroll) = try shown(page) { rows in LazyVStack(spacing: 0) { rows } }
        defer { window.isHidden = true }
        scroll.contentOffset.y = 2_000
        laidOut(page, scroll)
        page.rows.removeFirst(100)
        laidOut(page, scroll)
        XCTAssertEqual(scroll.contentOffset.y, scroll.contentSize.height + scroll.adjustedContentInset.bottom - scroll.bounds.height, accuracy: 1)
    }

    /// A scroll view and rows of a transcript as a pass laid them out, for what one update of a page cannot bring about.
    private func laidOut(
        _ rows: [(String, CGFloat)], in scroll: UIScrollView = UIScrollView(), endIsHeld: Bool, offset: (UIScrollView) -> CGFloat
    ) -> (UIScrollView, TranscriptPlace) {
        let place: TranscriptPlace = TranscriptPlace()
        scroll.frame = CGRect(x: 0, y: 0, width: 400, height: 800)
        stand(rows, in: scroll, place)
        scroll.contentOffset.y = offset(scroll)
        place.laidOut(in: scroll, from: scroll.contentOffset.y, endIsHeld: endIsHeld)
        return (scroll, place)
    }

    private func stand(_ rows: [(String, CGFloat)], in scroll: UIScrollView, _ place: TranscriptPlace) {
        var y: CGFloat = 0
        for (id, height) in rows {
            place.stands(id, at: CGRect(x: 0, y: y, width: 400, height: height))
            y += height
        }
        scroll.contentSize = CGSize(width: 400, height: y)
    }

    /// The end's anchor follows a first change of the content's height in a pass and misses a second one.
    func testTheEndIsHeldAfterItsAnchorFollowedAFirstChange() {
        let (scroll, place) = laidOut([("a", 3_000), ("b", 3_000)], endIsHeld: true) { $0.contentSize.height - 800 }
        stand([("a", 24_135), ("b", 3_040)], in: scroll, place)
        scroll.contentOffset.y = 5_240
        place.laidOut(in: scroll, from: 5_200, endIsHeld: true)
        XCTAssertEqual(scroll.contentOffset.y, 27_175 - 800, accuracy: 1)
    }

    /// Both changes stand above the last rows, as a chat's estimated ones are measured, or the room under them changes too as the
    /// composer comes: an opened chat was shown some 20,000 pt off its end for up to a second.
    func testAnOpenedChatStaysAtItsEndThroughEveryChangeOfOnePass() {
        for (above, followed, room): (CGFloat, CGFloat, CGFloat) in [(20_469, 16_191, 0), (33_477, -79, -79), (33_477, 0, 79)] {
            let scroll: UIScrollView = UIScrollView()
            scroll.contentInset.bottom = 144
            let (_, place) = laidOut([("a", 3_000), ("b", 900)], in: scroll, endIsHeld: true) { $0.contentSize.height + 144 - 800 }
            let before: CGFloat = scroll.contentOffset.y
            stand([("a", above), ("b", 900)], in: scroll, place)
            scroll.contentInset.bottom += room
            scroll.contentOffset.y = before + followed
            place.laidOut(in: scroll, from: before, endIsHeld: true)
            let end: CGFloat = scroll.contentSize.height + scroll.contentInset.bottom - 800
            XCTAssertEqual(scroll.contentOffset.y, end, accuracy: 1, "\(above), \(followed), \(room)")
        }
    }

    /// A chat that follows and is still on its way to its end is left to the scroll that takes it there.
    func testAPageOnItsWayToTheEndIsNotTakenThere() {
        let (scroll, place) = laidOut([("a", 3_000), ("b", 3_000)], endIsHeld: true) { _ in 2_000 }
        stand([("a", 3_500), ("b", 3_000)], in: scroll, place)
        place.laidOut(in: scroll, from: 2_000, endIsHeld: true)
        XCTAssertEqual(scroll.contentOffset.y, 2_000, accuracy: 1)
    }

    /// Rows above and below what is read got shorter in one pass, and the scroll view was pulled back to the new end: the page
    /// does not leave it.
    func testThePageDoesNotLeaveAShorterTranscript() {
        let (scroll, place) = laidOut([("a", 3_000), ("b", 2_400), ("c", 600)], endIsHeld: false) { $0.contentSize.height - 800 }
        stand([("a", 2_900), ("b", 2_400), ("c", 300)], in: scroll, place)
        scroll.contentOffset.y = 4_800
        place.pageWent(-400, pulled: true)
        place.laidOut(in: scroll, from: 5_200, endIsHeld: false)
        XCTAssertEqual(scroll.contentOffset.y, 4_800, accuracy: 1)
    }

    /// Older rows join and the lazy stack makes its rows anew, while the last row is being written and another comes under it with
    /// the line of the work: only the join moves the page.
    func testWhatIsWrittenAsOlderRowsJoinMovesNothing() {
        let (scroll, place) = laidOut([("a", 90), ("b", 2_000), ("c", 90)], endIsHeld: false) { _ in 40 }
        place.first(was: "a", of: ["y", "z", "a", "b", "c", "d"])
        place.goes("a")
        place.goes("b")
        place.stands("c", at: CGRect(x: 0, y: 5_690, width: 400, height: 150))
        place.stands("d", at: CGRect(x: 0, y: 5_840, width: 400, height: 400))
        scroll.contentSize.height = 6_290
        place.laidOut(in: scroll, from: 40, endIsHeld: false)
        XCTAssertEqual(scroll.contentOffset.y, 3_640, accuracy: 1)
    }

    /// The row being read is written on as older rows join: as the last one, and with another under it.
    func testARowThatGrowsWhileItIsReadMovesNothingAsOlderRowsJoin() {
        for under: [(String, CGFloat)] in [[], [("c", 90)]] {
            let (scroll, place) = laidOut([("a", 3_000), ("b", 2_000)] + under, endIsHeld: false) { _ in 3_500 }
            place.first(was: "a", of: ["z", "a", "b"] + under.map(\.0))
            stand([("z", 1_000), ("a", 3_000), ("b", 2_040)] + under, in: scroll, place)
            place.laidOut(in: scroll, from: 3_500, endIsHeld: false)
            XCTAssertEqual(scroll.contentOffset.y, 4_500, accuracy: 1, "with \(under.count) under it")
        }
    }

    /// Find in chat closes on a match among the rows it had drawn: those that are left do not take the page along, and the scroll
    /// view pulls it back to their end.
    func testRowsThatGoFromTheScreenMoveNothing() {
        let (scroll, place) = laidOut([("y", 6_000), ("z", 3_000), ("a", 900), ("b", 900)], endIsHeld: false) { _ in 6_500 }
        place.first(was: "a", of: ["y", "z", "a", "b"])
        place.first(was: "y", of: ["a", "b"])
        place.goes("y")
        place.goes("z")
        stand([("a", 900), ("b", 900)], in: scroll, place)
        scroll.contentOffset.y = 1_000
        place.laidOut(in: scroll, from: 6_500, endIsHeld: false)
        XCTAssertEqual(scroll.contentOffset.y, 1_000, accuracy: 1)
    }

    private final class Gliding: UIScrollView { override var isDecelerating: Bool { true } }

    /// The scroll view follows some corrections of the lazy stack itself, as the rows tell that they moved, in whichever order:
    /// moved here too, the page ran off by as much again. Others it leaves alone. What the glide goes beside that is the owner's.
    func testAPageThatFollowedItselfIsNotMovedAgain() {
        let steps: [(before: [CGFloat], after: [CGFloat], stands: CGFloat)] = [
            ([-40], [2_000], 5_060), ([-40, 2_000], [], 5_060), ([2_000], [-57], 5_043), ([-40], [-57], 5_003),
        ]
        for (before, after, stands) in steps {
            let (scroll, place) = laidOut([("a", 3_000), ("b", 900), ("c", 900), ("d", 900)], in: Gliding(), endIsHeld: false) { _ in 3_100 }
            func goes(_ way: CGFloat) {
                scroll.contentOffset.y += way
                place.pageWent(way)
            }
            before.forEach(goes)
            // The row under the one being read grows too, and those below it stand further down than the page went.
            stand([("a", 5_000), ("b", 900), ("c", 1_400), ("d", 900)], in: scroll, place)
            after.forEach(goes)
            place.laidOut(in: scroll, from: 3_100, endIsHeld: false)
            XCTAssertEqual(scroll.contentOffset.y, stands, accuracy: 1, "\(before), then \(after)")
        }
    }

    private final class Animating: UIScrollView { override var isScrollAnimating: Bool { true } }

    /// A tap on the status bar takes the chat to its top, over rows that are measured as it passes them. Moved for them too, the
    /// page stood 228 to 1,347 pt off its way for a frame, in three taps of four from the middle of a long chat.
    func testAScrollOfTheScrollViewsOwnIsLeftToIt() {
        for (endIsHeld, start): (Bool, CGFloat) in [(true, 5_200), (false, 3_600)] {
            let (scroll, place) = laidOut([("a", 3_000), ("b", 3_000)], in: Animating(), endIsHeld: endIsHeld) { _ in start }
            scroll.contentOffset.y = start - 4
            place.pageWent(-4)
            stand([("a", 5_000), ("b", 3_000)], in: scroll, place)
            place.laidOut(in: scroll, from: start - 4, endIsHeld: endIsHeld)
            XCTAssertEqual(scroll.contentOffset.y, start - 4, accuracy: 1, "the end is held: \(endIsHeld)")
        }
    }

    private final class Tapped: UIScrollView {
        var goes: Bool = false
        override var isScrollAnimating: Bool { goes }
    }

    /// A scroll view with the view that holds the place behind rows of given heights, each pass of their layout made by hand.
    @MainActor
    private final class Passes {
        let scroll: Tapped = Tapped(frame: CGRect(x: 0, y: 0, width: 400, height: 860))
        let place: TranscriptPlace = TranscriptPlace()
        private let window: UIWindow
        private let held: UIHostingController<HoldsTranscriptPlace>

        init() throws {
            window = UIWindow(windowScene: try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first))
            held = UIHostingController(rootView: HoldsTranscriptPlace(place: place, endIsHeld: { false }, seek: { _ in }))
            scroll.contentInsetAdjustmentBehavior = .never
            window.addSubview(scroll)
            scroll.addSubview(held.view)
            window.isHidden = false
        }

        /// One pass: the rows tell where they stand, but for the first `silent` ones, the content takes its size, with what comes after it, and
        /// the view behind is laid out.
        func laidOut(width: CGFloat, _ heights: [CGFloat], silent: Int = 0, behind: CGFloat? = nil, then goesOn: () -> Void = {}) {
            for (at, height) in heights.enumerated().dropFirst(silent) {
                place.stands(String(at), at: CGRect(x: 0, y: heights[..<at].reduce(0, +), width: width, height: height))
            }
            scroll.contentSize = CGSize(width: width, height: heights.reduce(0, +))
            goesOn()
            held.view.frame = CGRect(origin: .zero, size: CGSize(width: behind ?? width, height: scroll.contentSize.height))
            window.layoutIfNeeded()
        }

        func ends() { window.isHidden = true }
    }

    /// The status bar is tapped in the moments after a turn: the page is not taken back to what was read.
    func testAScrollThatBeginsEndsWhatATurnPutsBack() throws {
        let passes: Passes = try Passes()
        defer { passes.ends() }
        passes.laidOut(width: 400, [3_000, 1_000, 3_000])
        passes.scroll.contentOffset.y = 3_500
        passes.laidOut(width: 800, [1_500, 400, 1_500])
        XCTAssertEqual(passes.scroll.contentOffset.y, 1_700, accuracy: 1, "half-way down the second row, as before the turn")
        passes.scroll.goes = true
        passes.scroll.contentOffset.y = 900
        passes.scroll.goes = false
        passes.laidOut(width: 800, [1_510, 400, 1_500])
        XCTAssertEqual(passes.scroll.contentOffset.y, 900, accuracy: 1, "where the scroll went")
    }

    /// At the chat's end with no anchor that holds it, as while a thumb rests on the chat or a step stands open: the end stays on the screen.
    func testAPageAtTheEndStaysThereInATurn() throws {
        let passes: Passes = try Passes()
        defer { passes.ends() }
        passes.laidOut(width: 800, [1_500, 400, 1_500])
        passes.scroll.contentOffset.y = 3_400 - 860
        passes.laidOut(width: 400, [3_000, 1_000, 3_000])
        XCTAssertEqual(passes.scroll.contentOffset.y, 7_000 - 860, accuracy: 1, "upright")
        passes.laidOut(width: 800, [1_500, 400, 1_500])
        XCTAssertEqual(passes.scroll.contentOffset.y, 3_400 - 860, accuracy: 1, "on its side again")
        // Words written at the end take the page along for the turn's second alone, and do not make it longer: one may read an opened step.
        for written: CGFloat in [1_600, 1_700] {
            RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.6))
            passes.laidOut(width: 800, [1_500, 400, written])
        }
        XCTAssertEqual(passes.scroll.contentOffset.y, 3_500 - 860, accuracy: 1, "the end as it was in the turn's second")
    }

    /// A busy phone lays the chat out once more in the middle of its turn, with the page pulled back to the new end already and the view behind the
    /// rows as wide as before: what is read was asked anew there, and the chat of page 21 showed page 6.
    func testWhatWasReadIsAskedOnceInATurn() throws {
        let passes: Passes = try Passes()
        defer { passes.ends() }
        passes.laidOut(width: 400, [3_000, 1_000, 3_000])
        passes.scroll.contentOffset.y = 3_500
        passes.laidOut(width: 800, [1_500, 400, 1_500], behind: 400)
        passes.laidOut(width: 800, [1_200, 400, 1_500])
        XCTAssertEqual(passes.scroll.contentOffset.y, 1_400, accuracy: 1, "half-way down the second row, as before the turn")
    }

    /// The lazy stack keeps rows that it does not show, and those do not tell where they went as it estimates the rows above shorter: the last rows
    /// stand in their places then. What is read is the one that told, or a turn took the chat from page 22 to page 7.
    func testARowThatTellsNothingGivesWayToTheOneInItsPlace() throws {
        let passes: Passes = try Passes()
        defer { passes.ends() }
        passes.laidOut(width: 400, [2_000, 6_000, 1_000, 3_000])
        passes.scroll.contentOffset.y = 8_500
        passes.laidOut(width: 400, [500, 2_500, 1_000, 3_000], silent: 2)
        XCTAssertEqual(passes.scroll.contentOffset.y, 3_500, accuracy: 1, "half-way down the third row")
        passes.laidOut(width: 800, [1_000, 3_000, 400, 1_500])
        XCTAssertEqual(passes.scroll.contentOffset.y, 4_200, accuracy: 1, "half-way down the third row, as before the turn")
    }

    /// The rows above are measured in steps after a turn, close above the end: in one pass the scroll view pulls the page back to the end of each
    /// shorter content, and SwiftUI a little further, to an end that leaves the room under the rows out.
    func testWhatIsReadStaysAsTheEndComesUpPastIt() throws {
        let passes: Passes = try Passes()
        defer { passes.ends() }
        passes.scroll.contentInset.bottom = 130
        passes.laidOut(width: 400, [10_000, 1_000, 1_500])
        passes.scroll.contentOffset.y = 10_500
        passes.laidOut(width: 400, [7_800, 1_000, 1_500]) {
            passes.scroll.contentOffset.y -= 52
        }
        XCTAssertEqual(passes.scroll.contentOffset.y, 8_300, accuracy: 1, "half-way down the second row")
        XCTAssertEqual(passes.place.takeMoved(), 8_300 - 10_500, "none of it is the owner's scroll")
    }

    /// Nor should it ever follow older rows that join.
    func testAJoinTheScrollViewKeptIsNotMovedAgain() {
        let (scroll, place) = laidOut([("a", 700), ("b", 2_000)], in: Gliding(), endIsHeld: false) { _ in 605 }
        place.first(was: "a", of: ["z", "a", "b"])
        place.pageWent(10_800)
        stand([("z", 10_800), ("a", 700), ("b", 2_000)], in: scroll, place)
        place.pageWent(-57)
        scroll.contentOffset.y = 11_348
        place.laidOut(in: scroll, from: 605, endIsHeld: false)
        XCTAssertEqual(scroll.contentOffset.y, 11_348, accuracy: 1)
    }

    /// Forty older messages take the phone some 80 ms to lay out, and the glide goes on in that time: it moved the page after the
    /// content's height had changed, which was taken for a scroll that was meant, and the page showed messages 10,800 pt further up.
    func testAGlideThatMovesThePageAsOlderRowsJoinGoesOn() {
        let (scroll, place) = laidOut([("a", 700), ("b", 2_000)], in: Gliding(), endIsHeld: false) { _ in 605 }
        place.first(was: "a", of: ["z", "a", "b"])
        stand([("z", 10_800), ("a", 700), ("b", 2_000)], in: scroll, place)
        scroll.contentOffset.y = 548
        place.laidOut(in: scroll, from: 605, endIsHeld: false)
        XCTAssertEqual(scroll.contentOffset.y, 11_348, accuracy: 1)
        XCTAssertEqual(place.takeMoved(), 10_800, "the glide's part is the owner's")
    }

    /// Once the rows have told where they stand after a join, one that tells nothing has not moved: a new last row moves nothing.
    func testARowThatComesAtTheEndAfterAJoinMovesNothing() {
        let (scroll, place) = laidOut([("a", 90), ("b", 2_000)], endIsHeld: false) { _ in 40 }
        place.first(was: "a", of: ["z", "a", "b"])
        stand([("z", 1_000), ("a", 90), ("b", 2_000)], in: scroll, place)
        place.laidOut(in: scroll, from: 40, endIsHeld: false)
        XCTAssertEqual(scroll.contentOffset.y, 1_040, accuracy: 1)
        place.stands("c", at: CGRect(x: 0, y: 3_090, width: 400, height: 400))
        scroll.contentSize.height = 3_490
        place.laidOut(in: scroll, from: 1_040, endIsHeld: false)
        XCTAssertEqual(scroll.contentOffset.y, 1_040, accuracy: 1)
    }

    /// The follow reads the offset in whole points: what was moved here is told as those say it, or a rest of a point would be
    /// taken for the owner's scroll up, which ends the follow.
    func testWhatWasMovedIsToldAsTheFollowReadsIt() {
        let (scroll, place) = laidOut([("a", 3_000), ("b", 3_000)], endIsHeld: false) { _ in 3_100 + 2.0 / 3 }
        let before: Int = Int(scroll.contentOffset.y.rounded())
        stand([("a", 3_037 + 2.0 / 3), ("b", 3_000)], in: scroll, place)
        place.laidOut(in: scroll, from: scroll.contentOffset.y, endIsHeld: false)
        XCTAssertEqual(scroll.contentOffset.y, 3_138 + 1.0 / 3, accuracy: 1)
        XCTAssertEqual(place.takeMoved(), Int(scroll.contentOffset.y.rounded()) - before)
    }

    private func shown(_ page: Page, @ViewBuilder stack: @escaping (AnyView) -> some View) throws -> (UIWindow, UIScrollView) {
        let scene: UIWindowScene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window: UIWindow = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: Transcript(page: page, stack: stack))
        window.makeKeyAndVisible()
        window.layoutIfNeeded()
        func scrolls(in view: UIView) -> [UIScrollView] { ((view as? UIScrollView).map { [$0] } ?? []) + view.subviews.flatMap(scrolls) }
        let scroll: UIScrollView = try XCTUnwrap(scrolls(in: window).first)
        laidOut(page, scroll)
        // At its end, which no anchor holds here, as none does under a finger.
        scroll.contentOffset.y = scroll.contentSize.height + scroll.adjustedContentInset.bottom - scroll.bounds.height
        return (window, scroll)
    }

    /// Runs until the content is as tall as the page's rows: what follows a change of it is in the same layout pass.
    private func laidOut(_ page: Page, _ scroll: UIScrollView) {
        let height: CGFloat = page.rows.map(\.height).reduce(0, +)
        let deadline: Date = Date(timeIntervalSinceNow: 5)
        repeat { RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.02)) } while abs(scroll.contentSize.height - height) > 1 && Date() < deadline
        XCTAssertEqual(scroll.contentSize.height, height, accuracy: 1)
    }
}
