// swift-tools-version: 6.2
import PackageDescription

/// Dot's look, shared by the iPhone app and the Mac window: the mascot's clips and still, the outline icons (with their
/// licence) and, later, the views that draw them. SwiftUI lives here; the engine (DotEngine) stays Foundation only.
let package = Package(
    name: "DotLook",
    platforms: [.iOS(.v26), .macOS(.v26)],
    products: [.library(name: "DotLook", targets: ["DotLook"])],
    dependencies: [.package(path: "../DotEngine")],
    targets: [
        .target(
            name: "DotLook",
            dependencies: ["DotEngine"],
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
