import Foundation

// Dot's welcome on an empty Dot (item 2185, the phone's side of item 2184): the greeting cut into the pieces it streams
// in and the pause after each. The words are the app's catalogue's; this file
// holds no words, so that it can be tested alone.

/// The greeting's pieces as they stream in: each word with the space before and after it, so that joined they are the
/// text.
public func welcomeChunks(_ text: String) -> [String] {
    var chunks: [String] = []
    var current: String = ""
    var inSpaceAfterWord: Bool = false
    for character in text {
        if character.isWhitespace {
            current.append(character)
            if !current.trimmingCharacters(in: .whitespaces).isEmpty { inSpaceAfterWord = true }
        } else {
            if inSpaceAfterWord {
                chunks.append(current)
                current = ""
                inSpaceAfterWord = false
            }
            current.append(character)
        }
    }
    if !current.isEmpty { chunks.append(current) }
    return chunks
}

/// The pause after each piece, in milliseconds: longer after a sentence's end or a dash, then after a comma.
public func welcomePauses(_ chunks: [String]) -> [Int] {
    chunks.map { chunk in
        let word: String = chunk.trimmingCharacters(in: .whitespaces)
        if word == "—" || word.hasSuffix(".") || word.hasSuffix("!") || word.hasSuffix("?") || word.hasSuffix("…") { return 320 }
        if word.hasSuffix(",") || word.hasSuffix(";") || word.hasSuffix(":") { return 140 }
        return 45
    }
}
