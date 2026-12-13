// swift-tools-version: 6.2
import PackageDescription

let package = Package(
    name: "DotWorkspace",
    platforms: [.macOS(.v26)],
    products: [.library(name: "DotWorkspace", type: .dynamic, targets: ["DotWorkspace"])],
    dependencies: [.package(path: "../ios/DotEngine"), .package(path: "../ios/DotLook")],
    targets: [
        .target(name: "DotWorkspace", dependencies: ["DotEngine", "DotLook"]),
        .testTarget(name: "DotWorkspaceTests", dependencies: ["DotWorkspace", "DotEngine", "DotLook"]),
    ]
)
