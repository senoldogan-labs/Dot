// swift-tools-version: 6.2
import PackageDescription

/// Dot's look, shared by the iPhone app and the Mac window: the mascot's clips, still and player, the icons
/// (with the licence some of them still need) and the views that draw them. SwiftUI lives here. DotLook depends on nothing: the apps map
/// the engine's state to a `MascotClip` by raw value, so the engine stays Foundation only and this stays a look.
let package = Package(
    name: "DotLook",
    platforms: [.iOS(.v26), .macOS(.v26)],
    products: [.library(name: "DotLook", targets: ["DotLook"])],
    targets: [
        .target(
            name: "DotLook",
            resources: [
                .process("Resources/Icons.xcassets"),
                .copy("Resources/Mascot"),
                .copy("Resources/LICENSE-lucide.txt"),
            ],
            swiftSettings: [.swiftLanguageMode(.v6)]
        ),
        .testTarget(name: "DotLookTests", dependencies: ["DotLook"], swiftSettings: [.swiftLanguageMode(.v6)]),
    ]
)
