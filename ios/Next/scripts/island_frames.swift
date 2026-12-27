#!/usr/bin/env swift
// Cuts the frames the Dynamic Island's mascot moves by (item 4343) out of the mascot's clips into the Live Activity's asset
// catalog. A Live Activity plays no video: `LiveMascot` (`Shared/LiveMascot.swift`) shows these pictures in turn, there and
// back. Two sizes, as iOS may refuse an activity whose picture is larger than its place: 32 points for the closed Island, 48
// for the open one and the lock screen. Run from the repository's root after a clip changes:
// `swift ios/Next/scripts/island_frames.swift`.
import AVFoundation
import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

struct FrameError: Error, CustomStringConvertible {
    let description: String
}

/// A stretch of a clip: from `start`, a frame each `step` seconds, inside a square of the 720-pixel picture.
struct Loop {
    let name: String
    let clip: String
    let start: Double
    let step: Double
    let x: CGFloat
    let y: CGFloat
    let side: CGFloat
}

let frames: Int = 9
let loops: [Loop] = [
    Loop(name: "think", clip: "thinking", start: 0.5, step: 0.25, x: 170, y: 150, side: 410),
    Loop(name: "search", clip: "searching", start: 1.0, step: 0.25, x: 170, y: 190, side: 400),
    Loop(name: "write", clip: "writing", start: 0.5, step: 0.11, x: 180, y: 190, side: 420),
    Loop(name: "mac", clip: "desktop_act", start: 1.4, step: 0.125, x: 140, y: 130, side: 450),
    Loop(name: "make", clip: "creating", start: 1.0, step: 0.25, x: 135, y: 85, side: 500),
    Loop(name: "wait", clip: "ask_risky", start: 1.0, step: 0.21, x: 150, y: 190, side: 420),
    Loop(name: "done", clip: "completed", start: 1.9, step: 0.125, x: 140, y: 130, side: 450),
]
let sizes: [(name: String, points: Int)] = [("small", 32), ("large", 48)]
let clips: URL = URL(fileURLWithPath: "ios/DotLook/Sources/DotLook/Resources/Mascot")
let catalog: URL = URL(fileURLWithPath: "ios/NextLiveActivity/Mascot.xcassets")

func picture(_ generator: AVAssetImageGenerator, at seconds: Double, of loop: Loop) async throws -> CGImage {
    let whole: CGImage = try await generator.image(at: CMTime(seconds: seconds, preferredTimescale: 600)).image
    guard let cut = whole.cropping(to: CGRect(x: loop.x, y: loop.y, width: loop.side, height: loop.side)) else {
        throw FrameError(description: "cannot cut \(loop.clip) at \(seconds) s")
    }
    return cut
}

func scaled(_ image: CGImage, pixels: Int) throws -> CGImage {
    guard let space = CGColorSpace(name: CGColorSpace.sRGB),
          let context = CGContext(
              data: nil, width: pixels, height: pixels, bitsPerComponent: 8, bytesPerRow: 0, space: space,
              bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
    else { throw FrameError(description: "cannot draw a frame of \(pixels) pixels") }
    context.interpolationQuality = .high
    context.draw(image, in: CGRect(x: 0, y: 0, width: pixels, height: pixels))
    guard let drawn = context.makeImage() else { throw FrameError(description: "cannot draw a frame of \(pixels) pixels") }
    return drawn
}

func write(_ image: CGImage, to url: URL) throws {
    guard let destination = CGImageDestinationCreateWithURL(url as CFURL, UTType.png.identifier as CFString, 1, nil) else {
        throw FrameError(description: "cannot write \(url.path)")
    }
    CGImageDestinationAddImage(destination, image, nil)
    guard CGImageDestinationFinalize(destination) else { throw FrameError(description: "cannot write \(url.path)") }
}

let info: String = #""info" : { "author" : "xcode", "version" : 1 }"#
let files: FileManager = .default
try files.createDirectory(at: catalog, withIntermediateDirectories: true)
try Data("{ \(info) }\n".utf8).write(to: catalog.appendingPathComponent("Contents.json"))
for loop in loops {
    let generator: AVAssetImageGenerator = AVAssetImageGenerator(asset: AVURLAsset(url: clips.appendingPathComponent("\(loop.clip).mov")))
    generator.requestedTimeToleranceBefore = .zero
    generator.requestedTimeToleranceAfter = .zero
    for frame in 0..<frames {
        let image: CGImage = try await picture(generator, at: loop.start + Double(frame) * loop.step, of: loop)
        for size in sizes {
            let name: String = "\(loop.name)-\(size.name)-\(frame)"
            let folder: URL = catalog.appendingPathComponent("\(name).imageset")
            try files.createDirectory(at: folder, withIntermediateDirectories: true)
            try write(scaled(image, pixels: size.points * 3), to: folder.appendingPathComponent("\(name).png"))
            let entry: String = #"{ "filename" : "\#(name).png", "idiom" : "universal", "scale" : "3x" }"#
            try Data("{ \"images\" : [ \(entry) ], \(info) }\n".utf8).write(to: folder.appendingPathComponent("Contents.json"))
        }
    }
}
print("wrote \(loops.count * frames * sizes.count) pictures to \(catalog.path)")
