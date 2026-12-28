import DotEngine
import SafariServices
import SwiftUI
import UIKit
import os

/// What the rows under answers log: a site's icon that could not be fetched, a file that could not be shown.
let answersLogger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "answers")

extension EnvironmentValues {
    /// The chat whose words and file sheets these are, so that a bare name is found where its runs made the file (items
    /// 3307 and 4037). A task row sets its own chat even in its parent's screen.
    @Entry var fileThread: String? = nil
    /// The chat's newest ended run: once it changes, the Mac is asked again about the names drawn.
    @Entry var filesAsOf: String? = nil
}

/// What the Mac said of the names in chats' words (item 4037), kept while the app runs, and the asking: the names that
/// come together go in one request.
@MainActor @Observable final class NamedFileBook {
    static let shared: NamedFileBook = NamedFileBook()
    /// By chat, then by name.
    private(set) var said: [String: [String: FileWord]] = [:]
    @ObservationIgnored private var queued: [String: Set<String>] = [:]
    @ObservationIgnored private var asks: [String: Task<Void, Never>] = [:]

    /// Which of `names`, in the words of the chat `thread`, are drawn as files; every one where there is no chat.
    func chips(_ names: [String], thread: String?) -> FileChips {
        guard let thread, !names.isEmpty else { return .every }
        return fileChips(names, said: said[thread] ?? [:])
    }

    /// Asks the Mac about those of `names` it has not answered since the run `after` ended, and waits for the answer.
    func ask(_ names: [String], thread: String, after: String?, api: DaemonAPI) async {
        let wanted: [String] = namesToAsk(names, said: said[thread] ?? [:], after: after)
        guard !wanted.isEmpty else { return }
        queued[thread, default: []].formUnion(wanted)
        let asking: Task<Void, Never> = asks[thread] ?? Task { await send(thread: thread, after: after, api: api) }
        asks[thread] = asking
        await asking.value
    }

    private func send(thread: String, after: String?, api: DaemonAPI) async {
        // The rows drawn at the same moment, and those a scroll draws next, add their names before the request goes.
        do { try await Task.sleep(for: .milliseconds(150)) } catch { return }
        let names: [String] = Array(queued.removeValue(forKey: thread) ?? [])
        asks[thread] = nil
        for start in stride(from: 0, to: names.count, by: openableNamesPerAsk) {
            let batch: [String] = Array(names[start..<min(start + openableNamesPerAsk, names.count)])
            do throws(DaemonRequestError) {
                // A Mac with no route to ask is taken at the names' word, as before.
                let shows: [Bool] = try await api.openableFiles(paths: batch, thread: thread) ?? batch.map { _ in true }
                var words: [String: FileWord] = said[thread] ?? [:]
                for (name, shown) in zip(batch, shows) { words[name] = FileWord(shows: shown, after: after) }
                said[thread] = words
            } catch {
                // No answer: the names stay as words, and a row drawn again asks again.
                answersLogger.info("the Mac did not say which files it can show thread=\(thread, privacy: .public) error=\(String(describing: error), privacy: .public)")
                return
            }
        }
    }
}

/// Asks the Mac about the names `names` of the words it stands on: when they are drawn, when they change, once a run of
/// the chat ended and when the Mac is reached again (item 4037).
struct AsksAboutFiles: ViewModifier {
    let names: [String]
    @Environment(\.fileThread) private var thread: String?
    @Environment(\.filesAsOf) private var after: String?
    @Environment(AppModel.self) private var model: AppModel?

    private struct Question: Hashable {
        let names: [String]
        let thread: String?
        let after: String?
        let online: Bool
    }

    func body(content: Content) -> some View {
        content.task(id: Question(names: names, thread: thread, after: after, online: !names.isEmpty && model?.online == true)) {
            guard let thread, !names.isEmpty, let api: DaemonAPI = model?.settingsAPI else { return }
            await NamedFileBook.shared.ask(names, thread: thread, after: after, api: api)
        }
    }
}

/// An answer whose references open in place (the owner, 2026-11-26): a link in its words opens in Safari's in-app view,
/// a file it names (`answerInline`'s `dotfile:` address) in its preview sheet, a task it names by its id
/// (`TaskNames.swift`) in its chat. Nothing is listed under the answer. A name is a file only once the Mac said it can
/// show it (item 4037).
struct AnswerBody: View {
    let markdown: String
    let writing: Bool
    @Environment(\.fileThread) private var thread: String?
    @Environment(AppModel.self) private var model: AppModel?
    @State private var openedLink: OpenedLink?
    @State private var openedFile: OpenedFile?

