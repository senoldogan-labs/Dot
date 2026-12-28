import DotEngine
import DotLook
import SwiftUI
import UIKit

// The links and files an answer names, where its words name them (the owner, 2026-11-26): a link is its site's mark
// and a short form (`#1012` with the GitHub mark, an account's handle with its service's mark, `senoldogan.com` with
// the site's icon, or the words it was written with), a file its kind's symbol and its name; a tap opens the page in Safari's in-app view or the file's preview
// sheet (`AnswerBody`). Nothing is listed under the answer. A task named by its run's id is drawn as its chat
// (`TaskNames.swift`).

/// The mark drawn before a reference in an answer's words.
enum ReferenceMark: Hashable, Sendable {
    case github
    /// A site's own icon, by the address it is fetched for (`SiteIcons`).
    case site(URL)
    /// The mark of a service Dot knows, before an account's handle (the owner's look of 2026-11-28).
    case service(KnownService)
    /// A file's kind's symbol.
    case file(String)
    /// The face of the bot whose chat a task is, by the bot's id, before the chat's name (item 4372).
    case bot(String)
}

enum ReferenceMarkKey: AttributedStringKey {
    typealias Value = ReferenceMark
    static let name: String = "dotReferenceMark"
}

extension AttributeScopes {
    struct DotAttributes: AttributeScope {
        let referenceMark: ReferenceMarkKey
        let taskRun: TaskRunKey
        let swiftUI: SwiftUIAttributes
    }

    var dot: DotAttributes.Type { DotAttributes.self }
}

extension AttributeDynamicLookup {
    subscript<T: AttributedStringKey>(dynamicMember keyPath: KeyPath<AttributeScopes.DotAttributes, T>) -> T {
        self[T.self]
    }
}

/// The address a file's reference opens: the app's own scheme, which `AnswerBody` turns into the file's sheet.
let fileReferenceScheme: String = "dotfile"

func fileReferenceURL(_ path: String) -> URL? {
    var parts: URLComponents = URLComponents()
    parts.scheme = fileReferenceScheme
    parts.host = "open"
    parts.queryItems = [URLQueryItem(name: "path", value: path)]
    return parts.url
}

/// The path a file reference's address names, nil for any other address and for a path the web's rules would not
/// take for a file (a link the answer's own markdown wrote with this scheme opens nothing it could not name).
func fileReferencePath(_ url: URL) -> String? {
    guard url.scheme == fileReferenceScheme,
        let path: String = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.first(where: { $0.name == "path" })?.value,
        namesFileReference(path)
    else { return nil }
    return path
}

extension EnvironmentValues {
    /// Whether the answer drawn is whole, so its links' site icons may be asked for (`SiteIconBook`).
    @Entry var fetchesSiteIcons: Bool = false
}

/// Inline markdown of an answer with its references marked: a link (written or bare) shows its short form, or the
/// words it was written with, after its mark; a file named in a code span or in the words shows its name after its
/// kind's symbol, as a link to its sheet. Links are underlined, in the ink (review S3). Throws when the markdown does
/// not parse.
func answerInline(markdown: String) throws -> AttributedString {
    try answerInline(markdown: markdown, files: .every)
}

/// `answerInline` with only the files `files` draws as files (item 4037): another name stands as the code or the words
/// it was written as.
func answerInline(markdown: String, files: FileChips) throws -> AttributedString {
    var text: AttributedString = try answerText(markdown: markdown)
    markBareAddresses(&text)
    markFiles(&text, files)
    markFileLinks(&text, files)
    markLinks(&text)
    markTaskRuns(&text)
    return text
}

/// The owner's own words with the files they name (a document by its name or path, a `#` tag, a link to a file by its label)
/// as links to their sheet, underlined and nothing more: the words are shown as they were written, no other markdown
/// read (item 2781). The files are found by the web's rules (`fileParts`, item 2847). Pure.
func ownerWords(_ words: String) -> AttributedString {
    ownerWords(words, files: .every)
}

