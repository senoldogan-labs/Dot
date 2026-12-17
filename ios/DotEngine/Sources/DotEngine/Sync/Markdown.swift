import Foundation

/// A block of an answer's markdown (plan §4.1: headings, lists, tables that scroll sideways, code blocks with a header
/// row, quotes). The text of a block keeps its inline markdown (bold, links, code spans) for the app to draw.
public enum MarkdownBlock: Sendable, Equatable {
    case heading(level: Int, text: String)
    case paragraph(String)
    /// One item of a list: its depth (0 for the top), its number for an ordered list (`nil` for a bullet), its text.
    case listItem(depth: Int, number: Int?, text: String)
    case code(language: String, text: String)
    case table(header: [String], rows: [[String]])
    case quote(String)
    case rule
}

/// The blocks of `markdown`, in order. A fence left open runs to the end (an answer still being written); a table needs
/// its header row and its `---` row. Pure.
public func markdownBlocks(_ markdown: String) -> [MarkdownBlock] {
    linedBlocks(markdown).map(\.block)
}

/// What an answer being written was read as (`readGrowing`): its text, its blocks, and the UTF-8 offset in the text
/// where each block's first line starts.
public struct GrowingMarkdown: Sendable, Equatable {
    public let text: String
    public let blocks: [MarkdownBlock]
    public let starts: [Int]
}

/// `markdownBlocks(text)` for a text that grows at its end, as an answer being written does: of a text that begins with
/// `previous`'s, every block but the last two is kept as it was read and only the rest of the text is read again, so a
/// frame costs the words since the last blocks began rather than the whole answer. A block is read from its own lines,
/// the one line after them (a table's rule) and, for a list item, the indented lines that follow it, so only the block
/// that holds the last, unfinished line and the block before it can read differently once more words come. Pure.
public func readGrowing(_ previous: GrowingMarkdown?, _ text: String) -> GrowingMarkdown {
    var kept: Int = 0
    if let previous, previous.blocks.count > 2, text.utf8.count >= previous.text.utf8.count,
        text.utf8.prefix(previous.text.utf8.count).elementsEqual(previous.text.utf8)
    {
        kept = previous.blocks.count - 2
    }
    let from: Int = kept > 0 ? previous?.starts[kept] ?? 0 : 0
    let rest: Substring = Substring(text.utf8.dropFirst(from))
    let read: [(block: MarkdownBlock, line: Int)] = linedBlocks(String(rest))
    // The UTF-8 offset of each line of the rest, as `linedBlocks` numbers them (a CRLF counts as one line's end).
    var lineStarts: [Int] = [from]
    var offset: Int = from
    for byte in rest.utf8 {
        offset += 1
        if byte == 10 { lineStarts.append(offset) }
    }
    let starts: [Int] = Array((previous?.starts ?? []).prefix(kept)) + read.map { lineStarts[$0.line] }
    let blocks: [MarkdownBlock] = Array((previous?.blocks ?? []).prefix(kept)) + read.map(\.block)
    return GrowingMarkdown(text: text, blocks: blocks, starts: starts)
}

private typealias LinedBlock = (block: MarkdownBlock, line: Int)

/// Lines of a paragraph or block quote still being gathered, with the index of its opening line.
private enum OpenBlock {
    case paragraph(line: Int, lines: [String])
    case quote(line: Int, lines: [String])
}

/// The blocks of `markdown` with the index of the line each begins on.
private func linedBlocks(_ markdown: String) -> [LinedBlock] {
    let lines: [String] = markdown.replacingOccurrences(of: "\r\n", with: "\n").components(separatedBy: "\n")
    var blocks: [LinedBlock] = []
    var open: OpenBlock? = nil
    var index: Int = 0
    while index < lines.count {
        let line: String = lines[index]
        let trimmed: String = line.trimmingCharacters(in: .whitespaces)
        if trimmed.isEmpty {
            if let pending: OpenBlock = open { blocks.append(finishedBlock(pending)) }
            open = nil
            index += 1
        } else if let standalone = standaloneBlockOf(lines, at: index, line: line, trimmed: trimmed) {
            if let pending: OpenBlock = open { blocks.append(finishedBlock(pending)) }
            open = nil
            blocks.append((block: standalone.block, line: index))
            index = standalone.next
        } else if trimmed.hasPrefix(">") {
            let next = quoteLine(open, trimmed: trimmed, at: index)
            if let flushed: LinedBlock = next.flushed { blocks.append(flushed) }
            open = next.open
            index += 1
        } else {
            let next = plainLine(open, last: blocks.last, line: line, trimmed: trimmed, at: index)
            if let flushed: LinedBlock = next.flushed { blocks.append(flushed) }
            if let continued: LinedBlock = next.continued { blocks[blocks.count - 1] = continued }
            open = next.open
            index += 1
        }
    }
    if let pending: OpenBlock = open { blocks.append(finishedBlock(pending)) }
    return blocks
}