    var body: some View {
        // Words still being written are not read for names: none of them is a file yet.
        let names: [String] = writing || thread == nil ? [] : DrawnAnswers.names(of: markdown)
        let files: FileChips = writing && thread != nil ? .only([]) : NamedFileBook.shared.chips(names, thread: thread)
        AnswerView(markdown: markdown, writing: writing, files: files)
            .modifier(AsksAboutFiles(names: names))
            .modifier(AsksAboutTasks(ids: writing ? [] : DrawnAnswers.tasks(of: markdown)))
            .environment(\.namesTasks, !writing)
            .environment(
                \.openURL,
                OpenURLAction { url in
                    if let path: String = fileReferencePath(url) {
                        openedFile = OpenedFile(path: path)
                        return .handled
                    }
                    if let run: String = PhoneRunLink.run(inURL: url) {
                        model?.requestRun(run, source: .link)
                        return .handled
                    }
                    guard let scheme: String = url.scheme?.lowercased(), scheme == "http" || scheme == "https" else { return .systemAction }
                    openedLink = OpenedLink(url: url)
                    return .handled
                }
            )
            .sheet(item: $openedLink) { link in SafariSheet(url: link.url).ignoresSafeArea() }
            .sheet(item: $openedFile) { file in FilePreviewSheet(path: file.path, close: { openedFile = nil }) }
    }
}

struct OpenedLink: Identifiable, Hashable {
    let url: URL
    var id: URL { url }
}

struct OpenedFile: Identifiable, Hashable {
    let path: String
    var id: String { path }
}

/// The sites' icons the phone fetched: in memory, and on disk in the app's caches (`SiteIcons/<site>.png`) so a site is
/// asked once. A site is asked for its own icon only (`/apple-touch-icon.png`, then `/favicon.ico`), never another
/// service; a site that has none is not asked again until the app starts anew.
actor SiteIcons {
    static let shared: SiteIcons = SiteIcons(folder: URL.cachesDirectory.appending(path: "SiteIcons", directoryHint: .isDirectory))

    private static let byteLimit: Int = 512 * 1024
    private static let pixels: CGFloat = 96
    private let folder: URL
    private let session: URLSession
    private var held: [String: UIImage] = [:]
    private var missing: Set<String> = []
    private var asking: [String: Task<UIImage?, Never>] = [:]

    init(folder: URL) {
        self.folder = folder
        let configuration: URLSessionConfiguration = .ephemeral
        configuration.timeoutIntervalForRequest = 8
        configuration.httpCookieAcceptPolicy = .never
        session = URLSession(configuration: configuration)
    }

    func icon(for url: URL) async -> UIImage? {
        guard let site: String = bareSite(url), let scheme: String = url.scheme?.lowercased() else { return nil }
        let key: String = siteIconKey(scheme: scheme, site: url.host(percentEncoded: false) ?? site, port: url.port)
        if let image: UIImage = held[key] { return image }
        if missing.contains(key) { return nil }
        if let pending: Task<UIImage?, Never> = asking[key] { return await pending.value }
        let file: URL = folder.appending(path: key + ".png")
        let session: URLSession = session
        let task: Task<UIImage?, Never> = Task {
            if let image = Self.cachedImage(at: file) { return image }
            for path in ["/apple-touch-icon.png", "/favicon.ico"] {
                var parts: URLComponents = URLComponents()
                parts.scheme = scheme
                parts.host = url.host(percentEncoded: false)
                parts.port = url.port
                parts.path = path
                guard let address: URL = parts.url else { continue }
                do {
                    let data = try await BoundedMedia.bytes(for: URLRequest(url: address), on: session, limit: Self.byteLimit)
                    guard let image = ImageSizing.mediaPreview(data, longest: Self.pixels), image.size.width >= 8 else { continue }
                    if let png: Data = image.pngData() {
                        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
                        try png.write(to: file, options: .atomic)
                    }
                    return image
                } catch {
                    answersLogger.info("a site's icon was not fetched address=\(address.absoluteString, privacy: .public) error=\(String(describing: error), privacy: .public)")
                }
            }
            return nil
        }
        asking[key] = task
        let image: UIImage? = await task.value
        asking[key] = nil
        if let image { held[key] = image } else { missing.insert(key) }
        return image
    }

    private static func cachedImage(at url: URL) -> UIImage? {
        guard let file = try? FileHandle(forReadingFrom: url) else { return nil }
        defer { try? file.close() }
        guard let data = try? file.read(upToCount: byteLimit + 1), data.count <= byteLimit else { return nil }
        return ImageSizing.mediaPreview(data, longest: pixels)
    }
}

/// The name a site's icon is kept under: its scheme, host and port in letters a file name takes (pure).
func siteIconKey(scheme: String, site: String, port: Int?) -> String {
    let raw: String = "\(scheme)_\(site)" + (port.map { "_\($0)" } ?? "")
    return String(raw.lowercased().map { $0.isLetter || $0.isNumber || $0 == "." || $0 == "-" ? $0 : "_" })
}

/// A web page in Safari's own in-app view, in a sheet: its Done and a swipe down close it.
struct SafariSheet: UIViewControllerRepresentable {
    let url: URL

    func makeUIViewController(context: Context) -> SFSafariViewController {
        let configuration: SFSafariViewController.Configuration = SFSafariViewController.Configuration()
        configuration.entersReaderIfAvailable = false
        let controller: SFSafariViewController = SFSafariViewController(url: url, configuration: configuration)
        controller.dismissButtonStyle = .done
        return controller
    }

    func updateUIViewController(_ controller: SFSafariViewController, context: Context) {}
}
