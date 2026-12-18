import DotEngine
import ImageIO
import SwiftUI
import UIKit
import UniformTypeIdentifiers
import os

/// Dot Next in the share sheet (item 2143): what another app shares (a post's or a page's address, a text, up to four
/// pictures) goes to Dot with the owner's words of what to do with it, as a new chat with Dot or one of their agents, or
/// into a chat that is there. The message is kept in the app group's share inbox first and sent at once with the
/// phone's key; when the Mac does not answer it stays there and Dot Next sends it from its outbox when the link is up
/// (`ShareInbox`). Nothing is sent until the owner taps Send.
final class ShareViewController: UIViewController {
    override func viewDidLoad() {
        super.viewDidLoad()
        let model: ShareModel = ShareModel(
            items: (extensionContext?.inputItems as? [NSExtensionItem]) ?? [],
            onDone: { [weak self] in self?.extensionContext?.completeRequest(returningItems: nil) },
            onCancel: { [weak self] in self?.extensionContext?.cancelRequest(withError: CocoaError(.userCancelled)) })
        let host: UIHostingController<ShareView> = UIHostingController(rootView: ShareView(model: model))
        addChild(host)
        host.view.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(host.view)
        NSLayoutConstraint.activate([
            host.view.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            host.view.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            host.view.topAnchor.constraint(equalTo: view.topAnchor),
            host.view.bottomAnchor.constraint(equalTo: view.bottomAnchor),
        ])
        host.didMove(toParent: self)
        Task { await model.read() }
        Task { await model.readTargets() }
    }
}

/// What was shared, read from the extension's items, and how many items could not be read.
struct Shared: Sendable {
    var urls: [URL] = []
    var texts: [String] = []
    var pictures: [Data] = []
    var unread: Int = 0
}

/// A place the message can go, as the picker lists it.
struct ShareChoice: Identifiable, Hashable {
    let target: ShareTarget
    let title: String
    var id: ShareTarget { target }
}

/// The most pictures one share sends, the longest side each is sent at, and the most recent chats the picker lists.
private let maxPictures: Int = 4
private let pictureSide: CGFloat = 2048
private let recentChats: Int = 8

@MainActor
@Observable
final class ShareModel {
    enum Stage: Equatable {
        case reading
        case ready
        case sending
        /// Kept for Dot Next to send, for the reason `keptBecause` says.
        case kept
    }

    var shared: Shared = Shared()
    var note: String = ""
    var stage: Stage = .reading
    var problem: String?
    var keptBecause: KeptReason = .noAnswer
    var target: ShareTarget = .newChat(agent: nil)
    var agents: [ShareChoice] = []
    var chats: [ShareChoice] = []

    @ObservationIgnored private let items: [NSExtensionItem]
    /// The message's key: one message however often Send is tapped, or the app sends it again.
    @ObservationIgnored private let key: String = newMessageKey()
    @ObservationIgnored private let onDone: () -> Void
    @ObservationIgnored let onCancel: () -> Void
    @ObservationIgnored private let logger: Logger = Logger(subsystem: "dev.dotagent.phone.next", category: "share")

    init(items: [NSExtensionItem], onDone: @escaping () -> Void, onCancel: @escaping () -> Void) {
        self.items = items
        self.onDone = onDone
        self.onCancel = onCancel
    }

    private static var loopbackAllowed: Bool {
        #if DEBUG
            true
        #else
            false
        #endif
    }

    /// The daemon's API with the app's host and key, or the words of why there is none.
    private func api() -> Result<DaemonAPI, ShareProblem> {
        guard let host: DaemonHost = HostStore().load(loopbackAllowed: Self.loopbackAllowed) else { return .failure(.unpaired) }
        let saved: String?
        do {
            saved = try PhoneKeyStore().read()
        } catch {
            logger.error("phone key unreadable: error=\(error.description, privacy: .public)")
            return .failure(.keyUnreadable)
        }
        guard let key: String = saved else { return .failure(.unpaired) }
        return .success(DaemonAPI(host: host, key: key, session: DaemonAPI.makeSession(), streamSession: DaemonAPI.makeStreamSession()))
    }

