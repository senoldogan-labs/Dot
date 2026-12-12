// swift-tools-version: 6.2
import PackageDescription

let package = Package(
    name: "DotWorkspace",
    platforms: [.macOS(.v26)],
    products: [.library(name: "DotWorkspace", type: .dynamic, targets: ["DotWorkspace"])],
    dependencies: [.package(path: "../ios/DotEngine")],
    targets: [
        .target(name: "DotWorkspace", dependencies: ["DotEngine"]),
        .testTarget(name: "DotWorkspaceTests", dependencies: ["DotWorkspace", "DotEngine"]),
    ]
)
