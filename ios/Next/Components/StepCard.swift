import DotEngine
import SwiftUI

/// What a step was asked and what it said, in one card under its row (item 3999): a command after its `$`, coloured, at
/// most four lines until "Show more"; under a hairline its output, which opens at its end, where a command says how it
/// went. Any other call has its arguments over its answer.
struct StepCard: View {
    let entry: ToolEntry
    /// The monospaced size chosen in Settings › Appearance; 0 keeps the role's own.
    let points: Double

    private var isCommand: Bool { !entry.command.isEmpty }

    var body: some View {
        let asked: String = isCommand ? entry.command : entry.args
        // A command at work shows the end of what it printed so far (item 4021), until its result brings the whole.
        let said: String = !isCommand ? stepOutput(entry) : entry.state == .running ? entry.printed : commandSaid(entry.output)
        AskedCard(asked: asked, isCommand: isCommand, said: said, points: points)
    }
}

/// The card itself: what was asked over what came of it, either left out when empty. A step's, and what the chat waits on
/// (`WaitingLine`, item 4413).
struct AskedCard: View {
    let asked: String
    let isCommand: Bool
    let said: String
    let points: Double

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if !asked.isEmpty {
                StepAsked(text: asked, isCommand: isCommand, points: points)
                    .background(Tone.nested)
            }
            if !said.isEmpty {
                if !asked.isEmpty { Rectangle().fill(Tone.separator).frame(height: Metric.hair) }
                OutputText(
                    text: said, role: .code, points: points, ink: Tone.secondary, anchorsAtEnd: isCommand,
                    maxHeight: Metric.toolDetailMax)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Tone.chatCard)
        .clipShape(rounded(Radius.inner))
        .overlay { rounded(Radius.inner).strokeBorder(Tone.separator, lineWidth: Metric.hair) }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("step.card")
    }
}

/// What a command wrote, without the line the Mac puts over it when the command went well ("[exit 0 in 1.0s]"): the row
/// already says that it is done. A failed command keeps its line, which says how it failed. Pure.
func commandSaid(_ output: String) -> String {
    guard let line = output.prefixMatch(of: /\[exit 0 in [0-9.]+s\]\n?/) else { return output }
    return String(output[line.range.upperBound...])
}

/// The head of a step's card: four lines of what was asked, the rest behind "Show more".
private struct StepAsked: View {
    let text: String
    let isCommand: Bool
    let points: Double
    @State private var whole: Bool = false
    @State private var fullHeight: CGFloat = 0
    @State private var shownHeight: CGFloat = 0

