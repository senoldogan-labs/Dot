import SwiftUI
import UIKit

/// A photo shown full screen at its own size (item 2752): one in the composer, not sent yet, or one a message carried.
/// It is fitted to the screen at first; a pinch zooms and the photo pans, a double tap zooms (``ZoomableImage``). The ×
/// or a pull down of the photo at its fitted size closes it.
struct PhotoViewerScreen: View {
    let name: String
    /// Some sources have no image; a full-screen attachment also tells why its preview was refused.
    let load: @MainActor () async throws -> UIImage?
    let close: () -> Void
    var allowsPaging = false
    @State private var shown: Shown = .loading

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
                ProgressView().tint(.white).frame(maxWidth: .infinity, maxHeight: .infinity)
                    .accessibilityLabel(String(localized: "Loading the file", comment: "VoiceOver: a file preview is being fetched"))
            case .ready(let image):
                ZoomableImage(image: image, label: name, pulledDown: close, allowsPaging: allowsPaging).ignoresSafeArea()
            case .failed(let reason):
                Text(verbatim: reason == .tooLarge
                    ? String(localized: "The file is too large for the phone; open it on the Mac.", comment: "File preview: an image or a PDF too large to show")
                    : String(localized: "The image could not be read.", comment: "Composer attachment error"))
                    .textRole(.body).foregroundStyle(.white).multilineTextAlignment(.center)
                    .padding(Space.gutter)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            Button(action: close) {
                Image(systemName: "xmark")
                    .font(.system(.body, weight: .semibold))
                    .foregroundStyle(.white)
                    .frame(width: Metric.hit, height: Metric.hit)
                    .background(.black.opacity(0.5), in: Circle())
                    .padding(Space.s)
            }
            .accessibilityLabel(String(localized: "Close", comment: "VoiceOver: closes the full-screen photo"))
            .accessibilityIdentifier("photo.close")
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(String(localized: "Photo \(name)", comment: "VoiceOver: a photo the owner's message carried; the argument is its name"))
        .accessibilityIdentifier("photo.viewer")
        .task {
            let next: Shown
            do {
                next = try await load().map(Shown.ready) ?? .failed(.unreadable)
            } catch {
                next = .failed(error as? ImageSizing.PreviewFailure ?? .unreadable)
            }
            if !Task.isCancelled { shown = next }
        }
    }
}
