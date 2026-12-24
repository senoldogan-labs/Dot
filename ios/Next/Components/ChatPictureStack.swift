import DotEngine
import SwiftUI
import UIKit

/// Pictures of one owner message, in the order the message carried them. Pure.
func chatImages(of files: [AttachedFile]) -> [AttachedFile] {
    files.filter { $0.kind == "image" }
}

/// Videos, sounds and documents of the same message, still shown beside any pictures. Pure.
func chatFilesBesideImages(_ files: [AttachedFile]) -> [AttachedFile] {
    files.filter { $0.kind != "image" }
}

/// Whether two or more pictures of one message stand as one stack. Pure.
func chatImagesStandAsStack(_ files: [AttachedFile]) -> Bool {
    chatImages(of: files).count >= 2
}

/// Whether two or more pictures a run made stand as one stack. Pure.
func madeImagesStandAsStack(_ names: [String]) -> Bool {
    names.count >= 2
}

/// Tool screenshots stay one tile each. Pure.
func toolImagesStandAsStack(_ names: [String]) -> Bool {
    _ = names
    return false
}

/// The thumbs a stack draws: at most three, in order. Pure.
func chatStackThumbs<T>(_ pictures: [T]) -> [T] {
    Array(pictures.prefix(3))
}

/// How many pictures the stack's label names. Pure.
func chatStackCount<T>(_ pictures: [T]) -> Int {
    pictures.count
}

/// The picture the browser opens on: the tapped one, else the first. Pure.
func photoBrowserStart(photos: [String], tapped: String) -> String {
    photos.contains(tapped) ? tapped : (photos.first ?? tapped)
}

/// The picture after a swipe of `by` pages, clamped to the ends. Pure.
func photoAfterMove(photos: [String], selected: String, by delta: Int) -> String {
    guard let index = photos.firstIndex(of: selected) else { return photos.first ?? selected }
    let next = min(max(index + delta, 0), max(photos.count - 1, 0))
    return photos.isEmpty ? selected : photos[next]
}

/// The picture a filmstrip thumb selects. Pure.
func photoChosenFromFilmstrip(photos: [String], tapped: String) -> String {
    photoBrowserStart(photos: photos, tapped: tapped)
}

/// Copy, share, save and bookmark apply to this picture alone. Pure.
func photoActionTarget(selected: String) -> String {
    selected
}

/// A fitted picture pages on a sideways drag; a zoomed one pans. Pure.
func photoPagesWhenFitted(zoomScale: CGFloat, minimumZoomScale: CGFloat, horizontal: Bool) -> Bool {
    horizontal && zoomScale <= minimumZoomScale * 1.01
}

/// The localized count under a stack: the actual number of pictures, not the thumbs drawn.
func chatPhotoCountWords(_ count: Int) -> String {
    String(localized: "\(count) photos", comment: "Chat: how many pictures stand in one stack; the argument is the count")
}

/// One picture a chat stack or its browser can show, kept by its canonical id.
struct ChatPhotoRef: Identifiable, Hashable {
    let id: String
    let name: String
}

/// Two or more pictures of one message or result: up to three overlapping rounded thumbs and the count underneath.
/// A tap on a thumb or on the stack opens the photo browser at that picture.
struct ChatPictureStack: View {
    let photos: [ChatPhotoRef]
    let loadThumb: @MainActor (String) async -> UIImage?
    let open: (String) -> Void
    @ScaledMetric(relativeTo: .body) private var side: CGFloat = 96