/// `ownerWords` with only the files `files` draws as files (item 4037).
func ownerWords(_ words: String, files: FileChips) -> AttributedString {
    var text: AttributedString = AttributedString()
    for part in fileParts(words) {
        switch part {
        case .text(let value):
            text.append(AttributedString(value))
        case .file(let path, let label, let written):
            guard files.draws(path), let url: URL = fileReferenceURL(path) else {
                text.append(AttributedString(written ?? label))
                continue
            }
            var file: AttributedString = AttributedString(label)
            file.link = url
            file.underlineStyle = .single
            text.append(file)
        }
    }
    return text
}

/// A bare `https://…` in the words becomes a link (the parser leaves it as words).
private func markBareAddresses(_ text: inout AttributedString) {
    for run in text.runs.reversed() where run.link == nil && run.inlinePresentationIntent?.contains(.code) != true {
        let words: String = String(text[run.range].characters)
        for range in webAddressRanges(words).reversed() {
            guard let url: URL = URL(string: String(words[range])), let span = attributedRange(range, in: words, run: run.range, of: text) else { continue }
            text[span].link = url
            text[span].underlineStyle = .single
        }
    }
}

/// A file named in a code span or in the words becomes its name as a link to its sheet; a link to a file the markdown parser
/// left as words keeps the words it was written with.
private func markFiles(_ text: inout AttributedString, _ files: FileChips) {
    for run in text.runs.reversed() where run.link == nil {
        let words: String = String(text[run.range].characters)
        let isCode: Bool = run.inlinePresentationIntent?.contains(.code) == true
        let whole: FileMention = FileMention(range: words.startIndex..<words.endIndex, path: words, label: words, written: nil)
        // The files of the words are found by the web's rules, a link whose address has spaces (which the markdown parser
        // leaves as words) and a `#` tag included (item 2847).
        let found: [FileMention] = isCode ? (codeNamesFile(words) ? [whole] : []) : fileMentions(words)
        for mention in found.reversed() where files.draws(mention.path) {
            guard let url: URL = fileReferenceURL(mention.path), let span = attributedRange(mention.range, in: words, run: run.range, of: text) else { continue }
            var name: AttributedString = AttributedString(mention.written == nil ? (mention.path as NSString).lastPathComponent : mention.label)
            name.link = url
            name.underlineStyle = .single
            name.referenceMark = .file(fileSymbol(answerFileKind(mention.path)))
            text.replaceSubrange(span, with: name)
        }
    }
}

/// A link whose address is a file (`[the report](~/Desktop/report.pdf)`, the address with spaces in angle brackets) opens
/// the file's sheet, keeping the words it was written with; for a file `files` does not draw they are words alone.
private func markFileLinks(_ text: inout AttributedString, _ files: FileChips) {
    for run in text.runs.reversed() {
        guard let url: URL = run.link, let path: String = fileLinkTarget(url.absoluteString), let file: URL = fileReferenceURL(path) else { continue }
        guard files.draws(path) else {
            text[run.range].link = nil
            continue
        }
        text[run.range].link = file
        text[run.range].underlineStyle = .single
        text[run.range].referenceMark = .file(fileSymbol(answerFileKind(path)))
    }
}

/// A web link gets its mark; a bare address (its words are the address) shows its short form instead.
private func markLinks(_ text: inout AttributedString) {
    for run in text.runs.reversed() {
        guard let url: URL = run.link, url.scheme == "http" || url.scheme == "https", let label: InlineLinkLabel = inlineLinkLabel(url) else { continue }
        let words: String = String(text[run.range].characters)
        let mark: ReferenceMark =
            switch label.mark {
            case .github: .github
            case .service(let service): .service(service)
            case .site: .site(url)
            }
        if words == url.absoluteString || words.hasPrefix("http://") || words.hasPrefix("https://") {
            var short: AttributedString = AttributedString(label.text, attributes: run.attributes)
            short.link = url
            short.underlineStyle = .single
            short.referenceMark = mark
            text.replaceSubrange(run.range, with: short)
        } else {
            text[run.range].referenceMark = mark
        }
    }
}

