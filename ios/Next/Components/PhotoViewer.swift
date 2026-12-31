import DotEngine
import SwiftUI
import UIKit

/// One picture the shared photo browser can show.
struct PhotoPage: Identifiable {
    let id: String
    let name: String
    let load: @MainActor () async throws -> UIImage?
    let loadThumb: @MainActor () async -> UIImage?
}

/// A photo shown full screen at its own size (item 2752): one in the composer, not sent yet, or one a message carried.
/// It is fitted to the screen at first; a pinch zooms and the photo pans, a double tap zooms (``ZoomableImage``). The ×
/// or a pull down of the photo at its fitted size closes it.
struct PhotoViewerScreen: View {
    let name: String
    /// Some sources have no image; a full-screen attachment also tells why its preview was refused.
    let load: @MainActor () async throws -> UIImage?
    let close: () -> Void
    /// The small picture of its tile, on show until the whole one is there (item 4450).
    var loadThumb: (@MainActor () async -> UIImage?)?
    var allowsPaging = false
    var showsClose = true
    @State private var shown: Shown = .loading
    @State private var thumb: UIImage?

    private enum Shown {
        case loading
        case ready(UIImage)
        case failed(ImageSizing.PreviewFailure)
    }

    var body: some View {
        ZStack(alignment: .topLeading) {
            Color.black.ignoresSafeArea()
            switch shown {
            case .loading:
                if let thumb {
                    Image(uiImage: thumb).resizable().scaledToFit().frame(maxWidth: .infinity, maxHeight: .infinity)
                        .ignoresSafeArea().accessibilityHidden(true)
                }
                ProgressView().tint(.white).frame(maxWidth: .infinity, maxHeight: .infinity)
                    .accessibilityLabel(String(localized: "Loading the file", comment: "VoiceOver: a file preview is being fetched"))
            case .ready(let image):
                ZoomableImage(image: image, label: name, pulledDown: close, allowsPaging: allowsPaging).ignoresSafeArea()
            case .failed(let reason):
                VStack(spacing: Space.s) {
                    Text(verbatim: reason == .tooLarge
                        ? String(localized: "The file is too large for the phone; open it on the Mac.", comment: "File preview: an image or a PDF too large to show")
                        : String(localized: "The image could not be read.", comment: "Composer attachment error"))
                        .textRole(.body).foregroundStyle(.white).multilineTextAlignment(.center)
                    Button(String(localized: "Try again", comment: "Under a refused message: sends it again")) {
                        shown = .loading
                        Task { await read() }
                    }
                    .buttonStyle(.borderedProminent)
                    .frame(minHeight: Metric.hit)
                    .accessibilityIdentifier("photo.retry")
                }
                .padding(Space.gutter)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            if showsClose {
                closeButton
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(String(localized: "Photo \(name)", comment: "VoiceOver: a photo the owner's message carried; the argument is its name"))
        .accessibilityIdentifier("photo.viewer")
        .task { thumb = await loadThumb?() }
        .task { await read() }
    }

    private var closeButton: some View {
        Button(action: close) {
            Image(pen: "xmark")
                .font(.system(.body, weight: .semibold))
                .foregroundStyle(.white)
                .frame(width: Metric.hit, height: Metric.hit)
                .background(.black.opacity(0.5), in: Circle())
                .padding(Space.s)
        }
        .accessibilityLabel(String(localized: "Close", comment: "VoiceOver: closes the full-screen photo"))
        .accessibilityIdentifier("photo.close")
    }

    private func read() async {
        let next: Shown
        do {
            next = try await load().map(Shown.ready) ?? .failed(.unreadable)
        } catch {
            next = .failed(error as? ImageSizing.PreviewFailure ?? .unreadable)
        }
        if !Task.isCancelled { shown = next }
    }
}

/// One fullscreen dark photo browser: swipe fitted pictures, a lazy filmstrip, the current name, and close.
/// Zoomed pictures pan; actions, when given, apply to the selected picture alone.
struct PhotoPagesScreen<Actions: View>: View {
    let pages: [PhotoPage]
    @State var selected: String
    let close: () -> Void
    @ViewBuilder var actions: (String) -> Actions

    init(pages: [PhotoPage], selected: String, close: @escaping () -> Void, @ViewBuilder actions: @escaping (String) -> Actions) {
        self.pages = pages
        _selected = State(initialValue: selected)
        self.close = close
        self.actions = actions
    }

    var body: some View {
        TabView(selection: $selected) {
            ForEach(pages) { page in
                PhotoViewerScreen(
                    name: page.name, load: page.load, close: close, loadThumb: page.loadThumb, allowsPaging: pages.count > 1, showsClose: false)
                    .tag(page.id)
            }
        }
        .tabViewStyle(.page(indexDisplayMode: .never))
        .background(Color.black.ignoresSafeArea())
        .foregroundStyle(.white)
        .overlay(alignment: .topLeading) { closeButton }
        .overlay(alignment: .topTrailing) { actions(photoActionTarget(selected: selected)) }
        .overlay(alignment: .bottom) { footer }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("photo.pages")
    }

    private var closeButton: some View {
        Button(action: close) {
            Image(pen: "xmark")
                .font(.system(.body, weight: .semibold))
                .foregroundStyle(.white)
                .frame(width: Metric.hit, height: Metric.hit)
                .background(.black.opacity(0.5), in: Circle())
                .padding(Space.s)
        }
        .accessibilityLabel(String(localized: "Close", comment: "VoiceOver: closes the full-screen photo"))
        .accessibilityIdentifier("photo.close")
    }

    private var footer: some View {
        VStack(spacing: Space.xs) {
            if let page = pages.first(where: { $0.id == selected }) {
                Text(verbatim: page.name)
                    .textRole(.footnote)
                    .foregroundStyle(.white)
                    .lineLimit(1)
                    .accessibilityIdentifier("photo.caption")
            }
            PhotoFilmstrip(pages: pages, selected: $selected)
        }
        .padding(.bottom, Space.s)
        .padding(.horizontal, Space.s)
    }
}

extension PhotoPagesScreen where Actions == EmptyView {
    init(pages: [PhotoPage], selected: String, close: @escaping () -> Void) {
        self.init(pages: pages, selected: selected, close: close, actions: { _ in EmptyView() })
    }
}

/// Horizontal lazy thumbs that select the current picture and follow swipes.
private struct PhotoFilmstrip: View {
    let pages: [PhotoPage]
    @Binding var selected: String

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView(.horizontal) {
                LazyHStack(spacing: Space.xs) {
                    ForEach(pages) { page in
                        Button {
                            selected = photoChosenFromFilmstrip(photos: pages.map(\.id), tapped: page.id)
                        } label: {
                            PhotoFilmThumb(page: page, selected: page.id == selected)
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel(photoWords(page.name, place: photoPlace(of: page.id, in: pages.map(\.id))))
                        .accessibilityIdentifier("photo.filmstrip.item")
                        .accessibilityAddTraits(page.id == selected ? .isSelected : [])
                        .id(page.id)
                    }
                }
                .padding(.horizontal, Space.xs)
            }
            .scrollIndicators(.hidden)
            .frame(height: 56)
            .accessibilityIdentifier("photo.filmstrip")
            .onChange(of: selected) { _, id in
                proxy.scrollTo(id, anchor: .center)
            }
        }
    }
}

private struct PhotoFilmThumb: View {
    let page: PhotoPage
    let selected: Bool
    @State private var picture: UIImage?

    var body: some View {
        ZStack {
            Color.white.opacity(0.12)
            if let picture {
                Image(uiImage: picture).resizable().scaledToFill()
            }
        }
        .frame(width: 44, height: 44)
        .clipShape(rounded(Radius.inner))
        .overlay {
            rounded(Radius.inner).strokeBorder(selected ? Color.white : Color.white.opacity(0.25), lineWidth: selected ? 2 : Metric.hair)
        }
        .task(id: page.id) { picture = await page.loadThumb() }
    }
}