    var body: some View {
        let thumbs = chatStackThumbs(photos)
        Button {
            open(photos[0].id)
        } label: {
            VStack(alignment: .trailing, spacing: Space.xxs) {
                ZStack(alignment: .bottomTrailing) {
                    ForEach(Array(thumbs.enumerated()), id: \.element.id) { index, photo in
                        ChatPictureThumb(id: photo.id, name: photo.name, load: loadThumb)
                            .frame(width: side, height: side)
                            .offset(x: CGFloat(index) * 10, y: CGFloat(index) * -6)
                            .rotationEffect(.degrees(Double(index) * -3))
                            .zIndex(Double(thumbs.count - index))
                    }
                }
                .frame(width: side + 20, height: side + 12, alignment: .bottomTrailing)
                Text(verbatim: chatPhotoCountWords(chatStackCount(photos)))
                    .textRole(.label)
                    .foregroundStyle(Tone.secondary)
                    .accessibilityIdentifier("chat.photo.stack.count")
            }
        }
        .buttonStyle(.plain)
        .accessibilityLabel(chatPhotoCountWords(chatStackCount(photos)))
        .accessibilityIdentifier("chat.photo.stack")
        .overlay(alignment: .bottomTrailing) {
            HStack(spacing: 0) {
                ForEach(thumbs) { photo in
                    Button {
                        open(photo.id)
                    } label: {
                        Color.clear.frame(width: Metric.hit, height: Metric.hit)
                    }
                    .accessibilityLabel(String(localized: "Photo \(photo.name)", comment: "VoiceOver: a photo the owner's message carried; the argument is its name"))
                    .accessibilityIdentifier("chat.photo.stack.thumb")
                }
            }
        }
    }
}

/// A stack thumb: the picture once it is read, else the nested ground and a photo glyph.
private struct ChatPictureThumb: View {
    let id: String
    let name: String
    let load: @MainActor (String) async -> UIImage?
    @State private var picture: UIImage?

    var body: some View {
        ZStack {
            Tone.nested
            if let picture {
                Image(uiImage: picture).resizable().scaledToFill()
            } else {
                AppGlyph(name: "photo", size: 24, font: .system(.title3, weight: .regular)).foregroundStyle(Tone.secondary)
            }
        }
        .clipShape(rounded(Radius.inner))
        .overlay { rounded(Radius.inner).strokeBorder(Tone.separator, lineWidth: Metric.hair) }
        .accessibilityHidden(true)
        .task(id: id) { picture = await load(id) }
    }
}

/// The owner's pictures of one message as a stack, opening the shared photo browser.
struct OwnerPictureStack: View {
    let files: [AttachedFile]
    @Environment(AppModel.self) private var model: AppModel
    @State private var viewing: String?

    var body: some View {
        ChatPictureStack(
            photos: files.map { ChatPhotoRef(id: $0.id, name: $0.name) },
            loadThumb: { await model.attachmentPicture($0) },
            open: { viewing = $0 }
        )
        .modifier(GalleryBubbleMenu(source: .attachment, ref: files[0].id))
        .fullScreenCover(item: Binding(get: { viewing.map(PhotoOpen.init) }, set: { viewing = $0?.id })) { start in
            PhotoPagesScreen(
                pages: files.map { file in
                    PhotoPage(
                        id: file.id, name: file.name,
                        load: { try await model.wholeAttachmentPicture(file.id) },
                        loadThumb: { await model.attachmentPicture(file.id) })
                },
                selected: photoBrowserStart(photos: files.map(\.id), tapped: start.id),
                close: { viewing = nil })
        }
    }
}

/// The pictures a run made, as a stack when there are two or more.
struct MadePictureStack: View {
    let names: [String]
    let run: String
    @Environment(AppModel.self) private var model: AppModel
    @State private var viewing: String?

    var body: some View {
        ChatPictureStack(
            photos: names.map { ChatPhotoRef(id: $0, name: $0) },
            loadThumb: { await model.image(named: $0) },
            open: { viewing = $0 }
        )
        .modifier(GalleryBubbleMenu(source: .path, ref: names[0], run: run))
        .fullScreenCover(item: Binding(get: { viewing.map(PhotoOpen.init) }, set: { viewing = $0?.id })) { start in
            PhotoPagesScreen(
                pages: names.map { name in
                    PhotoPage(
                        id: name, name: name,
                        load: { await model.image(named: name) },
                        loadThumb: { await model.image(named: name) })
                },
                selected: photoBrowserStart(photos: names, tapped: start.id),
                close: { viewing = nil })
        }
    }
}

private struct PhotoOpen: Identifiable {
    let id: String
}