    /// A text too long to lay out whole on the chance that it fits (`OutputBox.isLong`): it never does.
    private var isLong: Bool { OutputBox.isLong(text) }
    private var isCut: Bool { isLong || fullHeight > shownHeight + 1 }

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            if isCommand {
                Text(verbatim: "$").textRole(.code).modifier(MonoSize(points: points)).foregroundStyle(Tone.tertiary)
                    .padding(.leading, Space.s).padding(.top, Space.s)
                    .accessibilityHidden(true)
            }
            VStack(alignment: .leading, spacing: 0) {
                if whole, isLong {
                    LongOutputText(text: text, role: .code, points: points, anchorsAtEnd: false).frame(height: Metric.toolDetailMax)
                } else {
                    words.lineLimit(whole ? nil : 4)
                        .textSelection(.enabled)
                        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { height in if !whole { shownHeight = height } }
                        .background(alignment: .top) {
                            if !isLong {
                                words.fixedSize(horizontal: false, vertical: true).hidden().accessibilityHidden(true)
                                    .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { fullHeight = $0 }
                            }
                        }
                        .padding(Space.s)
                }
                if isCut {
                    Button { whole.toggle() } label: {
                        Text(
                            whole
                                ? String(localized: "Show less", comment: "Under a step's long command: folds it again")
                                : String(localized: "Show more", comment: "Under the first lines of a step's long command: shows all of it")
                        )
                        .textRole(.label).foregroundStyle(Tone.secondary)
                        .padding(.horizontal, Space.s)
                        .frame(minWidth: Metric.hit, minHeight: Metric.hit, alignment: .leading)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .padding(.top, -Space.s)
                    .accessibilityIdentifier("step.card.more")
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var words: some View {
        Text(isCommand && !isLong ? colouredCommand(text) : AttributedString(isLong ? String(text.prefix(1200)) : text))
            .textRole(.code).modifier(MonoSize(points: points)).foregroundStyle(isCommand ? Tone.text : Tone.secondary)
            .frame(maxWidth: .infinity, alignment: .leading)
            .multilineTextAlignment(.leading)
    }
}

/// A command with a changed file's colours for a shell script. Pure.
func colouredCommand(_ command: String) -> AttributedString {
    var out: AttributedString = AttributedString()
    let lines: [[CodeToken]] = highlightLines(command.components(separatedBy: "\n"), language: .shell)
    for (index, tokens) in lines.enumerated() {
        if index > 0 { out += AttributedString("\n") }
        for token in tokens {
            var piece: AttributedString = AttributedString(token.text)
            piece.foregroundColor = ChangeTone.of(token.kind)
            out += piece
        }
    }
    return out
}

/// The pictures of steps in the chat (item 3999): one alone as large as the words beside it allow, several as one stack
/// with the newest in front (item 4362), as the pictures of a message and those a run made. A tap shows a picture whole.
struct PictureStrip: View {
    let names: [String]

    var body: some View {
        Group {
            if names.count == 1, let name = names.first {
                picture(name, size: .alone).frame(maxWidth: .infinity, alignment: .leading)
            } else {
                RunPictureStack(names: names.reversed()).frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(String(localized: "Pictures of the work", comment: "VoiceOver: the strip of the pictures a run's steps gave back, in the chat"))
        .accessibilityIdentifier("steps.pictures")
    }

    private func picture(_ name: String, size: ThumbSize) -> some View {
        DaemonImageThumb(name: name, label: String(localized: "Screenshot", comment: "VoiceOver: a screenshot a tool step returned"), size: size)
    }
}

/// How large one picture stands in the chat: what a run made at one height, a very wide or narrow one cut to a tile
/// (`width`), and what it saw as it worked (`alone`) whole (item 4316). Two or more stand as a stack.
enum ThumbSize: Equatable {
    case alone, made

    var height: CGFloat {
        switch self {
        case .alone: 192
        case .made: 148
        }
    }

    /// How wide a picture of `size` stands: as its shape asks, and one a run made within bounds, so that a very wide one
    /// fits a phone and a very narrow one stays easy to tap. Pure.
    func width(of size: CGSize) -> CGFloat {
        let (least, most): (CGFloat, CGFloat) = (height * 0.5, height * 1.43)
        guard size.height > 0 else { return least }
        let asked: CGFloat = height * size.width / size.height
        return self == .alone ? asked : min(max(asked, least), most)
    }
}

/// The pictures of `entries` in the order they came, each once; a finished run's own made pictures are left out when
/// `leavesMade`, as they stand under its answer. Pure.
func stepPictures(_ entries: [ToolEntry], leavesMade: Bool) -> [String] {
    var seen: Set<String> = []
    return entries.filter { !leavesMade || $0.tool != generatedPictureTool }.flatMap(\.images).filter { seen.insert($0).inserted }
}

/// The line of a thought its folded row shows (item 3999): the first of a stored one; while it is being written the
/// newest whole line, so that the row's words change once a line and not at every word; `nil` when there is none. Pure.
/// It reads from the end it needs and stops at the first line with words (item 4009): a thought still being written is
/// redrawn at every word, and going through the whole of it each time grows with the thought.
func thoughtPreview(_ text: String, live: Bool) -> String? {
    func said(_ line: Substring) -> String? {
        let words: String = plainWords(String(line)).trimmingCharacters(in: .whitespaces)
        return words.isEmpty ? nil : words
    }
    if live {
        // The newest whole line ends at the last newline; the line being written stands after it.
        guard var end: String.Index = text.lastIndex(where: \.isNewline) else { return nil }
        while true {
            let start: String.Index = text[..<end].lastIndex(where: \.isNewline).map { text.index(after: $0) } ?? text.startIndex
            if let words: String = said(text[start..<end]) { return words }
            if start == text.startIndex { return nil }
            end = text.index(before: start)
        }
    }
    var start: String.Index = text.startIndex
    while true {
        let end: String.Index = text[start...].firstIndex(where: \.isNewline) ?? text.endIndex
        if let words: String = said(text[start..<end]) { return words }
        if end == text.endIndex { return nil }
        start = text.index(after: end)
    }
}

/// A thought's words as they are read once opened: its marks of bold and code drawn, its lines kept. Pure.
func thoughtWords(_ text: String) -> AttributedString {
    let options: AttributedString.MarkdownParsingOptions = AttributedString.MarkdownParsingOptions(interpretedSyntax: .inlineOnlyPreservingWhitespace)
    return (try? AttributedString(markdown: text, options: options)) ?? AttributedString(text)
}
