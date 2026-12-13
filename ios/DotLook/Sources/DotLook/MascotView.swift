import OSLog
import SwiftUI
#if canImport(UIKit)
import UIKit
#elseif canImport(AppKit)
import AppKit
#endif

/// The mascot: for now the still alone, until the clip player lands (item 3065). The still is read from disk once per
/// process. A still that cannot be read draws nothing and is logged, so a bundle shipped without its resources shows
/// in the log rather than in what VoiceOver reads.
public struct MascotView: View {
    let size: CGFloat

    public init(size: CGFloat) {
        self.size = size
    }

    public var body: some View {
        Group {
            if let image = Self.still { image.resizable().scaledToFit() } else { Color.clear }
        }
        .frame(width: size, height: size)
        .accessibilityLabel(Text("Dot", comment: "The mascot's accessibility label"))
    }

    /// The still, read once; `nil` (and a log line) when it cannot be read.
    static let still: Image? = {
        switch readStill() {
        case let .success(image): return image
        case let .failure(error):
            Logger(subsystem: "dev.dot.look", category: "mascot").error("mascot still unavailable: \(error.description, privacy: .public)")
            return nil
        }
    }()

    static func readStill() -> Result<Image, LookResourcesError> {
        do {
            let url = try LookResources.file(MascotClip.stillPath)
            #if canImport(UIKit)
            guard let picture = UIImage(contentsOfFile: url.path) else { return .failure(.undecodable(url.path)) }
            return .success(Image(uiImage: picture))
            #else
            guard let picture = NSImage(contentsOf: url) else { return .failure(.undecodable(url.path)) }
            return .success(Image(nsImage: picture))
            #endif
        } catch {
            return .failure(error)
        }
    }
}
