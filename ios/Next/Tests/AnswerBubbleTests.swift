import SwiftUI
import UIKit
import XCTest

@testable import DotEngine
@testable import DotNext

/// Items 3506 and 3801: a message's bubble hugs its words up to its share of the row at every text size, keeps room for
/// the owner's ticks, and wears its tail on the last of a side's run.
@MainActor
final class AnswerBubbleTests: XCTestCase {
    private let rowWidth: CGFloat = 360
    private let long: String = String(
        repeating: "Dot read the three files, ran the tests twice and found the failing case in the parser. ", count: 8)

    /// Item 4454: nobody but VoiceOver is told in the bubble when a message was written; the ticks stay.
    func testAMessageHasItsTimeWithVoiceOverAlone() {
        let sent: PendingMessage = PendingMessage(key: "k", text: "Tamam", kind: .queue, at: 7, delivery: .sending)
        let mine: TranscriptItem = .owner(id: "p:k", text: "Tamam", delivery: .sending, files: [])
        let chat: ChatProjection = ChatProjection(threadId: "thr")
        XCTAssertEqual(messageStamp(of: mine, in: chat, pending: [sent], readsOut: false), MessageStamp(time: nil, ticks: .waiting))
        XCTAssertEqual(messageStamp(of: mine, in: chat, pending: [sent], readsOut: true), MessageStamp(time: 7, ticks: .waiting))
        let run: String = "run_a"
        let ended: EventRecord = EventRecord(id: 3, runId: run, ts: 9, kind: "run_finished", data: ["status": .string("done")])
        let done: ChatProjection = ChatReducer.frame(chat, .event(ended), connection: chat.marks.connection).0
        let answer: TranscriptItem = .answer(id: "r:\(run)", text: "Done.", writing: false, endedAt: 9)
        XCTAssertNil(messageStamp(of: answer, in: done, pending: [], readsOut: false))
        XCTAssertEqual(messageStamp(of: answer, in: done, pending: [], readsOut: true), MessageStamp(time: 9, ticks: nil))
    }

    /// The chat hands a time on with VoiceOver alone (item 4454): it is a small line under the words then.
    func testATimeForVoiceOverStandsUnderDotsWords() {
        let stamp: MessageStamp = MessageStamp(time: 1_796_229_800, ticks: nil)
        for size in [DynamicTypeSize.large, .accessibility3] {
            for words in ["Done.", long] {
                let more: CGFloat = dotBubble(words, stamp: stamp, size: size).height - dotBubble(words, stamp: nil, size: size).height
                XCTAssertGreaterThan(more, 8, "\(size): the time has a line of its own")
                XCTAssertLessThan(more, TypeRole.body.scaled(at: size).lineHeight, "\(size): a small one")
            }
        }
    }

    /// What the accessibility audit lets pass in the lowest rows of Home (item 4293): that they grow is measured here.
    func testABotsNameAndItsLineGrowInEveryStateOfARow() {
        let states: [RowState] = [.needsYou, .waitingOnHelpers(2), .working, .waiting("sh watch.sh"), .rest]
        for face in TextFace.allCases {
            let texts: [(String, AnyView)] = [("name", AnyView(Text(verbatim: "Writer").font(BotRowView.titleFont(face))))]
                + states.map { state in
                    ("\(state)", AnyView(RowStateLine(state: state, preview: "Drafts the mails", lineLimit: 1).font(BotRowView.lineFont(face))))
                }
            for (name, text) in texts {
                let heights: [CGFloat] = [DynamicTypeSize.large, .xxxLarge, .accessibility3].map { measured(text.fixedSize(), width: 2000, size: $0).height }
                XCTAssertGreaterThan(heights[1], heights[0] + 3, "\(face), \(name): the largest usual size")
                XCTAssertGreaterThan(heights[2], heights[1] + 8, "\(face), \(name): an accessibility size")
            }
        }
    }