/// Turns an open paragraph or block quote into its finished `MarkdownBlock` paired with its opening line index.
private func finishedBlock(_ open: OpenBlock) -> LinedBlock {
    switch open {
    case .paragraph(let line, let lines):
        return (block: .paragraph(lines.joined(separator: "\n")), line: line)
    case .quote(let line, let lines):
        return (block: .quote(lines.joined(separator: "\n")), line: line)
    }
}

/// Returns the updated quote state for a `>` line, flushing an open paragraph first when a quote begins right under it.
private func quoteLine(_ open: OpenBlock?, trimmed: String, at line: Int) -> (flushed: LinedBlock?, open: OpenBlock) {
    let text: String = String(trimmed.dropFirst()).trimmingCharacters(in: .whitespaces)
    if case .quote(let start, let lines) = open {
        return (flushed: nil, open: .quote(line: start, lines: lines + [text]))
    }
    return (flushed: open.map { finishedBlock($0) }, open: .quote(line: line, lines: [text]))
}

/// Returns the paragraph state with `text` added, continuing an open paragraph or starting a new one at `line`.
private func paragraphLine(_ open: OpenBlock?, text: String, at line: Int) -> OpenBlock {
    if case .paragraph(let start, let lines) = open {
        return .paragraph(line: start, lines: lines + [text])
    }
    return .paragraph(line: line, lines: [text])
}

/// Resolves a non-empty plain line into any flushed quote, an updated trailing list item, or the next paragraph state.
private func plainLine(
    _ open: OpenBlock?, last: LinedBlock?, line: String, trimmed: String, at index: Int
) -> (flushed: LinedBlock?, continued: LinedBlock?, open: OpenBlock?) {
    var flushed: LinedBlock? = nil
    var active: OpenBlock? = open
    if let pending: OpenBlock = active, case .quote = pending {
        flushed = finishedBlock(pending)
        active = nil
    }
    let effectiveLast: LinedBlock? = flushed ?? last
    if active == nil, let continued: LinedBlock = continuedListItem(effectiveLast, line: line, trimmed: trimmed) {
        return (flushed: flushed, continued: continued, open: nil)
    }
    return (flushed: flushed, continued: nil, open: paragraphLine(active, text: trimmed, at: index))
}

/// Reads a block starting on `lines[index]` that closes any open paragraph or quote (fenced code, heading, rule,
/// table, or list item, in precedence order), returning the block and the next line index to inspect.
private func standaloneBlockOf(
    _ lines: [String], at index: Int, line: String, trimmed: String
) -> (block: MarkdownBlock, next: Int)? {
    if let code = fencedCodeOf(lines, from: index, trimmed: trimmed) { return code }
    if let heading: (Int, String) = headingOf(trimmed) {
        return (block: .heading(level: heading.0, text: heading.1), next: index + 1)
    }
    if isRule(trimmed) { return (block: .rule, next: index + 1) }
    if let table = tableOf(lines, from: index, trimmed: trimmed) { return table }
    if let item: MarkdownBlock = listBlockOf(line: line, trimmed: trimmed) {
        return (block: item, next: index + 1)
    }
    return nil
}

/// Reads a fenced code block opening at `start` (` ``` ` or `~~~`) through its closing fence or the end of `lines` so
/// an unfinished streamed answer still shows its code, returning the block and the next line index.
private func fencedCodeOf(_ lines: [String], from start: Int, trimmed: String) -> (block: MarkdownBlock, next: Int)? {
    guard trimmed.hasPrefix("```") || trimmed.hasPrefix("~~~") else { return nil }
    let fence: String = String(trimmed.prefix(3))
    let language: String = String(trimmed.dropFirst(3)).trimmingCharacters(in: .whitespaces)
    var code: [String] = []
    var index: Int = start + 1
    while index < lines.count, !lines[index].trimmingCharacters(in: .whitespaces).hasPrefix(fence) {
        code.append(lines[index])
        index += 1
    }
    return (block: .code(language: language, text: code.joined(separator: "\n")), next: index + 1)
}

