import DotEngine
import DotLook
import PhotosUI
import SwiftUI
import UIKit
import UniformTypeIdentifiers
import VisionKit

/// The composer's two shapes (review S4): one capsule row at rest and while the owner types a short line (focus alone
/// does not change it, item 1924), split into the field and a toolbar once the owner writes more than a line, adds a
/// file or edits a queued message.
enum ComposerLayout: Equatable, Sendable {
    case compact
    case expanded

    static func of(text: String) -> ComposerLayout {
        if text.contains("\n") || text.count > 32 { return .expanded }
        return .compact
    }
}

/// What the model chip shows: the chat's model and level.
struct ModelChoice: Hashable, Identifiable {
    let ref: String
    let label: String
    /// The chat's mode; Auto is not said.
    let mode: ChatModeChoice
    let effort: String?
    /// The choice for the next message alone (`ultrathink`, `ultracode`), `nil` for none.
    let once: String?
    /// Fast mode is on for the next message.
    let fast: Bool
    var id: String { [ref, mode.rawValue, effort ?? "", once ?? "", fast ? "fast" : ""].joined(separator: "|") }
}

/// The composer's button beside the box: an ink disc of 44 pt. Its glyph says what a press does (send, stop or confirm
/// an edit).
struct ComposerButton: View {
    let buttons: ComposerButtons
    let perform: (ComposerAction) -> Void

    var body: some View {
        Button { perform(buttons.primary) } label: {
            Image(systemName: glyph(buttons.primary))
                .font(.system(.callout, weight: .semibold))
                .dynamicTypeSize(...DynamicTypeSize.xxxLarge)
                .foregroundStyle(buttons.enabled ? Tone.onAction : Tone.tertiary)
                .frame(width: Metric.hit, height: Metric.hit)
                .background(buttons.enabled ? Tone.action : Tone.nested, in: Circle())
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .disabled(!buttons.enabled)
        .keyboardShortcut(.return, modifiers: .command)
        .accessibilityLabel(composerActionWords(buttons.primary))
        .accessibilityHint(
            buttons.primary == .stop
                ? String(localized: "Stops the whole task", comment: "VoiceOver hint of Stop: stops the whole task (ask dock and composer)")
                : "")
        .accessibilityIdentifier("composer.send")
    }

    private func glyph(_ action: ComposerAction) -> String {
        switch action {
        case .send: "arrow.up"
        case .queue: "text.line.last.and.arrowtriangle.forward"
        case .steer: "arrow.turn.down.right"
        case .stop: "stop.fill"
        case .confirmEdit: "checkmark"
        }
    }
}

/// A round 44 pt toolbar button of the composer.
struct ComposerIconButton: View {
    let systemImage: String
    let label: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Symbol(name: systemImage, context: .toolbar)
                .foregroundStyle(Tone.secondary)
                .frame(width: Metric.hit, height: Metric.hit)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }
}

/// What the composer's pickers offer for a trigger (PLAN §22): the sections of one panel.
struct ComposerSuggestions: Sendable {
    let sections: @MainActor @Sendable (PickerTrigger) -> [PickerSection]

    static let none: ComposerSuggestions = ComposerSuggestions(sections: { _ in [] })
}

/// What the composer has to say (item 3809): why dictation cannot start or why the last recording ended early, and why
/// Talk could not start or why it ended. The screen places it over everything that floats above the box (the capsule,
/// the asks): between the capsule and the box it pushed the capsule up and read as part of neither. Reads the two
/// sessions itself, so a change of theirs draws this and not the screen.
struct ComposerNotices: View {
    let voice: VoiceInput
    /// The chat's Talk session (item 2744); `nil` where Talk cannot start.
    let talk: TalkSession?

    var body: some View {
        if let words = dictationNotice(phase: voice.phase, notice: voice.notice) {
            ComposerNotice(words: words, identifier: "composer.voiceLine", dismiss: { voice.clearFailure() })
        }
        if let talk, let words = talk.notice {
            ComposerNotice(words: words, identifier: "composer.talkLine", dismiss: { talk.clearNotice() })
        }
    }
}

/// The words dictation leaves over the composer (pure): why it failed, else why the last recording ended early.
func dictationNotice(phase: VoiceInput.Phase, notice: String?) -> String? {
    if case .failed(let words) = phase { return words }
    return notice
}

/// One of them: plain words on the composer's own glass, which keeps them readable over the transcript, and ✕.
private struct ComposerNotice: View {
    let words: String
    let identifier: String
    let dismiss: () -> Void

    var body: some View {
        HStack(alignment: .center, spacing: Space.xs) {
            Text(words).textRole(.footnote).foregroundStyle(Tone.text)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.vertical, Space.s)
                .accessibilityIdentifier(identifier)
            Button(action: dismiss) {
                Image(systemName: "xmark").font(.system(.footnote, weight: .semibold))
                    .foregroundStyle(Tone.glyph)
                    .frame(width: Metric.hit, height: Metric.hit)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(String(localized: "Dismiss", comment: "VoiceOver: the ✕ that closes a notice"))
        }
        .padding(.leading, Space.m)
        .composerGlass(in: rounded(Radius.inner))
        .onAppear { AccessibilityNotification.Announcement(words).post() }
    }
}

/// The composer, as a messenger's (item 3802): a round +, the box, and one round button beside it, all on glass. The
/// button is the microphone while there is nothing to send and nothing to stop (`composerDictates`), else what a press
/// does (`ComposerButton`), and the microphone then stands inside the box, in the camera's place. The box is one row
/// at rest; once the owner writes more than a line the model chip and the microphone stand under the words. The camera,
/// photos, files and a document scan go on the + menu in that order; `/` offers commands and skills, `@` agents.
/// The model chip (the model's provider mark and a chevron, never its name) is in both shapes and opens the chat's
/// settings (PLAN §24), the one grouped model picker; the microphone turns the pill into the recorder (`VoiceRecorderBar`),
/// whose ✓ puts the words in the field.
struct ComposerView: View {
    @Binding var text: String
    @Binding var attachments: [ComposerAttachment]
    /// A message the owner quotes (item 1972), shown in a card over the row; `nil` when none.
    @Binding var quote: String?
    /// Who said the quoted message; `nil` when the phone does not know.
    var quoteAuthor: QuoteAuthor? = nil
    let placeholder: String
    let buttons: ComposerButtons
    let perform: (ComposerAction) -> Void
    let model: ModelChoice?
    /// Opens the chat's settings sheet from the chip; `nil` shows no chip.
    let openSettings: (() -> Void)?
    let suggestions: ComposerSuggestions
    /// The field takes the focus as the composer appears (⇧⌘O's empty chat, item 3556); touch is unchanged elsewhere.
    var focusesOnAppear: Bool = false
    /// Told when the field takes or loses the cursor.
    var focusChanged: (Bool) -> Void = { _ in }
    @FocusState private var isFocused: Bool
    /// The screen's dictation: the screen owns it, so what it has to say (`ComposerNotices`) can stand where that
    /// screen has room for it, never between the box and the controls right over it (item 3809).
    let voice: VoiceInput
    @Environment(AppModel.self) private var app: AppModel
    @Environment(\.scenePhase) private var scenePhase: ScenePhase
    @State private var photoItems: [PhotosPickerItem] = []
    @State private var picking: Picker?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion: Bool
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize
    /// The hardware keyboard's send key (item 3542): the web's `dot.sendKey` choice, kept on this phone only.
    @AppStorage(PrefKey.sendKey) private var sendKeyRaw: String = SendKey.modEnter.rawValue