    /// Reads the shared items: an address, a text and the pictures, each kind in the order shared. An item that cannot
    /// be read (a picture still in iCloud, a format the phone cannot draw) is logged and counted, and the sheet says so.
    func read() async {
        var found: Shared = Shared()
        for provider in items.flatMap({ $0.attachments ?? [] }) {
            do {
                // A picture first: a photo is handed over as a file's address too, which is no page to read.
                if provider.hasItemConformingToTypeIdentifier(UTType.image.identifier) {
                    if found.pictures.count < maxPictures {
                        found.pictures.append(try await jpeg(from: try await pictureData(provider)))
                    }
                } else if provider.hasItemConformingToTypeIdentifier(UTType.url.identifier) {
                    guard let url: URL = try await provider.loadItem(forTypeIdentifier: UTType.url.identifier) as? URL else {
                        throw CocoaError(.fileReadCorruptFile)
                    }
                    found.urls.append(url)
                } else if provider.hasItemConformingToTypeIdentifier(UTType.plainText.identifier) {
                    guard let text: String = try await provider.loadItem(forTypeIdentifier: UTType.plainText.identifier) as? String else {
                        throw CocoaError(.fileReadCorruptFile)
                    }
                    found.texts.append(text)
                }
            } catch {
                logger.error("a shared item could not be read: error=\(String(describing: error), privacy: .public)")
                found.unread += 1
            }
        }
        shared = found
        if found.unread > 0 {
            problem = String(
                localized: "\(found.unread) shared items could not be read and are left out.",
                comment: "Share sheet: some of what was shared could not be read; the number is how many")
        }
        stage = .ready
    }

    /// The places the message can go: the owner's agents and their recent chats, from the copy Dot Next keeps (shown at
    /// once, also offline), then from the Mac when it answers. A list that cannot be read leaves "New chat with Dot".
    func readTargets() async {
        if let folder: URL = Engine.groupFolder(),
            let kept: CacheEnvelope<ListProjection> = SyncCache(folder: folder.appending(path: "cache", directoryHint: .isDirectory)).loadList(now: Date().timeIntervalSince1970)
        {
            chats = Self.recent(kept.content.rows.map(\.summary))
        }
        guard case .success(let api) = api() else { return }
        async let agentsRead: [AgentSummary] = api.agents()
        async let listRead: ThreadsView = api.threadsView()
        do {
            agents = try await agentsRead.map { ShareChoice(target: .newChat(agent: $0.record.id), title: $0.record.name) }
        } catch {
            logger.notice("agents not read for the share sheet: error=\(String(describing: error), privacy: .public)")
        }
        do {
            chats = Self.recent(try await listRead.threads.map(\.summary))
        } catch {
            logger.notice("chats not read for the share sheet: error=\(String(describing: error), privacy: .public)")
        }
    }

    private static func recent(_ summaries: [ThreadSummary]) -> [ShareChoice] {
        summaries.sorted { $0.updatedAt > $1.updatedAt }.prefix(recentChats).map { summary in
            ShareChoice(target: .chat(thread: summary.id), title: summary.title.isEmpty ? String(localized: "Untitled chat", comment: "Share sheet: a chat with no title") : summary.title)
        }
    }

    /// Keeps the message in the share inbox, then sends it. Sent: the sheet closes. The Mac out of reach: it stays for
    /// Dot Next, and the sheet says so. Refused: it leaves the inbox and the sheet says why, the owner's words kept.
    func send() async {
        stage = .sending
        problem = nil
        guard let inbox: ShareInbox = ShareInbox.inGroup() else {
            fail(.noStorage)
            return
        }
        let reached: DaemonAPI
        switch api() {
        case .success(let api): reached = api
        case .failure(let why):
            fail(why)
            return
        }
        let files: [(name: String, mediaType: String, data: Data)] = shared.pictures.enumerated().map { ("shared-\($0.offset + 1).jpg", "image/jpeg", $0.element) }
        let kept: SharedSend
        do {
            kept = try inbox.keep(id: key, target: target, text: sharedWords(note: note, texts: shared.texts, urls: shared.urls), files: files, now: Date().timeIntervalSince1970)
        } catch {
            logger.error("a shared message could not be kept: error=\(String(describing: error), privacy: .public)")
            fail(.notKept)
            return
        }
        do {
            guard try await deliver(kept, inbox: inbox, api: reached, clock: SystemClock()) else {
                stage = .kept
                return
            }
            logger.info("shared to Dot: pictures=\(kept.files.count) addresses=\(self.shared.urls.count)")
            onDone()
        } catch let error where keptForTheApp(error) != nil {
            logger.notice("shared message kept for the app: error=\(error.description, privacy: .public)")
            keptBecause = keptForTheApp(error) ?? .noAnswer
            stage = .kept
        } catch {
            logger.error("sharing to Dot was refused: error=\(error.description, privacy: .public)")
            inbox.remove(kept)
            fail(refusal(error.statusCode ?? 0))
        }
    }

