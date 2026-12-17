import AppKit
import CoreImage
import CoreImage.CIFilterBuiltins

/// A sharp QR code of `text`, drawn on this Mac: each module scaled up whole, never smoothed.
func qrImage(_ text: String, side: CGFloat) -> NSImage? {
    let filter: CIFilter & CIQRCodeGenerator = CIFilter.qrCodeGenerator()
    filter.message = Data(text.utf8)
    filter.correctionLevel = "M"
    guard let output: CIImage = filter.outputImage else { return nil }
    let scale: CGFloat = (side * 2 / output.extent.width).rounded(.down)
    let scaled: CIImage = output.transformed(by: CGAffineTransform(scaleX: scale, y: scale))
    guard let cgImage: CGImage = CIContext().createCGImage(scaled, from: scaled.extent) else { return nil }
    return NSImage(cgImage: cgImage, size: NSSize(width: side, height: side))
}