    @State private var preparing: Task<Void, Never>?
    /// The re-encoding of each video on show, so that the × of one gives that export up and not the whole pick.
    @State private var exports: [UUID: Task<ComposerAttachment, any Error>] = [:]
    @State private var mediaError: String?
    @State private var selectedStarter: PickerItem?
    @State private var keyboardSuggestion: String?
    @State private var dismissedSuggestionsFor: String?
    @State private var trimming: ComposerAttachment?
    /// The + menu of glass rows (item 4127); closed by a pick or a tap outside.
    @State private var attachMenuOpen: Bool = false

    private var blocksSending: Bool {
        buttons.primary != .stop && (preparing != nil || attachments.contains { $0.outgoing == nil })
    }

    enum Picker: String, Identifiable {
        case photos, camera, files, scan
        var id: String { rawValue }
    }

    var body: some View {
        // At the accessibility sizes the field takes its own line: one row would push the button off the edge.
        let layout: ComposerLayout =
            attachments.isEmpty && !dynamicTypeSize.isAccessibilitySize ? ComposerLayout.of(text: text) : .expanded
        let compact: Bool = layout == .compact
        VStack(alignment: .leading, spacing: Space.xs) {
            suggestionList
            // The + menu stands over the row, in the composer, so every action stays in sight (item 4127).
            if attachMenuOpen {
                ComposerAttachMenu(actions: attachActions) { action in
                    attachMenuOpen = false
                    take(action)
                }
                .transition(reduceMotion ? .opacity : .opacity.combined(with: .move(edge: .bottom)))
            }
            // A card of its own over the row (item 3863): the box keeps its size.
            if buttons.primary != .confirmEdit, let quoted = quote {
                QuoteCard(quote: quoted, author: quoteAuthor, remove: { quote = nil })
                    .transition(.opacity)
            }
            if voice.phase.isActive {
                VoiceRecorderBar(
                    levels: voice.levels, startedAt: voice.startedAt, heard: voice.heard, transcribing: voice.phase == .transcribing,
                    cancel: { voice.cancel() }, confirm: { voice.confirm() }
                )
                .padding(.horizontal, Space.xxs)
                .composerGlass(in: rounded(Radius.composer))
            } else {
                HStack(alignment: .bottom, spacing: Space.xs) {
                    if buttons.primary != .confirmEdit { plusMenu }
                    box(compact: compact)
                    if dictates {
                        micButton.composerGlass(in: Circle())
                    } else {
                        ComposerButton(buttons: buttons, perform: went).disabled(blocksSending)
                    }
                }
            }
        }
        .haptic(.medium, trigger: voice.phase == .recording)
        .onChange(of: text) {
            keyboardSuggestion = nil
            dismissedSuggestionsFor = nil
        }
        .onChange(of: quote) { _, now in if now != nil { isFocused = true } }
        .onAppear { if focusesOnAppear { isFocused = true } }
        .onChange(of: isFocused) { _, now in focusChanged(now) }
        .onChange(of: scenePhase) { _, phase in
            if phase == .background {
                voice.leftTheScreen()
            }
        }
        .animation(motionAnimation(.message, reduceMotion: reduceMotion), value: layout)
        .animation(motionAnimation(.message, reduceMotion: reduceMotion), value: quote)
        .animation(motionAnimation(.enter, reduceMotion: reduceMotion), value: attachMenuOpen)
        .photosPicker(isPresented: shown(.photos), selection: $photoItems, maxSelectionCount: OutgoingAttachment.maximumCount, matching: .any(of: [.images, .videos]), preferredItemEncoding: .current)
        .onChange(of: photoItems) { _, items in
            guard !items.isEmpty else { return }
            photoItems = []
            prepare(items, load: loadPhotoItem)
        }
        .fileImporter(isPresented: shown(.files), allowedContentTypes: [.item], allowsMultipleSelection: true) { result in
            switch result {
            case .success(let urls): prepare(urls, load: ComposerAttachment.document)
            case .failure(let error): mediaError = error.localizedDescription
            }
        }
        .fullScreenCover(item: Binding(get: { picking == .camera || picking == .scan ? picking : nil }, set: { picking = $0 })) { which in
            if which == .camera {
                CameraPicker { result in
                    picking = nil
                    switch result {
                    case .success(.photo(let image)): prepare([image], load: ComposerAttachment.photo)
                    case .success(.movie(let file)): prepare([file], load: { try await loadVideo($0, name: "Camera.mov") })
                    case .success(nil): break
                    case .failure(let error): mediaError = error.localizedDescription
                    }
                }
                .ignoresSafeArea()
            } else {
                DocumentScanner { pages in
                    picking = nil
                    if !pages.isEmpty { prepare(pages, load: ComposerAttachment.photo) }
                }
                .ignoresSafeArea()
            }
        }
        .sheet(item: $selectedStarter) { item in
            if let starter = item.starter {
                McpStarterSheet(title: item.name, starter: starter) { draft in
                    let start = text.lastIndex(where: \.isWhitespace).map { text.index(after: $0) } ?? text.startIndex
                    text.replaceSubrange(start..., with: draft)
                    selectedStarter = nil
                }
            }
        }
        .fullScreenCover(item: $trimming) { attachment in
            if case .needsTrim(let video, let name, let bytes) = attachment.content, let duration = attachment.duration {
                let limit: Double = max(0.1, min(3600, duration * Double(OutgoingAttachment.maximumMediaBytes) / Double(bytes) * 0.9))
                VideoTrimmer(file: video, maximumDuration: limit) { result in
                    trimming = nil
                    switch result {
                    case .success(let file?):
                        prepareReplacement(attachment.id, video: file, name: name)
                    case .success(nil): break
                    case .failure(let error): mediaError = error.localizedDescription
                    }
                }
                .ignoresSafeArea()
            }
        }
        .alert(String(localized: "Could not add attachment", comment: "Composer attachment error title"), isPresented: Binding(
            get: { mediaError != nil }, set: { if !$0 { mediaError = nil } }
        )) {
            Button(String(localized: "OK", comment: "Button that dismisses an alert"), role: .cancel) {}
        } message: {
            if let mediaError { Text(mediaError) }
        }
        .onDisappear {
            preparing?.cancel()
            // The microphone does not listen on behind another page (item 3931).
            voice.leftTheScreen()
        }
    }