/// A task's run named by its id in the words, or alone in a code span, is marked (item 4372); the words stay as they
/// were written.
private func markTaskRuns(_ text: inout AttributedString) {
    for run in text.runs.reversed() where run.link == nil {
        let words: String = String(text[run.range].characters)
        let isCode: Bool = run.inlinePresentationIntent?.contains(.code) == true
        for range in runIdRanges(words).reversed() where !isCode || range == words.startIndex..<words.endIndex {
            guard let span = attributedRange(range, in: words, run: run.range, of: text) else { continue }
            text[span].taskRun = String(words[range])
        }
    }
}

/// The part of `text` that `range` of the run's words `words` is.
private func attributedRange(_ range: Range<String.Index>, in words: String, run: Range<AttributedString.Index>, of text: AttributedString)
    -> Range<AttributedString.Index>?
{
    let start: Int = words.distance(from: words.startIndex, to: range.lowerBound)
    let length: Int = words.distance(from: range.lowerBound, to: range.upperBound)
    let lower: AttributedString.Index = text.characters.index(run.lowerBound, offsetBy: start)
    let upper: AttributedString.Index = text.characters.index(lower, offsetBy: length)
    return lower..<upper
}

/// The size in points that words of `role` are drawn at, at the text size `type` (the environment's, which Settings ›
/// Appearance may pin), as `TypeRoleModifier` reads it: the size of a reference's mark before them.
func referenceSide(role: TypeRole, type: DynamicTypeSize) -> CGFloat {
    let traits: UITraitCollection = UITraitCollection(preferredContentSizeCategory: UIContentSizeCategory(type))
    return UIFontMetrics(forTextStyle: role.uiTextStyle).scaledValue(for: role.points.size, compatibleWith: traits)
}

/// The words of an answer as one `Text`, each reference's mark drawn before it at the size of the words; a site's icon
/// shows once fetched (`SiteIconBook`), a globe until then.
struct ReferenceText: View {
    let text: AttributedString
    let role: TypeRole
    @Environment(AppModel.self) private var model: AppModel
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    @Environment(\.fetchesSiteIcons) private var fetchesSiteIcons: Bool
    @Environment(\.namesTasks) private var namesTasks: Bool
    @Environment(\.colorScheme) private var colorScheme: ColorScheme
    @Environment(\.appTheme) private var theme: AppTheme
    @Environment(\.displayScale) private var displayScale: CGFloat
    private var icons: SiteIconBook { SiteIconBook.shared }

    var body: some View {
        composed.textRole(role)
    }

    /// The runs joined into one `Text` by interpolation (`Text + Text` is deprecated since iOS 26); the key is built
    /// and looked up in a table the app does not have (`Verbatim`), so the String Catalog takes no key of it and it
    /// shows as it is. A reference's words may be several runs (a bold word inside a link, the colour steps of words
    /// fading in): its mark is drawn once, before the first of them (`markStarts`).
    private var composed: Text {
        // Only words that name a task read the names, so a name that comes draws no other words again.
        let words: AttributedString = namesTasks && !taskRuns(text).isEmpty ? namedTasks(text, names: TaskNameBook.shared.names) : text
        var parts: [Text] = []
        for (run, mark) in zip(words.runs, markStarts(words)) {
            if let mark {
                parts.append(markText(mark))
                parts.append(Text(verbatim: referenceMarkGap))
            }
            parts.append(Text(AttributedString(words[run.range])))
        }
        var joined: LocalizedStringKey.StringInterpolation = LocalizedStringKey.StringInterpolation(literalCapacity: 0, interpolationCount: parts.count)
        for part in parts { joined.appendInterpolation(part) }
        return Text(LocalizedStringKey(stringInterpolation: joined), tableName: "Verbatim")
    }

    /// The words' size in points at the app's own text size (the environment's, which Settings › Appearance may pin),
    /// as `TypeRoleModifier` reads it.
    private var side: CGFloat { referenceSide(role: role, type: dynamicTypeSize) }