/// Reads a pipe table whose header is `lines[start]` and whose rule is `lines[start + 1]`, normalizing each body row
/// to the header's column count and returning the block with the first line index after the table.
private func tableOf(_ lines: [String], from start: Int, trimmed: String) -> (block: MarkdownBlock, next: Int)? {
    guard trimmed.hasPrefix("|"), start + 1 < lines.count, isTableRule(lines[start + 1]) else { return nil }
    let header: [String] = cells(trimmed)
    var rows: [[String]] = []
    var index: Int = start + 2
    while index < lines.count, lines[index].trimmingCharacters(in: .whitespaces).hasPrefix("|") {
        let row: [String] = cells(lines[index].trimmingCharacters(in: .whitespaces))
        rows.append(Array((row + Array(repeating: "", count: max(0, header.count - row.count))).prefix(header.count)))
        index += 1
    }
    return (block: .table(header: header, rows: rows), next: index)
}

/// Reads a bullet or ordered list item from `line` (`trimmed` stripped of horizontal whitespace), measuring its
/// nesting depth (`0...4`) from leading spaces and tabs so nested items indent under their parent.
private func listBlockOf(line: String, trimmed: String) -> MarkdownBlock? {
    guard let item: (Int?, String) = listItemOf(trimmed) else { return nil }
    let indent: Int = line.prefix { $0 == " " || $0 == "\t" }.reduce(0) { $0 + ($1 == "\t" ? 4 : 1) }
    return .listItem(depth: min(indent / 2, 4), number: item.0, text: item.1)
}

/// Returns `last` with `trimmed` appended on a new line when `line` is two-space indented and `last` is a list item,
/// so a wrapped continuation line without its own marker stays inside that item.
private func continuedListItem(_ last: LinedBlock?, line: String, trimmed: String) -> LinedBlock? {
    guard line.hasPrefix("  "), let last, case .listItem(let depth, let number, let text) = last.block else {
        return nil
    }
    return (block: .listItem(depth: depth, number: number, text: text + "\n" + trimmed), line: last.line)
}

private func headingOf(_ line: String) -> (Int, String)? {
    let marks: Int = line.prefix { $0 == "#" }.count
    guard (1...6).contains(marks), line.dropFirst(marks).first == " " else { return nil }
    return (marks, String(line.dropFirst(marks + 1)).trimmingCharacters(in: .whitespaces))
}

private func isRule(_ line: String) -> Bool {
    let compact: String = line.replacingOccurrences(of: " ", with: "")
    guard compact.count >= 3, let first: Character = compact.first, "-*_".contains(first) else { return false }
    return compact.allSatisfy { $0 == first }
}

private func isTableRule(_ line: String) -> Bool {
    let trimmed: String = line.trimmingCharacters(in: .whitespaces)
    guard trimmed.contains("-"), trimmed.contains("|") || trimmed.hasPrefix("-") else { return false }
    return trimmed.allSatisfy { "|:- ".contains($0) }
}

private func cells(_ row: String) -> [String] {
    var inner: Substring = Substring(row)
    if inner.hasPrefix("|") { inner = inner.dropFirst() }
    if inner.hasSuffix("|") { inner = inner.dropLast() }
    return inner.split(separator: "|", omittingEmptySubsequences: false).map { $0.trimmingCharacters(in: .whitespaces) }
}

private func listItemOf(_ line: String) -> (Int?, String)? {
    for bullet in ["- ", "* ", "+ "] where line.hasPrefix(bullet) {
        return (nil, String(line.dropFirst(2)))
    }
    let digits: Substring = line.prefix { $0.isNumber }
    guard !digits.isEmpty, digits.count <= 4, let number: Int = Int(digits) else { return nil }
    let rest: Substring = line.dropFirst(digits.count)
    guard rest.hasPrefix(". ") || rest.hasPrefix(") ") else { return nil }
    return (number, String(rest.dropFirst(2)))
}
