// swift-tools-version: 6.2
import PackageDescription

/// The library that speaks Dot's own Turkish voices on the iPhone (item 4311). Its source is `voice/`; `voice/build.sh`
/// builds it and prints the checksum below. The library lies in a release, so that no build of the app needs Rust.
let package = Package(
    name: "DotVoice",
    platforms: [.iOS(.v26), .macOS(.v15)],
    products: [.library(name: "DotVoice", targets: ["DotVoice"])],
    targets: [
        .target(name: "DotVoice", dependencies: ["CDotVoice"], linkerSettings: [.linkedFramework("Accelerate")]),
        .binaryTarget(
            name: "CDotVoice",
            url: "https://github.com/senoldogan-labs/Dot/releases/download/turkish-voices-1/DotVoice.xcframework.zip",
            checksum: "09182e1fe82196c35540b6d9c8112a0118434799b54b637df80104da57df48e4"),
    ]
)