    /// The button's doing, after the keyboard went away for a message that goes (`putsKeyboardAway`, item 2133).
    private func went(_ action: ComposerAction) {
        guard putsKeyboardAway(action, recording: voice.phase.isActive) else {
            perform(action)
            return
        }
        // The keyboard writes the correction it still offers as the field gives the cursor up. That has to land before the
        // words are read: read first, the box held other words than the ones sent, so it was not emptied (item 4035).
        UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
        isFocused = false
        Task { @MainActor in perform(action) }
    }

    /// Whether the round button beside the box is the microphone: not while words wait for the Mac to name a new chat,
    /// nor while a file is made ready, whose Send is only not ready yet.
    private var dictates: Bool {
        composerDictates(buttons) && preparing == nil && text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    private func box(compact: Bool) -> some View {
            VStack(alignment: .leading, spacing: 0) {
                if buttons.primary != .confirmEdit {
                    // A mentioned bot or team wears its face and tag colour over the box while typing (item 3778);
                    // the field itself is plain words, so the tags stand over it.
                    let mentioned: [MentionTag] = mentionTags(in: text, agents: app.agents, teams: app.teams)
                    if !mentioned.isEmpty {
                        MentionChips(tags: mentioned)
                            .padding(.horizontal, Space.m)
                            .padding(.top, Space.s)
                    }
                    if !attachments.isEmpty { attachmentStrip }
                    if preparing != nil {
                        ProgressView(String(localized: "Preparing attachments…", comment: "Composer status while opening or exporting selected files"))
                            .padding(.horizontal, Space.m)
                            .padding(.top, Space.s)
                    }
                }
                // One field in one place whatever the layout: a field made anew when the composer grows on focus would
                // take the focus away again (found in the N1 end-to-end check).
                HStack(alignment: .bottom, spacing: 0) {
                    // The system's placeholder colour reads at 1.72:1 on a light chat (item 3895). Lighter than words that were typed.
                    TextField(placeholder, text: $text, prompt: Text(placeholder).foregroundStyle(Tone.tertiary), axis: .vertical)
                        .textRole(.body).foregroundStyle(Tone.text).tint(Tone.text)
                        .lineLimit(compact ? 1...4 : 1...6)
                        .focused($isFocused)
                        .onKeyPress(.upArrow) { moveSuggestion(by: -1) }
                        .onKeyPress(.downArrow) { moveSuggestion(by: 1) }
                        .onKeyPress(keys: [.return], phases: .down) { press in pressReturn(press) }
                        .onKeyPress(.escape) { dismissSuggestions() }
                        .accessibilityIdentifier("composer.field")
                        .padding(.vertical, compact ? Space.s : 0)
                        .padding(.leading, Space.m - Space.xxs)
                        .padding(.trailing, compact ? 0 : Space.m - Space.xxs)
                        .padding(.top, compact ? 0 : Space.m)
                    if compact {
                        modelChip(.markOnly)
                        if dictates { cameraButton } else { micButton }
                    }
                }
                if !compact {
                    HStack(spacing: 0) {
                        modelChip(.named)
                        Spacer(minLength: 0)
                        if dictates { cameraButton } else { micButton }
                    }
                }
            }
            .padding(.horizontal, Space.xxs)
            .composerGlass(in: rounded(Radius.composer))
    }
}

extension ComposerView {
    private func shown(_ source: Picker) -> Binding<Bool> {
        Binding(get: { picking == source }, set: { if !$0, picking == source { picking = nil } })
    }

    private func loadPhotoItem(_ item: PhotosPickerItem) async throws -> ComposerAttachment {
        if item.supportedContentTypes.contains(where: { $0.conforms(to: .movie) || $0.conforms(to: .video) }) {
            guard let movie = try await item.loadTransferable(type: MovieFile.self) else { throw ComposerMediaError.invalidVideo("Video") }
            return try await loadVideo(movie, name: movie.originalName)
        }
        // Decoded at the upload size, never at a camera's 12 MP (item 1926).
        guard let data = try await item.loadTransferable(type: Data.self), let image = ImageSizing.decoded(data, longest: ImageSizing.upload) else {
            throw ComposerMediaError.invalidImage
        }
        return try ComposerAttachment.photo(image)
    }

    private func prepare<Item>(_ items: [Item], load: @escaping @MainActor (Item) async throws -> ComposerAttachment) {
        preparing = Task {
            defer { preparing = nil }
            var errors: [String] = []
            for item in items {
                guard !Task.isCancelled else { return }
                guard attachments.count < OutgoingAttachment.maximumCount else {
                    errors.append(ComposerMediaError.tooMany.localizedDescription)
                    break
                }
                do {
                    let attachment: ComposerAttachment = try await load(item)
                    try Task.checkCancellation()
                    // A video's tile is on show already, as it is made ready (``loadVideo``).
                    if !attachments.contains(where: { $0.id == attachment.id }) { attachments.append(attachment) }
                } catch is CancellationError {
                    // The whole pick given up (the composer left), or one video (its × was pressed): the rest goes on.
                    if Task.isCancelled { return }
                } catch {
                    guard !Task.isCancelled else { return }
                    errors.append(error.localizedDescription)
                }
            }
            if !errors.isEmpty { mediaError = errors.joined(separator: "\n") }
        }
    }

    /// A video added: its tile (first frame, length, a ring) is on show at once, and is made ready in its place while the
    /// file is re-encoded. A video that fails or is given up leaves no tile.
    private func loadVideo(_ movie: MovieFile, name: String) async throws -> ComposerAttachment {
        let id: UUID = UUID()
        let shown: ComposerAttachment = try await ComposerAttachment.exportingVideo(movie, name: name, id: id)
        attachments.append(shown)
        let progress: ExportProgress? = shown.exportProgress
        let export: Task<ComposerAttachment, any Error> = Task { try await ComposerAttachment.video(movie, name: name, id: id, progress: progress) }
        exports[id] = export
        defer { exports[id] = nil }
        do {
            let ready: ComposerAttachment = try await withTaskCancellationHandler { try await export.value } onCancel: { export.cancel() }
            try Task.checkCancellation()
            // The owner took the tile away while it was made: nothing is added in its place.
            guard let index = attachments.firstIndex(where: { $0.id == id }) else { throw CancellationError() }
            attachments[index] = ready
            return ready
        } catch {
            attachments.removeAll { $0.id == id }
            throw error
        }
    }

