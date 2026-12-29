import AVFoundation
import DotEngine
import PhotosUI
import SwiftUI

/// The photos and files that go with the answer to a question (item 4423), as the composer takes them: a row that opens the
/// menu of ways to add one, and a chip or a tile for each. What cannot go says why; what is picked goes with Submit.
struct QuestionFiles: View {
    @Binding var files: [ComposerAttachment]
    /// Whether a pick is still being read or a video made smaller: the answer waits for it.
    @Binding var preparing: Bool

    private enum Way: String, Identifiable {
        case camera, photos, files
        var id: String { rawValue }
    }

    @State private var way: Way?
    @State private var picked: [PhotosPickerItem] = []
    @State private var problem: String?

    var body: some View {
        VStack(alignment: .leading, spacing: Space.xs) {
            if !files.isEmpty {
                ScrollView(.horizontal) {
                    HStack(alignment: .top, spacing: Space.xs) {
                        ForEach(files) { file in
                            ComposerAttachmentChip(attachment: file, trim: {}, remove: { files.removeAll { $0.id == file.id } })
                        }
                    }
                    .padding(.horizontal, Space.m).padding(.top, Space.s)
                }
                .scrollIndicators(.hidden)
            }
            addRow
        }
        .photosPicker(isPresented: shown(.photos), selection: $picked, maxSelectionCount: OutgoingAttachment.maximumCount, matching: .any(of: [.images, .videos]), preferredItemEncoding: .current)
        .onChange(of: picked) { _, items in
            guard !items.isEmpty else { return }
            picked = []
            add(items, load: Self.photo)
        }
        .fileImporter(isPresented: shown(.files), allowedContentTypes: [.item], allowsMultipleSelection: true) { result in
            switch result {
            case .success(let urls): add(urls, load: ComposerAttachment.document)
            case .failure(let error): problem = error.localizedDescription
            }
        }
        .fullScreenCover(isPresented: shown(.camera)) {
            CameraPicker { result in
                way = nil
                switch result {
                case .success(.photo(let image)): add([image], load: ComposerAttachment.photo)
                case .success(.movie(let movie)): add([movie]) { try await Self.video($0, name: "Camera.mov") }
                case .success(nil): break
                case .failure(let error): problem = error.localizedDescription
                }
            }
            .ignoresSafeArea()
        }
        .alert(
            String(localized: "Could not add attachment", comment: "Composer attachment error title"),
            isPresented: Binding(get: { problem != nil }, set: { if !$0 { problem = nil } })
        ) {
            Button(String(localized: "OK", comment: "Dismisses an alert"), role: .cancel) {}
        } message: {
            if let problem { Text(problem) }
        }
    }

    private var addRow: some View {
        SteadyMenu(drawn: [preparing ? "preparing" : "ready"]) {
            if UIImagePickerController.isSourceTypeAvailable(.camera) {
                Button { way = .camera } label: { AppMenuLabel(String(localized: "Camera", comment: "Composer + menu: takes a photo or records a video"), systemImage: "camera") }
            }
            Button { choosePhotos() } label: { AppMenuLabel(String(localized: "Photos and videos", comment: "Composer + menu: opens the photo library"), systemImage: "photo.on.rectangle") }
            Button { way = .files } label: { AppMenuLabel(String(localized: "Files", comment: "Composer + menu: picks documents or other files"), systemImage: "folder") }
        } face: {
            HStack(spacing: Space.s) {
                if preparing {
                    ProgressView().iconSlot()
                } else {
                    Text(Image(pen: "plus")).textRole(.body).foregroundStyle(Tone.tertiary).iconSlot().accessibilityHidden(true)
                }
                Text(String(localized: "Add a photo or a file", comment: "Ask dock: adds a photo or a file to the answer of a question"))
                    .textRole(.body).foregroundStyle(Tone.secondary)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, Space.m).frame(minHeight: Metric.hit).contentShape(Rectangle())
        }
        .equatable()
        .buttonStyle(.plain)
        .disabled(preparing || files.count >= OutgoingAttachment.maximumCount)
        .accessibilityIdentifier("ask.attach")
    }

    private func shown(_ which: Way) -> Binding<Bool> {
        Binding(get: { way == which }, set: { if !$0, way == which { way = nil } })
    }

    private func choosePhotos() {
        #if DEBUG
            // UI tests use their bundled photo, as the composer's do (item 2752).
            if let encoded = ProcessInfo.processInfo.environment["DotNextTestPhoto"], let data = Data(base64Encoded: encoded), let image = UIImage(data: data) {
                add([image], load: ComposerAttachment.photo)
                return
            }
        #endif
        way = .photos
    }

    /// Goes on when the owner turns to another question meanwhile: what is ready lands with the question it was picked for.
    private func add<Item>(_ items: [Item], load: @escaping @MainActor (Item) async throws -> ComposerAttachment) {
        preparing = true
        Task {
            defer { preparing = false }
            var problems: [String] = []
            for item in items {
                guard files.count < OutgoingAttachment.maximumCount else {
                    problems.append(ComposerMediaError.tooMany.localizedDescription)
                    break
                }
                do {
                    let ready: ComposerAttachment = try await load(item)
                    files.append(ready)
                } catch {
                    problems.append(error.localizedDescription)
                }
            }
            if !problems.isEmpty { problem = problems.joined(separator: "\n") }
        }
    }

    private static func photo(_ item: PhotosPickerItem) async throws -> ComposerAttachment {
        if item.supportedContentTypes.contains(where: { $0.conforms(to: .movie) || $0.conforms(to: .video) }) {
            guard let movie = try await item.loadTransferable(type: MovieFile.self) else { throw ComposerMediaError.invalidVideo("Video") }
            return try await video(movie, name: movie.originalName)
        }
        guard let data = try await item.loadTransferable(type: Data.self), let image = ImageSizing.decoded(data, longest: ImageSizing.upload) else {
            throw ComposerMediaError.invalidImage
        }
        return try ComposerAttachment.photo(image)
    }

    /// A video made ready to send. One still too big is refused: the composer, where it can be trimmed, takes it.
    private static func video(_ movie: MovieFile, name: String) async throws -> ComposerAttachment {
        let ready: ComposerAttachment = try await ComposerAttachment.video(movie, name: name, id: UUID(), progress: nil)
        if case .needsTrim(_, let name, let bytes) = ready.content { throw ComposerMediaError.tooLargeMedia(name, bytes) }
        return ready
    }
}
