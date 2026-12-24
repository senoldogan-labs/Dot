import DotEngine
import SwiftUI
import UIKit

// A side question (`/btw`) and its answer (item 4068): a sheet that holds a long answer whole, and a line over the
// composer that opens the latest one again. The Mac keeps each as events of the run (`agent.aside`), so the phone only
// holds the chat's latest, in the chat's screen.

/// A side question and the run's answer, or why there is none.
struct SideAnswer: Identifiable, Equatable {
    let question: String
    let answer: String
    var id: String { question + answer }
}

/// The first words of a side answer for its line: the first block that has words, its Markdown read away, on one line.
/// Pure.
func sideAnswerFirstWords(_ answer: String) -> String {
    let words: [String] = markdownBlocks(answer).compactMap { (block: MarkdownBlock) -> String? in
        switch block {
        case .heading(_, let text), .paragraph(let text), .listItem(_, _, let text), .quote(let text), .code(_, let text): text
        case .table(let header, _): header.joined(separator: " ")
        case .rule: nil
        }
    }
    let first: String = words.first ?? ""
    let plain: String = (try? answerText(markdown: first)).map { String($0.characters) } ?? first
    return plain.split(whereSeparator: \.isWhitespace).joined(separator: " ")
}

/// The latest side answer over the composer: "Side answer" and its first words on the composer's glass; a tap opens it
/// again. At the accessibility sizes the words take a line of their own.
struct SideAnswerLine: View {
    let side: SideAnswer
    let open: () -> Void
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize

    var body: some View {
        let title = Text(String(localized: "Side answer", comment: "Title of the sheet with a /btw answer and of the line over the composer that opens it again"))
            .fontWeight(.medium).foregroundStyle(Tone.text)
        let words = Text(verbatim: sideAnswerFirstWords(side.answer)).foregroundStyle(Tone.secondary).lineLimit(1)
        Button(action: open) {
            Group {
                if dynamicTypeSize.isAccessibilitySize {
                    VStack(alignment: .leading, spacing: 0) {
                        title
                        words
                    }
                } else {
                    HStack(spacing: Space.xs) {
                        title.fixedSize()
                        words
                    }
                }
            }
            .textRole(.footnote)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, Space.m)
            .padding(.vertical, Space.xs)
            .frame(minHeight: Metric.hit)
            .composerGlass(in: rounded(Radius.inner))
            .contentShape(rounded(Radius.inner))
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("composer.sideAnswer")
    }
}

/// The side question over its answer, drawn as an answer in the chat is, with a copy of the answer's words. Half height
/// first, the whole screen on a drag.
struct SideAnswerSheet: View {
    let side: SideAnswer
    let close: () -> Void
    @State private var copies: Int = 0
    @State private var showsCopied: Bool = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.m) {
                Text(verbatim: side.question).textRole(.footnote).foregroundStyle(Tone.secondary).textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityIdentifier("sideAnswer.question")
                AnswerBody(markdown: side.answer, writing: false)
            }
            .padding(Space.gutter)
        }
        .accessibilityIdentifier("sideAnswer.sheet")
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button {
                    UIPasteboard.general.string = side.answer
                    copies += 1
                    showsCopied = true
                } label: {
                    AppLabel(
                        showsCopied
                            ? String(localized: "Copied", comment: "Code block header after a copy")
                            : String(localized: "Copy", comment: "Code block header button that copies the code"),
                        systemImage: showsCopied ? "checkmark" : "doc.on.doc", textStyle: .body)
                }
                .haptic(.light, trigger: copies)
            }
        }
        .task(id: copies) {
            guard copies > 0 else { return }
            do { try await Task.sleep(for: .seconds(1.6)) } catch { return }
            showsCopied = false
        }
        .inspectorSheet(title: String(localized: "Side answer", comment: "Title of the sheet with a /btw answer and of the line over the composer that opens it again"), close: close)
    }
}
