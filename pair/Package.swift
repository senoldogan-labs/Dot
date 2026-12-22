// swift-tools-version: 6.2
import PackageDescription

// Dot Pair (item 3137): the one window Dot keeps on the Mac. It pairs a phone and does what only the Mac can: its
// grants and sign-ins (item 3859); everything else is done from Dot Next. `pair/build.sh` makes `Dot Pair.app`.
let package = Package(
    name: "DotPair",
    platforms: [.macOS(.v26)],
    products: [.executable(name: "DotPair", targets: ["DotPair"])],
    targets: [
        .target(name: "PairCore"),
        .executableTarget(name: "DotPair", dependencies: ["PairCore"]),
        .testTarget(name: "PairCoreTests", dependencies: ["PairCore"]),
        .testTarget(name: "DotPairTests", dependencies: ["DotPair", "PairCore"]),
    ]
)