    func finish() { onDone() }

    private func fail(_ why: ShareProblem) {
        problem = why.words
        stage = .ready
    }
}

/// Why a share did not go, in the owner's words.
enum ShareProblem: Error {
    case unpaired
    case keyUnreadable
    case noStorage
    case notKept
    case signedOut
    case tooLong
    case refused(code: Int)

    var words: String {
        switch self {
        case .unpaired: String(localized: "Open Dot Next and pair it with your Mac first.", comment: "Share sheet: the app is not paired yet")
        case .keyUnreadable: String(localized: "Dot Next could not read this iPhone's key. Open Dot Next and pair again.", comment: "Share sheet: the Keychain could not be read")
        case .noStorage: String(localized: "Dot Next's storage is not there. Reinstall Dot Next.", comment: "Share sheet: the app group is missing")
        case .notKept: String(localized: "This iPhone could not keep the message. Free some space, then try again.", comment: "Share sheet: writing the message failed")
        case .signedOut: String(localized: "This iPhone is no longer paired with Dot. Open Dot Next and pair again.", comment: "Share sheet: the daemon refused the key")
        case .tooLong: String(localized: "Dot did not take it: it is too long. Share less of it, then try again.", comment: "Share sheet: the daemon refused a message that is too long")
        case .refused(let code): String(localized: "Dot refused it (\(code)). Try again, or open Dot Next.", comment: "Share sheet: the daemon refused the message; the number is its status")
        }
    }
}

/// Why a shared message was kept for Dot Next to send rather than sent.
enum KeptReason: Equatable {
    /// The Mac did not answer, or answered with a failure that passes.
    case noAnswer
    /// The address did not prove it holds this phone's key, so nothing was sent (item 2957): the app sends it once it does.
    case unproven
    /// The Mac's Dot has no `/api/proof`: the app sends it once Dot on the Mac is updated.
    case daemonTooOld

    var words: String {
        switch self {
        case .noAnswer:
            String(localized: "Open Dot Next to see your shared message.", comment: "Share sheet: the app handles the saved message instead of this sheet")
        case .unproven:
            String(
                localized: "This address did not prove it holds this iPhone's key. Dot Next sends this once it does.",
                comment: "Share sheet: the saved address did not prove it holds the phone's key, so the message is kept and goes later")
        case .daemonTooOld:
            String(
                localized: "Update Dot on your Mac. Dot Next sends this once it is updated.",
                comment: "Share sheet: the Mac's Dot is too old to prove it holds the key, so the message is kept and goes later")
        }
    }
}

/// Whether a failed send is kept for Dot Next to send, and why (pure); `nil` for a refusal. Nothing went out when the
/// proof stopped it (item 2957), so a moved address or an old Dot keeps the copy, as no answer does.
func keptForTheApp(_ error: DaemonRequestError) -> KeptReason? {
    switch error {
    case .undecodable(let path, _) where path == "/api/runs" || path.hasSuffix("/queue"): .noAnswer
    case .unproven: .unproven
    case .daemonTooOld: .daemonTooOld
    case .status(_, 409, _) where error.detail.range(of: "being sent already", options: .caseInsensitive) != nil: .noAnswer
    default: error.isRetryable ? .noAnswer : nil
    }
}

/// What the sheet says of a refusal by its status, in the owner's language: the daemon's own words are English.
func refusal(_ code: Int) -> ShareProblem {
    switch code {
    case 401, 403: .signedOut
    case 413, 422: .tooLong
    default: .refused(code: code)
    }
}

/// The bytes of the picture `provider` shares, read on the main actor that owns the provider.
@MainActor
private func pictureData(_ provider: NSItemProvider) async throws -> Data {
    let item: NSSecureCoding? = try await provider.loadItem(forTypeIdentifier: UTType.image.identifier)
    switch item {
    case let url as URL:
        return try Data(contentsOf: url)
    case let data as Data:
        return data
    case let picture as UIImage:
        guard let png: Data = picture.pngData() else { throw CocoaError(.fileReadCorruptFile) }
        return png
    default:
        throw CocoaError(.fileReadCorruptFile)
    }
}