    private func prepareReplacement(_ id: UUID, video: MovieFile, name: String) {
        preparing = Task {
            defer { preparing = nil }
            do {
                let attachment: ComposerAttachment = try await ComposerAttachment.video(video, name: name, id: id, progress: nil)
                try Task.checkCancellation()
                if let index = attachments.firstIndex(where: { $0.id == id }) { attachments[index] = attachment }
            } catch {
                if !Task.isCancelled { mediaError = error.localizedDescription }
            }
        }
    }

    private func choosePhotos() {
        #if DEBUG
            // UI tests use their bundled movie but exercise the same export and chip as a picker selection.
            if let encoded = ProcessInfo.processInfo.environment["DotNextTestVideo"], let data = Data(base64Encoded: encoded) {
                prepare([data]) { bytes in
                    let file: MovieFile = MovieFile(fileExtension: "mp4")
                    try bytes.write(to: file.url)
                    return try await loadVideo(file, name: "Sample.mp4")
                }
                return
            }
            // And their bundled photo, as a picked one goes (item 2752).
            if let encoded = ProcessInfo.processInfo.environment["DotNextTestPhoto"], let data = Data(base64Encoded: encoded) {
                prepare([data]) { bytes in
                    guard let image: UIImage = UIImage(data: bytes) else { throw ComposerMediaError.invalidImage }
                    return try ComposerAttachment.photo(image)
                }
                return
            }
        #endif
        picking = .photos
    }

    private var attachActions: [ComposerAttachAction] {
        composerAttachActions(
            camera: UIImagePickerController.isSourceTypeAvailable(.camera),
            scan: VNDocumentCameraViewController.isSupported,
            paste: UIPasteboard.general.hasImages)
    }

    private var plusMenu: some View {
        Button {
            attachMenuOpen.toggle()
        } label: {
            Symbol(name: "plus", context: .toolbar).foregroundStyle(Tone.text).frame(width: Metric.hit, height: Metric.hit)
                .composerGlass(in: Circle()).contentShape(Circle())
        }
        .buttonStyle(.plain)
        .disabled(preparing != nil)
        .accessibilityIdentifier("composer.attach")
        .accessibilityLabel(String(localized: "Attach", comment: "VoiceOver: the composer's button that adds a photo or file"))
        .accessibilityAddTraits(attachMenuOpen ? .isSelected : [])
    }

    private func take(_ action: ComposerAttachAction) {
        switch action.kind {
        case .photos: choosePhotos()
        case .camera: picking = .camera
        case .scan: picking = .scan
        case .files: picking = .files
        case .paste:
            if let images = UIPasteboard.general.images { prepare(images, load: ComposerAttachment.photo) }
        }
    }

    /// How much of the model the chip says: the one-line capsule has the provider's mark and a chevron alone; the
    /// expanded one, which has the room, adds the model's name and, in grey, its level and fast mode (the name stays
    /// without the provider, whose mark is there).
    enum ChipStyle {
        case markOnly
        case named
    }