    /// A chat under a bot's row on Home cut its title after two lines at the accessibility sizes (item 4453).
    func testABranchShowsItsWholeTitleAtAnAccessibilitySize() throws {
        func height(_ title: String) throws -> CGFloat {
            let json: String = """
                {"summary":{"id":"a","title":"\(title)","source":"ui","created_at":1,"updated_at":1,"pinned_at":null,
                "run_count":1,"latest_run_id":"run_a","latest_status":"running","latest_created_at":1,"unread":false,
                "actor_id":null,"last_message":"","last_role":"assistant"},"revision":1,"asks":1}
                """
            let row: ThreadRow = try JSONDecoder().decode(ThreadRow.self, from: Data(json.utf8))
            return measured(BranchWords(chat: ChatRowModel(row: row, now: .now, bots: [])), width: 240, size: .accessibility3).height
        }
        let line: CGFloat = TypeRole.body.scaled(at: .accessibility3).lineHeight
        XCTAssertGreaterThan(try height("Check the dentist's free slots on their booking page"), try height("Check") + 3 * line)
    }

    func testYourTicksShareTheLastLineWhileThereIsRoomAndNeverCoverTheWords() {
        let stamp: MessageStamp = MessageStamp(time: nil, ticks: .seen)
        let line: CGFloat = TypeRole.body.scaled(at: .large).lineHeight
        XCTAssertEqual(ownerBubble("Tamam", stamp: stamp), ownerBubble("Tamam", stamp: nil), accuracy: 1)
        // Two narrow letters longer at a time: the ticks add nothing or one small line, and do add it for a line that is
        // nearly full. The room they need is narrower than a word, so a word at a time passes over it.
        var added: Set<Bool> = []
        for letters in stride(from: 0, through: 60, by: 2) {
            let words: String = "Words to fill a line " + String(repeating: "l", count: letters)
            let more: CGFloat = ownerBubble(words, stamp: stamp) - ownerBubble(words, stamp: nil)
            XCTAssertTrue(more > -1 && more < line + 1, "\(letters) letters: \(more)")
            added.insert(more > 1)
        }
        XCTAssertEqual(added, [true, false])
        // At AX3 the ticks are as tall as a line of the words: they stand under them, never on the last line (item 4151).
        let ax: CGFloat = measured(
            UserBubble(text: "Morning would be better").environment(\.messageStamp, stamp).environment(AppModel()),
            width: rowWidth, size: .accessibility3).height
        let plain: CGFloat = measured(
            UserBubble(text: "Morning would be better").environment(AppModel()),
            width: rowWidth, size: .accessibility3).height
        XCTAssertGreaterThan(ax, plain + 8, "AX3: the ticks have a line of their own")
    }

    /// The tags of a sent bubble are hidden from VoiceOver, so no UI test sees them: the row they add is measured.
    func testAMentionedBotsTagStandsOverTheWordsAndAnUnknownNamesDoesNot() {
        let model: AppModel = AppModel()
        model.agents = [
            AgentSummary(
                record: AgentRecord(
                    id: "ag_scout", name: "Scout", role: "", instructions: "", effort: nil, approvals: nil, tools: [], createdAt: 0, updatedAt: 0,
                    look: nil, pausedAt: nil, refuses: nil),
                home: nil, load: nil)
        ]
        func height(_ words: String) -> CGFloat {
            measured(UserBubble(text: words).environment(model), width: rowWidth, size: .large).height
        }
        let plain: CGFloat = height("Scout look here")
        XCTAssertGreaterThan(height("@Scout look here"), plain + 16, "the bot's tag has a row of its own")
        XCTAssertEqual(height("@Nobody look here"), plain, accuracy: 1, "a name nobody has stays plain words")
    }

    func testOnlyTheLastOfASidesRunWearsTheTailAndAStepEndsTheRun() {
        func owner(_ id: String) -> TranscriptBlock { .item(.owner(id: id, text: "Hi", delivery: nil, files: [])) }
        func dot(_ id: String, _ text: String) -> TranscriptBlock { .item(.answer(id: id, text: text, writing: false, endedAt: nil)) }
        let places: [String: BubblePlace] = bubblePlaces([
            owner("u:1"), owner("s:2"), dot("a:3", "One"), .steps([.thought(id: "t:4", text: "Hm", live: false)]), dot("a:5", "Two"),
            dot("a:6", "Three"), dot("w:7", " "),
        ])
        XCTAssertEqual(places["u:1"], BubblePlace(joined: false, tail: false))
        XCTAssertEqual(places["s:2"], BubblePlace(joined: true, tail: true))
        XCTAssertEqual(places["a:3"], .alone)
        XCTAssertEqual(places["a:5"], BubblePlace(joined: false, tail: false))
        XCTAssertEqual(places["a:6"], BubblePlace(joined: true, tail: true), "words not come yet are no bubble")
        XCTAssertNil(places["w:7"])
        XCTAssertNil(places["steps:t:4"])
    }