/// `data` as a JPEG at most `pictureSide` pixels on its longer side, upright. ImageIO makes the small picture without
/// opening the whole one (a 48 MP photo opened takes some 195 MB, past what a share extension may hold), off the main
/// actor so that the sheet stays live; throws when it is no picture the phone can read.
private func jpeg(from data: Data) async throws -> Data {
    try await Task.detached(priority: .userInitiated) {
        guard let source: CGImageSource = CGImageSourceCreateWithData(data as CFData, nil) else { throw CocoaError(.fileReadCorruptFile) }
        let options: [CFString: Any] = [
            kCGImageSourceThumbnailMaxPixelSize: pictureSide,
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceShouldCacheImmediately: true,
        ]
        guard let small: CGImage = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else { throw CocoaError(.fileReadCorruptFile) }
        guard let jpeg: Data = UIImage(cgImage: small).jpegData(compressionQuality: 0.85) else { throw CocoaError(.fileWriteUnknown) }
        return jpeg
    }.value
}

struct ShareView: View {
    @Bindable var model: ShareModel

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField(String(localized: "What should Dot do with it?", comment: "Share sheet: the field for the owner's words"), text: $model.note, axis: .vertical)
                        .lineLimit(2...6)
                        .accessibilityIdentifier("share.note")
                }
                Section {
                    Picker(String(localized: "Send to", comment: "Share sheet: where the message goes"), selection: $model.target) {
                        Text(String(localized: "New chat with Dot", comment: "Share sheet: start a new chat with Dot")).tag(ShareTarget.newChat(agent: nil))
                        ForEach(model.agents) { agent in
                            Text(String(localized: "New chat with \(agent.title)", comment: "Share sheet: start a new chat with one of the owner's agents; the name is the agent's"))
                                .tag(agent.target)
                        }
                        if !model.chats.isEmpty {
                            Section(String(localized: "Recent chats", comment: "Share sheet: the chats the message can go into")) {
                                ForEach(model.chats) { chat in Text(chat.title).lineLimit(1).tag(chat.target) }
                            }
                        }
                    }
                    .pickerStyle(.navigationLink)
                    .accessibilityIdentifier("share.target")
                }
                Section(String(localized: "Sharing", comment: "Share sheet: the section that lists what is shared")) {
                    if model.stage == .reading {
                        ProgressView()
                    } else {
                        ForEach(model.shared.urls, id: \.self) { url in
                            Label(url.host() ?? url.absoluteString, systemImage: "link").lineLimit(1)
                        }
                        ForEach(Array(model.shared.texts.enumerated()), id: \.offset) { _, text in
                            Label(text, systemImage: "text.alignleft").lineLimit(2)
                        }
                        if !model.shared.pictures.isEmpty {
                            Label(
                                String(localized: "\(model.shared.pictures.count) pictures", comment: "Share sheet: how many pictures are shared"),
                                systemImage: "photo")
                        }
                    }
                }
                if model.stage == .kept {
                    Section {
                        Label(model.keptBecause.words, systemImage: "clock")
                    }
                }
                if let problem: String = model.problem {
                    Section {
                        Text(problem).foregroundStyle(Tone.failure)
                    }
                }
            }
            // The app's look: no system blue; the buttons are the ink, a failure the app's own red (Next/Design).
            .tint(Tone.text)
            .navigationTitle(String(localized: "Send to Dot", comment: "Share sheet: its title"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(String(localized: "Cancel", comment: "Share sheet: closes it without sending"), role: .cancel) { model.onCancel() }
                        .disabled(model.stage == .sending || model.stage == .kept)
                }
                ToolbarItem(placement: .confirmationAction) {
                    switch model.stage {
                    case .sending: ProgressView()
                    case .kept: Button(String(localized: "Done", comment: "Share sheet: closes it once the message is kept")) { model.finish() }
                    case .reading, .ready:
                        Button(String(localized: "Send", comment: "Share sheet: sends the message")) { Task { await model.send() } }
                            .disabled(model.stage == .reading)
                            .accessibilityIdentifier("share.send")
                    }
                }
            }
        }
    }
}