    /// A reference's mark, decorative to VoiceOver (the words after it say what it is).
    private func markText(_ mark: ReferenceMark) -> Text {
        switch mark {
        case .file(let symbol):
            return Text(decorativeSymbol(symbol, side: side)).foregroundStyle(Tone.secondary).baselineOffset(-side * 0.12)
        case .github:
            return Text(decorativeAsset("plugin-github-icon", side: side)).foregroundStyle(Tone.text).baselineOffset(-side * 0.14)
        case .service(let service):
            return Text(decorativeAsset(service.logoAsset, side: side)).foregroundStyle(Tone.text).baselineOffset(-side * 0.14)
        case .site(let url):
            if let icon: UIImage = icons.icon(for: url, side: side, fetches: fetchesSiteIcons && model.engine != nil), let drawn: CGImage = icon.cgImage {
                return Text(Image(decorative: drawn, scale: icon.scale)).baselineOffset(-side * 0.16)
            }
            return Text(decorativeSymbol("globe", side: side)).foregroundStyle(Tone.secondary).baselineOffset(-side * 0.12)
        case .bot(let id):
            let face: Image = botMark(id: id, look: model.look(of: id), side: side, scheme: colorScheme, theme: theme, scale: displayScale)
            return Text(face).baselineOffset(-side * 0.15)
        }
    }
}

/// The gap between a reference's mark and its words (item 4013): a narrow no-break space, as narrow as the thin
/// space it replaces and never a line break, so the mark and the name it stands for stay on one line together
/// instead of the mark ending a line and its name starting the next.
let referenceMarkGap: String = "\u{202F}"

/// For each run of `text`, the mark drawn before it: a reference's mark before the first run of its words, nil before
/// the others. Neighbouring runs with the same mark and the same link are one reference. Pure.
func markStarts(_ text: AttributedString) -> [ReferenceMark?] {
    var starts: [ReferenceMark?] = []
    var previous: (mark: ReferenceMark, link: URL?)?
    for run in text.runs {
        let current: (mark: ReferenceMark, link: URL?)? = run.referenceMark.map { ($0, run.link) }
        if let current, previous.map({ $0.mark != current.mark || $0.link != current.link }) ?? true {
            starts.append(current.mark)
        } else {
            starts.append(nil)
        }
        previous = current
    }
    return starts
}

/// The marks drawn for the references of answers, by kind, name and size: each is drawn once while the app runs, not
/// on every drawing of the words it stands in (owner 2026-11-27: scrolling a long chat stuttered; each row coming into
/// sight drew its file and link marks anew). Template images, so one serves every colour and appearance; a bot's face
/// has colours of its own and is kept per appearance (`botMark`).
@MainActor private enum DrawnMarks {
    static var images: [String: Image] = [:]

    static func image(_ key: String, draw: () -> Image) -> Image {
        if let held: Image = images[key] { return held }
        let drawn: Image = draw()
        images[key] = drawn
        return drawn
    }
}

/// An image of the app's catalog as a decorative template image `side` points square (drawn once, `DrawnMarks`).
@MainActor private func decorativeAsset(_ name: String, side: CGFloat) -> Image {
    DrawnMarks.image("asset:\(name)@\(side)") { drawAsset(name, side: side) }
}

/// An SF Symbol as a decorative template image at `side` points (drawn once, `DrawnMarks`): inside a `Text` a symbol
/// image is read aloud by its name, a decorative image is not.
@MainActor private func decorativeSymbol(_ name: String, side: CGFloat) -> Image {
    DrawnMarks.image("symbol:\(name)@\(side)") { drawSymbol(name, side: side) }
}

/// A bot's face at rest as the mark beside words (`BotFaceDrawing.mark`), a decorative picture in its own colours, drawn
/// once for a shape and colour, a size and an appearance (`DrawnMarks`). Increase Contrast does not reach a picture
/// drawn apart from the screen, so it wears the usual contrast's colours.
@MainActor private func botMark(id: String, look: AgentLook?, side: CGFloat, scheme: ColorScheme, theme: AppTheme, scale: CGFloat) -> Image {
    let (shape, colour): (BotShape, BotColour) = botLook(id: id, look: look)
    return DrawnMarks.image("bot:\(shape.rawValue)/\(colour.rawValue)@\(side)x\(scale):\(scheme):\(theme)") {
        let renderer = ImageRenderer(
            content: BotFaceDrawing(id: id, look: look, size: side, pose: .rest, mark: true)
                .environment(\.colorScheme, scheme)
                .environment(\.appTheme, theme))
        renderer.scale = scale
        guard let drawn: UIImage = renderer.uiImage, let bitmap: CGImage = drawn.cgImage else { preconditionFailure("a bot's face did not draw: \(id)") }
        return Image(decorative: bitmap, scale: drawn.scale)
    }
}