    func testTheTailReachesPastTheBubbleOnItsOwnSideAlone() {
        let rect: CGRect = CGRect(x: 0, y: 0, width: 120, height: 40)
        let mine: CGRect = BubbleShape(edge: .trailing, tail: true).path(in: rect).boundingRect
        XCTAssertEqual(mine.maxX, rect.maxX + BubbleShape.reach, accuracy: 0.5)
        XCTAssertEqual(mine.minX, rect.minX, accuracy: 0.5)
        let dots: CGRect = BubbleShape(edge: .leading, tail: true).path(in: rect).boundingRect
        XCTAssertEqual(dots.minX, rect.minX - BubbleShape.reach, accuracy: 0.5)
        XCTAssertEqual(dots.maxX, rect.maxX, accuracy: 0.5)
        XCTAssertEqual(BubbleShape(edge: .trailing, tail: false).path(in: rect).boundingRect.maxX, rect.maxX, accuracy: 0.5)
    }

    private func dotBubble(_ text: String, stamp: MessageStamp?, size: DynamicTypeSize) -> CGSize {
        measured(
            DotBubble(blank: false) { AnswerWords(text: AttributedString(text)) }
                .environment(\.messageStamp, stamp).environment(AppModel()),
            width: rowWidth, size: size)
    }

    private func ownerBubble(_ text: String, stamp: MessageStamp?) -> CGFloat {
        measured(UserBubble(text: text).environment(\.messageStamp, stamp).environment(AppModel()), width: rowWidth, size: .large).height
    }

    func testAnswerWordsHugInTheBubbleAndFillTheColumnOutsideIt() {
        let model: AppModel = AppModel()
        let font: UIFont = ProseColumn.bodyFont(.large)
        let cap: CGFloat = rowWidth * Metric.answerBubbleFraction
        let inner: CGFloat = cap - 2 * BubblePadding.horizontal
        let shortText: String = "Done."
        let huggingShort: CGSize = measured(
            AnswerWords(text: AttributedString(shortText))
                .environment(\.answerHugsWords, true)
                .environment(model),
            width: inner, size: .large)
        XCTAssertLessThan(huggingShort.width, 100, "a short answer stays its words' width inside the bubble")
        XCTAssertLessThan(huggingShort.width, inner / 2, "the bubble hugs far inside its cap")
        let huggingLong: CGSize = measured(
            AnswerWords(text: AttributedString(long))
                .environment(\.answerHugsWords, true)
                .environment(model),
            width: inner, size: .large)
        XCTAssertLessThanOrEqual(huggingLong.width, inner + 1, "a long answer wraps at the bubble's inner width")
        XCTAssertGreaterThan(huggingLong.width, inner * 0.85, "a long answer fills the bubble's share of the row")
        XCTAssertGreaterThan(huggingLong.height, font.lineHeight * 2, "a long answer grows taller in the bubble")
        let plainShort: CGSize = measured(
            AnswerWords(text: AttributedString(shortText))
                .environment(\.answerHugsWords, false)
                .environment(model),
            width: inner, size: .large)
        XCTAssertEqual(plainShort.width, inner, accuracy: 1, "outside a bubble the words fill the column")
    }

    private func measured<V: View>(_ view: V, width: CGFloat, size: DynamicTypeSize) -> CGSize {
        let host: UIHostingController<AnyView> = UIHostingController(rootView: AnyView(view.dynamicTypeSize(size)))
        return host.sizeThatFits(in: CGSize(width: width, height: CGFloat.greatestFiniteMagnitude))
    }
}
