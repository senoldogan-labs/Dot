import ImageIO
import UIKit
import UniformTypeIdentifiers

/// A picture as another app hands it to the share sheet (item 3746), made small without opening it whole: iOS ends a
/// share extension that holds more than some 120 MB, and the picture and the owner's words are lost with it.
enum SharedPicture: Sendable {
    case file(URL)
    case data(Data)
    case drawn(UIImage)

    /// The most pixels a picture may have when it has to be opened whole to be made small: 24 million take 96 MB.
    static let openedWhole: Int = 24_000_000
    /// The same for a kind of file that is read at a smaller size.
    static let readSmaller: Int = 250_000_000
    private static let smallerKinds: Set<String> = [UTType.jpeg.identifier, UTType.heic.identifier, UTType.heif.identifier]

    /// The picture as a JPEG with its long side at most `longest` pixels, upright; throws when it is no picture the phone
    /// can read, or one too large to open here.
    func jpeg(longest: CGFloat) throws -> Data {
        let small: UIImage
        switch self {
        case .file(let url): small = try Self.small(CGImageSourceCreateWithURL(url as CFURL, Self.uncached), longest: longest)
        case .data(let data): small = try Self.small(CGImageSourceCreateWithData(data as CFData, Self.uncached), longest: longest)
        case .drawn(let image):
            let width: Int = Int(image.size.width * image.scale)
            let height: Int = Int(image.size.height * image.scale)
            guard ImageSizing.fits(width: width, height: height, pixels: Self.openedWhole) else { throw CocoaError(.fileReadTooLarge) }
            small = ImageSizing.fitted(image, longest: longest)
        }
        guard let jpeg: Data = small.jpegData(compressionQuality: 0.85) else { throw CocoaError(.fileWriteUnknown) }
        return jpeg
    }

    private static var uncached: CFDictionary { [kCGImageSourceShouldCache: false] as CFDictionary }

    private static func small(_ source: CGImageSource?, longest: CGFloat) throws -> UIImage {
        guard let source, let size = ImageSizing.pixels(source) else { throw CocoaError(.fileReadCorruptFile) }
        let kind: String = CGImageSourceGetType(source) as String? ?? ""
        let limit: Int = smallerKinds.contains(kind) ? readSmaller : openedWhole
        guard ImageSizing.fits(width: size.width, height: size.height, pixels: limit) else { throw CocoaError(.fileReadTooLarge) }
        guard let image: UIImage = ImageSizing.thumbnail(source, longest: longest) else { throw CocoaError(.fileReadCorruptFile) }
        return image
    }
}
