import SwiftUI
#if canImport(UIKit)
import UIKit
#elseif canImport(AppKit)
import AppKit
#endif

/// The mascot: for now the still alone, until the clip player lands (item 3065). A missing still draws nothing and
/// says why in the accessibility label, so a bundle shipped without its resources is seen, not hidden.
public struct MascotView: View {
    let size: CGFloat

    public init(size: CGFloat) {
        self.size = size
    }

    public var body: some View {
        switch Self.still() {
        case let .success(image):
            image
                .resizable()
                .scaledToFit()
                .frame(width: size, height: size)
                .accessibilityLabel(Text("Dot", comment: "The mascot's accessibility label"))
        case let .failure(error):
            Color.clear
                .frame(width: size, height: size)
                .accessibilityLabel(Text(verbatim: error.description))
        }
    }

    static func still() -> Result<Image, LookResourcesError> {
        do {
            let url = try LookResources.file(MascotClip.stillPath)
            #if canImport(UIKit)
            guard let picture = UIImage(contentsOfFile: url.path) else { return .failure(.fileMissing(url.path)) }
            return .success(Image(uiImage: picture))
            #else
            guard let picture = NSImage(contentsOf: url) else { return .failure(.fileMissing(url.path)) }
            return .success(Image(nsImage: picture))
            #endif
        } catch {
            return .failure(error)
        }
    }
}
