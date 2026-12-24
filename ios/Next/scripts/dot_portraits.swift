#!/usr/bin/env swift
// Cuts Dot's round portraits (item 4108) from the mascot's still into the app's asset catalog: the head, masked to a
// circle and scaled ahead of time at each size it is drawn at, 1x to 3x. Under 32 points the face fills the circle.
// `dotPortraitSizes` in `Components/Sheets.swift` names the same sizes. Run from the repository's root after the still
// changes: `swift ios/Next/scripts/dot_portraits.swift`.
import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

struct PortraitError: Error, CustomStringConvertible {
    let description: String
}

/// A square of the 720-pixel still, by its centre and side.
struct Cut {
    let centreX: CGFloat
    let centreY: CGFloat
    let side: CGFloat

    var rect: CGRect { CGRect(x: centreX - side / 2, y: centreY - side / 2, width: side, height: side) }
}

/// The face alone inside the hood, for the small sizes.
let face: Cut = Cut(centreX: 386, centreY: 360, side: 156)
/// The head with the hood, the ears and the collar.
let head: Cut = Cut(centreX: 370, centreY: 364, side: 256)
let portraits: [(points: Int, cut: Cut)] = [(16, face), (20, face), (28, face), (32, head), (44, head), (72, head), (132, head)]

let still: URL = URL(fileURLWithPath: "ios/DotLook/Sources/DotLook/Resources/Mascot/still.png")
let catalog: URL = URL(fileURLWithPath: "ios/Next/Resources/Assets.xcassets")

func read(_ url: URL) throws -> CGImage {
    guard let source = CGImageSourceCreateWithURL(url as CFURL, nil), let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
        throw PortraitError(description: "cannot read \(url.path); run from the repository's root")
    }
    return image
}

func portrait(_ image: CGImage, pixels: Int) throws -> CGImage {
    guard let space = CGColorSpace(name: CGColorSpace.sRGB),
          let context = CGContext(
              data: nil, width: pixels, height: pixels, bitsPerComponent: 8, bytesPerRow: 0, space: space,
              bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
    else { throw PortraitError(description: "cannot draw a portrait of \(pixels) pixels") }
    context.interpolationQuality = .high
    context.addEllipse(in: CGRect(x: 0, y: 0, width: pixels, height: pixels))
    context.clip()
    context.draw(image, in: CGRect(x: 0, y: 0, width: pixels, height: pixels))
    guard let drawn = context.makeImage() else { throw PortraitError(description: "cannot draw a portrait of \(pixels) pixels") }
    return drawn
}

func write(_ image: CGImage, to url: URL) throws {
    guard let destination = CGImageDestinationCreateWithURL(url as CFURL, UTType.png.identifier as CFString, 1, nil) else {
        throw PortraitError(description: "cannot write \(url.path)")
    }
    CGImageDestinationAddImage(destination, image, nil)
    guard CGImageDestinationFinalize(destination) else { throw PortraitError(description: "cannot write \(url.path)") }
}

let whole: CGImage = try read(still)
for (points, cut) in portraits {
    guard let part = whole.cropping(to: cut.rect) else { throw PortraitError(description: "the cut for \(points) points leaves the still") }
    let name: String = "DotPortrait\(points)"
    let folder: URL = catalog.appendingPathComponent("\(name).imageset")
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    var images: [String] = []
    for scale in 1...3 {
        let file: String = "\(name)@\(scale)x.png"
        try write(try portrait(part, pixels: points * scale), to: folder.appendingPathComponent(file))
        images.append("    { \"filename\" : \"\(file)\", \"idiom\" : \"universal\", \"scale\" : \"\(scale)x\" }")
    }
    let contents: String = "{\n  \"images\" : [\n\(images.joined(separator: ",\n"))\n  ],\n  \"info\" : { \"author\" : \"xcode\", \"version\" : 1 }\n}\n"
    try contents.write(to: folder.appendingPathComponent("Contents.json"), atomically: true, encoding: .utf8)
    print(name)
}
