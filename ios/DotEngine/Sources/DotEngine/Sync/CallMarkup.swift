import Foundation

/// The markup a model writes its tool calls in, cut out of an answer stored before the Mac cut it (item 4042), by the
/// Mac's own narrow rule (`llm/call_markup.py`): DeepSeek writes a call as tags between full-width bars, and a call its
/// server did not read stays in the words. Only markup that stands as a call goes, written whole or its closing half at
/// the end; a tag that prose or code talks about stays. `answer` itself when it holds none. Pure.
public func withoutCallMarkup(_ answer: String) -> String {
    // By code point: Foundation's `contains` took longer than all else in a chat's rows, on every stored answer.
    guard answer.unicodeScalars.contains("\u{FF5C}") else { return answer }
    return cutMarkup(cutMarkup(answer, matching: writtenCall), matching: closingHalf)
}

/// The bars and the word between them, which a model may space or write twice.
private let callBar: String = #"\uFF5C+(?:(?:\s*DSML)+\s*\uFF5C+)+\s*"#
private let callWrapper: String = #"\#(callBar)(?:calls|tool_calls|function_calls)"#
private let openWrapper: String = #"<\s*\#(callWrapper)\s*>"#
private let closeWrapper: String = #"</\s*\#(callWrapper)\s*>"#
private let openInvoke: String = #"<\s*\#(callBar)invoke\b[^<>]*>"#
private let closeInvoke: String = #"</\s*\#(callBar)invoke\s*>"#
private let closeCallTag: String = #"</\s*\#(callBar)(?:parameter|invoke|calls|tool_calls|function_calls)\s*>"#
private let openCallTag: String = #"<\s*\#(callBar)(?:parameter|invoke)\b[^<>]*>"#
private let nextCallTag: String = #"<\s*/?\s*\uFF5C"#
private let tagValue: String = #"(?:(?!\#(nextCallTag))[\s\S])*+"#
/// One part of a call's closing half: a closing tag, an opening one with its value, or a short value cut off at the end.
private let callElement: String =
    #"(?:\#(closeCallTag)|\#(openCallTag)\#(tagValue)(?=\#(nextCallTag))|\#(openCallTag)(?:(?!\#(nextCallTag))[\s\S]){0,200}+\z)"#
private let lineStart: String = #"(?<![^\n])[ \t]*+"#

/// A call written whole (or cut off while it was written): the wrapper with an invoke in it, an invoke with its
/// parameters, or a wrapper opened on a line of its own with nothing after it.
private let writtenCall: NSRegularExpression = regex(
    #"\#(openWrapper)(?=\s*\#(openInvoke))[\s\S]*?(?:\#(closeWrapper)|\z)"#
        + #"|\#(openInvoke)(?=\s*(?:<\s*\#(callBar)parameter\b|\#(closeInvoke)))"#
        + #"[\s\S]*?(?:\#(closeInvoke)(?:\s*\#(closeWrapper))?|\z)"#
        + #"|\#(lineStart)\#(openWrapper)\s*(?:<[^<>]*)?\z"#,
    caseless: false)
/// The closing half of a call whose opening is not there: two tags or more up to the end, or one on a line of its own.
private let closingHalf: NSRegularExpression = regex(
    #"(?:\#(openCallTag)\#(tagValue)\#(closeCallTag)|\#(closeCallTag)\s*\#(callElement))(?:\s*\#(callElement))*+\s*\z"#
        + #"|\#(lineStart)\#(closeCallTag)\s*\z"#,
    caseless: false)
/// A fenced block (to its fence, or to the end when none closes it) and a code span within a paragraph.
private let codeInWords: NSRegularExpression = regex(
    #"(?m)^[ \t]*+(`{3,}+|~{3,}+)[\s\S]*?(?:^[ \t]*+\1|\z)|(?<!`)(`++)(?:(?!\n[ \t]*\n)[\s\S])+?(?<!`)\2(?!`)"#,
    caseless: false)

/// `text` without each part `markup` matches outside its code; `text` itself when it matches none. Pure.
private func cutMarkup(_ text: String, matching markup: NSRegularExpression) -> String {
    let whole: NSString = text as NSString
    // Code is hidden from the rule as letters of the same length, so that its places stay those of `text`.
    let outsideCode: NSMutableString = NSMutableString(string: text)
    for code: NSTextCheckingResult in codeInWords.matches(in: text, range: NSRange(location: 0, length: whole.length)) {
        outsideCode.replaceCharacters(in: code.range, with: String(repeating: "x", count: code.range.length))
    }
    let found: [NSTextCheckingResult] = markup.matches(in: outsideCode as String, range: NSRange(location: 0, length: whole.length))
    if found.isEmpty { return text }
    var kept: [String] = []
    var start: Int = 0
    for match: NSTextCheckingResult in found {
        kept.append(whole.substring(with: NSRange(location: start, length: match.range.location - start)))
        start = NSMaxRange(match.range)
    }
    kept.append(whole.substring(from: start))
    return kept.map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty }.joined(separator: "\n\n")
}
