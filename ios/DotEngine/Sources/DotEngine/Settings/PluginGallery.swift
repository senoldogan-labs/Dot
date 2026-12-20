import Foundation

/// The web's gallery search and filter rules (item 3614), over `GET /api/plugin-gallery`. A daemon may be older than
/// the wider fields, so every field added after the phone's first gallery read is optional here and an older payload
/// still decodes.

/// `text` as the gallery's search compares it, as the web's `foldSearch`: case, accents and the Turkish dotted and
/// dotless i do not matter, so "İstanbul", "ISTANBUL" and "istanbul" are one word, and so are "Işık" and "isik".
public func foldSearch(_ text: String) -> String {
    let lowered: String = text.uppercased().lowercased()
        .replacingOccurrences(of: "ß", with: "ss")
        .replacingOccurrences(of: "ς", with: "σ")
    var bare: String.UnicodeScalarView = String.UnicodeScalarView()
    for scalar in lowered.decomposedStringWithCompatibilityMapping.unicodeScalars
    where !CharacterSet.nonBaseCharacters.contains(scalar) {
        bare.append(scalar)
    }
    return String(bare).trimmingCharacters(in: .whitespacesAndNewlines)
}

extension GalleryPlugin {
    /// Whether the gallery features the plugin; an older daemon that leaves `featured` out features none.
    public var isFeatured: Bool { featured == true }
}

/// Which gallery plugins the page lists: all, the featured ones, or the ones Dot installed.
public enum GalleryFilter: String, CaseIterable, Sendable {
    case all, featured, installed
}

/// How the gallery orders the plugins it lists: by the stars of its repository (popular) or by when the gallery took
/// it (newest).
public enum GalleryOrder: String, CaseIterable, Sendable {
    case popular, newest
}

/// The counts the filter choices show: every gallery plugin, the featured ones, and the installed ones together with
/// the plugins Dot reads that are not the gallery's.
public struct GalleryCounts: Sendable, Equatable {
    public let all: Int
    public let featured: Int
    public let installed: Int
}

/// The gallery plugins the page lists: those `filter` asks for that `query` matches, in `order`.
/// A plugin matches when its name, publisher, description, category (its key and its label in `categoryLabels`) or
/// any skill holds the folded query. An empty query matches every plugin.
public func galleryPlugins(
    _ plugins: [GalleryPlugin],
    filter: GalleryFilter,
    order: GalleryOrder,
    query: String,
    categoryLabels: [String: String]
) -> [GalleryPlugin] {
    let words: String = foldSearch(query)
    let listed: [GalleryPlugin] = plugins.filter { plugin in
        switch filter {
        case .all: break
        case .featured: guard plugin.isFeatured else { return false }
        case .installed: guard plugin.installed else { return false }
        }
        return words.isEmpty || foldSearch(galleryWords(plugin, categoryLabels: categoryLabels)).contains(words)
    }
    return galleryOrdered(listed, order: order)
}

/// The plugins Dot reads that are not the gallery's, which Installed lists under its own heading: those whose name or
/// description holds the folded query; every one for an empty query, in the daemon's order.
public func galleryOthers(_ others: [OtherPlugin], query: String) -> [OtherPlugin] {
    let words: String = foldSearch(query)
    guard !words.isEmpty else { return others }
    return others.filter { foldSearch("\($0.name) \($0.description ?? "")").contains(words) }
}

/// The counts of the three filter choices, as the web's `paintCounts` gives them.
public func galleryCounts(plugins: [GalleryPlugin], others: [OtherPlugin]) -> GalleryCounts {
    GalleryCounts(
        all: plugins.count,
        featured: plugins.filter(\.isFeatured).count,
        installed: plugins.filter(\.installed).count + others.count)
}

private func galleryWords(_ plugin: GalleryPlugin, categoryLabels: [String: String]) -> String {
    let category: String = plugin.category ?? ""
    let label: String = plugin.category.flatMap { categoryLabels[$0] } ?? ""
    return [
        plugin.name,
        plugin.publisher ?? "",
        plugin.does,
        category,
        label,
        (plugin.skills ?? []).joined(separator: " "),
    ].joined(separator: " ")
}

private func galleryOrdered(_ plugins: [GalleryPlugin], order: GalleryOrder) -> [GalleryPlugin] {
    func byName(_ a: GalleryPlugin, _ b: GalleryPlugin) -> Bool {
        let byName: ComparisonResult = a.name.localizedCaseInsensitiveCompare(b.name)
        if byName != .orderedSame { return byName == .orderedAscending }
        return a.id < b.id
    }
    func byStars(_ a: GalleryPlugin, _ b: GalleryPlugin) -> Bool {
        let left: Int = a.stars ?? 0
        let right: Int = b.stars ?? 0
        if left != right { return left > right }
        return byName(a, b)
    }
    switch order {
    case .popular:
        return plugins.sorted(by: byStars)
    case .newest:
        return plugins.sorted { a, b in
            let left: String = a.added ?? ""
            let right: String = b.added ?? ""
            if left != right { return left > right }
            return byStars(a, b)
        }
    }
}