    /// The model chip. VoiceOver reads the model, its level and fast mode in both styles. At the accessibility sizes
    /// the name may truncate and the level and the chevron give way; the mark stays.
    @ViewBuilder fileprivate func modelChip(_ style: ChipStyle) -> some View {
        if let model, let openSettings {
            let provider: String = providerOfModel(model.ref, in: app.models)
            let detail: String? = shownChipDetail(model)
            let accessible: Bool = dynamicTypeSize.isAccessibilitySize
            Button(action: openSettings) {
                HStack(spacing: Space.xs) {
                    modelMarkImage(model)
                    if style == .named {
                        Text(modelNameWithoutProvider(model.label, provider: provider)).textRole(.body).fontWeight(.medium)
                            .foregroundStyle(Tone.text).lineLimit(1).truncationMode(.tail)
                            .accessibilityIdentifier("composer.model.name")
                        if let detail, !accessible {
                            Text(detail).textRole(.footnote).foregroundStyle(Tone.tertiary).lineLimit(1).layoutPriority(-1)
                                .accessibilityIdentifier("composer.model.detail")
                        }
                    }
                    if !accessible { Symbol(name: "chevron.down", context: .status).foregroundStyle(Tone.glyph) }
                }
                .padding(.horizontal, Space.xs)
                .frame(minWidth: Metric.hit, minHeight: Metric.hit)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(String(localized: "Model: \(chipWords(model))", comment: "VoiceOver: the composer's model button; the argument is the model and effort"))
            .accessibilityHint(String(localized: "Opens the chat's settings", comment: "VoiceOver hint of the composer's model chip"))
            .accessibilityIdentifier("composer.model")
        }
    }

    @ViewBuilder private func modelMarkImage(_ choice: ModelChoice) -> some View {
        switch modelMark(ref: choice.ref, provider: providerOfModel(choice.ref, in: app.models)) {
        case .asset(let name):
            Image(name).resizable().renderingMode(.template).scaledToFit().frame(width: 20, height: 20).foregroundStyle(Tone.text)
        case .symbol(let name):
            AppGlyph(name: name, size: 20).frame(width: 20, height: 20).foregroundStyle(Tone.text).accessibilityHidden(true)
        }
    }

    private func chipWords(_ choice: ModelChoice) -> String {
        [choice.label, shownChipDetail(choice)].compactMap { $0 }.joined(separator: " · ")
    }

    /// The mode, level and fast mode the chip says after the name; none while developer mode is off (item 3020), as the
    /// chat's settings then offer none of them.
    private func shownChipDetail(_ choice: ModelChoice) -> String? {
        app.developerMode ? chipDetail(mode: choice.mode, effort: choice.effort, once: choice.once, fast: choice.fast) : nil
    }

    /// The camera in the empty box, one tap away as in a messenger; nothing on a device without one.
    @ViewBuilder fileprivate var cameraButton: some View {
        if UIImagePickerController.isSourceTypeAvailable(.camera) {
            ComposerIconButton(systemImage: "camera", label: String(localized: "Camera", comment: "Composer + menu: takes a photo or records a video")) { picking = .camera }
                .accessibilityIdentifier("composer.camera")
        }
    }

    /// The microphone: the composer becomes the recorder; ✓ adds the words after what was typed.
    fileprivate var micButton: some View {
        ComposerIconButton(systemImage: "mic", label: String(localized: "Dictate", comment: "VoiceOver: the composer's microphone button")) {
            let defaults: UserDefaults = .standard
            voice.start(
                VoiceInput.Start(
                    on: TranscribeOn.current(defaults), mac: app.engine?.api, locale: DictationLanguage.current(defaults).locale(app: Locale.current),
                    order: MicSlot.read(defaults),
                    deliver: { words in text = DictationText.merged(base: text, heard: words) },
                    learned: { port in MicSlot.write(learning(port, into: MicSlot.read(defaults)), defaults) }))
        }
        .accessibilityIdentifier("composer.mic")
    }

    private var attachmentStrip: some View {
        ScrollView(.horizontal) {
            HStack(spacing: Space.xs) {
                ForEach(attachments) { attachment in
                    ComposerAttachmentChip(attachment: attachment, trim: { trimming = attachment }, remove: {
                        // A video being re-encoded is given up with its tile; the rest of the pick goes on.
                        exports[attachment.id]?.cancel()
                        attachments.removeAll { $0.id == attachment.id }
                    })
                    .disabled(preparing != nil && attachment.exportProgress == nil)
                }
            }
            .padding(.horizontal, Space.m)
            .padding(.top, Space.m)
        }
        .scrollIndicators(.hidden)
    }

    private var suggestionSections: [PickerSection] {
        guard dismissedSuggestionsFor != text else { return [] }
        guard let trigger = pickerTrigger(in: text) else { return [] }
        return suggestions.sections(trigger)
    }

    private func pickSuggestion(_ item: PickerItem) {
        if item.starter != nil {
            dismissSuggestionsForCurrentText()
            selectedStarter = item
        } else {
            text = completing(text, with: item.token)
        }
    }

    private func moveSuggestion(by offset: Int) -> KeyPress.Result {
        let items: [PickerItem] = suggestionSections.flatMap(\.items)
        guard !items.isEmpty else { return .ignored }
        let current: Int? = items.firstIndex { $0.id == keyboardSuggestion }
        let next: Int = current.map { ($0 + offset + items.count) % items.count } ?? (offset > 0 ? 0 : items.count - 1)
        keyboardSuggestion = items[next].id
        return .handled
    }

    private func chooseSuggestion() -> KeyPress.Result {
        pickOpenSuggestion() ? .handled : .ignored
    }

    private func pickOpenSuggestion() -> Bool {
        let items: [PickerItem] = suggestionSections.flatMap(\.items)
        guard let item = items.first(where: { $0.id == keyboardSuggestion }) ?? items.first else { return false }
        pickSuggestion(item)
        return true
    }

    /// What Return does with a hardware keyboard (item 3542): a plain Return picks an open suggestion first, then sends
    /// only with the Return choice; Shift+Return always adds a line, and Command+Return stays with the button's shortcut.
    private func pressReturn(_ press: KeyPress) -> KeyPress.Result {
        let held: ComposerKeyModifiers = heldModifiers(press.modifiers)
        if held.isEmpty, pickOpenSuggestion() { return .handled }
        switch composerKeyAction(key: .returnKey, modifiers: held, choice: SendKey.chosen(sendKeyRaw)) {
        case .send:
            // ComposerButton's keyboardShortcut sends on ⌘Return, whether or not the field has focus.
            guard !held.contains(.command) else { return .ignored }
            guard buttons.enabled, !blocksSending, buttons.primary != .stop else { return .ignored }
            went(buttons.primary)
            return .handled
        case .newLine, .ignored:
            return .ignored
        }
    }

    /// The event's modifiers the send-key rule knows (item 3542); Caps Lock and the like do not change it.
    private func heldModifiers(_ modifiers: EventModifiers) -> ComposerKeyModifiers {
        var held: ComposerKeyModifiers = []
        if modifiers.contains(.shift) { held.insert(.shift) }
        if modifiers.contains(.control) { held.insert(.control) }
        if modifiers.contains(.option) { held.insert(.option) }
        if modifiers.contains(.command) { held.insert(.command) }
        return held
    }

    private func dismissSuggestions() -> KeyPress.Result {
        guard !suggestionSections.isEmpty else { return .ignored }
        dismissSuggestionsForCurrentText()
        return .handled
    }

    private func dismissSuggestionsForCurrentText() {
        keyboardSuggestion = nil
        dismissedSuggestionsFor = text
    }

    /// The one panel above the composer: short descriptions, with the same pick for touch and hardware keys.
    @ViewBuilder private var suggestionList: some View {
        let sections: [PickerSection] = suggestionSections
        if !sections.isEmpty {
            ScrollViewReader { reader in
                ScrollView {
                    VStack(alignment: .leading, spacing: Space.xs) {
                        ForEach(sections) { section in
                            Text(pickerHeader(section.kind)).textRole(.label).fontWeight(.medium)
                                .foregroundStyle(Tone.secondary).padding(.horizontal, Space.m).padding(.top, Space.xs)
                                .accessibilityAddTraits(.isHeader)
                            ForEach(section.items) { item in
                                Button { pickSuggestion(item) } label: {
                                    HStack(alignment: .firstTextBaseline, spacing: Space.s) {
                                        pickerMark(item).iconSlot()
                                        Text(item.kind == .command || item.kind == .skill ? item.token : item.name).textRole(.body).foregroundStyle(Tone.text)
                                            .lineLimit(1).layoutPriority(1)
                                        Text(item.detail).textRole(.footnote).foregroundStyle(Tone.tertiary).lineLimit(1)
                                        Spacer(minLength: 0)
                                    }
                                    .padding(.horizontal, Space.m)
                                    .frame(minHeight: Metric.hit)
                                    .background(item.id == keyboardSuggestion ? Tone.action.opacity(0.12) : Color.clear)
                                    .contentShape(Rectangle())
                                }
                                .buttonStyle(.plain)
                                .accessibilityElement(children: .combine)
                                .accessibilityIdentifier("picker.row")
                                .id(item.id)
                            }
                        }
                    }
                    .padding(.vertical, Space.xs)
                }
                .onChange(of: keyboardSuggestion) { _, selected in
                    if let selected { reader.scrollTo(selected) }
                }
            }
            .scrollBounceBehavior(.basedOnSize)
            // Bounded, so the composer under it stays above the keyboard.
            .frame(maxHeight: 230)
            .fixedSize(horizontal: false, vertical: true)
            .background(Tone.chatCard, in: rounded(Radius.bubble))
        }
    }
}

extension ComposerView {
    /// What a picker row wears before its name: the face of whose it is (items 2755 and 3508) — Dot's own, a bot's
    /// coloured face in its own look, or a group's bots' — and any other row its kind's symbol.
    @ViewBuilder func pickerMark(_ item: PickerItem) -> some View {
        switch item.owner {
        case .bot(let id) where id == dotAgentId:
            DotFace(size: Metric.slotFace)
        case .bot(let id):
            BotFace(id: id, look: app.agents.first { $0.record.id == id }?.record.look, size: Metric.slotFace)
        case .group(let id):
            TeamFaces(members: app.teams.first { $0.record.id == id }?.members ?? [], size: Metric.slotFace * 0.65, most: 2)
        case nil:
            Symbol(name: pickerSymbol(item.kind), context: .tool).foregroundStyle(Tone.secondary)
        }
    }
}

/// Collect the arguments on the phone before inserting the server's text into the editable draft.
private struct McpStarterSheet: View {
    let title: String
    let starter: PalettePrompt
    let insert: (String) -> Void
    @Environment(AppModel.self) private var app: AppModel
    @Environment(\.dismiss) private var dismiss: DismissAction
    @State private var arguments: [String: String] = [:]
    @State private var failure: SettingsFailure?
    @State private var loading: Bool = false

