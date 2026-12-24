import Foundation

// How the words of a Markdown file stand when it is read as a document (item 4143). An answer in the chat keeps each line
// its writer broke; a file's lines are often one text that an editor wrapped at its own width.

/// The lines a paragraph of a document stands in: one when its lines are one text wrapped at a width, which the phone
/// wraps anew; else each as it was written. When every line begins with the name of a field (`Post: …`, `Reason: …`),
/// the names are bold. Pure.
public func documentLines(_ paragraph: String) -> [String] {
    let lines: [String] = paragraph.components(separatedBy: "\n").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
    guard lines.count > 1 else { return lines }
    let fields: [String] = lines.compactMap(fieldLine)
    if fields.count == lines.count { return fields }
    return isWrapped(lines) ? [lines.joined(separator: " ")] : lines
}

/// The narrowest width a text is taken to be wrapped at, in characters: shorter lines are lines of their own.
private let narrowestWrap: Int = 50
/// What the first line of a list's item lost with its mark and indent, in characters.
private let markRoom: Int = 4

/// Whether `lines` are one text wrapped at a width: no line had room for the first word of the next, each goes on with
/// words, and not every line ends a sentence.
private func isWrapped(_ lines: [String]) -> Bool {
    let width: Int = lines.map(\.count).max() ?? 0
    guard width >= narrowestWrap, !lines.dropLast().allSatisfy(endsASentence) else { return false }
    return zip(lines, lines.dropFirst()).allSatisfy { line, next in
        goesOn(next) && line.count + 1 + next.prefix { $0 != " " }.count + markRoom > width
    }
}

private func endsASentence(_ line: String) -> Bool {
    line.last.map { ".!?:;…".contains($0) } ?? true
}

/// Whether `line` can be the middle of a text: it begins with a word, a quote, a bracket or a mark of Markdown inside a
/// line, not with a bullet or an emoji of its own.
private func goesOn(_ line: String) -> Bool {
    line.first.map { $0.isLetter || $0.isNumber || "\"'“‘«([*_`~/@&#+$€".contains($0) } ?? false
}

/// `line` with the name of its field bold, when it begins with one: up to three words and a colon, then its value.
private func fieldLine(_ line: String) -> String? {
    guard let colon: String.Index = line.firstIndex(of: ":") else { return nil }
    let name: Substring = line[..<colon]
    let value: Substring = line[line.index(after: colon)...]
    guard name.count <= 24, name.first?.isLetter == true, name.split(separator: " ").count <= 3,
        name.allSatisfy({ $0.isLetter || $0.isNumber || $0 == " " || $0 == "-" }), value.first == " ", value.contains(where: { $0 != " " })
    else { return nil }
    return "**\(name):**\(value)"
}