/// An image of the app's catalog drawn as a decorative template image `side` points square.
@MainActor private func drawAsset(_ name: String, side: CGFloat) -> Image {
    guard let asset: UIImage = UIImage(named: name) else { preconditionFailure("an image the app names is not in its catalog: \(name)") }
    let size: CGSize = CGSize(width: side, height: side)
    let image: UIImage = UIGraphicsImageRenderer(size: size).image { _ in asset.withTintColor(.black).draw(in: CGRect(origin: .zero, size: size)) }
    guard let drawn: CGImage = image.cgImage else { preconditionFailure("a drawn image has no bitmap: \(name)") }
    return Image(decorative: drawn, scale: image.scale).renderingMode(.template)
}

/// An icon drawn as a decorative template image, its square `side` points.
@MainActor private func drawSymbol(_ name: String, side: CGFloat) -> Image {
    let configuration: UIImage.SymbolConfiguration = UIImage.SymbolConfiguration(pointSize: side / DotIcon.em)
    guard let symbol: UIImage = AppSymbol.of(name)?.picture(configuration) else {
        preconditionFailure("an icon the app names is not in its set: \(name)")
    }
    let image: UIImage = UIGraphicsImageRenderer(size: symbol.size).image { _ in symbol.withTintColor(.black).draw(at: .zero) }
    guard let drawn: CGImage = image.cgImage else { preconditionFailure("a drawn symbol has no bitmap: \(name)") }
    return Image(decorative: drawn, scale: image.scale).renderingMode(.template)
}

/// The sites' icons the answers draw, held while the app runs: asked of `SiteIcons` once per site and size, drawn
/// rounded at the words' size. Only a whole answer of a paired Mac's chat asks (`fetches`), so neither a half-written
/// address nor a test reaches a site, and at most `siteIconsAsked` sites a launch: a link planted in what a run read
/// makes the phone ask its site for an icon, so the asking is bounded.
@MainActor @Observable final class SiteIconBook {
    static let shared: SiteIconBook = SiteIconBook()
    static let siteIconsAsked: Int = 48
    private var drawn: [String: UIImage] = [:]
    @ObservationIgnored private var asked: Set<String> = []

    /// How many of `sites` have their icon drawn at `side`, the size their words draw them at: a table's cells measure
    /// by it (`TableMeasureKey`), as an icon takes a globe's place.
    func drawnIcons(of sites: [URL], side: CGFloat) -> Int {
        sites.filter { site in bareSite(site).map { drawn[iconKey(site: $0, side: side)] != nil } ?? false }.count
    }

    private func iconKey(site: String, side: CGFloat) -> String { "\(site)@\(Int(side.rounded()))" }

    func icon(for url: URL, side: CGFloat, fetches: Bool) -> UIImage? {
        guard let site: String = bareSite(url) else { return nil }
        let key: String = iconKey(site: site, side: side)
        if let held: UIImage = drawn[key] { return held }
        if fetches, !asked.contains(key), asked.count < Self.siteIconsAsked {
            asked.insert(key)
            Task {
                guard let image: UIImage = await SiteIcons.shared.icon(for: url) else { return }
                drawn[key] = rounded(image, side: side)
            }
        }
        return nil
    }

    private func rounded(_ image: UIImage, side: CGFloat) -> UIImage {
        let size: CGSize = CGSize(width: side, height: side)
        return UIGraphicsImageRenderer(size: size).image { _ in
            UIBezierPath(roundedRect: CGRect(origin: .zero, size: size), cornerRadius: side * 0.22).addClip()
            image.draw(in: CGRect(origin: .zero, size: size))
        }
    }
}