    var body: some View {
        NavigationStack {
            Form {
                Text(String(localized: "Review your draft before sending.", comment: "MCP starter form instruction"))
                ForEach(starter.prompt.arguments, id: \.name) { argument in
                    VStack(alignment: .leading) {
                        TextField(argument.name, text: Binding(
                            get: { arguments[argument.name, default: ""] },
                            set: { arguments[argument.name] = $0 }))
                            .textInputAutocapitalization(.never)
                        if let detail = argument.description { Text(detail).foregroundStyle(Tone.secondary) }
                        if argument.required {
                            Text(String(localized: "Required", comment: "MCP starter form: a required argument"))
                                .foregroundStyle(Tone.secondary)
                        }
                    }
                }
                if let failure {
                    Text(failureWords(failure)).foregroundStyle(Tone.text)
                }
            }
            .disabled(loading)
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(String(localized: "Cancel", comment: "Closes an MCP starter form"), role: .cancel) { dismiss() }
                        .disabled(loading)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(String(localized: "Insert draft", comment: "Puts the expanded MCP prompt into the composer")) {
                        Task { await expand() }
                    }
                    .disabled(loading || starter.prompt.arguments.contains {
                        $0.required && arguments[$0.name, default: ""].trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                    })
                }
            }
        }
        .interactiveDismissDisabled(loading)
    }

    private func expand() async {
        guard let api = app.settingsAPI else {
            failure = .unreachable
            return
        }
        loading = true
        defer { loading = false }
        do {
            insert(try await api.expandPrompt(starter, arguments: arguments.filter { !$0.value.isEmpty }))
        } catch {
            failure = settingsFailure(error)
        }
    }
}

/// The bar over the composer while a queued message is edited (§20): "Editing queued message · Cancel".
struct EditingQueuedBar: View {
    let cancel: () -> Void

    var body: some View {
        HStack(spacing: Space.xs) {
            Symbol(name: "pencil", context: .tool).foregroundStyle(Tone.secondary)
            Text(String(localized: "Editing queued message", comment: "Bar over the composer while a queued message is edited")).textRole(.footnote).foregroundStyle(Tone.secondary)
            Spacer(minLength: 0)
            Button(String(localized: "Cancel", comment: "Edit sheet toolbar: discards the edits"), action: cancel)
                .textRole(.body).fontWeight(.medium).foregroundStyle(Tone.text).frame(minHeight: Metric.hit)
                .accessibilityIdentifier("composer.cancelEdit")
        }
        .padding(.horizontal, Space.m)
    }
}

/// The system camera, with its own photo and video controls.
struct CameraPicker: UIViewControllerRepresentable {
    enum Capture {
        case photo(UIImage)
        case movie(MovieFile)
    }

    let done: (Result<Capture?, Error>) -> Void

    func makeUIViewController(context: Context) -> UIImagePickerController {
        let picker: UIImagePickerController = UIImagePickerController()
        picker.sourceType = .camera
        picker.mediaTypes = UIImagePickerController.availableMediaTypes(for: .camera)?
            .filter { $0 == UTType.image.identifier || $0 == UTType.movie.identifier } ?? [UTType.image.identifier]
        picker.videoQuality = .typeHigh
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ controller: UIImagePickerController, context: Context) {}
    func makeCoordinator() -> Coordinator { Coordinator(done: done) }

    final class Coordinator: NSObject, UIImagePickerControllerDelegate, UINavigationControllerDelegate {
        let done: (Result<Capture?, Error>) -> Void
        init(done: @escaping (Result<Capture?, Error>) -> Void) { self.done = done }

        func imagePickerController(_ picker: UIImagePickerController, didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]) {
            if let url = info[.mediaURL] as? URL {
                done(Result { .movie(try MovieFile.copy(url)) })
            } else if let image = info[.originalImage] as? UIImage {
                done(.success(.photo(image)))
            } else {
                done(.failure(ComposerMediaError.invalidImage))
            }
        }

        func imagePickerControllerDidCancel(_ picker: UIImagePickerController) { done(.success(nil)) }
    }
}

/// The system document scanner: each page as an image.
struct DocumentScanner: UIViewControllerRepresentable {
    let done: ([UIImage]) -> Void

    func makeUIViewController(context: Context) -> VNDocumentCameraViewController {
        let scanner: VNDocumentCameraViewController = VNDocumentCameraViewController()
        scanner.delegate = context.coordinator
        return scanner
    }

    func updateUIViewController(_ controller: VNDocumentCameraViewController, context: Context) {}
    func makeCoordinator() -> Coordinator { Coordinator(done: done) }

    final class Coordinator: NSObject, VNDocumentCameraViewControllerDelegate {
        let done: ([UIImage]) -> Void
        init(done: @escaping ([UIImage]) -> Void) { self.done = done }
        func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFinishWith scan: VNDocumentCameraScan) {
            done((0..<scan.pageCount).map { scan.imageOfPage(at: $0) })
        }
        func documentCameraViewControllerDidCancel(_ controller: VNDocumentCameraViewController) { done([]) }
        func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFailWithError error: Error) { done([]) }
    }
}

/// A lasting break in contact with the Mac. A newly paired client may have no previous contact to show.
struct LinkLine: Equatable, Sendable {
    let lastContact: Double?

    var words: String {
        guard let lastContact else {
            return String(localized: "Mac asleep or unreachable", comment: "Connection status when the last contact time is unknown")
        }
        let time: String = clockWords(Date(timeIntervalSince1970: lastContact), format: .twentyFour, locale: .current)
        return String(localized: "Mac asleep or unreachable since \(time)", comment: "Connection status with the time of the last successful contact")
    }
}

