import Foundation

/// Where DotLook's resource bundle is, in every app that ships it.
///
/// SwiftPM's generated `Bundle.module` looks only beside the main bundle's root and in the build folder, and stops the
/// process when both miss. The Mac window is a dynamic library the desktop shell loads from `Contents/Frameworks`, and
/// the shell ships this bundle in `Contents/Resources` (a file at the app's root would break its signature), so the
/// generated accessor would stop the Mac app. This lookup tries the app's resources first, then the folder of the
/// binary DotLook was linked into, then the build folder a development run uses.
public enum LookResources {
    /// The bundle's folder name, as SwiftPM names it: `<package>_<target>.bundle`.
    public static let bundleName = "DotLook_DotLook.bundle"

    /// The places the bundle may be, most likely first (pure).
    public static func candidates(mainResources: URL?, mainBundle: URL, binaryFolder: URL?) -> [URL] {
        var found: [URL] = []
        if let mainResources { found.append(mainResources.appending(path: bundleName)) }
        found.append(mainBundle.appending(path: bundleName))
        if let binaryFolder {
            found.append(binaryFolder.appending(path: bundleName))
            found.append(binaryFolder.deletingLastPathComponent().appending(path: "Resources").appending(path: bundleName))
        }
        return found
    }

    /// DotLook's resource bundle. Throws `LookResourcesError.missing` with every place tried when none holds it.
    public static func bundle() throws(LookResourcesError) -> Bundle {
        let tried = candidates(
            mainResources: Bundle.main.resourceURL,
            mainBundle: Bundle.main.bundleURL,
            binaryFolder: Bundle(for: BundleToken.self).bundleURL.deletingLastPathComponent()
        )
        for url in tried {
            if let bundle = Bundle(url: url) { return bundle }
        }
        #if DEBUG
        // A `swift build` / `swift test` run keeps the bundle in the build folder only the generated accessor knows.
        // The accessor stops the process when that folder is gone too, so a debug app shipped without the bundle
        // stops here rather than drawing nothing.
        return Bundle.module
        #else
        throw .missing(tried: tried.map(\.path))
        #endif
    }

    /// A file of the bundle's copied folders (`Mascot/idle.mov`, `LICENSE-lucide.txt`).
    public static func file(_ relativePath: String) throws(LookResourcesError) -> URL {
        let root = try bundle()
        guard let base = root.resourceURL else { throw .missing(tried: [root.bundlePath]) }
        let url = base.appending(path: relativePath)
        guard FileManager.default.fileExists(atPath: url.path) else { throw .fileMissing(url.path) }
        return url
    }
}

/// Why DotLook's resources could not be found.
public enum LookResourcesError: Error, Equatable, CustomStringConvertible {
    case missing(tried: [String])
    case fileMissing(String)
    case undecodable(String)

    public var description: String {
        switch self {
        case let .missing(tried): "DotLook's resource bundle is not in the app; looked in: \(tried.joined(separator: ", "))"
        case let .fileMissing(path): "DotLook's resource bundle has no \(path)"
        case let .undecodable(path): "DotLook's \(path) is not a picture this system can draw"
        }
    }
}

private final class BundleToken {}