/// What the floating capsule says about the chat's work; a segment exists only while it has something to say. A run
/// that simply works has no segment and the capsule no Stop (item 2105, the owner's word of 2026-11-28): the
/// transcript's live line says it works, and the composer's button, with the field empty, is its Stop.
struct WorkingSummary: Equatable, Sendable {
    /// The chat's state while it is more than work: it waits on the owner (item 1769: never what the run does, which
    /// the transcript's live line says); `nil` while the run simply works.
    let status: ChatStatus?
    /// Since when the run works, which the clock beside "Waiting on you" counts every second, whether events come or
    /// not.
    let since: Date?
    let queued: Int
    /// How the link to the Mac stands while it is not live, in the status's place (item 1931); `nil` while the chat is
    /// live.
    let link: LinkLine?
    /// The chat's tasks that work or wait on the owner (item 2013), or ended unseen (`capsuleTaskCount`, item 2756); 0
    /// hides the segment.
    let tasks: Int
    /// The chat's tasks whose end the owner has not seen (item 2756): the segment wears the unread dot.
    let unreadTasks: Int
    /// The Chats button (item 2722): how many of the bot's other chats work, wait on the owner or are unread; `nil` hides
    /// the segment (a chat with no other chat to go to, or one that is not a bot's).
    let chats: Int?
    /// The chat's run drives a browser or the Mac, which the owner can watch (item 4039).
    let live: Bool

    /// The pill opens with the link's words or the status.
    var leads: Bool { status != nil || link != nil }

    var isEmpty: Bool { !leads && !live && queued == 0 && tasks == 0 && chats == nil }
}

/// The working capsule and the scroll-to-bottom circle in one glass container, so the two merge (plan §4.1, R-a §3).
/// The capsule is one pill for everything about the chat's work, thin dividers between its segments (item 1880, the
/// owner's reference app): "Waiting on you, 1m 50s" | watch live | queued | tasks | Chats. The plan and the helpers are lines of the ⋯
/// menu (item 3999).
/// A run that simply works has no segment and the pill no Stop (item 2105): the live line says it, the composer's
/// button stops it. Each segment is its own button, at least 44 pt each way. It stays one line at the default text
/// size: in words where they fit, else as their glyphs with the numbers (the smallest iPhone with every segment shown). No segment spins. At the accessibility sizes the segments stack, as glyphs.
struct FloatingWorkingControl: View {
    let summary: WorkingSummary
    let showsScrollToBottom: Bool
    let openStatus: () -> Void
    let openLive: () -> Void
    let openQueue: () -> Void
    let openTasks: () -> Void
    let openChats: () -> Void
    let scrollToBottom: () -> Void
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize

    var body: some View {
        GlassEffectContainer(spacing: 12) {
            HStack(spacing: Space.xs) {
                if !summary.isEmpty {
                    if compact {
                        capsule(glyphs: true)
                    } else {
                        // One line always: in words where they fit, else as glyphs (the smallest iPhone with every
                        // segment shown).
                        ViewThatFits(in: .horizontal) {
                            capsule(glyphs: false)
                            capsule(glyphs: true)
                        }
                    }
                }
                if showsScrollToBottom {
                    Button(action: scrollToBottom) {
                        Symbol(name: "chevron.down", context: .toolbar)
                            .foregroundStyle(Tone.text)
                            .frame(width: Metric.hit, height: Metric.hit)
                            .contentShape(Circle())
                    }
                    .buttonStyle(.plain)
                    .interactiveGlass(in: Circle())
                    .accessibilityLabel(String(localized: "Scroll to the newest message", comment: "VoiceOver: the round button over the composer"))
                    .accessibilityIdentifier("chat.scrollToBottom")
                }
            }
        }
    }

    private var compact: Bool { dynamicTypeSize.isAccessibilitySize }

    /// The pill; with `glyphs`, the segments are their glyphs with the numbers, and the segments sit closer.
    private func capsule(glyphs: Bool) -> some View {
        let inset: CGFloat = glyphs ? Space.xs : Space.s
        let layout: AnyLayout = compact ? AnyLayout(VStackLayout(alignment: .leading, spacing: 0)) : AnyLayout(HStackLayout(spacing: 0))
        return layout {
            if let link = summary.link {
                segment(action: openStatus, label: link.words, inset: inset) {
                    Text(link.words).textRole(.label).fontWeight(.medium).foregroundStyle(Tone.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .accessibilityIdentifier("capsule.link")
            } else if let status = summary.status {
                // The status and its clock are drawn every second, whether events come or not: a clock drawn with
                // the screen froze between events and jumped when they came (the owner's report of 2026-11-25). The
                // ticks are counted from the run's start, never from `.now`: a schedule from `.now` began again at
                // every drawing of the screen, so words streaming faster than once a second held the clock still.
                TimelineView(.periodic(from: summary.since ?? .distantPast, by: 1)) { context in
                    let clock: String? = summary.since.map { elapsedWords(from: $0, to: context.date) }
                    segment(action: openStatus, label: [status.word, clock].compactMap { $0 }.joined(separator: ", "), inset: inset) {
                        // A status that is not work (asks, failed) keeps its mark. The clock stands under it at the
                        // accessibility sizes, where both do not fit beside each other.
                        let line: AnyLayout =
                            compact ? AnyLayout(VStackLayout(alignment: .leading, spacing: 0)) : AnyLayout(HStackLayout(spacing: Space.xxs + 1))
                        line {
                            StatusWord(status: status)
                            if let clock {
                                Text(clock).textRole(.label).foregroundStyle(Tone.tertiary).tabularNumbers().lineLimit(1).fixedSize()
                            }
                        }
                    }
                    .accessibilityIdentifier("capsule.status")
                }
            }
            if summary.live {
                if summary.leads { divider }
                let words: String = String(localized: "Watch live", comment: "The capsule over the composer: opens the live picture of what the run does")
                segment(action: openLive, label: words, inset: inset) {
                    HStack(spacing: Space.xxs) {
                        Image(systemName: "display")
                        if !glyphs { Text(verbatim: words).lineLimit(1).fixedSize() }
                    }
                    .textRole(.label).fontWeight(.medium).foregroundStyle(Tone.secondary)
                }
                .accessibilityIdentifier("chat.watchLive")
            }
            if summary.queued > 0 {
                if summary.leads || summary.live { divider }
                segment(action: openQueue, label: String(localized: "\(summary.queued) queued", comment: "VoiceOver: the capsule segment of queued messages; the argument is their count"), inset: inset) {
                    Label { Text(verbatim: "\(summary.queued)").lineLimit(1).fixedSize() } icon: { Image(systemName: "list.number") }.textRole(.label).fontWeight(.medium)
                        .tabularNumbers().foregroundStyle(Tone.secondary)
                }
                .accessibilityIdentifier("capsule.queue")
            }
            if summary.tasks > 0 {
                if summary.leads || summary.live || summary.queued > 0 { divider }
                let words: String = String(localized: "\(summary.tasks) tasks", comment: "The capsule segment of the chat's tasks at work or waiting on the owner; the argument is their count")
                let unread: String = String(localized: "task.unread", defaultValue: "Unread", comment: "Tasks sheet and capsule: a task whose end the owner has not seen")
                segment(action: openTasks, label: summary.unreadTasks > 0 ? "\(words), \(unread)" : words, inset: inset) {
                    HStack(spacing: Space.xxs) {
                        Label {
                            Text(verbatim: glyphs ? "\(summary.tasks)" : words).lineLimit(1).fixedSize()
                        } icon: {
                            Image(systemName: "square.stack")
                        }
                        .textRole(.label).fontWeight(.medium).tabularNumbers().foregroundStyle(Tone.secondary)
                        // A task that ended unseen (item 2756): its chat's row is unread for it, and this is the way to it.
                        if summary.unreadTasks > 0 { Circle().fill(Tone.action).frame(width: 8, height: 8) }
                    }
                }
                .accessibilityIdentifier("capsule.tasks")
            }
            if let chats = summary.chats {
                if summary.leads || summary.live || summary.queued > 0 || summary.tasks > 0 { divider }
                let words: String = String(localized: "Chats", comment: "Title of the chat list")
                let label: String =
                    chats > 0
                    ? String(localized: "Chats, \(chats) at work or unread", comment: "VoiceOver: the capsule's button of the bot's chats; the argument is how many of its other chats work, wait on the owner or are unread")
                    : words
                segment(action: openChats, label: label, inset: inset) {
                    HStack(spacing: Space.xxs) {
                        Image(systemName: "bubble.left.and.bubble.right")
                        if !glyphs { Text(verbatim: words).lineLimit(1).fixedSize() }
                        if chats > 0 { Text(verbatim: "\(chats)").lineLimit(1).fixedSize().foregroundStyle(Tone.live) }
                    }
                    .textRole(.label).fontWeight(.medium).tabularNumbers().foregroundStyle(Tone.secondary)
                }
                .accessibilityIdentifier("capsule.chats")
            }
        }
        .padding(.horizontal, Space.xxs)
        .interactiveGlass(in: compact ? AnyShape(rounded(Radius.bubble)) : AnyShape(Capsule()))
    }

    @ViewBuilder private var divider: some View {
        if !compact {
            Rectangle().fill(Tone.separator).frame(width: 1, height: 14).accessibilityHidden(true)
        }
    }

    private func segment<Label: View>(action: @escaping () -> Void, label: String, inset: CGFloat, @ViewBuilder content: () -> Label)
        -> some View
    {
        Button(action: action) {
            content()
                .padding(.horizontal, inset)
                .frame(minWidth: Metric.hit, minHeight: Metric.hit)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(label)
        .accessibilityAddTraits(.isButton)
    }
}

/// One action of the composer's + sheet (item 4116).
enum ComposerAttachKind: String, Equatable, Sendable {
    case camera, photos, files, scan, paste
}

struct ComposerAttachAction: Identifiable, Equatable, Sendable {
    let kind: ComposerAttachKind
    let title: String
    let systemImage: String
    var id: String { kind.rawValue }
}

/// The + sheet's actions, in the order the menu had: camera when the phone has one, photos, files, a scan when it is
/// supported, paste when the clipboard holds an image. Pure.
func composerAttachActions(camera: Bool, scan: Bool, paste: Bool) -> [ComposerAttachAction] {
    var actions: [ComposerAttachAction] = []
    if camera {
        actions.append(
            ComposerAttachAction(
                kind: .camera, title: String(localized: "Camera", comment: "Composer + menu: takes a photo or records a video"),
                systemImage: "camera"))
    }
    actions.append(
        ComposerAttachAction(
            kind: .photos, title: String(localized: "Photos and videos", comment: "Composer + menu: opens the photo library"),
            systemImage: "photo.on.rectangle"))
    actions.append(
        ComposerAttachAction(
            kind: .files, title: String(localized: "Files", comment: "Composer + menu: picks documents or other files"), systemImage: "folder"))
    if scan {
        actions.append(
            ComposerAttachAction(
                kind: .scan, title: String(localized: "Scan a document", comment: "Composer + menu: scans paper pages"),
                systemImage: "doc.viewfinder"))
    }
    if paste {
        actions.append(
            ComposerAttachAction(
                kind: .paste, title: String(localized: "Paste image", comment: "Composer + menu: adds the image on the clipboard"),
                systemImage: "doc.on.clipboard"))
    }
    return actions
}

/// The + sheet: large tiles of the attach actions, on the sheet's own ground.
struct ComposerAttachSheet: View {
    let actions: [ComposerAttachAction]
    let pick: (ComposerAttachAction) -> Void
    let close: () -> Void
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize: DynamicTypeSize

    var body: some View {
        let columns: [GridItem] = Array(
            repeating: GridItem(.flexible(), spacing: Space.s), count: dynamicTypeSize.isAccessibilitySize ? 1 : 2)
        ScrollView {
            LazyVGrid(columns: columns, spacing: Space.s) {
                ForEach(actions) { action in
                    Button { pick(action) } label: {
                        VStack(spacing: Space.s) {
                            Symbol(name: action.systemImage, context: .toolbar)
                                .foregroundStyle(Tone.text)
                                .frame(width: Metric.hit, height: Metric.hit)
                                .background(Tone.nested, in: Circle())
                            Text(action.title).textRole(.footnote).foregroundStyle(Tone.text).multilineTextAlignment(.center)
                        }
                        .frame(maxWidth: .infinity, minHeight: Metric.hit * 2)
                        .padding(Space.m)
                        .background(Tone.card, in: rounded(Radius.section))
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(action.title)
                    .accessibilityIdentifier("composer.attach.\(action.id)")
                }
            }
            .padding(Space.gutter)
        }
        .background(Tone.sheet)
        .accessibilityIdentifier("composer.attachSheet")
        .inspectorSheet(title: String(localized: "Attach", comment: "VoiceOver: the composer's button that adds a photo or file"), close: close)
        .presentationDetents([.medium, .large])
    }
}
